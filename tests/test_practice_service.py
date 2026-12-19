import sqlite3
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from backend import practice_service


TODAY = date(2026, 12, 14)


class SQLiteCursorAdapter:
	def __init__(self, cursor, dictionary=False, fail_session_completion=False):
		self.cursor = cursor
		self.closed = False
		self.dictionary = dictionary
		self.fail_session_completion = fail_session_completion

	@property
	def lastrowid(self):
		return self.cursor.lastrowid

	def execute(self, query, parameters=()):
		parameters = tuple(
			value.isoformat() if isinstance(value, date) else value
			for value in parameters
		)
		query = query.replace("%s", "?").replace("FOR UPDATE", "")
		if (
			self.fail_session_completion
			and query.lstrip().startswith("UPDATE practice_sessions")
		):
			raise RuntimeError("simulated completion failure")
		self.cursor.execute(query, parameters)

	def _row_to_dict(self, row):
		if row is None:
			return None
		values = dict(zip((column[0] for column in self.cursor.description), row))
		for key in ("started_at", "completed_at", "created_at", "activity_date"):
			if values.get(key) and isinstance(values[key], str):
				try:
					values[key] = date.fromisoformat(values[key][:10])
				except ValueError:
					pass
		return values

	def fetchone(self):
		row = self.cursor.fetchone()
		return self._row_to_dict(row) if self.dictionary else row

	def fetchall(self):
		rows = self.cursor.fetchall()
		return [self._row_to_dict(row) for row in rows] if self.dictionary else rows

	def close(self):
		self.cursor.close()
		self.closed = True


class SQLiteConnectionAdapter:
	def __init__(self, connection, fail_session_completion=False):
		self.connection = connection
		self.closed = False
		self.fail_session_completion = fail_session_completion

	def cursor(self, dictionary=False):
		return SQLiteCursorAdapter(
			self.connection.cursor(),
			dictionary=dictionary,
			fail_session_completion=self.fail_session_completion,
		)

	def start_transaction(self):
		self.connection.execute("BEGIN")

	def commit(self):
		self.connection.commit()

	def rollback(self):
		self.connection.rollback()

	def close(self):
		self.closed = True


def create_practice_database():
	connection = sqlite3.connect(":memory:")
	connection.execute("PRAGMA foreign_keys = ON")
	connection.executescript(
		"""
		CREATE TABLE companies (
			company_id INTEGER PRIMARY KEY,
			company_name TEXT NOT NULL
		);
		CREATE TABLE practice_sessions (
			session_id INTEGER PRIMARY KEY AUTOINCREMENT,
			company_id INTEGER,
			session_type TEXT,
			topic TEXT,
			started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
			completed_at TIMESTAMP,
			status TEXT DEFAULT 'Started',
			FOREIGN KEY (company_id) REFERENCES companies(company_id)
				ON DELETE CASCADE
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
				ON DELETE CASCADE
		);
		INSERT INTO companies VALUES (1, 'Acme'), (2, 'Northwind');
		"""
	)
	for migration_path in sorted(
		(Path(__file__).resolve().parents[1] / "database" / "migrations").glob("*.sql")
	):
		connection.executescript(migration_path.read_text(encoding="utf-8"))
	connection.commit()
	return connection


class PracticeServiceTests(unittest.TestCase):
	def setUp(self):
		self.database = create_practice_database()
		self.connection_patch = patch(
			"backend.practice_service.get_connection",
			side_effect=lambda: SQLiteConnectionAdapter(self.database),
		)
		self.connection_patch.start()
		self.addCleanup(self.connection_patch.stop)
		self.addCleanup(self.database.close)

	def test_create_general_and_company_associated_sessions(self):
		general_id = practice_service.create_practice_session("DSA Practice", "Arrays")
		company_id = practice_service.create_practice_session(
			"Mock Interview - Company",
			"Backend interview",
			company_id=1,
		)

		general = practice_service.get_session_details(general_id)
		company_session = practice_service.get_session_details(company_id)
		self.assertEqual(general["status"], "Started")
		self.assertIsNone(general["company_id"])
		self.assertEqual(company_session["company_name"], "Acme")
		self.assertEqual(company_session["topic"], "Backend interview")

	def test_session_validation_rejects_blank_values_and_invalid_company(self):
		with patch("backend.practice_service.get_connection") as get_connection:
			with self.assertRaises(ValueError):
				practice_service.create_practice_session("DSA Practice", " ")
			with self.assertRaises(ValueError):
				practice_service.create_practice_session("", "Arrays")
		get_connection.assert_not_called()

		with self.assertRaises(practice_service.CompanyNotFoundError):
			practice_service.create_practice_session(
				"Technical Practice",
				"Python",
				company_id=999,
			)
		self.assertEqual(
			self.database.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0],
			0,
		)

	def test_save_result_calculates_score_and_completes_session_atomically(self):
		session_id = practice_service.create_practice_session("SQL Practice", "Joins")
		result_id = practice_service.save_practice_result(
			session_id,
			total_questions=8,
			correct_answers=6,
			feedback="Review join types",
			weak_topics="LEFT JOIN, GROUP BY",
		)

		details = practice_service.get_session_details(session_id)
		self.assertGreater(result_id, 0)
		self.assertEqual(details["status"], "Completed")
		self.assertIsNotNone(details["completed_at"])
		self.assertEqual(float(details["score"]), 75.0)
		self.assertEqual(details["total_questions"], 8)
		self.assertEqual(details["correct_answers"], 6)
		self.assertEqual(details["weak_topics"], "LEFT JOIN, GROUP BY")

	def test_explicit_score_validation_and_duplicate_result_protection(self):
		session_id = practice_service.create_practice_session("DSA Practice", "Trees")
		invalid_results = (
			{"total_questions": 0, "correct_answers": 0},
			{"total_questions": 4, "correct_answers": 5},
			{"total_questions": 4, "correct_answers": -1},
			{"total_questions": 4, "correct_answers": 2, "score": 101},
			{"total_questions": 4, "correct_answers": 2, "score": float("nan")},
		)
		for values in invalid_results:
			with self.subTest(values=values), self.assertRaises(ValueError):
				practice_service.save_practice_result(session_id, **values)
		self.assertEqual(
			self.database.execute("SELECT COUNT(*) FROM practice_results").fetchone()[0],
			0,
		)

		practice_service.save_practice_result(session_id, 4, 2, score=40)
		with self.assertRaises(practice_service.PracticeResultAlreadySavedError):
			practice_service.save_practice_result(session_id, 4, 2)

	def test_result_failure_rolls_back_insert_and_completion(self):
		session_id = practice_service.create_practice_session("SQL Practice", "Subqueries")
		with patch(
			"backend.practice_service.get_connection",
			return_value=SQLiteConnectionAdapter(
				self.database,
				fail_session_completion=True,
			),
		):
			with self.assertRaisesRegex(RuntimeError, "simulated completion failure"):
				practice_service.save_practice_result(session_id, 5, 4)

		self.assertEqual(
			self.database.execute("SELECT COUNT(*) FROM practice_results").fetchone()[0],
			0,
		)
		self.assertEqual(
			self.database.execute(
				"SELECT status FROM practice_sessions WHERE session_id = ?",
				(session_id,),
			).fetchone()[0],
			"Started",
		)

	def test_unscored_session_can_be_completed_once(self):
		session_id = practice_service.create_practice_session(
			"Mock Interview - General",
			"Behavioral",
		)
		practice_service.complete_practice_session(session_id)
		details = practice_service.get_session_details(session_id)
		self.assertEqual(details["status"], "Completed")
		self.assertIsNotNone(details["completed_at"])
		self.assertIsNone(details["result_id"])
		with self.assertRaises(practice_service.PracticeSessionAlreadyCompletedError):
			practice_service.complete_practice_session(session_id)

	def test_history_filters_and_session_details(self):
		dsa_id = practice_service.create_practice_session("DSA Practice", "Arrays")
		sql_id = practice_service.create_practice_session(
			"Mock Interview - Company",
			"SQL",
			company_id=2,
		)
		practice_service.save_practice_result(dsa_id, 2, 1, score=50)

		self.assertEqual(
			[session["session_id"] for session in practice_service.get_practice_history(category="DSA Practice")],
			[dsa_id],
		)
		self.assertEqual(
			[session["session_id"] for session in practice_service.get_practice_history(category="Mock Interviews")],
			[sql_id],
		)
		self.assertEqual(
			[session["session_id"] for session in practice_service.get_practice_history(company_id=2)],
			[sql_id],
		)
		self.assertEqual(
			[session["session_id"] for session in practice_service.get_practice_history(status="Started")],
			[sql_id],
		)
		self.assertIsNone(practice_service.get_session_details(999))

	def test_summary_topic_category_score_and_weak_topic_analytics(self):
		arrays_id = practice_service.create_practice_session("DSA Practice", "Arrays")
		joins_id = practice_service.create_practice_session("SQL Practice", "Joins")
		practice_service.save_practice_result(
			arrays_id,
			10,
			8,
			feedback="Good",
			weak_topics="Hash maps; Sliding window",
		)
		practice_service.save_practice_result(
			joins_id,
			5,
			3,
			feedback="Practice joins",
			weak_topics="Hash maps, LEFT JOIN",
		)

		summary = practice_service.get_practice_summary()
		self.assertEqual(summary["total_sessions"], 2)
		self.assertEqual(summary["completed_sessions"], 2)
		self.assertEqual(summary["average_score"], 70.0)
		self.assertEqual(summary["total_questions_attempted"], 15)
		self.assertEqual(
			practice_service.get_topic_performance()[0]["topic"],
			"Arrays",
		)
		self.assertEqual(
			{row["category"]: row["session_count"] for row in practice_service.get_category_distribution()},
			{"DSA Practice": 1, "SQL Practice": 1},
		)
		self.assertGreaterEqual(len(practice_service.get_score_history()), 1)
		weak_topics = practice_service.get_weak_topics()
		self.assertEqual(weak_topics[0], {"topic": "Hash maps", "count": 2})

	def test_empty_summary_and_recent_limit_validation(self):
		self.assertEqual(
			practice_service.get_practice_summary(),
			{
				"total_sessions": 0,
				"completed_sessions": 0,
				"average_score": None,
				"total_questions_attempted": 0,
				"attempted_questions": 0,
				"completed_questions": 0,
				"accuracy_percent": None,
			},
		)
		self.assertEqual(practice_service.get_recent_sessions(), [])
		with self.assertRaises(ValueError):
			practice_service.get_recent_sessions(-1)


if __name__ == "__main__":
	unittest.main()