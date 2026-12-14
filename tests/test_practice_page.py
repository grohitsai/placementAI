from contextlib import ExitStack
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mysql.connector import Error as MySQLError
from streamlit.testing.v1 import AppTest


TODAY = date.today()


def session_record(session_id=1, **overrides):
	session = {
		"session_id": session_id,
		"company_id": None,
		"company_name": None,
		"session_type": "DSA Practice",
		"topic": "Arrays",
		"started_at": TODAY,
		"completed_at": None,
		"status": "Started",
		"result_id": None,
		"score": None,
		"total_questions": None,
		"correct_answers": None,
		"feedback": None,
		"weak_topics": None,
		"result_created_at": None,
	}
	session.update(overrides)
	return session


def question_record(category="DSA Practice", question_kind="coding", **overrides):
	question = {
		"question_id": "question-1",
		"category": category,
		"question_kind": question_kind,
		"topic": "Arrays" if category == "DSA Practice" else "Python",
		"difficulty": "Easy",
		"title": "Practice question",
		"prompt": "Solve this original practice question.",
		"options": [],
		"coding_details": {
			"input_description": "A list of values.",
			"output_description": "A value.",
			"constraints_text": "Small input.",
			"starter_code": "def solve(values):\n    pass",
			"reference_solution": "def solve(values):\n    return values[0]",
			"solution_explanation": "Return the first value.",
		},
		"sql_details": None,
		"dataset_tables": [],
		"test_cases": [
			{"input_payload": "values = [1]", "expected_output": "1"}
		],
	}
	question.update(overrides)
	return question


class PracticePageTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.app_path = str(Path(__file__).resolve().parents[1] / "app.py")

	def run_page(self):
		class Connection:
			def close(self):
				pass

		with patch(
			"database.mysql_connection.get_connection",
			return_value=Connection(),
		):
			app = AppTest.from_file(self.app_path).run(timeout=10)
			return app.switch_page("pages/practice.py").run(timeout=10)

	def patch_data(
		self,
		summary=None,
		recent=None,
		topics=None,
		categories=None,
		score_history=None,
		weak_topics=None,
		companies=None,
		history=None,
		details=None,
		question=None,
		attempts=None,
	):
		question = question or question_record()
		topics_by_category = {
			"DSA Practice": ["Arrays"],
			"SQL Practice": ["Joins"],
			"Technical MCQs": ["Python"],
		}
		patches = [
			patch(
				"backend.practice_service.get_practice_summary",
				return_value=summary
				or {
					"total_sessions": 0,
					"completed_sessions": 0,
					"average_score": None,
					"total_questions_attempted": 0,
					"attempted_questions": 0,
					"completed_questions": 0,
					"accuracy_percent": None,
				},
			),
			patch("backend.practice_service.get_recent_sessions", return_value=list(recent or [])),
			patch("backend.practice_service.get_topic_performance", return_value=list(topics or [])),
			patch("backend.practice_service.get_category_distribution", return_value=list(categories or [])),
			patch("backend.practice_service.get_score_history", return_value=list(score_history or [])),
			patch("backend.practice_service.get_weak_topics", return_value=list(weak_topics or [])),
			patch(
				"backend.practice_service.get_company_options",
				return_value=list(companies if companies is not None else [{"company_id": 2, "company_name": "Acme"}]),
			),
			patch("backend.practice_service.get_practice_history", return_value=list(history or [])),
			patch("backend.practice_service.get_session_details", return_value=details),
			patch(
				"backend.practice_service.get_question_topics",
				side_effect=lambda category: topics_by_category[category],
			),
			patch(
				"backend.practice_service.get_question_list",
				side_effect=lambda category, topic=None, difficulty=None: (
					[question]
					if question["category"] == category
					and (topic is None or question["topic"] == topic)
					and (difficulty is None or question["difficulty"] == difficulty)
					else []
				),
			),
			patch(
				"backend.practice_service.get_question_details",
				return_value=question,
			),
			patch(
				"backend.practice_service.get_session_question_attempts",
				return_value=list(attempts or []),
			),
		]
		return patches

	def run_with_patches(self, patches):
		with ExitStack() as stack:
			for patcher in patches:
				stack.enter_context(patcher)
			return self.run_page()

	def test_empty_dashboard_shows_zero_metrics_and_empty_states(self):
		page = self.run_with_patches(self.patch_data())

		self.assertEqual(len(page.exception), 0)
		metrics = {metric.label: str(metric.value) for metric in page.metric}
		self.assertEqual(metrics["Practice sessions"], "0")
		self.assertEqual(metrics["Completed sessions"], "0")
		self.assertEqual(metrics["Average score"], "—")
		self.assertEqual(metrics["Questions attempted"], "0")
		self.assertEqual(metrics["Questions completed"], "0")
		self.assertEqual(metrics["Accuracy"], "—")
		self.assertTrue(any("No practice sessions have been recorded" in item.value for item in page.info))
		self.assertTrue(any("Weak topics will appear" in item.value for item in page.info))
		self.assertEqual(len(page.get("plotly_chart")), 0)
		self.assertEqual(
			{tab.label for tab in page.tabs},
			{"Overview", "Question Practice", "Mock Interviews", "History"},
		)

	def test_populated_metrics_and_analytics_render_from_database_results(self):
		record = session_record(
			status="Completed",
			completed_at=TODAY,
			result_id=5,
			score=80.0,
			total_questions=10,
			correct_answers=8,
		)
		page = self.run_with_patches(
			self.patch_data(
				summary={
					"total_sessions": 4,
					"completed_sessions": 3,
					"average_score": 75.5,
					"total_questions_attempted": 40,
					"attempted_questions": 40,
					"completed_questions": 40,
					"accuracy_percent": 80.0,
				},
				recent=[record],
				topics=[{"topic": "Arrays", "session_count": 2, "average_score": 80.0}],
				categories=[{"category": "DSA Practice", "session_count": 2}],
				score_history=[{"activity_date": TODAY, "average_score": 80.0, "result_count": 1}],
				weak_topics=[{"topic": "Hash maps", "count": 2}],
				history=[record],
				details=record,
			),
		)

		self.assertEqual(len(page.exception), 0)
		metrics = {metric.label: str(metric.value) for metric in page.metric}
		self.assertEqual(metrics["Practice sessions"], "4")
		self.assertEqual(metrics["Completed sessions"], "3")
		self.assertEqual(metrics["Average score"], "75.5%")
		self.assertEqual(metrics["Questions attempted"], "40")
		self.assertEqual(len(page.get("plotly_chart")), 3)
		self.assertTrue(any("Hash maps" in str(item.value) for item in page.dataframe))

	def test_coding_question_shows_problem_samples_and_non_execution_notice(self):
		session = session_record(session_id=31)
		question = question_record()
		patches = self.patch_data(
			question=question,
			history=[session],
			attempts=[
				{"question_id": "question-1", "attempt_number": 1, "is_correct": None}
			],
		)
		with ExitStack() as stack:
			for patcher in patches:
				stack.enter_context(patcher)
			coding_attempt = stack.enter_context(
				patch("backend.practice_service.submit_coding_attempt", return_value={"attempt_id": "a1"})
			)
			page = self.run_page()
			page.text_area(key="coding_solution_31_question-1").set_value(
				"def solve(values): return values[0]"
			)
			next(button for button in page.button if button.label == "Save solution").click()
			page.run(timeout=10)

		coding_attempt.assert_called_once_with(
			31,
			"question-1",
			"def solve(values): return values[0]",
		)
		self.assertEqual(len(page.exception), 0)
		self.assertTrue(any("not executed or automatically evaluated" in item.value for item in page.info))
		self.assertTrue(any("Sample cases" in item.value for item in page.markdown))

	def test_mcq_submission_uses_attempt_service_and_reveals_explanation(self):
		session = session_record(
			session_id=32,
			session_type="Technical MCQs",
			topic="Python",
		)
		question = question_record(
			category="Technical MCQs",
			question_kind="mcq",
			topic="Python",
			coding_details=None,
			options=[
				{"option_id": "o1", "option_key": "A", "option_text": "Wrong"},
				{"option_id": "o2", "option_key": "B", "option_text": "Right"},
			],
		)
		patches = self.patch_data(question=question, history=[session])
		with ExitStack() as stack:
			for patcher in patches:
				stack.enter_context(patcher)
			submit_attempt = stack.enter_context(
				patch("backend.practice_service.submit_mcq_attempt", return_value={"is_correct": True})
			)
			page = self.run_page()
			page.selectbox(key="practice_question_category").set_value("Technical MCQs")
			page.run(timeout=10)
			page.radio(key="mcq_option_32_question-1").set_value("o2")
			next(button for button in page.button if button.label == "Check answer").click()
			page.run(timeout=10)

		submit_attempt.assert_called_once_with(32, "question-1", "o2")
		self.assertEqual(len(page.exception), 0)

	def test_practice_question_empty_state_shows_seed_instruction(self):
		patches = self.patch_data(question=question_record())
		with ExitStack() as stack:
			for patcher in patches:
				stack.enter_context(patcher)
			stack.enter_context(
				patch("backend.practice_service.get_question_topics", return_value=[])
			)
			page = self.run_page()

		self.assertEqual(len(page.exception), 0)
		self.assertTrue(any("No active questions" in item.value for item in page.info))

	def test_start_company_specific_mock_interview_requires_selected_company(self):
		patches = self.patch_data()
		with ExitStack() as stack:
			for patcher in patches:
				stack.enter_context(patcher)
			create_session = stack.enter_context(
				patch("backend.practice_service.create_practice_session", return_value=22)
			)
			page = self.run_page()
			page.radio(key="mock_interview_type").set_value("Company-specific")
			page.run(timeout=10)
			page.button(key="start_mock_interview").click()
			page.run(timeout=10)

		create_session.assert_called_once_with(
			"Mock Interview - Company-specific",
			"Behavioral",
			company_id=2,
		)
		self.assertEqual(len(page.exception), 0)

	def test_database_failure_shows_friendly_error(self):
		with patch(
			"backend.practice_service.get_practice_summary",
			side_effect=MySQLError("sensitive connection detail"),
		):
			page = self.run_page()

		self.assertEqual(len(page.exception), 0)
		self.assertTrue(any("Could not load Practice data" in item.value for item in page.error))
		self.assertFalse(any("sensitive connection detail" in item.value for item in page.error))


if __name__ == "__main__":
	unittest.main()