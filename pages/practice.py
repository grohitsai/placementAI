import logging
from datetime import date
from typing import Dict, List, Optional

import plotly.graph_objects as go
import streamlit as st
from mysql.connector import Error as MySQLError

from backend import practice_service


logger = logging.getLogger(__name__)
CUSTOM_TOPIC = "Custom topic"
PRACTICE_TOPICS = {
	"DSA Practice": (
		"Arrays",
		"Strings",
		"Linked Lists",
		"Stacks and Queues",
		"Searching and Sorting",
		"Recursion",
		"Trees",
		"Graphs",
		"Dynamic Programming",
	),
	"SQL Practice": (
		"Basic SQL",
		"SELECT and WHERE",
		"Joins",
		"GROUP BY and HAVING",
		"Subqueries",
		"Aggregate Functions",
		"Window Functions",
	),
	"Technical Practice": (
		"Python",
		"Java",
		"OOP Concepts",
		"DBMS",
		"Operating Systems",
		"Computer Networks",
	),
}
MOCK_TOPICS = (
	"Behavioral",
	"Technical",
	"Data Structures and Algorithms",
	"System Design",
	"Custom topic",
)


def _format_date(value) -> str:
	if not value:
		return "—"
	return value.strftime("%b %d, %Y") if hasattr(value, "strftime") else str(value)


def _handle_database_error(action: str) -> None:
	logger.exception("Could not %s", action)
	st.error(f"Could not {action} because a database error occurred. Please retry.")


def _company_selector(companies: List[Dict], label: str, key: str, optional: bool = True):
	company_ids = [company["company_id"] for company in companies]
	company_names = {
		company["company_id"]: company["company_name"]
		for company in companies
	}
	options = ([None] if optional else []) + company_ids
	if not options:
		st.selectbox(label, options=[None], format_func=lambda _: "No companies available", key=key)
		return None
	return st.selectbox(
		label,
		options=options,
		format_func=lambda company_id: (
			"No company" if company_id is None else company_names[company_id]
		),
		key=key,
	)


def _selected_topic(category: str, key_prefix: str) -> str:
	topic_choice = st.selectbox(
		"Topic",
		options=(*PRACTICE_TOPICS[category], CUSTOM_TOPIC),
		key=f"{key_prefix}_topic_choice",
	)
	if topic_choice == CUSTOM_TOPIC:
		return st.text_input(
			"Custom topic",
			max_chars=100,
			key=f"{key_prefix}_custom_topic",
		)
	return topic_choice


def _save_result(
	session_id: int,
	total_questions: int,
	correct_answers: int,
	score: Optional[float],
	feedback: str,
	weak_topics: str,
) -> None:
	try:
		practice_service.save_practice_result(
			session_id=session_id,
			total_questions=total_questions,
			correct_answers=correct_answers,
			score=score,
			feedback=feedback,
			weak_topics=weak_topics,
		)
	except ValueError as error:
		st.error(str(error))
	except practice_service.PracticeSessionNotFoundError:
		st.error("This session no longer exists. Refresh and retry.")
	except practice_service.PracticeResultAlreadySavedError:
		st.error("A result has already been saved for this session.")
	except MySQLError:
		_handle_database_error("save the practice result")
	else:
		st.session_state["practice_notice"] = "Result saved and session completed."
		st.rerun()


def _complete_without_score(session_id: int) -> None:
	try:
		practice_service.complete_practice_session(session_id)
	except practice_service.PracticeSessionNotFoundError:
		st.error("This session no longer exists. Refresh and retry.")
	except practice_service.PracticeSessionAlreadyCompletedError:
		st.error("This session is already complete.")
	except MySQLError:
		_handle_database_error("complete the practice session")
	else:
		st.session_state["practice_notice"] = "Session marked complete without a score."
		st.rerun()


def _render_mock_sessions(sessions: List[Dict]) -> None:
	if not sessions:
		st.info("No mock interviews are currently in progress.")
		return
	for session in sessions:
		company = session["company_name"] or "No company"
		st.write(
			f"**{session['session_type']} · {session['topic']}** "
			f"({company}) · Started {_format_date(session['started_at'])}"
		)
		if st.button(
			"Mark interview complete",
			key=f"complete_mock_interview_{session['session_id']}",
		):
			_complete_without_score(session["session_id"])


def _render_score_chart(score_history: List[Dict]) -> None:
	if not score_history:
		st.info("Complete scored sessions to see your score trend.")
		return
	figure = go.Figure(
		go.Scatter(
			x=[row["activity_date"] for row in score_history],
			y=[float(row["average_score"]) for row in score_history],
			mode="lines+markers",
			line={"color": "#2563eb", "width": 3},
			marker={"size": 8, "color": "#0ea5e9"},
			name="Average score",
		)
	)
	figure.update_layout(
		height=300,
		margin={"l": 8, "r": 8, "t": 16, "b": 8},
		yaxis={"range": [0, 100], "title": "Score (%)"},
		xaxis={"title": None},
		showlegend=False,
	)
	st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})


def _render_topic_chart(topic_performance: List[Dict]) -> None:
	scored_topics = [row for row in topic_performance if row["average_score"] is not None]
	if not scored_topics:
		st.info("Scored sessions by topic will appear here.")
		return
	figure = go.Figure(
		go.Bar(
			x=[float(row["average_score"]) for row in scored_topics],
			y=[row["topic"] for row in scored_topics],
			orientation="h",
			marker_color="#4387d7",
			text=[f"{float(row['average_score']):.1f}%" for row in scored_topics],
			textposition="outside",
		)
	)
	figure.update_layout(
		height=max(280, 42 * len(scored_topics)),
		margin={"l": 8, "r": 40, "t": 12, "b": 8},
		xaxis={"range": [0, 110], "title": "Average score (%)"},
		yaxis={"title": None, "autorange": "reversed"},
		showlegend=False,
	)
	st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})


def _render_category_chart(category_distribution: List[Dict]) -> None:
	if not category_distribution:
		st.info("Category distribution will appear after your first session.")
		return
	figure = go.Figure(
		go.Pie(
			labels=[row["category"] for row in category_distribution],
			values=[int(row["session_count"]) for row in category_distribution],
			hole=0.48,
			sort=False,
			marker={"colors": ["#2563eb", "#0ea5e9", "#60a5fa", "#64748b"]},
			textinfo="label+percent",
		)
	)
	figure.update_layout(
		height=300,
		margin={"l": 8, "r": 8, "t": 12, "b": 8},
		showlegend=False,
	)
	st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})


def _session_table_rows(sessions: List[Dict]) -> List[Dict]:
	return [
		{
			"Date": _format_date(session["completed_at"] or session["started_at"]),
			"Category": session["session_type"] or "Unspecified",
			"Topic": session["topic"] or "—",
			"Company": session["company_name"] or "—",
			"Score": f"{float(session['score']):.1f}%" if session["score"] is not None else "—",
			"Correct / total": (
				f"{session['correct_answers']} / {session['total_questions']}"
				if session["total_questions"] is not None
				else "—"
			),
			"Status": session["status"] or "Unspecified",
		}
		for session in sessions
	]


def _render_revealed_solution(question_id: str) -> None:
	try:
		revealed = practice_service.get_question_details(
			question_id,
			reveal_answers=True,
		)
	except MySQLError:
		_handle_database_error("reveal the question solution")
		return
	if revealed is None:
		st.warning("This question is no longer available.")
		return
	if revealed["question_kind"] == "coding":
		details = revealed.get("coding_details") or {}
		st.write("**Reference solution**")
		st.code(details.get("reference_solution") or "", language="python")
		st.write(f"**Explanation:** {details.get('solution_explanation') or 'No explanation available.'}")
	elif revealed["question_kind"] == "sql":
		details = revealed.get("sql_details") or {}
		st.write("**Reference query**")
		st.code(details.get("reference_query") or "", language="sql")
		st.write(f"**Explanation:** {details.get('solution_explanation') or 'No explanation available.'}")


def _show_question_review(question: Dict, attempt: Dict) -> None:
	if question["question_kind"] == "mcq":
		if attempt["is_correct"]:
			st.success("Correct answer.")
		else:
			st.error("Not quite. Review the correct answer and explanation below.")
		review = practice_service.get_question_details(
			question["question_id"],
			reveal_answers=True,
		)
		correct_option = next(
			(option for option in review["options"] if option["is_correct"]),
			None,
		)
		if correct_option:
			st.write(f"**Correct option:** {correct_option['option_key']}. {correct_option['option_text']}")
		st.write(f"**Explanation:** {review['explanation']}")
	elif question["question_kind"] == "coding":
		st.info("Your solution was saved. Code is not executed or automatically evaluated.")
		if st.button(
			"Reveal Solution",
			key=f"reveal_review_solution_{question['question_id']}",
		):
			_render_revealed_solution(question["question_id"])
	elif question["question_kind"] == "sql":
		if attempt["is_correct"]:
			st.success("Your result matches the expected result.")
		else:
			st.error("Your result does not match the expected result.")
		if attempt["execution_output"]:
			import json
			output = json.loads(attempt["execution_output"])
			st.write("**Your query result**")
			st.dataframe(output["rows"], column_config=None, hide_index=True, width="stretch")
		if st.button(
			"Reveal Solution",
			key=f"reveal_review_solution_{question['question_id']}",
		):
			_render_revealed_solution(question["question_id"])


def _render_question(question: Dict, session_id: int, attempts: List[Dict]) -> None:
	question_id = question["question_id"]
	st.subheader(question["title"])
	st.caption(f"{question['topic']} · {question['difficulty'] or 'Unrated'}")
	st.markdown(question["prompt"])
	latest_attempt = next(
		(attempt for attempt in attempts if attempt["question_id"] == question_id),
		None,
	)
	if question["question_kind"] == "coding":
		details = question["coding_details"] or {}
		st.write(f"**Input:** {details.get('input_description') or 'See the prompt.'}")
		st.write(f"**Output:** {details.get('output_description') or 'See the prompt.'}")
		st.write(f"**Constraints:** {details.get('constraints_text') or 'None specified.'}")
		st.write("**Sample cases**")
		st.dataframe(
			[
				{
					"Input": case["input_payload"],
					"Expected output": case["expected_output"],
				}
				for case in question["test_cases"]
			],
			hide_index=True,
			width="stretch",
		)
		st.caption("Solve this problem in your own IDE or an external coding platform. PlacementAI does not run or evaluate code.")
	elif question["question_kind"] == "mcq":
		option_names = {
			option["option_id"]: f"{option['option_key']}. {option['option_text']}"
			for option in question["options"]
		}
		if not option_names:
			st.info("This question has no answer options configured.")
		else:
			with st.form(f"mcq_answer_{session_id}_{question_id}"):
				selected_option_id = st.radio(
					"Choose one answer",
					options=list(option_names),
					format_func=lambda option_id: option_names[option_id],
					key=f"mcq_option_{session_id}_{question_id}",
				)
				submitted = st.form_submit_button("Check answer", type="primary")
			if submitted:
				try:
					practice_service.submit_mcq_attempt(
						session_id,
						question_id,
						selected_option_id,
					)
				except ValueError as error:
					st.error(str(error))
				except MySQLError:
					_handle_database_error("save the MCQ attempt")
				else:
					st.rerun()
	elif question["question_kind"] == "sql":
		st.caption("Solve this question in your own SQL environment. No query editor or execution is provided here.")
		with st.expander("Schema and sample tables"):
			for table in question["dataset_tables"]:
				st.write(f"**{table['table_name']}**")
				st.dataframe(
					[
						dict(zip((column["name"] for column in table["columns"]), row))
						for row in table["rows"]
					],
					hide_index=True,
					width="stretch",
				)
				st.caption(", ".join(
					f"{column['name']} {column['type']}"
					for column in table["columns"]
				))
	if latest_attempt is not None:
		st.caption(f"Attempt {latest_attempt['attempt_number']}")
		_show_question_review(question, latest_attempt)


def _render_question_progress(category: str) -> None:
	try:
		topics = practice_service.get_question_topics(category)
	except MySQLError:
		_handle_database_error("load question topics")
		return
	if not topics:
		st.info(
			"No active questions are available. Apply "
			"database/migrations/001_practice_question_bank.sql, then run "
			"`python -m database.seed_practice_question_bank`."
		)
		return
	topic_options = ["All topics", *topics]
	difficulty_options = ("All difficulties", "Easy", "Medium", "Hard")
	status_options = ("All statuses", *practice_service.QUESTION_PROGRESS_STATUSES)
	filter_columns = st.columns(3)
	with filter_columns[0]:
		topic_filter = st.selectbox(
			"Topic",
			options=topic_options,
			key=f"progress_topic_filter_{category}",
		)
	with filter_columns[1]:
		difficulty_filter = st.selectbox(
			"Difficulty",
			options=difficulty_options,
			key=f"progress_difficulty_filter_{category}",
		)
	with filter_columns[2]:
		status_filter = st.selectbox(
			"Progress status",
			options=status_options,
			key=f"progress_status_filter_{category}",
		)
	try:
		questions = practice_service.get_question_progress(
			category,
			topic=None if topic_filter == "All topics" else topic_filter,
			difficulty=(
				None if difficulty_filter == "All difficulties" else difficulty_filter
			),
		)
	except MySQLError:
		_handle_database_error("load question progress")
		return
	completed_count = sum(
		question["progress_status"] == "Completed" for question in questions
	)
	remaining_count = len(questions) - completed_count
	progress_columns = st.columns(3)
	progress_columns[0].metric("Questions", len(questions))
	progress_columns[1].metric("Completed", completed_count)
	progress_columns[2].metric("Remaining", remaining_count)
	if status_filter != "All statuses":
		questions = [
			question
			for question in questions
			if question["progress_status"] == status_filter
		]
	if not questions:
		st.info("No questions match these filters.")
		return
	for question in questions:
		question_id = question["question_id"]
		status = question["progress_status"]
		with st.expander(
			f"{question['title']} · {question['difficulty'] or 'Unrated'} · {status}"
		):
			try:
				details = practice_service.get_question_details(question_id)
			except MySQLError:
				_handle_database_error("load the selected question")
				continue
			if details is None:
				st.warning("This question is no longer available.")
				continue
			_render_question(details, session_id=0, attempts=[])
			selected_status = st.selectbox(
				"Progress status",
				options=practice_service.QUESTION_PROGRESS_STATUSES,
				index=practice_service.QUESTION_PROGRESS_STATUSES.index(status),
				key=f"question_progress_status_{question_id}",
			)
			if selected_status != status:
				try:
					practice_service.set_question_progress(question_id, selected_status)
				except ValueError as error:
					st.error(str(error))
				except MySQLError:
					_handle_database_error("save question progress")
				else:
					st.rerun()
			if status == "Completed" and st.button(
				"Reveal Solution",
				key=f"reveal_solution_{question_id}",
			):
				_render_revealed_solution(question_id)


def _render_question_session(companies: List[Dict]) -> None:
	category = st.selectbox(
		"Practice category",
		options=practice_service.QUESTION_CATEGORIES,
		key="practice_question_category",
	)
	if category in {"DSA Practice", "SQL Practice"}:
		_render_question_progress(category)
		return
	try:
		topics = practice_service.get_question_topics(category)
	except MySQLError:
		_handle_database_error("load question topics")
		return
	if not topics:
		st.info(
			"No active questions are available. Apply "
			"database/migrations/001_practice_question_bank.sql, then run "
			"`python -m database.seed_practice_question_bank`."
		)
		return
	topic = st.selectbox("Topic", options=topics, key=f"practice_question_topic_{category}")
	difficulty_options = ("All", "Easy", "Medium", "Hard")
	difficulty = st.selectbox(
		"Difficulty",
		options=difficulty_options,
		key=f"practice_question_difficulty_{category}",
	)
	try:
		questions = practice_service.get_question_list(
			category,
		topic=topic,
		difficulty=None if difficulty == "All" else difficulty,
		)
		active_sessions = practice_service.get_practice_history(
			category=category,
			status=practice_service.SESSION_STARTED,
		)
	except MySQLError:
		_handle_database_error("load practice questions or sessions")
		return
	active_sessions = [session for session in active_sessions if session["topic"] == topic]
	active_session_ids = [session["session_id"] for session in active_sessions]
	selection_key = f"active_question_session_{category}_{topic}"
	pending_session_id = st.session_state.pop("pending_practice_session_id", None)
	if pending_session_id in active_session_ids:
		default_session_id = pending_session_id
		st.session_state[selection_key] = pending_session_id
	else:
		stored_session_id = st.session_state.get(selection_key)
		default_session_id = (
			stored_session_id
			if stored_session_id in active_session_ids
			else (active_session_ids[0] if active_session_ids else None)
		)
		if stored_session_id not in active_session_ids:
			st.session_state.pop(selection_key, None)
	selection_options = [None] + active_session_ids
	selected_session_id = st.selectbox(
		"Active session",
		options=selection_options,
		index=selection_options.index(default_session_id),
		format_func=lambda value: (
			"Start a new session" if value is None else f"Session {value}"
		),
		key=selection_key,
	)
	company_id = _company_selector(
		companies,
		"Company (optional)",
		f"question_session_company_{category}_{topic}",
	)
	if st.button("Start new session", type="primary", key=f"start_question_session_{category}_{topic}"):
		try:
			session_id = practice_service.create_practice_session(
				category,
				topic,
				company_id=company_id,
			)
		except ValueError as error:
			st.error(str(error))
		except practice_service.CompanyNotFoundError:
			st.error("The selected company no longer exists. Refresh and retry.")
		except MySQLError:
			_handle_database_error("start the practice session")
		else:
			st.session_state["pending_practice_session_id"] = session_id
			st.rerun()
	if selected_session_id is None:
		st.info("Start or select a session to answer questions. Existing Started sessions are preserved.")
		return
	if not questions:
		st.info("No questions match this topic and difficulty.")
		return
	try:
		attempts = practice_service.get_session_question_attempts(selected_session_id)
	except MySQLError:
		_handle_database_error("load session question attempts")
		return
	st.caption(f"{len(attempts)} question(s) answered in this session.")
	question_by_id = {question["question_id"]: question for question in questions}
	question_ids = list(question_by_id)
	question_id = st.selectbox(
		"Question",
		options=question_ids,
		format_func=lambda value: (
			f"{question_by_id[value]['title']} · {question_by_id[value]['difficulty']}"
		),
		key=f"practice_question_picker_{selected_session_id}_{topic}_{difficulty}",
	)
	try:
		question = practice_service.get_question_details(question_id)
	except MySQLError:
		_handle_database_error("load the selected question")
		return
	if question is None:
		st.warning("This question is no longer available.")
		return
	_render_question(question, selected_session_id, attempts)
	if st.button(
		"Complete practice session",
		key=f"complete_question_session_{selected_session_id}",
		disabled=not attempts,
	):
		try:
			result = practice_service.complete_question_session(selected_session_id)
		except ValueError as error:
			st.error(str(error))
		except MySQLError:
			_handle_database_error("complete the practice session")
		else:
			st.session_state["practice_notice"] = (
				f"Session completed with {result['attempted_questions']} question attempt(s)."
			)
			st.rerun()


st.title("Practice")
st.write("Solve curated questions, practice SQL safely, and track your progress.")
notice = st.session_state.pop("practice_notice", None)
if notice:
	st.success(notice)

try:
	summary = practice_service.get_practice_summary()
	recent_sessions = practice_service.get_recent_sessions(limit=6)
	topic_performance = practice_service.get_topic_performance()
	category_distribution = practice_service.get_category_distribution()
	score_history = practice_service.get_score_history()
	weak_topics = practice_service.get_weak_topics()
	companies = practice_service.get_company_options()
except MySQLError:
	_handle_database_error("load Practice data")
	st.stop()

metric_columns = st.columns(6)
metric_columns[0].metric("Practice sessions", summary["total_sessions"])
metric_columns[1].metric("Completed sessions", summary["completed_sessions"])
metric_columns[2].metric(
	"Average score",
	f"{summary['average_score']:.1f}%" if summary["average_score"] is not None else "—",
)
metric_columns[3].metric("Questions attempted", summary["attempted_questions"])
metric_columns[4].metric("Questions completed", summary["completed_questions"])
metric_columns[5].metric(
	"Accuracy",
	f"{summary['accuracy_percent']:.1f}%" if summary["accuracy_percent"] is not None else "—",
)

overview_tab, practice_tab, mock_tab, history_tab = st.tabs(
	("Overview", "Question Practice", "Mock Interviews", "History")
)

with overview_tab:
	st.subheader("Recent practice activity")
	if recent_sessions:
		st.dataframe(_session_table_rows(recent_sessions), hide_index=True, width="stretch")
	else:
		st.info("No practice sessions have been recorded yet.")
	score_column, category_column = st.columns(2)
	with score_column:
		st.subheader("Average score over time")
		_render_score_chart(score_history)
	with category_column:
		st.subheader("Practice by category")
		_render_category_chart(category_distribution)
	topic_column, weak_column = st.columns(2)
	with topic_column:
		st.subheader("Topic performance")
		_render_topic_chart(topic_performance)
	with weak_column:
		st.subheader("Weak topics")
		if weak_topics:
			st.dataframe(
				[
					{"Topic": row["topic"], "Incorrect reports": row["count"]}
					for row in weak_topics
				],
				hide_index=True,
				width="stretch",
			)
		else:
			st.info("Weak topics will appear after you submit answers or record legacy results.")

with practice_tab:
	_render_question_session(companies)

with mock_tab:
	st.subheader("Mock interview setup")
	st.info("Mock interview tracking is available. AI-generated questions and AI evaluation are not implemented.")
	interview_type = st.radio(
		"Interview type",
		options=("General", "Company-specific"),
		horizontal=True,
		key="mock_interview_type",
	)
	interview_company = None
	if interview_type == "Company-specific":
		interview_company = _company_selector(
			companies,
			"Company *",
			"mock_interview_company",
			optional=False,
		)
	interview_topic_choice = st.selectbox(
		"Interview focus",
		options=MOCK_TOPICS,
		key="mock_interview_topic_choice",
	)
	if interview_topic_choice == CUSTOM_TOPIC:
		interview_topic = st.text_input(
			"Custom interview focus",
			max_chars=100,
			key="mock_interview_custom_topic",
		)
	else:
		interview_topic = interview_topic_choice
	if st.button("Start mock interview", type="primary", key="start_mock_interview"):
		if interview_type == "Company-specific" and interview_company is None:
			st.error("Select a company for a company-specific mock interview.")
		else:
			stored_type = f"{practice_service.MOCK_INTERVIEW_PREFIX} - {interview_type}"
			try:
				session_id = practice_service.create_practice_session(
					stored_type,
					interview_topic,
					company_id=interview_company,
				)
			except ValueError as error:
				st.error(str(error))
			except practice_service.CompanyNotFoundError:
				st.error("The selected company no longer exists. Refresh and retry.")
			except MySQLError:
				_handle_database_error("start the mock interview")
			else:
				st.session_state["practice_notice"] = f"Started mock interview (ID: {session_id})."
				st.rerun()
		st.divider()
		st.subheader("Mock interviews in progress")
		try:
			mock_sessions = practice_service.get_practice_history(
				category="Mock Interviews",
				status=practice_service.SESSION_STARTED,
			)
		except MySQLError:
			_handle_database_error("load active mock interviews")
		else:
			_render_mock_sessions(mock_sessions)

with history_tab:
	st.subheader("Practice history")
	try:
		all_sessions = practice_service.get_practice_history()
		filtered_data = True
	except MySQLError:
		_handle_database_error("load practice history")
		all_sessions = []
		filtered_data = False
	category_options = ["All"] + list(practice_service.QUESTION_CATEGORIES) + ["Mock Interviews"]
	category_filter = st.selectbox(
		"Category",
		options=category_options,
		key="practice_history_category",
	)
	topic_options = ["All"] + sorted(
		{session["topic"] for session in all_sessions if session["topic"]}
	)
	topic_filter = st.selectbox(
		"Topic",
		options=topic_options,
		key="practice_history_topic",
	)
	company_options = [None] + [company["company_id"] for company in companies]
	company_names = {company["company_id"]: company["company_name"] for company in companies}
	company_filter = st.selectbox(
		"Company",
		options=company_options,
		format_func=lambda company_id: (
			"All companies" if company_id is None else company_names[company_id]
		),
		key="practice_history_company",
	)
	if filtered_data:
		try:
			filtered_sessions = practice_service.get_practice_history(
				category=None if category_filter == "All" else category_filter,
				topic=None if topic_filter == "All" else topic_filter,
				company_id=company_filter,
			)
		except MySQLError:
			_handle_database_error("filter practice history")
			filtered_sessions = []
	else:
		filtered_sessions = []
	if filtered_sessions:
		st.dataframe(_session_table_rows(filtered_sessions), hide_index=True, width="stretch")
		session_ids = [session["session_id"] for session in filtered_sessions]
		selected_session_id = st.selectbox(
			"Open session details",
			options=session_ids,
			format_func=lambda session_id: next(
				f"{session['session_type']} · {session['topic']} · ID {session_id}"
				for session in filtered_sessions
				if session["session_id"] == session_id
			),
			key="practice_history_session_detail",
		)
		try:
			details = practice_service.get_session_details(selected_session_id)
			attempts = practice_service.get_session_question_attempts(selected_session_id)
		except MySQLError:
			_handle_database_error("load practice session details")
		else:
			if details is not None:
				st.write(f"**Category:** {details['session_type']}")
				st.write(f"**Topic:** {details['topic']}")
				st.write(f"**Company:** {details['company_name'] or 'None'}")
				st.write(f"**Started:** {_format_date(details['started_at'])}")
				st.write(f"**Completed:** {_format_date(details['completed_at'])}")
				st.write(f"**Status:** {details['status'] or 'Unspecified'}")
				if details["result_id"] is not None:
					st.write(
						f"**Score:** {float(details['score']):.1f}% · "
						f"**Correct:** {details['correct_answers']} / {details['total_questions']}"
					)
					st.write(f"**Feedback:** {details['feedback'] or 'None'}")
					st.write(f"**Weak topics:** {details['weak_topics'] or 'None'}")
				if attempts:
					st.subheader("Question attempts")
					st.dataframe(
						[
							{
								"Question": attempt["title"],
								"Topic": attempt["topic"],
								"Attempt": attempt["attempt_number"],
								"Result": (
									"Not automatically graded"
									if attempt["is_correct"] is None
									else "Correct" if attempt["is_correct"] else "Incorrect"
								),
							}
							for attempt in attempts
						],
						hide_index=True,
						width="stretch",
					)
	else:
		st.info("No practice sessions match these filters.")
