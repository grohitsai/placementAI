import logging
from datetime import date
from typing import Dict

import plotly.graph_objects as go
import streamlit as st
from mysql.connector import Error as MySQLError

from backend import dashboard_service


logger = logging.getLogger(__name__)


def _save_task_status(task_id: int, status: str) -> None:
    try:
        dashboard_service.update_task_status(task_id, status)
    except dashboard_service.TaskNotFoundError:
        st.error("This task no longer exists. Refresh the dashboard and try again.")
    except MySQLError:
        logger.exception("Could not update study task ID %s", task_id)
        st.error("The task status was not updated because a database error occurred.")
    else:
        st.rerun()


def _days_remaining(target_date: date, today: date) -> int:
    return (target_date - today).days


st.title("PlacementAI Dashboard")
today = date.today()
st.subheader("Welcome back")
st.write("Stay focused, prepare consistently, and keep your placement goals in view.")
st.caption(today.strftime("%A, %B %d, %Y"))

navigation_columns = st.columns(4)
for column, page_path, label in zip(
    navigation_columns,
    (
        "pages/companies.py",
        "pages/calendar.py",
        "pages/study_planner.py",
        "pages/practice.py",
    ),
    ("Companies", "Calendar", "Study Planner", "Practice"),
):
    with column:
        st.page_link(page_path, label=label)

if st.button("Refresh dashboard"):
    st.rerun()

try:
    dashboard_data = dashboard_service.get_dashboard_data(today)
except MySQLError:
    logger.exception("Could not load dashboard data")
    st.error(
        "Dashboard data could not be loaded. Check the MySQL connection and retry."
    )
    st.stop()

summary = dashboard_data["summary"]

st.divider()
summary_columns = st.columns(4)
summary_columns[0].metric("Total Companies", summary["total_companies"])
summary_columns[1].metric("Upcoming Drives", summary["upcoming_drives"])
summary_columns[2].metric("Pending Tasks", summary["pending_tasks"])
summary_columns[3].metric(
    "Preparation Progress",
    f"{summary['preparation_progress']}%",
)

st.divider()
st.subheader("Today's Tasks")
todays_tasks = dashboard_data["todays_tasks"]
if not todays_tasks:
    st.info("No study tasks are scheduled for today.")
else:
    for task in todays_tasks:
        task_column, status_column, completed_column, pending_column = st.columns(
            [5, 1.4, 1.5, 1.4]
        )
        with task_column:
            st.write(task["task_title"])
            related_details = [
                value
                for value in (task["topic"], task["plan_name"], task["company_name"])
                if value
            ]
            if related_details:
                st.caption(" · ".join(related_details))

        current_status = (task["status"] or "Unspecified").strip()
        with status_column:
            st.caption(f"Status: {current_status}")

        status_key = current_status.casefold()
        with completed_column:
            if status_key != "completed" and st.button(
                "Complete",
                key=f"complete_task_{task['task_id']}",
            ):
                _save_task_status(task["task_id"], "Completed")
        with pending_column:
            if status_key != "pending" and st.button(
                "Pending",
                key=f"pending_task_{task['task_id']}",
            ):
                _save_task_status(task["task_id"], "Pending")

st.divider()
drives_column, deadlines_column = st.columns(2)
with drives_column:
    st.subheader("Upcoming Placement Drives")
    upcoming_drives = dashboard_data["upcoming_drives"]
    if upcoming_drives:
        drive_rows = [
            {
                "Company": drive["company_name"],
                "Job role": drive["job_role"] or "—",
                "Package": drive["package"] or "—",
                "Drive date": drive["drive_date"],
                "Days remaining": _days_remaining(drive["drive_date"], today),
                "Status": drive["status"] or "Unspecified",
            }
            for drive in upcoming_drives
        ]
        st.dataframe(drive_rows, hide_index=True, width="stretch")
    else:
        st.info("No upcoming placement drives.")
    st.page_link("pages/companies.py", label="Open Companies")

with deadlines_column:
    st.subheader("Application Deadlines")
    upcoming_deadlines = dashboard_data["upcoming_deadlines"]
    if upcoming_deadlines:
        deadline_rows = [
            {
                "Company": deadline["company_name"],
                "Deadline": deadline["application_deadline"],
                "Days remaining": _days_remaining(
                    deadline["application_deadline"],
                    today,
                ),
            }
            for deadline in upcoming_deadlines
        ]
        st.dataframe(deadline_rows, hide_index=True, width="stretch")
    else:
        st.info("No upcoming application deadlines.")

st.divider()
st.subheader("Preparation Progress")
task_status_counts = dashboard_data["task_status_counts"]
if not task_status_counts:
    st.info("Complete study tasks to see your preparation progress.")
else:
    status_colors: Dict[str, str] = {
        "completed": "#2563eb",
        "pending": "#93c5fd",
        "in progress": "#0ea5e9",
    }
    labels = [row["status"] for row in task_status_counts]
    values = [int(row["task_count"]) for row in task_status_counts]
    colors = [
        status_colors.get(label.strip().casefold(), "#94a3b8")
        for label in labels
    ]
    progress_figure = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.55,
                sort=False,
                marker={"colors": colors},
                textinfo="label+percent",
            )
        ]
    )
    progress_figure.update_layout(
        height=320,
        margin={"l": 8, "r": 8, "t": 12, "b": 8},
        showlegend=True,
    )
    st.plotly_chart(
        progress_figure,
        width="stretch",
        config={"displayModeBar": False},
    )

st.divider()
recent_companies_column, practice_column = st.columns(2)
with recent_companies_column:
    st.subheader("Recently Added Companies")
    recent_companies = dashboard_data["recent_companies"]
    if recent_companies:
        company_rows = [
            {
                "Company": company["company_name"],
                "Job role": company["job_role"] or "—",
                "Package": company["package"] or "—",
                "Drive date": company["drive_date"],
                "Status": company["status"] or "Unspecified",
            }
            for company in recent_companies
        ]
        st.dataframe(company_rows, hide_index=True, width="stretch")
    else:
        st.info("No companies have been added yet.")

with practice_column:
    st.subheader("Recent Practice Activity")
    practice_activity = dashboard_data["recent_practice_activity"]
    if practice_activity:
        practice_rows = [
            {
                "Session type": activity["session_type"] or "Unspecified",
                "Topic": activity["topic"] or "—",
                "Date": activity["session_date"],
                "Status": activity["status"] or "Unspecified",
                "Score": activity["score"],
            }
            for activity in practice_activity
        ]
        st.dataframe(practice_rows, hide_index=True, width="stretch")
    else:
        st.info("No practice activity has been recorded yet.")

st.divider()
st.subheader("Preparation Recommendations")
for recommendation in dashboard_service.build_recommendations(dashboard_data):
    st.info(recommendation)