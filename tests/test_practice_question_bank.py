import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import practice_service
from backend.sql_practice_runner import execute_read_only_query
from database.seed_practice_question_bank import seed_question_bank


ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "database" / "question_bank_v1.json"
MIGRATIONS_DIR = ROOT / "database" / "migrations"


class SQLiteCursorAdapter:
	def __init__(self, cursor, dictionary=False):
		self.cursor = cursor
		self.dictionary = dictionary

	@property
	def lastrowid(self):
		return self.cursor.lastrowid

	def execute(self, query, parameters=()):
		self.cursor.execute(query.replace("%s", "?").replace("FOR UPDATE", ""), parameters)

	def _as_dict(self, row):
		if row is None:
			return None
		return dict(zip((column[0] for column in self.cursor.description), row))

	def fetchone(self):
		row = self.cursor.fetchone()
		return self._as_dict(row) if self.dictionary else row

	def fetchall(self):
		rows = self.cursor.fetchall()
		return [self._as_dict(row) for row in rows] if self.dictionary else rows

	def close(self):
		self.cursor.close()


class SQLiteConnectionAdapter:
	def __init__(self, connection):
		self.connection = connection

	def cursor(self, dictionary=False):
		return SQLiteCursorAdapter(self.connection.cursor(), dictionary)

	def start_transaction(self):
		self.connection.execute("BEGIN")

	def commit(self):
		self.connection.commit()

	def rollback(self):
		self.connection.rollback()

	def close(self):
		pass


def create_question_bank_database():
	connection = sqlite3.connect(":memory:")
	connection.execute("PRAGMA foreign_keys = ON")
	connection.executescript(
		"""
		CREATE TABLE practice_sessions (
			session_id INTEGER PRIMARY KEY,
			company_id INTEGER,
			session_type VARCHAR(50),
			topic VARCHAR(100),
			started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
			completed_at TIMESTAMP,
			status VARCHAR(30) DEFAULT 'Started'
		);
		CREATE TABLE practice_results (
			result_id INTEGER PRIMARY KEY AUTOINCREMENT,
			session_id INTEGER NOT NULL,
			score DECIMAL(5, 2),
			total_questions INTEGER,
			correct_answers INTEGER,
			feedback TEXT,
			weak_topics TEXT,
			created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
			FOREIGN KEY (session_id) REFERENCES practice_sessions(session_id)
		);
		INSERT INTO practice_sessions (
			session_id, session_type, topic, status
		) VALUES (201, 'DSA Practice', 'Arrays', 'Started');
		"""
	)
	for migration_path in sorted(MIGRATIONS_DIR.glob("*.sql")):
		connection.executescript(migration_path.read_text(encoding="utf-8"))
	connection.commit()
	return connection


class PracticeQuestionBankTests(unittest.TestCase):
	def setUp(self):
		self.database = create_question_bank_database()
		self.adapter = SQLiteConnectionAdapter(self.database)
		self.connection_patch = patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		)
		self.connection_patch.start()
		self.addCleanup(self.connection_patch.stop)
		self.addCleanup(self.database.close)

	def test_seed_is_idempotent_and_covers_all_requested_topics(self):
		first_seed = seed_question_bank(self.adapter, CATALOG_PATH)
		second_seed = seed_question_bank(self.adapter, CATALOG_PATH)
		catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
		self.assertEqual(first_seed["questions"], len(catalog["questions"]))
		self.assertEqual(second_seed, {key: 0 for key in first_seed})
		self.assertEqual(
			{row["category"] for row in practice_service.get_question_list("DSA Practice")},
			{"DSA Practice"},
		)
		self.assertEqual(
			set(practice_service.get_question_topics("DSA Practice")),
			{
				"Arrays",
				"Strings",
				"Linked Lists",
				"Trees",
				"Sorting",
				"Searching",
				"Recursion",
				"Graphs",
				"Dynamic Programming",
			},
		)
		self.assertEqual(len(practice_service.get_question_topics("SQL Practice")), 7)
		self.assertEqual(len(practice_service.get_question_topics("Technical MCQs")), 6)

	def test_mcq_keys_are_hidden_until_reveal_and_exactly_one_option_is_correct(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		mcq_questions = practice_service.get_question_list("Technical MCQs")
		self.assertEqual(len(mcq_questions), 6)
		for question in mcq_questions:
			public_question = practice_service.get_question_details(question["question_id"])
			self.assertNotIn("explanation", public_question)
			self.assertTrue(all("is_correct" not in option for option in public_question["options"]))
			revealed = practice_service.get_question_details(
				question["question_id"],
				reveal_answers=True,
			)
			self.assertEqual(
				sum(bool(option["is_correct"]) for option in revealed["options"]),
				1,
			)
			self.assertTrue(revealed["explanation"])

	def test_curated_sql_solutions_match_isolated_dataset_expected_results(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		for question in practice_service.get_question_list("SQL Practice"):
			with self.subTest(question=question["title"]):
				bundle = practice_service.get_question_details(
					question["question_id"],
					reveal_answers=True,
				)
				self.assertEqual(len(bundle["test_cases"]), 1)
				result = execute_read_only_query(
					bundle["sql_details"]["reference_query"],
					bundle["dataset_tables"],
					bundle["test_cases"][0]["expected_output"],
				)
				self.assertTrue(result["is_correct"])

	def test_coding_and_sql_solutions_are_hidden_until_deliberate_reveal(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		for category in ("DSA Practice", "SQL Practice"):
			questions = practice_service.get_question_list(category)
			self.assertTrue(questions)
			for question in questions:
				with self.subTest(category=category, question=question["title"]):
					public_question = practice_service.get_question_details(
						question["question_id"]
					)
					revealed_question = practice_service.get_question_details(
						question["question_id"],
						reveal_answers=True,
					)
					self.assertNotIn("explanation", public_question)
					self.assertEqual(public_question["prompt"], question["prompt"])
					self.assertTrue(public_question["test_cases"])
					self.assertIn("input_payload", public_question["test_cases"][0])
					public_json = json.dumps(public_question)
					if category == "DSA Practice":
						details = public_question["coding_details"]
						self.assertIsNotNone(details)
						for field in (
							"input_description",
							"output_description",
							"constraints_text",
							"starter_code",
						):
							self.assertIn(field, details)
						for hidden_field in (
							"reference_solution",
							"solution_explanation",
						):
							self.assertNotIn(hidden_field, details)
						self.assertIn("expected_output", public_question["test_cases"][0])
						revealed_details = revealed_question["coding_details"]
						self.assertTrue(revealed_details["reference_solution"])
						self.assertTrue(revealed_details["solution_explanation"])
						self.assertNotIn(
							revealed_details["reference_solution"],
							public_json,
						)
						self.assertNotIn(
							revealed_details["solution_explanation"],
							public_json,
						)
					else:
						details = public_question["sql_details"]
						self.assertIsNotNone(details)
						for hidden_field in (
							"reference_query",
							"solution_explanation",
						):
							self.assertNotIn(hidden_field, details)
						self.assertTrue(public_question["dataset_tables"])
						self.assertTrue(
							public_question["dataset_tables"][0]["columns"]
						)
						self.assertTrue(public_question["dataset_tables"][0]["rows"])
						revealed_details = revealed_question["sql_details"]
						self.assertTrue(revealed_details["reference_query"])
						self.assertTrue(revealed_details["solution_explanation"])
						self.assertNotIn(
							revealed_details["reference_query"],
							public_json,
						)
						self.assertNotIn(
							revealed_details["solution_explanation"],
							public_json,
						)

	def test_mcq_and_coding_attempts_are_recorded_and_session_result_is_derived(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		mcq = practice_service.get_question_list("Technical MCQs")[0]
		question = practice_service.get_question_details(
			mcq["question_id"],
			reveal_answers=True,
		)
		correct_option = next(option for option in question["options"] if option["is_correct"])
		session_id = practice_service.create_practice_session(
			"Technical MCQs",
			mcq["topic"],
		)
		answer = practice_service.submit_mcq_attempt(
			session_id,
			mcq["question_id"],
			correct_option["option_id"],
		)
		self.assertTrue(answer["is_correct"])
		self.assertEqual(practice_service.get_practice_summary()["attempted_questions"], 1)

		coding = practice_service.get_question_list("DSA Practice", topic="Arrays")[0]
		coding_session_id = practice_service.create_practice_session(
			"DSA Practice",
			"Arrays",
		)
		coding_attempt = practice_service.submit_coding_attempt(
			coding_session_id,
			coding["question_id"],
			"def two_sum(nums, target): return []",
		)
		self.assertIsNone(coding_attempt["is_correct"])

		result = practice_service.complete_question_session(session_id)
		self.assertEqual(result["attempted_questions"], 1)
		self.assertEqual(result["graded_questions"], 1)
		self.assertEqual(result["score"], 100.0)
		self.assertEqual(
			self.database.execute(
				"SELECT status FROM practice_sessions WHERE session_id = ?",
				(session_id,),
			).fetchone()[0],
			"Completed",
		)
		self.assertEqual(practice_service.get_practice_summary()["total_questions_attempted"], 2)
		self.assertEqual(practice_service.get_practice_summary()["accuracy_percent"], 100.0)
		self.assertIn(
			mcq["topic"],
			{row["topic"] for row in practice_service.get_topic_performance()},
		)
		coding_result = practice_service.complete_question_session(coding_session_id)
		self.assertEqual(coding_result["attempted_questions"], 1)
		self.assertEqual(coding_result["graded_questions"], 0)
		self.assertIsNone(coding_result["score"])

	def test_sql_attempt_runs_against_question_dataset_only(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		question = practice_service.get_question_list("SQL Practice")[0]
		session_id = practice_service.create_practice_session("SQL Practice", question["topic"])
		bundle = practice_service.get_question_details(question["question_id"], reveal_answers=True)
		result = practice_service.submit_sql_attempt(
			session_id,
			question["question_id"],
			bundle["sql_details"]["reference_query"],
		)
		self.assertTrue(result["is_correct"])
		self.assertEqual(result["rows"], [["Amina"], ["Bo"], ["Cy"]])
		self.assertEqual(
			self.database.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0],
			2,
		)

	def test_question_attempt_must_match_session_category_and_topic(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		question = practice_service.get_question_list("DSA Practice", topic="Arrays")[0]
		session_id = practice_service.create_practice_session("DSA Practice", "Trees")
		with self.assertRaisesRegex(ValueError, "topic does not match"):
			practice_service.submit_coding_attempt(
				session_id,
				question["question_id"],
				"def solve(values): return values[0]",
			)

	def test_question_progress_persists_without_answer_or_evaluation_data(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		question = practice_service.get_question_list("DSA Practice", topic="Arrays")[0]
		initial = practice_service.get_question_progress(
			"DSA Practice",
			topic="Arrays",
		)
		self.assertEqual(initial[0]["progress_status"], "Not Started")

		sessions_before = self.database.execute(
			"SELECT COUNT(*) FROM practice_sessions"
		).fetchone()[0]
		attempts_before = self.database.execute(
			"SELECT COUNT(*) FROM practice_question_attempts"
		).fetchone()[0]

		practice_service.set_question_progress(question["question_id"], "In Progress")
		progress = practice_service.get_question_progress(
			"DSA Practice",
			topic="Arrays",
		)
		self.assertEqual(progress[0]["progress_status"], "In Progress")
		stored = self.database.execute(
			"SELECT status, created_at IS NOT NULL, updated_at IS NOT NULL "
			"FROM practice_question_progress WHERE question_id = ?",
			(question["question_id"],),
		).fetchone()
		self.assertEqual(stored, ("In Progress", 1, 1))
		self.assertEqual(
			self.database.execute(
				"SELECT COUNT(*) FROM practice_question_attempts"
			).fetchone()[0],
			attempts_before,
		)
		self.assertEqual(
			self.database.execute(
				"SELECT COUNT(*) FROM practice_sessions"
			).fetchone()[0],
			sessions_before,
		)
		self.assertEqual(practice_service.get_practice_summary()["attempted_questions"], 0)
		array_performance = next(
			row
			for row in practice_service.get_topic_performance()
			if row["topic"] == "Arrays"
		)
		self.assertEqual(array_performance["total_questions"], 0)
		self.assertIsNone(array_performance["average_score"])

		practice_service.set_question_progress(question["question_id"], "Completed")
		practice_service.set_question_progress(question["question_id"], "Not Started")
		progress = practice_service.get_question_progress(
			"DSA Practice",
			topic="Arrays",
			status="Not Started",
		)
		self.assertEqual([row["question_id"] for row in progress], [question["question_id"]])
		self.assertEqual(
			self.database.execute(
				"SELECT COUNT(*) FROM practice_question_progress WHERE question_id = ?",
				(question["question_id"],),
			).fetchone()[0],
			1,
		)
		self.assertEqual(
			self.database.execute(
				"SELECT COUNT(*) FROM practice_question_attempts"
			).fetchone()[0],
			attempts_before,
		)
		self.assertEqual(
			self.database.execute(
				"SELECT COUNT(*) FROM practice_sessions"
			).fetchone()[0],
			sessions_before,
		)

	def test_legacy_submitted_code_is_shown_in_progress_without_modification(self):
		seed_question_bank(self.adapter, CATALOG_PATH)
		question = practice_service.get_question_list("DSA Practice", topic="Arrays")[0]
		self.database.execute(
			"""
			INSERT INTO practice_question_attempts (
				attempt_id, session_id, question_id, attempt_number,
				submitted_answer, is_correct, attempt_status
			) VALUES (?, ?, ?, ?, ?, NULL, 'Submitted')
			""",
			("legacy-code-001", 201, question["question_id"], 1, "def old_solution(): pass"),
		)
		self.database.commit()

		progress = practice_service.get_question_progress(
			"DSA Practice",
			topic="Arrays",
		)
		self.assertEqual(progress[0]["progress_status"], "In Progress")
		self.assertNotIn("legacy_answer", progress[0])
		self.assertEqual(
			self.database.execute(
				"SELECT attempt_status, submitted_answer FROM practice_question_attempts "
				"WHERE attempt_id = ?",
				("legacy-code-001",),
			).fetchone(),
			("Submitted", "def old_solution(): pass"),
		)


if __name__ == "__main__":
	unittest.main()