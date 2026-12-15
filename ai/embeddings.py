import os
from typing import List

import requests
from dotenv import load_dotenv

from ai import ollama_service


load_dotenv()
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")


class EmbeddingUnavailableError(RuntimeError):
    """Raised when Ollama cannot be reached or the embedding model is missing."""


class EmbeddingResponseError(ValueError):
    """Raised when Ollama returns an embedding payload that cannot be used."""


def _validate_embeddings(payload: object, expected_count: int) -> List[List[float]]:
    if not isinstance(payload, dict) or "embeddings" not in payload:
        raise EmbeddingResponseError(
            "Ollama embedding response did not include embeddings."
        )

    embeddings = payload["embeddings"]
    if not isinstance(embeddings, list) or len(embeddings) != expected_count:
        raise EmbeddingResponseError(
            "Ollama returned a different number of embeddings than requested."
        )

    validated: List[List[float]] = []
    for embedding in embeddings:
        if (
            not isinstance(embedding, list)
            or not embedding
            or any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                for value in embedding
            )
        ):
            raise EmbeddingResponseError("Ollama returned an invalid embedding vector.")
        validated.append([float(value) for value in embedding])
    return validated


def _model_missing(response: requests.Response) -> bool:
    if response.status_code == 404:
        return True
    try:
        body = response.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    error_text = str(body.get("error", "")).lower()
    return "model" in error_text and "not found" in error_text


def _request_embeddings(texts: List[str]) -> List[List[float]]:
    try:
        response = requests.post(
            f"{ollama_service.OLLAMA_BASE_URL}/api/embed",
            json={"model": OLLAMA_EMBED_MODEL, "input": texts},
            timeout=ollama_service.OLLAMA_TIMEOUT_SECONDS,
        )
    except requests.ConnectionError as error:
        raise EmbeddingUnavailableError(
            "Could not connect to Ollama at "
            f"{ollama_service.OLLAMA_BASE_URL}. Start Ollama and try again."
        ) from error
    except requests.Timeout as error:
        raise EmbeddingUnavailableError(
            "Ollama did not respond in time while creating embeddings."
        ) from error
    except requests.RequestException as error:
        raise EmbeddingUnavailableError(
            "Ollama could not be reached while creating embeddings."
        ) from error

    if _model_missing(response):
        raise EmbeddingUnavailableError(
            f"Ollama embedding model '{OLLAMA_EMBED_MODEL}' is not installed. "
            f"Install it with: ollama pull {OLLAMA_EMBED_MODEL}"
        )

    try:
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as error:
        raise EmbeddingUnavailableError(
            "Ollama rejected the embedding request. Check that "
            f"'{OLLAMA_EMBED_MODEL}' is installed and Ollama is healthy."
        ) from error
    except ValueError as error:
        raise EmbeddingResponseError(
            "Ollama returned an invalid embedding response."
        ) from error

    return _validate_embeddings(payload, len(texts))


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Embed each text with the configured Ollama embedding model."""
    if isinstance(texts, str) or not isinstance(texts, list) or not texts:
        raise ValueError("At least one text value is required.")

    prepared: List[str] = []
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Each text value must be a non-empty string.")
        prepared.append(text)
    return _request_embeddings(prepared)


def embed_text(text: str) -> List[float]:
    """Embed one text with the configured Ollama embedding model."""
    return embed_texts([text])[0]
