"""One-time backfill of the ChromaDB RAG index for existing company PDFs.

Run manually from the project directory:
    venv\\Scripts\\python.exe scripts\\backfill_rag_index.py
"""

import sys
from pathlib import Path
from typing import Any, Dict, Iterable, IO, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai import rag
from backend import document_service
from database.mysql_connection import get_connection
from utils import pdf_extractor


class SkippedDocumentError(Exception):
    """Raised when a document record cannot be indexed as a valid stored PDF."""


def _is_positive_int(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 1


def load_document_records() -> List[Dict[str, Any]]:
    """Read existing company document metadata without modifying the database."""
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT document_id, company_id, file_name, file_path
            FROM company_documents
            ORDER BY document_id
            """
        )
        return list(cursor.fetchall())
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def backfill_document(record: object) -> int:
    """Index one stored PDF record and return the number of chunks indexed."""
    if not isinstance(record, dict):
        raise SkippedDocumentError("document record is invalid.")

    document_id = record.get("document_id")
    company_id = record.get("company_id")
    file_name = record.get("file_name")
    file_path = record.get("file_path")
    if (
        not _is_positive_int(document_id)
        or not _is_positive_int(company_id)
        or not isinstance(file_name, str)
        or not file_name.strip()
        or not isinstance(file_path, str)
        or not file_path.strip()
    ):
        raise SkippedDocumentError("document metadata is incomplete or invalid.")

    try:
        resolved_path = document_service._resolve_stored_path(file_path)
    except document_service.DocumentProcessingError as error:
        raise SkippedDocumentError(str(error)) from error
    if not resolved_path.is_file():
        raise SkippedDocumentError(f"PDF file not found: {file_path}")

    pdf_bytes = resolved_path.read_bytes()
    pages = pdf_extractor.extract_pages_from_pdf_bytes(pdf_bytes)
    chunks = pdf_extractor.chunk_page_texts(pages)
    if not chunks:
        raise ValueError("No indexable text chunks were extracted from the PDF.")

    rag.replace_document_chunks(
        document_id,
        company_id,
        file_name,
        chunks,
    )
    return len(chunks)


def backfill_documents(
    records: Optional[Iterable[object]] = None,
    output: Optional[IO[str]] = None,
) -> Dict[str, int]:
    """Backfill ChromaDB for all supplied records or all database records."""
    report_stream = sys.stdout if output is None else output
    if records is None:
        records = load_document_records()

    processed = 0
    skipped = 0
    failed = 0
    total_chunks = 0

    for record in records:
        document_id = record.get("document_id") if isinstance(record, dict) else None
        label = (
            f"document {document_id}"
            if document_id is not None
            else "unknown document"
        )
        try:
            chunk_count = backfill_document(record)
        except SkippedDocumentError as error:
            skipped += 1
            print(f"Skipped {label}: {error}", file=report_stream)
        except Exception as error:
            failed += 1
            print(f"Failed {label}: {error}", file=report_stream)
        else:
            processed += 1
            total_chunks += chunk_count
            print(
                f"Processed {label}: indexed {chunk_count} chunks",
                file=report_stream,
            )

    print("Backfill report:", file=report_stream)
    print(f"Documents processed: {processed}", file=report_stream)
    print(f"Documents skipped: {skipped}", file=report_stream)
    print(f"Documents failed: {failed}", file=report_stream)
    print(f"Total chunks indexed: {total_chunks}", file=report_stream)
    return {
        "processed": processed,
        "skipped": skipped,
        "failed": failed,
        "chunks_indexed": total_chunks,
    }


def main() -> int:
    try:
        report = backfill_documents()
    except Exception as error:
        print(
            f"Could not load company documents for backfill: {error}",
            file=sys.stderr,
        )
        return 1
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
