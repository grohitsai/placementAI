from contextlib import contextmanager
from datetime import date
from typing import Any, Dict, Iterator, List, Optional, Tuple

from database.mysql_connection import get_connection


PLAN_TYPES = ("General", "Company-specific")
TASK_STATUSES = ("Pending", "Completed")


class StudyPlanNotFoundError(LookupError):
	"""Raised when a study plan does not exist."""


class StudyTaskNotFoundError(LookupError):
	"""Raised when a study task does not exist."""


class CompanyNotFoundError(LookupError):
	"""Raised when a selected company does not exist."""


@contextmanager
def _cursor(dictionary: bool = False) -> Iterator[Tuple[Any, Any]]:
	connection = get_connection()
	cursor = None
	try:
		cursor = connection.cursor(dictionary=True) if dictionary else connection.cursor()
		yield connection, cursor
	finally:
		if cursor is not None:
			cursor.close()
		connection.close()


@contextmanager
def _transaction(dictionary: bool = False) -> Iterator[Tuple[Any, Any]]:
	with _cursor(dictionary=dictionary) as (connection, cursor):
		transaction_started = False
		try:
			connection.start_transaction()
			transaction_started = True
			yield connection, cursor
			connection.commit()
		except Exception:
			if transaction_started:
				connection.rollback()
			raise


def _prepare_plan_values(
	plan_name: str,
	plan_type: str,
	company_id: Optional[int],
	start_date: Optional[date],
	end_date: Optional[date],
) -> Tuple[str, str, Optional[int], Optional[date], Optional[date]]:
	if not isinstance(plan_name, str) or not plan_name.strip():
		raise ValueError("Plan name is required.")
	plan_name = plan_name.strip()
	if len(plan_name) > 150:
		raise ValueError("Plan name must be 150 characters or fewer.")
	if plan_type not in PLAN_TYPES:
		raise ValueError("Plan type must be General or Company-specific.")
	if plan_type == "General" and company_id is not None:
		raise ValueError("General plans cannot be linked to a company.")
	if plan_type == "Company-specific" and company_id is None:
		raise ValueError("Select a company for a company-specific plan.")
	if company_id is not None and (
		isinstance(company_id, bool) or not isinstance(company_id, int)
	):
		raise ValueError("Company ID must be an integer or None.")
	if start_date is not None and not isinstance(start_date, date):
		raise ValueError("Start date must be a date or None.")
	if end_date is not None and not isinstance(end_date, date):
		raise ValueError("End date must be a date or None.")
	if start_date is not None and end_date is not None and end_date < start_date:
		raise ValueError("End date cannot be before start date.")
	return plan_name, plan_type, company_id, start_date, end_date


def _prepare_task_values(
	task_title: str,
	topic: Optional[str],
	task_date: date,
) -> Tuple[str, Optional[str], date]:
	if not isinstance(task_title, str) or not task_title.strip():
		raise ValueError("Task title is required.")
	task_title = task_title.strip()
	if len(task_title) > 255:
		raise ValueError("Task title must be 255 characters or fewer.")
	topic = topic.strip() or None if topic is not None else None
	if topic is not None and len(topic) > 100:
		raise ValueError("Topic must be 100 characters or fewer.")
	if not isinstance(task_date, date):
		raise ValueError("Task date is required.")
	return task_title, topic, task_date


def _validate_company(connection_cursor, company_id: Optional[int]) -> None:
	if company_id is None:
		return
	_, cursor = connection_cursor
	cursor.execute(
		"SELECT company_id FROM companies WHERE company_id = %s FOR UPDATE",
		(company_id,),
	)
	if cursor.fetchone() is None:
		raise CompanyNotFoundError(f"Company ID {company_id} does not exist.")


def _validate_task_date(task_date: date, start_date: Optional[date], end_date: Optional[date]) -> None:
	if start_date is not None and task_date < start_date:
		raise ValueError("Task date cannot be before the plan start date.")
	if end_date is not None and task_date > end_date:
		raise ValueError("Task date cannot be after the plan end date.")


def _progress_values(row: Dict[str, Any]) -> Dict[str, int]:
	total_tasks = int(row.get("total_tasks") or 0)
	completed_tasks = int(row.get("completed_tasks") or 0)
	pending_tasks = int(row.get("pending_tasks") or 0)
	return {
		"total_tasks": total_tasks,
		"completed_tasks": completed_tasks,
		"pending_tasks": pending_tasks,
		"progress_percent": round(completed_tasks * 100 / total_tasks) if total_tasks else 0,
	}


def get_company_options() -> List[Dict[str, Any]]:
	"""Return company IDs and names for company-specific study plans."""
	with _cursor(dictionary=True) as (_, cursor):
		cursor.execute(
			"SELECT company_id, company_name FROM companies "
			"ORDER BY company_name, company_id"
		)
		return cursor.fetchall()


def get_study_plans() -> List[Dict[str, Any]]:
	"""Return study plans with company details and task progress counts."""
	with _cursor(dictionary=True) as (_, cursor):
		cursor.execute(
			"""
			SELECT
				plan.plan_id,
				plan.company_id,
				plan.plan_name,
				plan.plan_type,
				plan.start_date,
				plan.end_date,
				plan.created_at,
				company.company_name,
				COUNT(task.task_id) AS total_tasks,
				COALESCE(SUM(
					CASE WHEN LOWER(TRIM(COALESCE(task.status, ''))) = 'completed'
					THEN 1 ELSE 0 END
				), 0) AS completed_tasks,
				COALESCE(SUM(
					CASE WHEN LOWER(TRIM(COALESCE(task.status, ''))) = 'pending'
					THEN 1 ELSE 0 END
				), 0) AS pending_tasks
			FROM study_plans AS plan
			LEFT JOIN companies AS company ON company.company_id = plan.company_id
			LEFT JOIN study_tasks AS task ON task.plan_id = plan.plan_id
			GROUP BY
				plan.plan_id,
				plan.company_id,
				plan.plan_name,
				plan.plan_type,
				plan.start_date,
				plan.end_date,
				plan.created_at,
				company.company_name
			ORDER BY
				CASE WHEN plan.plan_type = 'General' THEN 0 ELSE 1 END,
				plan.plan_name,
				plan.plan_id
			"""
		)
		plans = cursor.fetchall()
	for plan in plans:
		plan.update(_progress_values(plan))
	return plans


def create_study_plan(
	plan_name: str,
	plan_type: str,
	company_id: Optional[int] = None,
	start_date: Optional[date] = None,
	end_date: Optional[date] = None,
) -> int:
	"""Create a study plan and return its generated plan_id."""
	values = _prepare_plan_values(
		plan_name, plan_type, company_id, start_date, end_date
	)
	with _transaction() as connection_cursor:
		_validate_company(connection_cursor, company_id)
		_, cursor = connection_cursor
		cursor.execute(
			"""
			INSERT INTO study_plans (
				plan_name, plan_type, company_id, start_date, end_date
			) VALUES (%s, %s, %s, %s, %s)
			""",
			values,
		)
		return cursor.lastrowid


def update_study_plan(
	plan_id: int,
	plan_name: str,
	plan_type: str,
	company_id: Optional[int] = None,
	start_date: Optional[date] = None,
	end_date: Optional[date] = None,
) -> None:
	"""Update plan details without changing its associated tasks."""
	values = _prepare_plan_values(
		plan_name, plan_type, company_id, start_date, end_date
	)
	with _transaction(dictionary=True) as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"SELECT plan_id FROM study_plans WHERE plan_id = %s FOR UPDATE",
			(plan_id,),
		)
		if cursor.fetchone() is None:
			raise StudyPlanNotFoundError(f"Study plan ID {plan_id} does not exist.")
		boundary_conditions = []
		boundary_parameters = [plan_id]
		if start_date is not None:
			boundary_conditions.append("task_date < %s")
			boundary_parameters.append(start_date)
		if end_date is not None:
			boundary_conditions.append("task_date > %s")
			boundary_parameters.append(end_date)
		if boundary_conditions:
			cursor.execute(
				"SELECT COUNT(*) AS out_of_range_count FROM study_tasks "
				"WHERE plan_id = %s AND task_date IS NOT NULL AND ("
				+ " OR ".join(boundary_conditions)
				+ ")",
				tuple(boundary_parameters),
			)
			out_of_range_count = int(cursor.fetchone()["out_of_range_count"] or 0)
			if out_of_range_count:
				raise ValueError(
					"The new plan date range would exclude scheduled tasks. "
					"Update those task dates first."
				)
		_validate_company(connection_cursor, company_id)
		cursor.execute(
			"""
			UPDATE study_plans
			SET plan_name = %s,
				plan_type = %s,
				company_id = %s,
				start_date = %s,
				end_date = %s
			WHERE plan_id = %s
			""",
			(*values, plan_id),
		)


def delete_study_plan(plan_id: int) -> None:
	"""Delete a plan; MySQL cascades the delete to its study tasks."""
	with _transaction() as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"SELECT plan_id FROM study_plans WHERE plan_id = %s FOR UPDATE",
			(plan_id,),
		)
		if cursor.fetchone() is None:
			raise StudyPlanNotFoundError(f"Study plan ID {plan_id} does not exist.")
		cursor.execute("DELETE FROM study_plans WHERE plan_id = %s", (plan_id,))


def get_plan_tasks(plan_id: int) -> List[Dict[str, Any]]:
	"""Return a plan's tasks ordered by scheduled date and task ID."""
	with _cursor(dictionary=True) as (_, cursor):
		cursor.execute(
			"SELECT plan_id FROM study_plans WHERE plan_id = %s",
			(plan_id,),
		)
		if cursor.fetchone() is None:
			raise StudyPlanNotFoundError(f"Study plan ID {plan_id} does not exist.")
		cursor.execute(
			"""
			SELECT task_id, plan_id, task_title, topic, task_date, status, created_at
			FROM study_tasks
			WHERE plan_id = %s
			ORDER BY task_date IS NULL, task_date, task_id
			""",
			(plan_id,),
		)
		return cursor.fetchall()


def create_study_task(
	plan_id: int,
	task_title: str,
	topic: Optional[str],
	task_date: date,
) -> int:
	"""Create a Pending task inside its plan's configured date boundaries."""
	values = _prepare_task_values(task_title, topic, task_date)
	with _transaction(dictionary=True) as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"""
			SELECT plan_id, start_date, end_date
			FROM study_plans
			WHERE plan_id = %s
			FOR UPDATE
			""",
			(plan_id,),
		)
		plan = cursor.fetchone()
		if plan is None:
			raise StudyPlanNotFoundError(f"Study plan ID {plan_id} does not exist.")
		_validate_task_date(task_date, plan["start_date"], plan["end_date"])
		cursor.execute(
			"""
			INSERT INTO study_tasks (plan_id, task_title, topic, task_date, status)
			VALUES (%s, %s, %s, %s, 'Pending')
			""",
			(plan_id, *values),
		)
		return cursor.lastrowid


def update_study_task(
	task_id: int,
	task_title: str,
	topic: Optional[str],
	task_date: date,
) -> None:
	"""Update a task's title, topic, and date within its plan's boundaries."""
	values = _prepare_task_values(task_title, topic, task_date)
	with _transaction(dictionary=True) as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"""
			SELECT task.task_id, plan.start_date, plan.end_date
			FROM study_tasks AS task
			JOIN study_plans AS plan ON plan.plan_id = task.plan_id
			WHERE task.task_id = %s
			FOR UPDATE
			""",
			(task_id,),
		)
		task = cursor.fetchone()
		if task is None:
			raise StudyTaskNotFoundError(f"Study task ID {task_id} does not exist.")
		_validate_task_date(task_date, task["start_date"], task["end_date"])
		cursor.execute(
			"""
			UPDATE study_tasks
			SET task_title = %s, topic = %s, task_date = %s
			WHERE task_id = %s
			""",
			(*values, task_id),
		)


def update_study_task_status(task_id: int, status: str) -> None:
	"""Set a task to Pending or Completed."""
	if status not in TASK_STATUSES:
		raise ValueError("Task status must be Pending or Completed.")
	with _transaction() as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"SELECT task_id FROM study_tasks WHERE task_id = %s FOR UPDATE",
			(task_id,),
		)
		if cursor.fetchone() is None:
			raise StudyTaskNotFoundError(f"Study task ID {task_id} does not exist.")
		cursor.execute(
			"UPDATE study_tasks SET status = %s WHERE task_id = %s",
			(status, task_id),
		)


def delete_study_task(task_id: int) -> None:
	"""Delete one task."""
	with _transaction() as connection_cursor:
		_, cursor = connection_cursor
		cursor.execute(
			"SELECT task_id FROM study_tasks WHERE task_id = %s FOR UPDATE",
			(task_id,),
		)
		if cursor.fetchone() is None:
			raise StudyTaskNotFoundError(f"Study task ID {task_id} does not exist.")
		cursor.execute("DELETE FROM study_tasks WHERE task_id = %s", (task_id,))


def get_plan_progress(plan_id: int) -> Dict[str, int]:
	"""Return total, completed, pending, and completion percentage for a plan."""
	with _cursor(dictionary=True) as (_, cursor):
		cursor.execute(
			"SELECT plan_id FROM study_plans WHERE plan_id = %s",
			(plan_id,),
		)
		if cursor.fetchone() is None:
			raise StudyPlanNotFoundError(f"Study plan ID {plan_id} does not exist.")
		cursor.execute(
			"""
			SELECT
				COUNT(*) AS total_tasks,
				COALESCE(SUM(
					CASE WHEN LOWER(TRIM(COALESCE(status, ''))) = 'completed'
					THEN 1 ELSE 0 END
				), 0) AS completed_tasks,
				COALESCE(SUM(
					CASE WHEN LOWER(TRIM(COALESCE(status, ''))) = 'pending'
					THEN 1 ELSE 0 END
				), 0) AS pending_tasks
			FROM study_tasks
			WHERE plan_id = %s
			""",
			(plan_id,),
		)
		return _progress_values(cursor.fetchone() or {})
