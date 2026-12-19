import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import database.mysql_connection
from backend.chatbot_service import ChatbotUnavailableError


class AssistantPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_path = str(Path(__file__).resolve().parents[1] / "app.py")

    def run_page(self):
        class Connection:
            def close(self):
                pass

        with patch(
            "database.mysql_connection.get_connection",
            return_value=Connection(),
        ):
            app = AppTest.from_file(self.app_path).run()
            return app.switch_page("pages/assistant.py").run()

    def test_empty_state_discloses_unavailable_ai_and_shows_suggestions(self):
        page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(any("Welcome!" in item.value for item in page.info))
        self.assertTrue(
            any("no AI response was generated" in item.value for item in page.info)
        )
        self.assertEqual(len(page.chat_input), 1)
        self.assertEqual(len(page.button), 3)

    def test_submitted_message_is_kept_without_an_invented_answer(self):
        with patch(
            "backend.chatbot_service.generate_response",
            side_effect=ChatbotUnavailableError("No model is configured."),
        ) as generate_response:
            page = self.run_page()
            page.chat_input[0].set_value("How do I prepare for an interview?")
            page = page.run()

        generate_response.assert_called_once_with(
            "How do I prepare for an interview?"
        )
        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any(
                "How do I prepare for an interview?" in item.value
                for item in page.markdown
            )
        )
        self.assertEqual(
            [message["role"] for message in page.session_state["assistant_messages"]],
            ["user"],
        )
        self.assertTrue(
            any("no AI response was generated" in item.value for item in page.info)
        )

    def test_successful_answer_is_added_to_chat_history(self):
        with patch(
            "backend.chatbot_service.generate_response",
            return_value=(
                "The package is 12 LPA.\n\nSources:\n- amazon.pdf, page 2"
            ),
        ) as generate_response:
            page = self.run_page()
            page.chat_input[0].set_value("What is the package?")
            page = page.run()

        generate_response.assert_called_once_with("What is the package?")
        self.assertEqual(len(page.exception), 0)
        self.assertEqual(
            [message["role"] for message in page.session_state["assistant_messages"]],
            ["user", "assistant"],
        )
        self.assertTrue(
            any("The package is 12 LPA." in item.value for item in page.markdown)
        )
        self.assertTrue(
            any("amazon.pdf, page 2" in item.value for item in page.markdown)
        )
        self.assertFalse(
            any("no AI response was generated" in item.value for item in page.info)
        )

    def test_confirmed_clear_removes_session_messages(self):
        with patch(
            "backend.chatbot_service.generate_response",
            side_effect=ChatbotUnavailableError("No model is configured."),
        ):
            page = self.run_page()
            page.chat_input[0].set_value("How do I prepare?")
            page = page.run()
            page.button(key="open_clear_assistant_conversation").click()
            page = page.run()

            page.button(key="confirm_clear_assistant_conversation").click()
            page = page.run()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(any("Welcome!" in item.value for item in page.info))
        self.assertFalse(
            any("How do I prepare?" in item.value for item in page.markdown)
        )
