from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from database.mysql_connection import get_connection


SOURCE_COMPANY_DRIVE = "company_drive"
SOURCE_APPLICATION_DEADLINE = "application_deadline"
SOURCE_STUDY_TASK = "study_task"
SOURCE_MANUAL = "manual"

SOURCE_LABELS = {
    SOURCE_COMPANY_DRIVE: "Company",
    SOURCE_APPLICATION_DEADLINE: "Company",
    SOURCE_STUDY_TASK: "Study Task",
    SOURCE_MANUAL: "Manual",
}


class CalendarEventNotFoundError(LookupError):
    """Raised when a manual calendar event no longer exists."""


def _validate_date_range(
    start_date: Optional[date],
    end_date: Optional[date],
) -> None:
    if start_date is not None and not isinstance(start_date, date):
        raise ValueError("Start date must be a date.")
    if end_date is not None and not isinstance(end_date, date):
        raise ValueError("End date must be a date.")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("Start date must be on or before end date.")


def _date_conditions(
    column: str,
    start_date: Optional[date],
    end_date: Optional[date],
) -> Tuple[str, Tuple[date, ...]]:
    conditions = [f"{column} IS NOT NULL"]
    parameters = []
    if start_date is not None:
        conditions.append(f"{column} >= %s")
        parameters.append(start_date)
    if end_date is not None:
        conditions.append(f"{column} <= %s")
        parameters.append(end_date)
    if not conditions:
        return "", ()
    return " WHERE " + " AND ".join(conditions), tuple(parameters)


def _normalize_event(
    source: str,
    source_record_id: int,
    title: str,
    event_type: Optional[str],
    event_date: date,
    description: Optional[str],
    company_id: Optional[int],
    company_name: Optional[str],
    **details: Any,
) -> Dict[str, Any]:
    return {
        "event_key": f"{source}:{source_record_id}",
        "source": source,
        "source_label": SOURCE_LABELS[source],
        "source_record_id": source_record_id,
        "event_id": source_record_id if source == SOURCE_MANUAL else None,
        "title": title,
        "event_type": event_type or "Other",
        "event_date": event_date,
        "description": description,
        "company_id": company_id,
        "company_name": company_name,
        "editable": source == SOURCE_MANUAL,
        **details,
    }


def _deduplicate_events(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    unique_events = {}
    for event in events:
        identity = (event["source"], event["source_record_id"])
        unique_events.setdefault(identity, event)
    return list(unique_events.values())


def get_calendar_events(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """Return manual and generated events, optionally limited to a date range."""
    _validate_date_range(start_date, end_date)
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        events = []

        date_filter, parameters = _date_conditions(
            "calendar_events.event_date", start_date, end_date
        )
        cursor.execute(
            """
            SELECT
                calendar_events.event_id,
                calendar_events.event_title,
                calendar_events.event_type,
                calendar_events.event_date,
                calendar_events.description,
                calendar_events.company_id,
                companies.company_name
            FROM calendar_events
            LEFT JOIN companies ON companies.company_id = calendar_events.company_id
            """
            + date_filter
            + " ORDER BY calendar_events.event_date, calendar_events.event_id",
            parameters,
        )
        for row in cursor.fetchall():
            events.append(
                _normalize_event(
                    SOURCE_MANUAL,
                    row["event_id"],
                    row["event_title"],
                    row["event_type"],
                    row["event_date"],
                    row["description"],
                    row["company_id"],
                    row["company_name"],
                )
            )

        date_filter, parameters = _date_conditions(
            "drive_date", start_date, end_date
        )
        cursor.execute(
            """
            SELECT company_id, company_name, job_role, status, drive_date
            FROM companies
            """
            + date_filter
            + " ORDER BY drive_date, company_id",
            parameters,
        )
        for row in cursor.fetchall():
            description = " · ".join(
                value for value in (row["job_role"], row["status"]) if value
            ) or None
            events.append(
                _normalize_event(
                    SOURCE_COMPANY_DRIVE,
                    row["company_id"],
                    f"{row['company_name']} Placement Drive",
                    "Placement Drive",
                    row["drive_date"],
                    description,
                    row["company_id"],
                    row["company_name"],
                )
            )

        date_filter, parameters = _date_conditions(
            "application_deadline", start_date, end_date
        )
        cursor.execute(
            """
            SELECT company_id, company_name, job_role, application_deadline
            FROM companies
            """
            + date_filter
            + " ORDER BY application_deadline, company_id",
            parameters,
        )
        for row in cursor.fetchall():
            description = row["job_role"] or None
            events.append(
                _normalize_event(
                    SOURCE_APPLICATION_DEADLINE,
                    row["company_id"],
                    f"{row['company_name']} Application Deadline",
                    "Application Deadline",
                    row["application_deadline"],
                    description,
                    row["company_id"],
                    row["company_name"],
                )
            )

        date_filter, parameters = _date_conditions(
            "task.task_date", start_date, end_date
        )
        cursor.execute(
            """
            SELECT
                task.task_id,
                task.task_title,
                task.topic,
                task.status,
                task.task_date,
                plan.plan_name,
                company.company_id,
                company.company_name
            FROM study_tasks AS task
            LEFT JOIN study_plans AS plan ON plan.plan_id = task.plan_id
            LEFT JOIN companies AS company ON company.company_id = plan.company_id
            """
            + date_filter
            + " ORDER BY task.task_date, task.task_id",
            parameters,
        )
        for row in cursor.fetchall():
            description = " · ".join(
                value
                for value in (
                    row["topic"],
                    row["plan_name"],
                    row["status"],
                )
                if value
            ) or None
            events.append(
                _normalize_event(
                    SOURCE_STUDY_TASK,
                    row["task_id"],
                    row["task_title"],
                    "Study Task",
                    row["task_date"],
                    description,
                    row["company_id"],
                    row["company_name"],
                    status=row["status"],
                    plan_name=row["plan_name"],
                )
            )

        unique_events = _deduplicate_events(events)
        return sorted(
            unique_events,
            key=lambda event: (
                event["event_date"],
                event["title"].casefold(),
                event["source"],
                event["source_record_id"],
            ),
        )
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_upcoming_events(
    today: Optional[date] = None,
    limit: Optional[int] = 10,
) -> List[Dict[str, Any]]:
    """Return events from today onward, ordered by date and title."""
    current_date = today or date.today()
    events = get_calendar_events(start_date=current_date)
    if limit is not None:
        if limit < 0:
            raise ValueError("Limit must be zero or greater.")
        events = events[:limit]
    return events


def _prepare_event_values(
    event_title: str,
    event_type: str,
    event_date: date,
    company_id: Optional[int],
    description: Optional[str],
) -> Tuple[str, str, date, Optional[int], Optional[str]]:
    if not isinstance(event_title, str) or not event_title.strip():
        raise ValueError("Event title is required.")
    event_title = event_title.strip()
    if len(event_title) > 255:
        raise ValueError("Event title must be 255 characters or fewer.")
    if not isinstance(event_type, str) or not event_type.strip():
        raise ValueError("Event type is required.")
    event_type = event_type.strip()
    if len(event_type) > 50:
        raise ValueError("Event type must be 50 characters or fewer.")
    if not isinstance(event_date, date):
        raise ValueError("Event date is required.")
    if company_id is not None and (
        isinstance(company_id, bool) or not isinstance(company_id, int)
    ):
        raise ValueError("Company ID must be an integer or None.")
    description = description.strip() or None if description is not None else None
    return event_title, event_type, event_date, company_id, description


def add_calendar_event(
    event_title: str,
    event_type: str,
    event_date: date,
    company_id: Optional[int] = None,
    description: Optional[str] = None,
) -> int:
    """Insert a manual event and return its event_id."""
    values = _prepare_event_values(
        event_title, event_type, event_date, company_id, description
    )
    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO calendar_events (
                event_title, event_type, event_date, company_id, description
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            values,
        )
        event_id = cursor.lastrowid
        connection.commit()
        return event_id
    except Exception:
        if transaction_started:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def update_calendar_event(
    event_id: int,
    event_title: str,
    event_type: str,
    event_date: date,
    company_id: Optional[int] = None,
    description: Optional[str] = None,
) -> None:
    """Update a manual event; generated events are not stored in this table."""
    values = _prepare_event_values(
        event_title, event_type, event_date, company_id, description
    )
    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor()
        cursor.execute(
            "SELECT event_id FROM calendar_events WHERE event_id = %s FOR UPDATE",
            (event_id,),
        )
        if cursor.fetchone() is None:
            raise CalendarEventNotFoundError(
                f"Calendar event ID {event_id} does not exist."
            )
        cursor.execute(
            """
            UPDATE calendar_events
            SET event_title = %s,
                event_type = %s,
                event_date = %s,
                company_id = %s,
                description = %s
            WHERE event_id = %s
            """,
            (*values, event_id),
        )
        connection.commit()
    except Exception:
        if transaction_started:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def delete_calendar_event(event_id: int) -> None:
    """Delete a manual event by ID; generated events cannot be deleted here."""
    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor()
        cursor.execute(
            "SELECT event_id FROM calendar_events WHERE event_id = %s FOR UPDATE",
            (event_id,),
        )
        if cursor.fetchone() is None:
            raise CalendarEventNotFoundError(
                f"Calendar event ID {event_id} does not exist."
            )
        cursor.execute(
            "DELETE FROM calendar_events WHERE event_id = %s",
            (event_id,),
        )
        connection.commit()
    except Exception:
        if transaction_started:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_company_options() -> List[Dict[str, Any]]:
    """Return company IDs and names for optional event associations."""
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT company_id, company_name FROM companies "
            "ORDER BY company_name, company_id"
        )
        return cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()