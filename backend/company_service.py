from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from database.mysql_connection import get_connection


class CompanyNotFoundError(LookupError):
    """Raised when a company ID does not exist."""


class CompanyHasRelatedRecordsError(Exception):
    """Raised when dependent data prevents a company from being deleted."""

    def __init__(self, related_counts: Dict[str, int]) -> None:
        self.related_counts = related_counts
        super().__init__("Company has related records.")


def _prepare_company_values(
    company_name: str,
    job_role: Optional[str],
    package: Optional[str],
    eligibility: Optional[str],
    selection_process: Optional[str],
    status: Optional[str],
) -> Tuple[str, Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
    company_name = company_name.strip()
    if not company_name:
        raise ValueError("Company name is required.")
    if len(company_name) > 150:
        raise ValueError("Company name must be 150 characters or fewer.")

    job_role = job_role.strip() or None if job_role is not None else None
    package = package.strip() or None if package is not None else None
    eligibility = eligibility.strip() or None if eligibility is not None else None
    selection_process = (
        selection_process.strip() or None if selection_process is not None else None
    )
    status = status.strip() or None if status is not None else None

    for label, value, max_length in (
        ("Job role", job_role, 150),
        ("Package", package, 50),
        ("Status", status, 30),
    ):
        if value is not None and len(value) > max_length:
            raise ValueError(f"{label} must be {max_length} characters or fewer.")

    return (
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    )


def _insert_company(
    cursor,
    company_values: Tuple[
        str,
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
    ],
    drive_date: Optional[date],
    application_deadline: Optional[date],
) -> int:
    company_name, job_role, package, eligibility, selection_process, status = (
        company_values
    )
    cursor.execute(
        """
        INSERT INTO companies (
            company_name,
            job_role,
            package,
            eligibility,
            drive_date,
            application_deadline,
            selection_process,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            company_name,
            job_role,
            package,
            eligibility,
            drive_date,
            application_deadline,
            selection_process,
            status,
        ),
    )
    return cursor.lastrowid


def insert_company_in_transaction(
    cursor,
    company_name: str,
    job_role: Optional[str] = None,
    package: Optional[str] = None,
    eligibility: Optional[str] = None,
    drive_date: Optional[date] = None,
    application_deadline: Optional[date] = None,
    selection_process: Optional[str] = None,
    status: Optional[str] = "Upcoming",
) -> int:
    """Insert a company using a caller-owned cursor without committing."""
    company_values = _prepare_company_values(
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    )
    return _insert_company(
        cursor,
        company_values,
        drive_date,
        application_deadline,
    )


def add_company(
    company_name: str,
    job_role: Optional[str] = None,
    package: Optional[str] = None,
    eligibility: Optional[str] = None,
    drive_date: Optional[date] = None,
    application_deadline: Optional[date] = None,
    selection_process: Optional[str] = None,
    status: Optional[str] = "Upcoming",
) -> int:
    """Insert a company and return its generated company_id."""
    (
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    ) = _prepare_company_values(
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    )

    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor()
        company_id = _insert_company(
            cursor,
            (
                company_name,
                job_role,
                package,
                eligibility,
                selection_process,
                status,
            ),
            drive_date,
            application_deadline,
        )
        connection.commit()
        return company_id
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_company(company_id: int) -> Optional[Dict[str, Any]]:
    """Return all editable fields for one company, or None if it no longer exists."""
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT
                company_id,
                company_name,
                job_role,
                package,
                eligibility,
                drive_date,
                application_deadline,
                selection_process,
                status
            FROM companies
            WHERE company_id = %s
            """,
            (company_id,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def update_company(
    company_id: int,
    company_name: str,
    job_role: Optional[str] = None,
    package: Optional[str] = None,
    eligibility: Optional[str] = None,
    drive_date: Optional[date] = None,
    application_deadline: Optional[date] = None,
    selection_process: Optional[str] = None,
    status: Optional[str] = "Upcoming",
) -> None:
    """Update an existing company; raise LookupError if its ID is missing."""
    (
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    ) = _prepare_company_values(
        company_name,
        job_role,
        package,
        eligibility,
        selection_process,
        status,
    )

    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            UPDATE companies
            SET
                company_name = %s,
                job_role = %s,
                package = %s,
                eligibility = %s,
                drive_date = %s,
                application_deadline = %s,
                selection_process = %s,
                status = %s
            WHERE company_id = %s
            """,
            (
                company_name,
                job_role,
                package,
                eligibility,
                drive_date,
                application_deadline,
                selection_process,
                status,
                company_id,
            ),
        )
        cursor.execute(
            "SELECT company_id FROM companies WHERE company_id = %s",
            (company_id,),
        )
        if cursor.fetchone() is None:
            connection.rollback()
            raise LookupError(f"Company ID {company_id} does not exist.")
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_companies() -> List[Dict[str, Any]]:
    """Return company records for the Companies page."""
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT
                company_id,
                company_name,
                job_role,
                package,
                drive_date,
                application_deadline,
                status,
                created_at
            FROM companies
            ORDER BY company_name, company_id
            """
        )
        return cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def delete_company(company_id: int) -> None:
    """Delete a company only when it has no dependent records."""
    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT company_id FROM companies WHERE company_id = %s FOR UPDATE",
            (company_id,),
        )
        if cursor.fetchone() is None:
            raise CompanyNotFoundError(f"Company ID {company_id} does not exist.")

        cursor.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM calendar_events WHERE company_id = %s)
                    AS calendar_events,
                (SELECT COUNT(*) FROM company_documents WHERE company_id = %s)
                    AS company_documents,
                (SELECT COUNT(*) FROM interview_research WHERE company_id = %s)
                    AS interview_research,
                (SELECT COUNT(*) FROM practice_sessions WHERE company_id = %s)
                    AS practice_sessions,
                (SELECT COUNT(*) FROM study_plans WHERE company_id = %s)
                    AS study_plans
            """,
            (company_id, company_id, company_id, company_id, company_id),
        )
        counts = cursor.fetchone() or {}
        related_counts = {
            table_name: int(count)
            for table_name, count in counts.items()
            if count
        }
        if related_counts:
            raise CompanyHasRelatedRecordsError(related_counts)

        cursor.execute(
            "DELETE FROM companies WHERE company_id = %s",
            (company_id,),
        )
        if cursor.rowcount != 1:
            raise CompanyNotFoundError(f"Company ID {company_id} does not exist.")
        connection.commit()
    except Exception:
        if transaction_started:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()