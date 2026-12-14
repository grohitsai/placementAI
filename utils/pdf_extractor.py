import pymupdf


class PDFExtractionError(ValueError):
    """Raised when a PDF cannot provide usable text."""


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
