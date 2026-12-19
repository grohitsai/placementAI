import logging
import unicodedata
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from uuid import uuid4

from ai import ollama_service, rag
from backend import company_service
from database.mysql_connection import get_connection
from utils import pdf_extractor


logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
UPLOADS_DIR = PROJECT_ROOT / "uploads"
MAX_PDF_SIZE_MB = 10
MAX_PDF_SIZE_BYTES = MAX_PDF_SIZE_MB * 1024 * 1024
STATUS_PENDING = "Pending"
STATUS_PROCESSING = "Processing"
STATUS_REVIEW_REQUIRED = "Review required"
STATUS_COMPLETED = "Completed"
STATUS_FAILED = "Failed"
APPROVED_FIELDS = {
    "job_role",
    "package",
    "eligibility",
    "drive_date",
    "application_deadline",
    "selection_process",
    "status",
}
DATE_FIELDS = {"drive_date", "application_deadline"}
TEXT_FIELD_LIMITS = {"job_role": 150, "package": 50, "status": 30}


class DocumentUploadError(ValueError):
    """Raised when an uploaded file does not meet the PDF upload requirements."""


class DocumentNotFoundError(LookupError):
    """Raised when a company document no longer exists."""


class DocumentProcessingError(RuntimeError):
    """Raised when PDF extraction or AI processing cannot be completed."""


class CompanyIdentityMismatchError(DocumentProcessingError):
    """Raised when the document company is not confirmed as the target company."""


class CompanyResolutionError(DocumentProcessingError):
    """Raised when the selected company no longer matches the review decision."""


def normalize_company_name(company_name: Optional[str]) -> str:
    """Normalize case, spacing, and punctuation without fuzzy matching."""
    if not isinstance(company_name, str):
        return ""
    normalized = unicodedata.normalize("NFKC", company_name).casefold()
    return "".join(character for character in normalized if character.isalnum())


def company_names_match(
    document_company_name: Optional[str],
    target_company_name: Optional[str],
) -> bool:
    document_name = normalize_company_name(document_company_name)
    target_name = normalize_company_name(target_company_name)
    return bool(document_name and target_name and document_name == target_name)


def _validate_upload(file_name: str, file_bytes: bytes) -> str:
    if not isinstance(file_name, str) or not file_name.strip():
        raise DocumentUploadError("Choose a PDF file to upload.")
    safe_name = file_name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not safe_name.casefold().endswith(".pdf"):
        raise DocumentUploadError("Only PDF files can be uploaded.")
    if len(safe_name) > 255:
        raise DocumentUploadError("The PDF filename must be 255 characters or fewer.")
    if not isinstance(file_bytes, bytes) or not file_bytes:
        raise DocumentUploadError("The uploaded file is empty.")
    if len(file_bytes) > MAX_PDF_SIZE_BYTES:
        raise DocumentUploadError(
            f"PDF files must be {MAX_PDF_SIZE_MB} MB or smaller."
        )
    if b"%PDF-" not in file_bytes[:1024]:
        raise DocumentUploadError("The uploaded file does not have a PDF signature.")
    return safe_name


@contextmanager
def _cursor(dictionary: bool = False) -> Iterator[Tuple[Any, Any]]:
    connection = get_connection()
    cursor = None
    try:
        cursor = (
            connection.cursor(dictionary=True)
            if dictionary
            else connection.cursor()
        )
        yield connection, cursor
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()

def get_company_documents(company_id: int) -> List[Dict[str, Any]]:
    """Return saved document metadata for one company."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT
                document_id,
                company_id,
                file_name,
                file_path,
                uploaded_at,
                processing_status
            FROM company_documents
            WHERE company_id = %s
            ORDER BY uploaded_at DESC, document_id DESC
            """,
            (company_id,),
        )
        return cursor.fetchall()


def _get_document(document_id: int) -> Dict[str, Any]:
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT document_id, company_id, file_name, file_path, processing_status
            FROM company_documents
            WHERE document_id = %s
            """,
            (document_id,),
        )
        document = cursor.fetchone()
    if document is None:
        raise DocumentNotFoundError(
            f"Company document ID {document_id} does not exist."
        )
    return document


def _set_status(document_id: int, status: str) -> None:
    with _cursor() as (connection, cursor):
        cursor.execute(
            "UPDATE company_documents SET processing_status = %s "
            "WHERE document_id = %s",
            (status, document_id),
        )
        connection.commit()


def upload_document(company_id: int, file_name: str, file_bytes: bytes) -> int:
    """Store a validated PDF and create its company_documents record."""
    safe_name = _validate_upload(file_name, file_bytes)
    if isinstance(company_id, bool) or not isinstance(company_id, int) or company_id < 1:
        raise ValueError("Select a valid company.")
    if company_service.get_company(company_id) is None:
        raise company_service.CompanyNotFoundError(
            f"Company ID {company_id} does not exist."
        )

    stored_name = f"{uuid4().hex}.pdf"
    company_directory = UPLOADS_DIR / str(company_id)
    company_directory.mkdir(parents=True, exist_ok=True)
    stored_path = company_directory / stored_name
    relative_path = (Path("uploads") / str(company_id) / stored_name).as_posix()
    stored_path.write_bytes(file_bytes)

    persisted = False
    connection = None
    cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO company_documents (
                company_id, file_name, file_path, uploaded_at, processing_status
            )
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, %s)
            """,
            (company_id, safe_name, relative_path, STATUS_PENDING),
        )
        connection.commit()
        persisted = True
        return cursor.lastrowid
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()
        if not persisted:
            try:
                stored_path.unlink()
            except OSError:
                logger.exception("Could not remove untracked PDF %s", stored_path)


def extract_uploaded_pdf(
    file_name: str,
    file_bytes: bytes,
) -> Tuple[str, Dict[str, Optional[str]]]:
    """Extract placement details from an in-memory PDF without saving it."""
    safe_name = _validate_upload(file_name, file_bytes)
    try:
        document_text = pdf_extractor.extract_text_from_pdf_bytes(file_bytes)
        extracted_details = ollama_service.extract_company_details(document_text)
    except (
        DocumentProcessingError,
        pdf_extractor.PDFExtractionError,
        ollama_service.OllamaUnavailableError,
        ollama_service.OllamaResponseError,
    ) as error:
        raise DocumentProcessingError(str(error)) from error
    return safe_name, extracted_details


def _resolve_stored_path(file_path: str) -> Path:
    candidate = Path(file_path)
    if candidate.is_absolute():
        raise DocumentProcessingError("The stored PDF path is invalid.")
    resolved_path = (PROJECT_ROOT / candidate).resolve()
    try:
        resolved_path.relative_to(UPLOADS_DIR.resolve())
    except ValueError as error:
        raise DocumentProcessingError("The stored PDF path is invalid.") from error
    return resolved_path


def _index_document_pdf(
    document_id: int,
    company_id: int,
    file_name: str,
    pdf_bytes: bytes,
) -> None:
    """Chunk and embed a PDF, replacing any chunks already stored for it."""
    try:
        pages = pdf_extractor.extract_pages_from_pdf_bytes(pdf_bytes)
        chunks = pdf_extractor.chunk_page_texts(pages)
        rag.replace_document_chunks(
            document_id,
            company_id,
            file_name,
            chunks,
        )
    except DocumentProcessingError:
        raise
    except Exception as error:
        raise DocumentProcessingError(
            f"Could not index the PDF for search: {error}"
        ) from error


def _update_document_index_company(document_id: int, company_id: int) -> None:
    """Update stored chunk company metadata without re-embedding the document."""
    try:
        rag.update_document_company(document_id, company_id)
    except Exception as error:
        raise DocumentProcessingError(
            "Could not update the document index for the new company: "
            f"{error}"
        ) from error


def process_document(document_id: int) -> Dict[str, Optional[str]]:
    """Extract PDF text, request placement details, and index the PDF."""
    document = _get_document(document_id)
    _set_status(document_id, STATUS_PROCESSING)
    try:
        pdf_path = _resolve_stored_path(document["file_path"])
        pdf_bytes = pdf_path.read_bytes()
        document_text = pdf_extractor.extract_text_from_pdf_bytes(pdf_bytes)
        extracted_details = ollama_service.extract_company_details(document_text)
        _index_document_pdf(
            document_id,
            document.get("company_id"),
            document.get("file_name"),
            pdf_bytes,
        )
    except (
        OSError,
        DocumentProcessingError,
        pdf_extractor.PDFExtractionError,
        ollama_service.OllamaUnavailableError,
        ollama_service.OllamaResponseError,
    ) as error:
        _set_status(document_id, STATUS_FAILED)
        raise DocumentProcessingError(str(error)) from error

    _set_status(document_id, STATUS_REVIEW_REQUIRED)
    return extracted_details


def _validate_approved_fields(
    approved_fields: Dict[str, Any],
    allow_empty: bool = False,
) -> Dict[str, Any]:
    if not isinstance(approved_fields, dict):
        raise ValueError("Approved placement fields must be provided as a mapping.")
    if not approved_fields and not allow_empty:
        raise ValueError("Approve at least one placement field to save.")
    unexpected_fields = set(approved_fields) - APPROVED_FIELDS
    if unexpected_fields:
        raise ValueError("The approval includes an unsupported company field.")

    validated = {}
    for field, value in approved_fields.items():
        if field in DATE_FIELDS:
            if isinstance(value, str):
                try:
                    value = date.fromisoformat(value)
                except ValueError as error:
                    raise ValueError(f"{field} must be a valid ISO date.") from error
            if value is not None and not isinstance(value, date):
                raise ValueError(f"{field} must be a date or None.")
        elif value is not None:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must contain a non-empty value.")
            value = value.strip()
            max_length = TEXT_FIELD_LIMITS.get(field)
            if max_length and len(value) > max_length:
                raise ValueError(
                    f"{field} must be {max_length} characters or fewer."
                )
        if value is not None:
            validated[field] = value
    if not validated and not allow_empty:
        raise ValueError("Approve at least one non-empty placement field to save.")
    return validated


def finalize_uploaded_document(
    file_name: str,
    file_bytes: bytes,
    document_company_name: Optional[str],
    confirmed_company_name: str,
    approved_fields: Dict[str, Any],
    resolution: str,
    existing_company_id: Optional[int] = None,
    confirm_company_name: bool = False,
) -> int:
    """Save an approved upload and its company changes in one transaction."""
    safe_name = _validate_upload(file_name, file_bytes)
    if (
        not isinstance(confirmed_company_name, str)
        or not confirmed_company_name.strip()
    ):
        raise ValueError("Confirm or enter the company name before saving.")
    confirmed_company_name = confirmed_company_name.strip()
    if len(confirmed_company_name) > 150:
        raise ValueError("Company name must be 150 characters or fewer.")
    if document_company_name is not None and not isinstance(
        document_company_name,
        str,
    ):
        raise ValueError("The extracted document company name is invalid.")
    if not isinstance(confirm_company_name, bool) or not confirm_company_name:
        raise CompanyIdentityMismatchError(
            "Confirm that the company name is correct before saving."
        )
    if resolution not in {"create", "update", "keep"}:
        raise ValueError("Choose how to resolve the company before saving.")
    if existing_company_id is not None and (
        isinstance(existing_company_id, bool)
        or not isinstance(existing_company_id, int)
        or existing_company_id < 1
    ):
        raise ValueError("Select a valid existing company.")
    if resolution == "create" and existing_company_id is not None:
        raise ValueError("A new company cannot have an existing company ID.")
    if resolution in {"update", "keep"} and existing_company_id is None:
        raise ValueError("Select an existing company before continuing.")

    if resolution == "keep":
        approved_fields = {}
    else:
        approved_fields = _validate_approved_fields(
            approved_fields,
            allow_empty=resolution == "create",
        )

    connection = None
    cursor = None
    transaction_started = False
    stored_path = None
    try:
        connection = get_connection()
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT company_id, company_name FROM companies FOR UPDATE"
        )
        matching_companies = [
            company
            for company in cursor.fetchall()
            if company_names_match(
                confirmed_company_name,
                company.get("company_name"),
            )
        ]

        if resolution == "create":
            if matching_companies:
                raise CompanyResolutionError(
                    "A company with this name already exists. Review the existing "
                    "company before saving."
                )
            target_company_id = company_service.insert_company_in_transaction(
                cursor,
                company_name=confirmed_company_name,
                job_role=approved_fields.get("job_role"),
                package=approved_fields.get("package"),
                eligibility=approved_fields.get("eligibility"),
                drive_date=approved_fields.get("drive_date"),
                application_deadline=approved_fields.get("application_deadline"),
                selection_process=approved_fields.get("selection_process"),
                status=approved_fields.get("status", "Upcoming"),
            )
        else:
            target_company = next(
                (
                    company
                    for company in matching_companies
                    if company["company_id"] == existing_company_id
                ),
                None,
            )
            if target_company is None:
                raise CompanyResolutionError(
                    "The company match has changed. Review the company name and "
                    "choose the matching company again."
                )
            target_company_id = existing_company_id
            if resolution == "update":
                assignments = ", ".join(
                    f"{field} = %s" for field in approved_fields
                )
                values = tuple(approved_fields.values()) + (target_company_id,)
                cursor.execute(
                    f"UPDATE companies SET {assignments} WHERE company_id = %s",
                    values,
                )

        stored_name = f"{uuid4().hex}.pdf"
        company_directory = UPLOADS_DIR / str(target_company_id)
        company_directory.mkdir(parents=True, exist_ok=True)
        stored_path = company_directory / stored_name
        relative_path = (
            Path("uploads") / str(target_company_id) / stored_name
        ).as_posix()
        stored_path.write_bytes(file_bytes)
        cursor.execute(
            """
            INSERT INTO company_documents (
                company_id, file_name, file_path, uploaded_at, processing_status
            )
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, %s)
            """,
            (
                target_company_id,
                safe_name,
                relative_path,
                STATUS_COMPLETED,
            ),
        )
        document_id = cursor.lastrowid
        if (
            isinstance(document_id, bool)
            or not isinstance(document_id, int)
            or document_id < 1
        ):
            raise DocumentProcessingError(
                "Could not determine the saved document ID for indexing."
            )
        _index_document_pdf(
            document_id,
            target_company_id,
            safe_name,
            file_bytes,
        )
        connection.commit()
        return target_company_id
    except Exception:
        if transaction_started:
            connection.rollback()
        if stored_path is not None:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not remove untracked PDF %s", stored_path)
        raise
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


def approve_document(
    document_id: int,
    target_company_id: int,
    document_company_name: Optional[str],
    approved_fields: Dict[str, Any],
    confirm_identity: bool = False,
) -> None:
    """Validate the target, save approved values, and complete the document."""
    approved_fields = _validate_approved_fields(approved_fields)
    if (
        isinstance(target_company_id, bool)
        or not isinstance(target_company_id, int)
        or target_company_id < 1
    ):
        raise ValueError("Select a valid target company.")
    if document_company_name is not None and not isinstance(
        document_company_name,
        str,
    ):
        raise ValueError("The extracted document company name is invalid.")
    if not isinstance(confirm_identity, bool):
        raise ValueError("Company identity confirmation must be true or false.")

    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT company_id, processing_status
            FROM company_documents
            WHERE document_id = %s
            FOR UPDATE
            """,
            (document_id,),
        )
        document = cursor.fetchone()
        if document is None:
            raise DocumentNotFoundError(
                f"Company document ID {document_id} does not exist."
            )
        if document["processing_status"] != STATUS_REVIEW_REQUIRED:
            raise DocumentProcessingError(
                "This document is not awaiting review. Process it again before saving."
            )

        cursor.execute(
            """
            SELECT company_id, company_name
            FROM companies
            WHERE company_id = %s
            FOR UPDATE
            """,
            (target_company_id,),
        )
        target_company = cursor.fetchone()
        if target_company is None:
            raise company_service.CompanyNotFoundError(
                f"Company ID {target_company_id} does not exist."
            )
        if not company_names_match(
            document_company_name,
            target_company["company_name"],
        ) and not confirm_identity:
            raise CompanyIdentityMismatchError(
                "The PDF company does not match the selected company. "
                "Confirm the correct target before saving."
            )

        assignments = ", ".join(f"{field} = %s" for field in approved_fields)
        values = tuple(approved_fields.values()) + (target_company_id,)
        cursor.execute(
            f"UPDATE companies SET {assignments} WHERE company_id = %s",
            values,
        )
        cursor.execute(
            "UPDATE company_documents SET company_id = %s, processing_status = %s "
            "WHERE document_id = %s",
            (target_company_id, STATUS_COMPLETED, document_id),
        )
        if document["company_id"] != target_company_id:
            _update_document_index_company(document_id, target_company_id)
        connection.commit()
    except Exception:
        if transaction_started:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
