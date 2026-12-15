from typing import Dict, List, Tuple

import pymupdf


class PDFExtractionError(ValueError):
    """Raised when a PDF cannot provide usable text."""


PageText = Tuple[int, str]
TextChunk = Dict[str, object]


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise PDFExtractionError("The uploaded PDF is empty.")

    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (
        pymupdf.FileDataError,
        pymupdf.EmptyFileError,
        RuntimeError,
    ) as error:
        raise PDFExtractionError("The uploaded file is not a valid PDF.") from error

    try:
        with document:
            if document.needs_pass:
                raise PDFExtractionError(
                    "Password-protected PDFs are not supported."
                )
            if not document.page_count:
                raise PDFExtractionError("The PDF contains no pages.")

            text = "\n".join(page.get_text() for page in document)
    except (pymupdf.FileDataError, RuntimeError) as error:
        raise PDFExtractionError("The PDF could not be read.") from error

    if not text.strip():
        raise PDFExtractionError(
            "No selectable text was found in the PDF. Scanned PDFs are not supported."
        )
    return text


def extract_pages_from_pdf_bytes(pdf_bytes: bytes) -> List[PageText]:
    """Extract selectable text with 1-based page numbers, retaining empty pages."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise PDFExtractionError("The uploaded PDF is empty.")

    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (
        pymupdf.FileDataError,
        pymupdf.EmptyFileError,
        RuntimeError,
    ) as error:
        raise PDFExtractionError("The uploaded file is not a valid PDF.") from error

    page_texts = []
    try:
        with document:
            if document.needs_pass:
                raise PDFExtractionError(
                    "Password-protected PDFs are not supported."
                )
            if not document.page_count:
                raise PDFExtractionError("The PDF contains no pages.")

            for page_number, page in enumerate(document, start=1):
                page_texts.append((page_number, page.get_text()))
    except (pymupdf.FileDataError, RuntimeError) as error:
        raise PDFExtractionError("The PDF could not be read.") from error

    if not any(text.strip() for _, text in page_texts):
        raise PDFExtractionError(
            "No selectable text was found in the PDF. Scanned PDFs are not supported."
        )
    return page_texts


def _chunk_end(text: str, start: int, limit: int) -> int:
    if limit >= len(text) or text[limit].isspace():
        return limit

    previous_space = text.rfind(" ", start, limit)
    if previous_space > start:
        return previous_space

    next_space = text.find(" ", limit)
    return len(text) if next_space == -1 else next_space


def chunk_page_texts(
    pages: List[PageText],
    chunk_size: int = 1800,
    overlap: int = 250,
) -> List[TextChunk]:
    """Split page text into character-sized chunks without losing page provenance.

    Chunk indexes are zero-based within each source page. A single word longer
    than ``chunk_size`` is kept whole rather than split.
    """
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("Chunk size must be a positive integer.")
    if isinstance(overlap, bool) or not isinstance(overlap, int) or overlap < 0:
        raise ValueError("Chunk overlap must be a non-negative integer.")
    if overlap >= chunk_size:
        raise ValueError("Chunk overlap must be smaller than chunk size.")

    chunks: List[TextChunk] = []
    for page_number, page_text in pages:
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            raise ValueError("Page numbers must be positive integers.")
        if not isinstance(page_text, str):
            raise ValueError("Page text must be a string.")

        normalized_text = " ".join(page_text.split())
        if not normalized_text:
            continue

        start = 0
        page_chunk_index = 0
        while start < len(normalized_text):
            limit = min(start + chunk_size, len(normalized_text))
            end = _chunk_end(normalized_text, start, limit)
            chunk_text = normalized_text[start:end].strip()
            if chunk_text:
                chunks.append(
                    {
                        "page_number": page_number,
                        "chunk_index": page_chunk_index,
                        "text": chunk_text,
                    }
                )
                page_chunk_index += 1
            if end >= len(normalized_text):
                break

            next_start = max(start + 1, end - overlap)
            if next_start < len(normalized_text) and not normalized_text[
                next_start
            ].isspace():
                previous_space = normalized_text.rfind(" ", start, next_start)
                if previous_space > start:
                    next_start = previous_space + 1
                else:
                    next_space = normalized_text.find(" ", next_start, end)
                    next_start = next_space + 1 if next_space >= 0 else end
            while next_start < len(normalized_text) and normalized_text[
                next_start
            ].isspace():
                next_start += 1
            if next_start <= start:
                next_start = end
            start = next_start

    return chunks
