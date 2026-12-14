import logging
from datetime import date
from typing import Dict, List

import streamlit as st
from mysql.connector import Error as MySQLError

from backend import planner_service


logger = logging.getLogger(__name__)


def _format_date(value) -> str:
	return value.strftime("%b %d, %Y") if value else "Not set"


def _plan_label(plan: Dict) -> str:
	company = plan["company_name"] or "General"
	return f"{plan['plan_name']} · {company} · ID {plan['plan_id']}"


def _company_name_map(companies: List[Dict]) -> Dict:
	return {company["company_id"]: company["company_name"] for company in companies}


def _company_selector(companies: List[Dict], key: str, selected_id=None):
	company_ids = [company["company_id"] for company in companies]
	company_names = _company_name_map(companies)
	options = [None] + company_ids
	return st.selectbox(
		"Company",
		options=options,
		index=options.index(selected_id) if selected_id in options else 0,
		format_func=lambda company_id: (
			"Select a company" if company_id is None else company_names[company_id]
		),
		key=key,
	)


def _handle_database_error(action: str, error: Exception) -> None:
	logger.exception("Could not %s", action)
	st.error(f"Could not {action} because a database error occurred. Please retry.")


@st.dialog("Create study plan")
def _create_study_plan_dialog(companies: List[Dict]) -> None:
	plan_type = st.radio(
		"Plan type",
		options=planner_service.PLAN_TYPES,
		horizontal=True,
		key="create_study_plan_type",
	)
	with st.form("create_study_plan_form"):
		plan_name = st.text_input("Plan name *", max_chars=150)
		company_id = None
		if plan_type == "Company-specific":
			company_id = _company_selector(companies, "create_study_plan_company")
		start_date = st.date_input("Start date (optional)", value=None)
		end_date = st.date_input("End date (optional)", value=None)
		submitted = st.form_submit_button("Create plan", type="primary")
	if submitted:
		try:
			plan_id = planner_service.create_study_plan(
				plan_name,
				plan_type,
				company_id=company_id,
				start_date=start_date,
				end_date=end_date,
			)
		except ValueError as error:
			st.error(str(error))
		except planner_service.CompanyNotFoundError:
			st.error("The selected company no longer exists. Refresh and retry.")
		except MySQLError as error:
			_handle_database_error("create the study plan", error)
		else:
			st.session_state["study_planner_notice"] = f"Created study plan (ID: {plan_id})."
			st.rerun()


@st.dialog("Edit study plan")
def _edit_study_plan_dialog(plan: Dict, companies: List[Dict]) -> None:
	plan_id = plan["plan_id"]
	plan_type = st.radio(
		"Plan type",
		options=planner_service.PLAN_TYPES,
		index=(
			planner_service.PLAN_TYPES.index(plan["plan_type"])
			if plan["plan_type"] in planner_service.PLAN_TYPES
			else 0
		),
		horizontal=True,
		key=f"edit_study_plan_type_{plan_id}",
	)
	with st.form(f"edit_study_plan_form_{plan_id}"):
		plan_name = st.text_input(
			"Plan name *",
			value=plan["plan_name"],
			max_chars=150,
			key=f"edit_study_plan_name_{plan_id}",
		)
		company_id = None
		if plan_type == "Company-specific":
			company_id = _company_selector(
				companies,
				f"edit_study_plan_company_{plan_id}",
				plan["company_id"],
			)
		start_date = st.date_input(
			"Start date (optional)",
			value=plan["start_date"],
			key=f"edit_study_plan_start_{plan_id}",
		)
		end_date = st.date_input(
			"End date (optional)",
			value=plan["end_date"],
			key=f"edit_study_plan_end_{plan_id}",
		)
		submitted = st.form_submit_button("Save changes", type="primary")
	if submitted:
		try:
			planner_service.update_study_plan(
				plan_id,
				plan_name,
				plan_type,
				company_id=company_id,
				start_date=start_date,
				end_date=end_date,
			)
		except ValueError as error:
			st.error(str(error))
		except planner_service.StudyPlanNotFoundError:
			st.error("This study plan no longer exists. Refresh and retry.")
		except planner_service.CompanyNotFoundError:
			st.error("The selected company no longer exists. Refresh and retry.")
		except MySQLError as error:
			_handle_database_error("update the study plan", error)
		else:
			st.session_state.pop("study_planner_edit_plan_id", None)
			st.session_state["study_planner_notice"] = "Updated the study plan."
			st.rerun()


@st.dialog("Confirm study plan deletion")
def _confirm_study_plan_deletion(plan: Dict) -> None:
	task_count = int(plan["total_tasks"] or 0)
	st.warning(f"Delete '{plan['plan_name']}'?")
	if task_count:
		st.write(
			f"This plan has {task_count} associated study task(s). "
			"They will also be deleted by the existing foreign-key cascade."
		)
	else:
		st.write(
			"Any tasks added before deletion will also be deleted by the existing "
			"foreign-key cascade."
		)
	confirm_column, cancel_column = st.columns(2)
	with confirm_column:
		if st.button(
			"Delete plan and tasks",
			type="primary",
			key=f"confirm_delete_study_plan_{plan['plan_id']}",
		):
			try:
				planner_service.delete_study_plan(plan["plan_id"])
			except planner_service.StudyPlanNotFoundError:
				st.error("This study plan no longer exists. Refresh and retry.")
			except MySQLError as error:
				_handle_database_error("delete the study plan", error)
			else:
				st.session_state.pop("study_planner_edit_plan_id", None)
				st.session_state["study_planner_notice"] = "Deleted the study plan and its tasks."
				st.rerun()
	with cancel_column:
		if st.button("Cancel", key=f"cancel_delete_study_plan_{plan['plan_id']}"):
			st.rerun()


@st.dialog("Confirm task deletion")
def _confirm_task_deletion(task: Dict) -> None:
	st.warning(f"Delete '{task['task_title']}'?")
	if st.button(
		"Delete task",
		type="primary",
		key=f"confirm_delete_study_task_{task['task_id']}",
	):
		try:
			planner_service.delete_study_task(task["task_id"])
		except planner_service.StudyTaskNotFoundError:
			st.error("This study task no longer exists. Refresh and retry.")
		except MySQLError as error:
			_handle_database_error("delete the study task", error)
		else:
			st.session_state.pop("study_planner_edit_task_id", None)
			st.session_state["study_planner_notice"] = "Deleted the study task."
			st.rerun()
	if st.button("Cancel", key=f"cancel_delete_study_task_{task['task_id']}"):
		st.rerun()


def _task_editor(task: Dict, plan: Dict) -> None:
	task_id = task["task_id"]
	with st.form(f"edit_study_task_form_{task_id}"):
		title = st.text_input(
			"Task title *",
			value=task["task_title"],
			max_chars=255,
			key=f"edit_study_task_title_{task_id}",
		)
		topic = st.text_input(
			"Topic",
			value=task["topic"] or "",
			max_chars=100,
			key=f"edit_study_task_topic_{task_id}",
		)
		task_date = st.date_input(
			"Scheduled date",
			value=task["task_date"],
			key=f"edit_study_task_date_{task_id}",
		)
		submitted = st.form_submit_button("Save task", type="primary")
	if submitted:
		try:
			planner_service.update_study_task(task_id, title, topic, task_date)
		except ValueError as error:
			st.error(str(error))
		except planner_service.StudyTaskNotFoundError:
			st.error("This study task no longer exists. Refresh and retry.")
		except MySQLError as error:
			_handle_database_error("update the study task", error)
		else:
			st.session_state.pop("study_planner_edit_task_id", None)
			st.session_state["study_planner_notice"] = "Updated the study task."
			st.rerun()
	if st.button("Cancel task edit", key=f"cancel_edit_study_task_{task_id}"):
		st.session_state.pop("study_planner_edit_task_id", None)
		st.rerun()


def _plan_tasks(plan: Dict) -> None:
	plan_id = plan["plan_id"]
	try:
		tasks = planner_service.get_plan_tasks(plan_id)
	except planner_service.StudyPlanNotFoundError:
		st.error("This study plan no longer exists. Refresh the page and retry.")
		return
	except MySQLError as error:
		_handle_database_error("load study tasks", error)
		return

	if tasks:
		rows = [
			{
				"Task": task["task_title"],
				"Topic": task["topic"] or "—",
				"Scheduled date": _format_date(task["task_date"]),
				"Status": task["status"] or "Unspecified",
			}
			for task in tasks
		]
		st.dataframe(rows, hide_index=True, width="stretch")
		for task in tasks:
			status_column, edit_column, delete_column = st.columns([3, 1, 1])
			with status_column:
				st.caption(
					f"{task['task_title']} · {task['status'] or 'Unspecified'}"
				)
			with edit_column:
				if st.button("Edit", key=f"edit_study_task_{task['task_id']}"):
					st.session_state["study_planner_edit_task_id"] = task["task_id"]
					st.rerun()
			with delete_column:
				if st.button("Delete", key=f"delete_study_task_{task['task_id']}"):
					_confirm_task_deletion(task)
			if st.session_state.get("study_planner_edit_task_id") == task["task_id"]:
				_task_editor(task, plan)
			if task["status"] == "Completed":
				button_label, new_status = "Mark pending", "Pending"
			else:
				button_label, new_status = "Mark completed", "Completed"
			if st.button(button_label, key=f"toggle_task_status_{task['task_id']}"):
				try:
					planner_service.update_study_task_status(task["task_id"], new_status)
				except planner_service.StudyTaskNotFoundError:
					st.error("This study task no longer exists. Refresh and retry.")
				except MySQLError as error:
					_handle_database_error("update the task status", error)
				else:
					st.session_state["study_planner_notice"] = f"Task marked {new_status.lower()}."
					st.rerun()
	else:
		st.info("No tasks in this plan yet.")

	with st.expander("Add task"):
		default_date = date.today()
		if plan["start_date"] and default_date < plan["start_date"]:
			default_date = plan["start_date"]
		if plan["end_date"] and default_date > plan["end_date"]:
			default_date = plan["end_date"]
		with st.form(f"add_study_task_form_{plan_id}"):
			task_title = st.text_input("Task title *", max_chars=255)
			topic = st.text_input("Topic", max_chars=100)
			task_date = st.date_input("Scheduled date *", value=default_date)
			submitted = st.form_submit_button("Add task", type="primary")
		if submitted:
			try:
				task_id = planner_service.create_study_task(
					plan_id,
					task_title,
					topic,
					task_date,
				)
			except ValueError as error:
				st.error(str(error))
			except planner_service.StudyPlanNotFoundError:
				st.error("This study plan no longer exists. Refresh and retry.")
			except MySQLError as error:
				_handle_database_error("add the study task", error)
			else:
				st.session_state["study_planner_notice"] = f"Added study task (ID: {task_id})."
				st.rerun()


st.title("Study Planner")
st.write("Organize preparation plans and track your progress.")
notice = st.session_state.pop("study_planner_notice", None)
if notice:
	st.success(notice)

try:
	plans = planner_service.get_study_plans()
	companies = planner_service.get_company_options()
except MySQLError as error:
	_handle_database_error("load study planner data", error)
	st.stop()

total_plans = len(plans)
total_tasks = sum(plan["total_tasks"] for plan in plans)
completed_tasks = sum(plan["completed_tasks"] for plan in plans)
pending_tasks = sum(plan["pending_tasks"] for plan in plans)
overall_progress = round(completed_tasks * 100 / total_tasks) if total_tasks else 0

metric_columns = st.columns(5)
metric_columns[0].metric("Preparation progress", f"{overall_progress}%")
metric_columns[1].metric("Study plans", total_plans)
metric_columns[2].metric("Total tasks", total_tasks)
metric_columns[3].metric("Completed", completed_tasks)
metric_columns[4].metric("Pending", pending_tasks)
st.progress(overall_progress / 100, text="Overall task completion")

if st.button("Create Study Plan", type="primary", key="open_create_study_plan"):
	_create_study_plan_dialog(companies)

general_plans = [plan for plan in plans if plan["plan_type"] == "General"]
company_plans = [plan for plan in plans if plan["plan_type"] != "General"]

st.divider()
st.subheader("General Study Plans")
if general_plans:
	st.dataframe(
		[
			{
				"Plan": plan["plan_name"],
				"Start date": _format_date(plan["start_date"]),
				"End date": _format_date(plan["end_date"]),
				"Tasks": plan["total_tasks"],
				"Completed": plan["completed_tasks"],
				"Progress": f"{plan['progress_percent']}%",
			}
			for plan in general_plans
		],
		hide_index=True,
		width="stretch",
	)
else:
	st.info("No general study plans yet.")

st.subheader("Company-specific Study Plans")
if company_plans:
	st.dataframe(
		[
			{
				"Plan": plan["plan_name"],
				"Company": plan["company_name"] or "Not set",
				"Start date": _format_date(plan["start_date"]),
				"End date": _format_date(plan["end_date"]),
				"Tasks": plan["total_tasks"],
				"Completed": plan["completed_tasks"],
				"Progress": f"{plan['progress_percent']}%",
			}
			for plan in company_plans
		],
		hide_index=True,
		width="stretch",
	)
else:
	st.info("No company-specific study plans yet.")

if plans:
	st.divider()
	st.subheader("Open a study plan")
	plan_ids = [plan["plan_id"] for plan in plans]
	selected_plan_id = st.selectbox(
		"Select a plan",
		options=plan_ids,
		format_func=lambda plan_id: _plan_label(
			next(plan for plan in plans if plan["plan_id"] == plan_id)
		),
		key="selected_study_plan_id",
	)
	selected_plan = next(plan for plan in plans if plan["plan_id"] == selected_plan_id)
	st.subheader(selected_plan["plan_name"])
	plan_details = st.columns(4)
	plan_details[0].metric("Tasks", selected_plan["total_tasks"])
	plan_details[1].metric("Completed", selected_plan["completed_tasks"])
	plan_details[2].metric("Pending", selected_plan["pending_tasks"])
	plan_details[3].metric("Progress", f"{selected_plan['progress_percent']}%")
	st.caption(
		f"{selected_plan['plan_type']} · "
		f"{selected_plan['company_name'] or 'No company'} · "
		f"{_format_date(selected_plan['start_date'])} to "
		f"{_format_date(selected_plan['end_date'])}"
	)
	if selected_plan["start_date"] or selected_plan["end_date"]:
		st.caption("Task dates must fall within the plan's configured date boundaries.")
	else:
		st.caption("No plan date boundaries are set; tasks may be scheduled on any date.")
	edit_column, delete_column = st.columns(2)
	with edit_column:
		if st.button("Edit plan", key=f"edit_study_plan_{selected_plan_id}"):
			_edit_study_plan_dialog(selected_plan, companies)
	with delete_column:
		if st.button("Delete plan", key=f"delete_study_plan_{selected_plan_id}"):
			_confirm_study_plan_deletion(selected_plan)
	_plan_tasks(selected_plan)
