import calendar as month_calendar
from html import escape
import logging
from datetime import date, timedelta
from typing import Dict, List

import streamlit as st
from mysql.connector import Error as MySQLError

from backend import calendar_service


logger = logging.getLogger(__name__)
EVENT_TYPES = ("Interview", "Preparation", "Reminder", "Other")
WEEKDAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
EVENT_CLASSES = {
	"company_drive": "company",
	"application_deadline": "deadline",
	"study_task": "study",
	"manual": "personal",
}


def _shift_month(value: date, months: int) -> date:
	month_index = value.year * 12 + value.month - 1 + months
	year, month = divmod(month_index, 12)
	month += 1
	final_day = month_calendar.monthrange(year, month)[1]
	return date(year, month, min(value.day, final_day))


def _visible_range(view: str, selected_date: date):
	if view == "Month":
		weeks = month_calendar.Calendar(firstweekday=6).monthdatescalendar(
			selected_date.year,
			selected_date.month,
		)
		return weeks[0][0], weeks[-1][-1]
	if view == "Week":
		week_start = selected_date - timedelta(days=selected_date.weekday())
		return week_start, week_start + timedelta(days=6)
	return selected_date, selected_date


def _events_by_date(events: List[Dict]):
	grouped = {}
	for event in events:
		grouped.setdefault(event["event_date"], []).append(event)
	return grouped


def _event_option(event: Dict) -> str:
	return f"{event['title']} · {event['event_type']} · {event['source_label']}"


def _event_markup(event: Dict) -> str:
	category = EVENT_CLASSES.get(event["source"], "personal")
	title = escape(str(event["title"]))
	return (
		f'<div class="calendar-event calendar-event--{category}" '
		f'data-event-date="{event["event_date"].isoformat()}" '
		f'title="{title}">{title}</div>'
	)


def _event_details_markup(event: Dict) -> str:
	fields = (
		("Event", event["title"]),
		("Date", event["event_date"]),
		("Event type", event["event_type"]),
		("Related company", event["company_name"] or "None"),
		("Source", event["source_label"]),
		("Description", event["description"] or "No description"),
	)
	rows = "".join(
		"<tr>"
		f"<th>{escape(label)}</th>"
		f"<td>{escape(str(value))}</td>"
		"</tr>"
		for label, value in fields
	)
	return (
		'<div class="calendar-notes">'
		"<h3>Notes / Event Details</h3>"
		f"<table>{rows}</table>"
		"</div>"
	)


def _save_manual_event(
	event_title: str,
	event_type: str,
	event_date: date,
	company_id,
	description: str,
) -> None:
	try:
		event_id = calendar_service.add_calendar_event(
			event_title=event_title,
			event_type=event_type,
			event_date=event_date,
			company_id=company_id,
			description=description,
		)
	except ValueError as error:
		st.error(str(error))
	except MySQLError:
		logger.exception("Could not add a calendar event")
		st.error("The event was not saved because a database error occurred.")
	else:
		st.session_state["calendar_notice"] = f"Added event (ID: {event_id})."
		st.rerun()


def _save_event_changes(
	event_id: int,
	event_title: str,
	event_type: str,
	event_date: date,
	company_id,
	description: str,
) -> None:
	try:
		calendar_service.update_calendar_event(
			event_id=event_id,
			event_title=event_title,
			event_type=event_type,
			event_date=event_date,
			company_id=company_id,
			description=description,
		)
	except ValueError as error:
		st.error(str(error))
	except calendar_service.CalendarEventNotFoundError:
		st.error("This manual event no longer exists. Refresh the calendar and retry.")
	except MySQLError:
		logger.exception("Could not update calendar event ID %s", event_id)
		st.error("The event was not updated because a database error occurred.")
	else:
		st.session_state.pop("calendar_edit_event_id", None)
		st.session_state["calendar_notice"] = "Updated the manual event."
		st.rerun()


@st.dialog("Confirm event deletion")
def _confirm_event_deletion(event_id: int, title: str) -> None:
	st.warning(f"Delete '{title}'?")
	st.write("Only this manually created event will be deleted.")
	if st.button(
		"Confirm delete",
		type="primary",
		key=f"confirm_delete_event_{event_id}",
	):
		try:
			calendar_service.delete_calendar_event(event_id)
		except calendar_service.CalendarEventNotFoundError:
			st.error("This manual event no longer exists. Refresh the calendar and retry.")
		except MySQLError:
			logger.exception("Could not delete calendar event ID %s", event_id)
			st.error("The event was not deleted because a database error occurred.")
		else:
			st.session_state.pop("calendar_edit_event_id", None)
			st.session_state["calendar_notice"] = "Deleted the manual event."
			st.rerun()
	if st.button("Cancel", key=f"cancel_delete_event_{event_id}"):
		st.rerun()


st.title("Calendar")
st.write("Track placement milestones and preparation events.")

notice = st.session_state.pop("calendar_notice", None)
if notice:
	st.success(notice)

st.markdown(
	"""
	<style>
	[data-testid="stVerticalBlockBorderWrapper"] {
		box-sizing: border-box;
		background: #ffffff !important;
		border: 1px solid #c9d0d8 !important;
	border-radius: 0 !important;
		height: 150px !important;
		min-height: 150px !important;
		padding: 5px !important;
		overflow: hidden;
	}
	[data-testid="stButton"] button {
		border-radius: 0 !important;
	}
	.calendar-weekday {
		box-sizing: border-box;
		background: #172b49;
		border: 1px solid #172b49;
		color: #ffffff;
		font-size: 13px;
		font-weight: 600;
		padding: 9px 4px;
		text-align: center;
	}
	.calendar-event {
		box-sizing: border-box;
		font-size: 12px;
		line-height: 1.3;
		max-height: 32px;
		margin: 3px 0;
		overflow: hidden;
		padding: 3px 5px;
		text-overflow: ellipsis;
		white-space: normal;
		border-left: 3px solid;
	}
	.calendar-event--company {
		background: #e8f0fb;
		border-color: #3b6ea8;
		color: #183c67;
	}
	.calendar-event--deadline {
		background: #f9e9e7;
		border-color: #bd5b53;
		color: #74312d;
	}
	.calendar-event--study {
		background: #e8f2e9;
		border-color: #56835d;
		color: #2e5234;
	}
	.calendar-event--personal {
		background: #fff2d9;
		border-color: #bd8a2c;
		color: #684d1c;
	}
	.calendar-notes {
		background: #f0f2f4;
		border: 1px solid #d5d9de;
		color: #263445;
		margin: 8px 0 16px;
		padding: 14px 18px;
	}
	.calendar-notes h3 {
		font-size: 17px;
		font-weight: 600;
		margin: 0 0 8px;
	}
	.calendar-notes table {
		border-collapse: collapse;
		width: 100%;
	}
	.calendar-notes th,
	.calendar-notes td {
		border-top: 1px solid #d5d9de;
		padding: 5px 8px;
		text-align: left;
		vertical-align: top;
	}
	.calendar-notes th {
		font-weight: 600;
		width: 160px;
	}
	</style>
	""",
	unsafe_allow_html=True,
)

today = date.today()
st.session_state.setdefault("calendar_selected_date", today)
st.session_state.setdefault("calendar_view", "Month")
selected_date = st.session_state["calendar_selected_date"]
view = st.radio(
	"Calendar view",
	options=("Month", "Week", "Day"),
	horizontal=True,
	key="calendar_view",
)

previous_column, today_column, heading_column, next_column = st.columns([1, 1, 3, 1])
with previous_column:
	previous_label = "Previous Month" if view == "Month" else "Previous"
	if st.button(previous_label, key="calendar_previous"):
		offset = -1 if view == "Month" else (-7 if view == "Week" else -1)
		st.session_state["calendar_selected_date"] = (
			_shift_month(selected_date, offset) if view == "Month"
			else selected_date + timedelta(days=offset)
		)
		st.rerun()
with today_column:
	if st.button("Today", key="calendar_today"):
		st.session_state["calendar_selected_date"] = today
		st.rerun()
with next_column:
	next_label = "Next Month" if view == "Month" else "Next"
	if st.button(next_label, key="calendar_next"):
		offset = 1 if view == "Month" else (7 if view == "Week" else 1)
		st.session_state["calendar_selected_date"] = (
			_shift_month(selected_date, offset) if view == "Month"
			else selected_date + timedelta(days=offset)
		)
		st.rerun()

selected_date = st.session_state["calendar_selected_date"]
if view == "Month":
	heading = selected_date.strftime("%B %Y")
elif view == "Week":
	heading = f"Week of {(selected_date - timedelta(days=selected_date.weekday())).strftime('%B %d, %Y')}"
else:
	heading = selected_date.strftime("%A, %B %d, %Y")
with heading_column:
	st.subheader(heading)

range_start, range_end = _visible_range(view, selected_date)
try:
	events = calendar_service.get_calendar_events(range_start, range_end)
	upcoming_events = calendar_service.get_upcoming_events(limit=8)
	companies = calendar_service.get_company_options()
except MySQLError:
	logger.exception("Could not load calendar data")
	st.error("Calendar data could not be loaded. Check the MySQL connection and retry.")
	st.stop()

events_by_date = _events_by_date(events)
if view == "Month":
	weekday_columns = st.columns(7, gap="small")
	for column, weekday in zip(weekday_columns, WEEKDAYS):
		with column:
			st.markdown(
				f'<div class="calendar-weekday">{weekday}</div>',
				unsafe_allow_html=True,
			)
	weeks = month_calendar.Calendar(firstweekday=6).monthdatescalendar(
		selected_date.year,
		selected_date.month,
	)
	for week in weeks:
		day_columns = st.columns(7, gap="small")
		for day_column, day in zip(day_columns, week):
			with day_column:
				with st.container(border=True):
					button_type = (
						"primary" if day == today
						else "tertiary" if day.month != selected_date.month
						else "secondary"
					)
					if st.button(
						str(day.day),
						key=f"calendar_day_{day.isoformat()}",
						type=button_type,
					):
						st.session_state["calendar_selected_date"] = day
						st.rerun()
					day_events = events_by_date.get(day, [])
					for event in day_events[:2]:
						st.markdown(_event_markup(event), unsafe_allow_html=True)
					if len(day_events) > 2:
						if st.button(
							f"+ {len(day_events) - 2} more",
							key=f"calendar_more_{day.isoformat()}",
							type="tertiary",
						):
							st.session_state["calendar_selected_date"] = day
							st.rerun()
elif view == "Week":
	week_start = selected_date - timedelta(days=selected_date.weekday())
	day_columns = st.columns(7)
	for offset, day_column in enumerate(day_columns):
		day = week_start + timedelta(days=offset)
		with day_column:
			st.subheader(day.strftime("%a %d"))
			st.caption("Today" if day == today else " ")
			for event in events_by_date.get(day, []):
				st.caption(f"{event['source_label']}: {event['title']}")
elif events:
	st.caption("Events for the selected date")
	for event in events_by_date.get(selected_date, []):
		st.write(f"{event['source_label']}: {event['title']}")

if not events:
	st.info("No events are scheduled in this view.")

st.divider()
selected_day_events = events_by_date.get(selected_date, [])
st.subheader(f"Events on {selected_date.strftime('%B %d, %Y')}")
selected_event = None
if selected_day_events:
	event_keys = [event["event_key"] for event in selected_day_events]
	events_by_key = {event["event_key"]: event for event in selected_day_events}
	selected_event_key = st.selectbox(
		"Select an event",
		options=event_keys,
		format_func=lambda key: _event_option(events_by_key[key]),
		key=f"calendar_event_select_{selected_date.isoformat()}",
	)
	selected_event = events_by_key[selected_event_key]
	st.markdown(_event_details_markup(selected_event), unsafe_allow_html=True)

	if selected_event["editable"]:
		event_id = selected_event["event_id"]
		edit_column, delete_column = st.columns(2)
		with edit_column:
			if st.button("Edit event", key=f"edit_event_{event_id}"):
				st.session_state["calendar_edit_event_id"] = event_id
				st.rerun()
		with delete_column:
			if st.button("Delete event", key=f"delete_event_{event_id}"):
				_confirm_event_deletion(event_id, selected_event["title"])

		if st.session_state.get("calendar_edit_event_id") == event_id:
			company_ids = [None] + [company["company_id"] for company in companies]
			company_names = {
				company["company_id"]: company["company_name"]
				for company in companies
			}
			with st.form(f"edit_calendar_event_form_{event_id}"):
				st.subheader("Edit manual event")
				edit_title = st.text_input(
					"Event title *",
					value=selected_event["title"],
					max_chars=255,
					key=f"edit_event_title_{event_id}",
				)
				edit_type = st.text_input(
					"Event type *",
					value=selected_event["event_type"],
					max_chars=50,
					key=f"edit_event_type_{event_id}",
				)
				edit_date = st.date_input(
					"Event date",
					value=selected_event["event_date"],
					key=f"edit_event_date_{event_id}",
				)
				edit_company = st.selectbox(
					"Company (optional)",
					options=company_ids,
					index=company_ids.index(selected_event["company_id"]),
					format_func=lambda company_id: (
						"No company" if company_id is None else company_names[company_id]
					),
					key=f"edit_event_company_{event_id}",
				)
				edit_description = st.text_area(
					"Description",
					value=selected_event["description"] or "",
					key=f"edit_event_description_{event_id}",
				)
				save_edit = st.form_submit_button("Save changes", type="primary")
			if save_edit:
				_save_event_changes(
					event_id,
					edit_title,
					edit_type,
					edit_date,
					edit_company,
					edit_description,
				)
			if st.button("Cancel edit", key=f"cancel_edit_event_{event_id}"):
				st.session_state.pop("calendar_edit_event_id", None)
				st.rerun()
else:
	st.markdown(
		'<div class="calendar-notes"><h3>Notes / Event Details</h3>'
		"Select a date with an event to see its details.</div>",
		unsafe_allow_html=True,
	)

st.divider()
st.subheader("Add event")
company_ids = [None] + [company["company_id"] for company in companies]
company_names = {
	company["company_id"]: company["company_name"]
	for company in companies
}
with st.form("add_calendar_event_form"):
	event_title = st.text_input("Event title *", max_chars=255)
	event_type = st.selectbox("Event type", options=EVENT_TYPES)
	event_date = st.date_input("Event date", value=selected_date)
	company_id = st.selectbox(
		"Company (optional)",
		options=company_ids,
		format_func=lambda value: "No company" if value is None else company_names[value],
	)
	description = st.text_area("Description")
	submitted = st.form_submit_button("Add event", type="primary")
if submitted:
	_save_manual_event(event_title, event_type, event_date, company_id, description)

st.divider()
st.subheader("Upcoming events")
if upcoming_events:
	for event in upcoming_events:
		date_column, event_column = st.columns([1, 4])
		with date_column:
			st.write(event["event_date"])
		with event_column:
			st.write(f"{event['title']} · {event['source_label']}")
else:
	st.info("No upcoming events.")
