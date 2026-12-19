import json
import unittest
from unittest.mock import patch

import requests

from ai import ollama_service


class FakeResponse:
    def __init__(self, value, status_code=200):
        self.value = value
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class OllamaServiceTests(unittest.TestCase):
    def test_returns_validated_fields_and_null_for_missing_values(self):
        response = FakeResponse(
            {
                "response": json.dumps(
                    {
                        "document_company_name": "Amazon",
                        "job_role": "Software Engineer",
                        "drive_date": "20 Dec 2026",
                    }
                )
            }
        )
        with patch.object(
            ollama_service.requests,
            "post",
            return_value=response,
        ) as post:
            details = ollama_service.extract_company_details(
                "Amazon: Software Engineer campus drive on 20 Dec 2026"
            )

        self.assertEqual(details["document_company_name"], "Amazon")
        self.assertEqual(details["job_role"], "Software Engineer")
        self.assertEqual(details["drive_date"], "2026-12-20")
        self.assertIsNone(details["package"])
        request_payload = post.call_args.kwargs["json"]
        self.assertEqual(request_payload["model"], "qwen2.5:3b")
        self.assertEqual(request_payload["options"]["temperature"], 0)
        self.assertIn("Never infer, guess, calculate", request_payload["prompt"])
        self.assertIn("document_company_name", request_payload["prompt"])
        self.assertIn("copy the date text exactly", request_payload["prompt"])

    def test_ollama_connection_failure_is_reported(self):
        with patch.object(
            ollama_service.requests,
            "post",
            side_effect=requests.ConnectionError,
        ):
            with self.assertRaises(ollama_service.OllamaUnavailableError):
                ollama_service.extract_company_details("A placement notice")

    def test_invalid_json_is_rejected(self):
        with patch.object(
            ollama_service.requests,
            "post",
            return_value=FakeResponse({"response": "not json"}),
        ):
            with self.assertRaises(ollama_service.OllamaResponseError):
                ollama_service.extract_company_details("A placement notice")

    def test_normalizes_unambiguous_dates_and_returns_null_otherwise(self):
        examples = (
            ("2026-03-04", "2026-03-04"),
            ("2026/3/4", "2026-03-04"),
            ("March 4, 2026", "2026-03-04"),
            ("4 Mar 2026", "2026-03-04"),
            ("13/04/2026", "2026-04-13"),
            ("04/13/2026", "2026-04-13"),
            ("03/04/2026", None),
            ("03/04-2026", None),
            ("February 30, 2026", None),
            ("4 March", None),
            (None, None),
        )
        for raw_date, expected in examples:
            with self.subTest(raw_date=raw_date):
                self.assertEqual(
                    ollama_service.normalize_document_date(raw_date),
                    expected,
                )

    def test_generate_text_posts_plain_prompt_with_configured_model(self):
        response = FakeResponse({"response": "  Package is 12 LPA.  "})
        with patch.object(
            ollama_service.requests,
            "post",
            return_value=response,
        ) as post:
            answer = ollama_service.generate_text("Answer from excerpts.")

        self.assertEqual(answer, "Package is 12 LPA.")
        self.assertEqual(
            post.call_args.args[0],
            f"{ollama_service.OLLAMA_BASE_URL}/api/generate",
        )
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "qwen2.5:3b")
        self.assertEqual(payload["prompt"], "Answer from excerpts.")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["temperature"], 0)
        self.assertNotIn("format", payload)
        self.assertEqual(
            post.call_args.kwargs["timeout"],
            ollama_service.OLLAMA_TIMEOUT_SECONDS,
        )

    def test_generate_text_reports_connection_failure(self):
        with patch.object(
            ollama_service.requests,
            "post",
            side_effect=requests.ConnectionError,
        ):
            with self.assertRaises(ollama_service.OllamaUnavailableError) as raised:
                ollama_service.generate_text("Answer from excerpts.")

        self.assertIn(ollama_service.OLLAMA_BASE_URL, str(raised.exception))

    def test_generate_text_reports_missing_model_with_install_command(self):
        response = FakeResponse(
            {"error": 'model "qwen2.5:3b" not found'},
            status_code=404,
        )
        with patch.object(
            ollama_service.requests,
            "post",
            return_value=response,
        ):
            with self.assertRaises(ollama_service.OllamaUnavailableError) as raised:
                ollama_service.generate_text("Answer from excerpts.")

        message = str(raised.exception)
        self.assertIn("qwen2.5:3b", message)
        self.assertIn("ollama pull qwen2.5:3b", message)

    def test_generate_text_rejects_malformed_responses(self):
        responses = (
            ValueError("not json"),
            [],
            {},
            {"response": None},
            {"response": "   "},
        )
        for payload in responses:
            with self.subTest(payload=payload):
                with patch.object(
                    ollama_service.requests,
                    "post",
                    return_value=FakeResponse(payload),
                ):
                    with self.assertRaises(ollama_service.OllamaResponseError):
                        ollama_service.generate_text("Answer from excerpts.")

    def test_generate_text_rejects_blank_prompt_before_request(self):
        with patch.object(ollama_service.requests, "post") as post:
            with self.assertRaises(ValueError):
                ollama_service.generate_text("   ")

        post.assert_not_called()

    def test_invalid_or_ambiguous_model_dates_become_null(self):
        response = FakeResponse(
            {
                "response": json.dumps(
                    {
                        "drive_date": "03/04/2026",
                        "application_deadline": "31 February 2026",
                    }
                )
            }
        )
        with patch.object(ollama_service.requests, "post", return_value=response):
            details = ollama_service.extract_company_details("A placement notice")

        self.assertIsNone(details["drive_date"])
        self.assertIsNone(details["application_deadline"])


if __name__ == "__main__":
    unittest.main()
