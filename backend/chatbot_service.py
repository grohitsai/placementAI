from typing import Dict, List

from ai import ollama_service, rag


EMPTY_DOCUMENTS_RESPONSE = (
    "The uploaded placement documents do not contain enough information "
    "to answer that question."
)


class ChatbotUnavailableError(RuntimeError):
    """Raised when response generation is unavailable."""


def _format_source_citations(chunks: List[Dict[str, object]]) -> str:
    citations = []
    seen = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        file_name = chunk.get("file_name") or "unknown file"
        page_number = chunk.get("page_number")
        page_label = (
            f"page {page_number}"
            if page_number is not None
            else "unknown page"
        )
        citation = f"- {file_name}, {page_label}"
        if citation in seen:
            continue
        seen.add(citation)
        citations.append(citation)
    if not citations:
        return ""
    return "Sources:\n" + "\n".join(citations)


def generate_response(message: str) -> str:
    """Answer a placement question using retrieved PDF excerpts."""
    if not isinstance(message, str) or not message.strip():
        raise ValueError("A non-empty message is required.")
    question = message.strip()

    try:
        chunks = rag.retrieve_relevant_chunks(question)
    except Exception as error:
        raise ChatbotUnavailableError(
            "Could not search the uploaded placement documents: "
            f"{error}"
        ) from error

    if not chunks:
        return EMPTY_DOCUMENTS_RESPONSE

    try:
        prompt = rag.build_grounded_prompt(question, chunks)
    except Exception as error:
        raise ChatbotUnavailableError(
            f"Could not prepare the placement document context: {error}"
        ) from error

    try:
        answer = ollama_service.generate_text(prompt)
    except ollama_service.OllamaUnavailableError as error:
        raise ChatbotUnavailableError(str(error)) from error
    except ollama_service.OllamaResponseError as error:
        raise ChatbotUnavailableError(
            f"The AI model returned an invalid response: {error}"
        ) from error

    citations = _format_source_citations(chunks)
    if citations:
        return f"{answer}\n\n{citations}"
    return answer
