class ChatbotUnavailableError(RuntimeError):
    """Raised when response generation is unavailable."""


def generate_response(message: str) -> str:
    """Generate an assistant response when a model provider is configured."""
    if not isinstance(message, str) or not message.strip():
        raise ValueError("A non-empty message is required.")

    raise ChatbotUnavailableError(
        "AI response generation is not configured; no response was generated."
    )
