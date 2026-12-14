from datetime import date
from typing import Any, Dict, List, Optional

from database.mysql_connection import get_connection


UPCOMING_WINDOW_DAYS = 7
SEVERAL_PENDING_TASKS = 3


class TaskNotFoundError(LookupError):
    """Raised when a task ID does not exist."""


def get_dashboard_data(today: Optional[date] = None) -> Dict[str, Any]:
    """Fetch all dashboard sections using one database connection."""
    current_date = today or date.today()
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM companies) AS total_companies,
                (
                    SELECT COUNT(*)
                    FROM companies
                    WHERE drive_date >= %s
                      AND LOWER(TRIM(COALESCE(status, ''))) <> 'completed'
                ) AS upcoming_drives,
                (
                    SELECT COUNT(*)
                    FROM study_tasks
                    WHERE LOWER(TRIM(COALESCE(status, ''))) = 'pending'
                ) AS pending_tasks,
                (SELECT COUNT(*) FROM study_tasks) AS total_tasks,
                (
                    SELECT COUNT(*)
                    FROM study_tasks
                    WHERE LOWER(TRIM(COALESCE(status, ''))) = 'completed'
                ) AS completed_tasks
            """,
            (current_date,),
        )
        summary_row = cursor.fetchone() or {}
        summary = {
            key: int(summary_row.get(key) or 0)
            for key in (
                "total_companies",
                "upcoming_drives",
                "pending_tasks",
                "total_tasks",
                "completed_tasks",
            )
        }
        summary["preparation_progress"] = (
            round(summary["completed_tasks"] * 100 / summary["total_tasks"])
            if summary["total_tasks"]
            else 0
        )

        cursor.execute(
            """
            SELECT
                CASE
                    WHEN status IS NULL OR TRIM(status) = '' THEN 'Unspecified'
                    ELSE TRIM(status)
                END AS status,
                COUNT(*) AS task_count
            FROM study_tasks
            GROUP BY
                CASE
                    WHEN status IS NULL OR TRIM(status) = '' THEN 'Unspecified'
                    ELSE TRIM(status)
                END
            ORDER BY status
            """
        )
        task_status_counts = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                task.task_id,
                task.task_title,
                task.topic,
                task.task_date,
                task.status,
                plan.plan_name,
                company.company_name
            FROM study_tasks AS task
            LEFT JOIN study_plans AS plan ON plan.plan_id = task.plan_id
            LEFT JOIN companies AS company ON company.company_id = plan.company_id
            WHERE task.task_date = %s
            ORDER BY task.task_id
            """,
            (current_date,),
        )
        todays_tasks = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                company_id,
                company_name,
                job_role,
                package,
                drive_date,
                status
            FROM companies
            WHERE drive_date >= %s
              AND LOWER(TRIM(COALESCE(status, ''))) <> 'completed'
            ORDER BY drive_date, company_id
            """,
            (current_date,),
        )
        upcoming_drives = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                company_id,
                company_name,
                application_deadline
            FROM companies
            WHERE application_deadline >= %s
            ORDER BY application_deadline, company_id
            """,
            (current_date,),
        )
        upcoming_deadlines = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                company_id,
                company_name,
                job_role,
                package,
                drive_date,
                status
            FROM companies
            ORDER BY created_at DESC, company_id DESC
            LIMIT 5
            """
        )
        recent_companies = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                practice.session_id,
                practice.session_type,
                practice.topic,
                COALESCE(practice.completed_at, practice.started_at) AS session_date,
                practice.status,
                (
                    SELECT practice_result.score
                    FROM practice_results AS practice_result
                    WHERE practice_result.session_id = practice.session_id
                    ORDER BY practice_result.created_at DESC, practice_result.result_id DESC
                    LIMIT 1
                ) AS score
            FROM practice_sessions AS practice
            ORDER BY
                COALESCE(practice.completed_at, practice.started_at) DESC,
                practice.session_id DESC
            LIMIT 5
            """
        )
        recent_practice_activity = cursor.fetchall()

        return {
            "today": current_date,
            "summary": summary,
            "task_status_counts": task_status_counts,
            "todays_tasks": todays_tasks,
            "upcoming_drives": upcoming_drives,
            "upcoming_deadlines": upcoming_deadlines,
            "recent_companies": recent_companies,
            "recent_practice_activity": recent_practice_activity,
        }
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def update_task_status(task_id: int, status: str) -> None:
    """Persist a user-requested task status change."""
    if status not in {"Completed", "Pending"}:
        raise ValueError("Task status must be Completed or Pending.")

    connection = get_connection()
    cursor = None
    transaction_started = False
    try:
        connection.start_transaction()
        transaction_started = True
        cursor = connection.cursor()
        cursor.execute(
            "SELECT task_id FROM study_tasks WHERE task_id = %s FOR UPDATE",
            (task_id,),
        )
        if cursor.fetchone() is None:
            raise TaskNotFoundError(f"Study task ID {task_id} does not exist.")

        cursor.execute(
            "UPDATE study_tasks SET status = %s WHERE task_id = %s",
            (status, task_id),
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


def build_recommendations(dashboard_data: Dict[str, Any]) -> List[str]:
    """Create simple recommendations from the dashboard's database results."""
    today = dashboard_data["today"]
    summary = dashboard_data["summary"]
    recommendations = []

    for drive in dashboard_data["upcoming_drives"]:
        days_remaining = (drive["drive_date"] - today).days
        if days_remaining <= UPCOMING_WINDOW_DAYS:
            timing = "today" if days_remaining == 0 else f"in {days_remaining} days"
            recommendations.append(
                f"{drive['company_name']}'s placement drive is {timing}."
            )
            break

    for deadline in dashboard_data["upcoming_deadlines"]:
        days_remaining = (deadline["application_deadline"] - today).days
        if days_remaining <= UPCOMING_WINDOW_DAYS:
            timing = "today" if days_remaining == 0 else f"in {days_remaining} days"
            recommendations.append(
                f"{deadline['company_name']}'s application deadline is {timing}."
            )
            break

    if summary["pending_tasks"] >= SEVERAL_PENDING_TASKS:
        recommendations.append(
            f"You have {summary['pending_tasks']} pending study tasks to review."
        )
    if summary["total_tasks"] == 0:
        recommendations.append("No study tasks have been scheduled yet.")
    elif not dashboard_data["todays_tasks"]:
        recommendations.append("No study tasks are scheduled for today.")

    if not recommendations:
        recommendations.append("No urgent preparation actions based on current records.")
    return recommendations
