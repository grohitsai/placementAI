import unittest
from unittest.mock import patch

from ai import embeddings, ollama_service, rag
from backend import chatbot_service


class ChatbotServiceTests(unittest.TestCase):
    def setUp(self):
        self.chunks = [
            {
                "id": "15:2:0",
                "text": "Package: 12 LPA",
                "company_id": 7,
                "document_id": 15,
                "file_name": "amazon.pdf",
                "page_number": 2,
                "chunk_index": 0,
                "distance": 0.05,
            }
        ]

    def test_successful_retrieval_generates_grounded_answer_with_citations(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=self.chunks,
        ) as retrieve, patch.object(
            ollama_service,
            "generate_text",
            return_value="The package is 12 LPA.",
        ) as generate_text:
            response = chatbot_service.generate_response(
                "What is the package?"
            )

        retrieve.assert_called_once_with("What is the package?")
        prompt = generate_text.call_args.args[0]
        self.assertIn("What is the package?", prompt)
        self.assertIn("Package: 12 LPA", prompt)
        self.assertIn("[1] amazon.pdf, page 2", prompt)
        self.assertIn("using only the placement document excerpts", prompt)
        self.assertEqual(
            response,
            "The package is 12 LPA.\n\nSources:\n- amazon.pdf, page 2",
        )

    def test_source_citations_are_deduplicated_and_keep_retrieval_order(self):
        chunks = [
            {**self.chunks[0], "id": "15:2:0"},
            {**self.chunks[0], "id": "15:2:1", "chunk_index": 1},
            {
                **self.chunks[0],
                "id": "15:1:0",
                "page_number": 1,
                "chunk_index": 0,
            },
        ]
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=chunks,
        ), patch.object(
            ollama_service,
            "generate_text",
            return_value="Grounded answer.",
        ):
            response = chatbot_service.generate_response("What is the package?")

        self.assertIn(
            "Sources:\n- amazon.pdf, page 2\n- amazon.pdf, page 1",
            response,
        )

    def test_no_relevant_documents_returns_clear_message_without_generation(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=[],
        ), patch.object(
            rag,
            "build_grounded_prompt",
        ) as build_prompt, patch.object(
            ollama_service,
            "generate_text",
        ) as generate_text:
            response = chatbot_service.generate_response("What is the bond?")

        self.assertIn(
            "uploaded placement documents do not contain enough information",
            response,
        )
        build_prompt.assert_not_called()
        generate_text.assert_not_called()

    def test_insufficient_model_answer_is_preserved(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=self.chunks,
        ), patch.object(
            ollama_service,
            "generate_text",
            return_value=(
                "The uploaded documents do not contain that information."
            ),
        ):
            response = chatbot_service.generate_response("What is the bond?")

        self.assertIn(
            "uploaded documents do not contain that information",
            response,
        )
        self.assertIn("amazon.pdf, page 2", response)

    def test_ollama_unavailable_raises_chatbot_unavailable_error(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=self.chunks,
        ), patch.object(
            ollama_service,
            "generate_text",
            side_effect=ollama_service.OllamaUnavailableError(
                "Ollama is offline."
            ),
        ):
            with self.assertRaisesRegex(
                chatbot_service.ChatbotUnavailableError,
                "Ollama is offline",
            ):
                chatbot_service.generate_response("What is the package?")

    def test_missing_model_raises_chatbot_unavailable_error(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=self.chunks,
        ), patch.object(
            ollama_service,
            "generate_text",
            side_effect=ollama_service.OllamaUnavailableError(
                "Ollama model 'qwen2.5:3b' is not installed. "
                "Install it with: ollama pull qwen2.5:3b"
            ),
        ):
            with self.assertRaisesRegex(
                chatbot_service.ChatbotUnavailableError,
                "ollama pull qwen2.5:3b",
            ):
                chatbot_service.generate_response("What is the package?")

    def test_malformed_ollama_response_raises_chatbot_unavailable_error(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=self.chunks,
        ), patch.object(
            ollama_service,
            "generate_text",
            side_effect=ollama_service.OllamaResponseError(
                "Ollama returned an invalid response."
            ),
        ):
            with self.assertRaisesRegex(
                chatbot_service.ChatbotUnavailableError,
                "invalid response",
            ):
                chatbot_service.generate_response("What is the package?")

    def test_retrieval_errors_are_reported_gracefully(self):
        errors = (
            RuntimeError("ChromaDB collection failed."),
            embeddings.EmbeddingUnavailableError("Ollama is offline."),
        )
        for error in errors:
            with self.subTest(error=error):
                with patch.object(
                    rag,
                    "retrieve_relevant_chunks",
                    side_effect=error,
                ), patch.object(
                    ollama_service,
                    "generate_text",
                ) as generate_text:
                    with self.assertRaisesRegex(
                        chatbot_service.ChatbotUnavailableError,
                        "Could not search the uploaded placement documents",
                    ):
                        chatbot_service.generate_response(
                            "What is the package?"
                        )
                generate_text.assert_not_called()

    def test_empty_user_message_is_rejected_before_retrieval(self):
        for message in ("", "   ", None, 42):
            with self.subTest(message=message):
                with patch.object(
                    rag,
                    "retrieve_relevant_chunks",
                ) as retrieve:
                    with self.assertRaises(ValueError):
                        chatbot_service.generate_response(message)
                retrieve.assert_not_called()

    def test_question_whitespace_is_trimmed_before_retrieval(self):
        with patch.object(
            rag,
            "retrieve_relevant_chunks",
            return_value=[],
        ) as retrieve:
            chatbot_service.generate_response("  What is the package?  ")

        retrieve.assert_called_once_with("What is the package?")


if __name__ == "__main__":
    unittest.main()
