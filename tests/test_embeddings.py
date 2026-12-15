import unittest
from unittest.mock import patch

import requests

from ai import embeddings, ollama_service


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


class EmbeddingTests(unittest.TestCase):
    def test_embed_text_posts_one_input_and_returns_its_vector(self):
        response = FakeResponse({"embeddings": [[0.1, 0.2]]})
        with patch.object(embeddings.requests, "post", return_value=response) as post:
            vector = embeddings.embed_text("eligibility criteria")

        self.assertEqual(vector, [0.1, 0.2])
        self.assertEqual(
            post.call_args.args[0],
            f"{ollama_service.OLLAMA_BASE_URL}/api/embed",
        )
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "nomic-embed-text")
        self.assertEqual(payload["input"], ["eligibility criteria"])
        self.assertEqual(
            post.call_args.kwargs["timeout"],
            ollama_service.OLLAMA_TIMEOUT_SECONDS,
        )

    def test_embed_texts_preserves_order_for_multiple_inputs(self):
        response = FakeResponse({"embeddings": [[1, 0], [0, 1]]})
        with patch.object(embeddings.requests, "post", return_value=response) as post:
            vectors = embeddings.embed_texts(["first chunk", "second chunk"])

        self.assertEqual(vectors, [[1.0, 0.0], [0.0, 1.0]])
        self.assertEqual(
            post.call_args.kwargs["json"]["input"],
            ["first chunk", "second chunk"],
        )

    def test_configured_embedding_model_is_sent(self):
        response = FakeResponse({"embeddings": [[0.5]]})
        with patch.object(embeddings, "OLLAMA_EMBED_MODEL", "custom-embed"), patch.object(
            embeddings.requests, "post", return_value=response
        ) as post:
            embeddings.embed_text("package details")

        self.assertEqual(post.call_args.kwargs["json"]["model"], "custom-embed")

    def test_connection_failure_names_the_ollama_server(self):
        with patch.object(
            embeddings.requests,
            "post",
            side_effect=requests.ConnectionError,
        ):
            with self.assertRaises(embeddings.EmbeddingUnavailableError) as raised:
                embeddings.embed_text("drive date")

        self.assertIn(ollama_service.OLLAMA_BASE_URL, str(raised.exception))

    def test_missing_model_is_reported_with_install_command(self):
        response = FakeResponse(
            {"error": 'model "nomic-embed-text" not found'},
            status_code=404,
        )
        with patch.object(embeddings.requests, "post", return_value=response):
            with self.assertRaises(embeddings.EmbeddingUnavailableError) as raised:
                embeddings.embed_text("drive date")

        message = str(raised.exception)
        self.assertIn("nomic-embed-text", message)
        self.assertIn("ollama pull nomic-embed-text", message)

    def test_invalid_embedding_payload_is_rejected(self):
        responses = (
            {"model": "nomic-embed-text"},
            {"embeddings": [[0.1], [0.2]]},
            {"embeddings": [[True]]},
            {"embeddings": [None]},
        )
        for payload in responses:
            with self.subTest(payload=payload):
                with patch.object(
                    embeddings.requests,
                    "post",
                    return_value=FakeResponse(payload),
                ):
                    with self.assertRaises(embeddings.EmbeddingResponseError):
                        embeddings.embed_text("selection process")

    def test_non_json_response_is_rejected(self):
        with patch.object(
            embeddings.requests,
            "post",
            return_value=FakeResponse(ValueError("not json")),
        ):
            with self.assertRaises(embeddings.EmbeddingResponseError):
                embeddings.embed_text("selection process")

    def test_blank_text_is_rejected_before_the_request(self):
        with patch.object(embeddings.requests, "post") as post:
            with self.assertRaises(ValueError):
                embeddings.embed_texts(["useful", " "])
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
