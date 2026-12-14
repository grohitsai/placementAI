import sqlite3
import unittest
from pathlib import Path


MIGRATION_PATH = (
	Path(__file__).resolve().parents[1]
	/ "database"
	/ "migrations"
	/ "001_practice_question_bank.sql"
)


class PracticeQuestionBankMigrationTests(unittest.TestCase):
	def setUp(self):
		self.connection = sqlite3.connect(":memory:")
		self.connection.execute("PRAGMA foreign_keys = ON")
		self.connection.executescript(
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
				result_id INTEGER PRIMARY KEY,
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
			) VALUES
				(101, 'DSA Practice', 'Arrays', 'Started'),
				(102, 'DSA Practice', 'Arrays', 'Started'),
				(103, 'Mock Interview - General', 'Behavioral', 'Started');
			"""
		)
		self.connection.commit()
		self.original_session_columns = self.connection.execute(
			"PRAGMA table_info(practice_sessions)"
		).fetchall()
		self.original_result_columns = self.connection.execute(
			"PRAGMA table_info(practice_results)"
		).fetchall()

	def tearDown(self):
		self.connection.close()

	def apply_migration(self):
		self.connection.executescript(MIGRATION_PATH.read_text(encoding="utf-8"))

	def test_migration_adds_question_bank_tables_without_altering_sessions_or_results(self):
		self.apply_migration()

		tables = {
			row[0]
			for row in self.connection.execute(
				"SELECT name FROM sqlite_master WHERE type = 'table'"
			)
		}
		self.assertTrue(
			{
				"practice_sql_datasets",
				"practice_sql_dataset_tables",
				"practice_questions",
				"practice_question_options",
				"practice_coding_details",
				"practice_sql_details",
				"practice_test_cases",
				"practice_question_attempts",
			}.issubset(tables)
		)
		self.assertEqual(
			self.connection.execute("PRAGMA table_info(practice_sessions)").fetchall(),
			self.original_session_columns,
		)
		self.assertEqual(
			self.connection.execute("PRAGMA table_info(practice_results)").fetchall(),
			self.original_result_columns,
		)
		self.assertEqual(
			self.connection.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0],
			3,
		)
		self.assertEqual(
			self.connection.execute(
				"SELECT COUNT(*) FROM practice_sessions WHERE status = 'Started'"
			).fetchone()[0],
			3,
		)
		self.assertEqual(
			self.connection.execute("SELECT COUNT(*) FROM practice_results").fetchone()[0],
			0,
		)

	def test_question_relationships_enforce_expected_cascade_and_history_rules(self):
		self.apply_migration()
		self.connection.execute(
			"INSERT INTO practice_sql_datasets (dataset_id, dataset_name) VALUES (?, ?)",
			("dataset-001", "Retail"),
		)
		self.connection.execute(
			"INSERT INTO practice_questions "
			"(question_id, category, question_kind, topic, title, prompt, sql_dataset_id) "
			"VALUES (?, ?, ?, ?, ?, ?, ?)",
			("question-001", "SQL Practice", "sql", "Joins", "Customers", "Select customers", "dataset-001"),
		)
		self.connection.execute(
			"INSERT INTO practice_question_options "
			"(option_id, question_id, option_key, option_text, is_correct) "
			"VALUES (?, ?, ?, ?, ?)",
			("option-001", "question-001", "A", "All customers", True),
		)
		self.connection.execute(
			"INSERT INTO practice_question_attempts "
			"(attempt_id, session_id, question_id, selected_option_id) VALUES (?, ?, ?, ?)",
			("attempt-001", 101, "question-001", "option-001"),
		)
		self.connection.commit()

		with self.assertRaises(sqlite3.IntegrityError):
			self.connection.execute(
				"DELETE FROM practice_questions WHERE question_id = ?",
				("question-001",),
			)
		self.connection.rollback()

		self.connection.execute(
			"DELETE FROM practice_sessions WHERE session_id = ?",
			(101,),
		)
		self.assertEqual(
			self.connection.execute(
				"SELECT COUNT(*) FROM practice_question_attempts WHERE session_id = 101"
			).fetchone()[0],
			0,
		)
		self.connection.execute(
			"DELETE FROM practice_sql_datasets WHERE dataset_id = ?",
			("dataset-001",),
		)
		self.assertIsNone(
			self.connection.execute(
				"SELECT sql_dataset_id FROM practice_questions WHERE question_id = ?",
				("question-001",),
			).fetchone()[0]
		)


if __name__ == "__main__":
	unittest.main()