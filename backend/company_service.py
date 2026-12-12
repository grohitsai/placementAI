from datetime import date
from typing import Optional

from database.mysql_connection import get_connection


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
    company_name = company_name.strip()
    if not company_name:
        raise ValueError("Company name is required.")
    if len(company_name) > 150:
        raise ValueError("Company name must be 150 characters or fewer.")

    optional_text = (
        job_role,
        package,
        eligibility,
        selection_process,
    )
    normalized_text = tuple(value.strip() or None if value is not None else None for value in optional_text)
    status = status.strip() or None if status is not None else None

    for label, value, max_length in (
        ("Job role", normalized_text[0], 150),
        ("Package", normalized_text[1], 50),
        ("Status", status, 30),
    ):
        if value is not None and len(value) > max_length:
            raise ValueError(f"{label} must be {max_length} characters or fewer.")

    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor()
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
                normalized_text[0],
                normalized_text[1],
                normalized_text[2],
                drive_date,
                application_deadline,
                normalized_text[3],
                status,
            ),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()