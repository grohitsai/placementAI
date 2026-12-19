import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import practice_service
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

	def _row_to_dict(self, row):
		if row is None:
			return None
		return dict(zip((column[0] for column in self.cursor.description), row))

	def fetchone(self):
		row = self.cursor.fetchone()
		return self._row_to_dict(row) if self.dictionary else row

	def fetchall(self):
		rows = self.cursor.fetchall()
		return [self._row_to_dict(row) for row in rows] if self.dictionary else rows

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


def create_database(apply_progress_migration=True):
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
			status TEXT DEFAULT 'Started'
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
		"""
	)
	migrations = sorted(MIGRATIONS_DIR.glob("*.sql"))
	for migration_path in migrations:
		if (
			not apply_progress_migration
			and migration_path.name == "002_practice_question_progress.sql"
		):
			continue
		connection.executescript(migration_path.read_text(encoding="utf-8"))
	connection.commit()
	return connection


class PracticeQuestionProgressMigrationTests(unittest.TestCase):
	def setUp(self):
		self.connection = create_database(apply_progress_migration=False)
		self.adapter = SQLiteConnectionAdapter(self.connection)
		seed_question_bank(self.adapter, CATALOG_PATH)
		self.questions = dict(
			self.connection.execute(
				"SELECT topic, question_id FROM practice_questions "
				"WHERE category IN ('DSA Practice', 'SQL Practice')"
			).fetchall()
		)
		self.connection.execute(
			"INSERT INTO practice_sessions "
			"(session_id, session_type, topic, status) VALUES (301, 'DSA Practice', 'Arrays', 'Started')"
		)
		self.connection.execute(
			"INSERT INTO practice_sessions "
			"(session_id, session_type, topic, status) VALUES (302, 'SQL Practice', 'Joins', 'Started')"
		)
		self.connection.commit()

	def tearDown(self):
		self.connection.close()

	def apply_progress_migration(self):
		self.connection.executescript(
			(
				MIGRATIONS_DIR / "002_practice_question_progress.sql"
			).read_text(encoding="utf-8")
		)
		self.connection.commit()

	def test_migration_creates_table_and_backfills_latest_progress_without_history_changes(self):
		arrays_id = self.questions["Arrays"]
		strings_id = self.questions["Strings"]
		joins_id = self.questions["Joins"]
		trees_id = self.questions["Trees"]
		self.connection.executemany(
			"""
			INSERT INTO practice_question_attempts (
				attempt_id, session_id, question_id, attempt_number,
				attempt_status, submitted_answer, is_correct, attempted_at
			) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
			""",
			[
				("progress-old", 301, arrays_id, 1, "Completed", None, None, "2026-01-01 10:00:00"),
				("progress-new", 301, arrays_id, 2, "In Progress", None, None, "2026-01-02 10:00:00"),
				("legacy-dsa", 301, strings_id, 1, "Submitted", "def solve(s): return s", None, "2026-01-03 10:00:00"),
				("legacy-sql", 302, joins_id, 1, "Submitted", "SELECT 1", True, "2026-01-04 10:00:00"),
			],
		)
		self.connection.execute(
			"INSERT INTO practice_results "
			"(session_id, score, total_questions, correct_answers) VALUES (302, 100, 1, 1)"
		)
		self.connection.commit()
		sessions_before = self.connection.execute(
			"SELECT session_id, company_id, session_type, topic, started_at, completed_at, status "
			"FROM practice_sessions ORDER BY session_id"
		).fetchall()
		results_before = self.connection.execute(
			"SELECT * FROM practice_results ORDER BY result_id"
		).fetchall()
		attempts_before = self.connection.execute(
			"SELECT * FROM practice_question_attempts ORDER BY attempt_id"
		).fetchall()

		self.apply_progress_migration()

		columns = [
			row[1]
			for row in self.connection.execute(
				"PRAGMA table_info(practice_question_progress)"
			).fetchall()
		]
		self.assertEqual(
			columns,
			["question_id", "status", "created_at", "updated_at"],
		)
		primary_key = [
			row[1]
			for row in self.connection.execute(
				"PRAGMA table_info(practice_question_progress)"
			).fetchall()
			if row[5]
		]
		self.assertEqual(primary_key, ["question_id"])
		foreign_keys = self.connection.execute(
			"PRAGMA foreign_key_list(practice_question_progress)"
		).fetchall()
		self.assertEqual(len(foreign_keys), 1)
		self.assertEqual(foreign_keys[0][2], "practice_questions")
		self.assertEqual(foreign_keys[0][3], "question_id")
		self.assertEqual(foreign_keys[0][4], "question_id")
		self.assertEqual(foreign_keys[0][6].upper(), "CASCADE")

		progress = dict(
			self.connection.execute(
				"SELECT question_id, status FROM practice_question_progress"
			).fetchall()
		)
		self.assertEqual(progress[arrays_id], "In Progress")
		self.assertEqual(progress[strings_id], "In Progress")
		self.assertEqual(progress[joins_id], "Completed")
		self.assertNotIn(trees_id, progress)
		self.assertEqual(
			self.connection.execute(
				"SELECT session_id, company_id, session_type, topic, started_at, completed_at, status "
				"FROM practice_sessions ORDER BY session_id"
			).fetchall(),
			sessions_before,
		)
		self.assertEqual(
			self.connection.execute(
				"SELECT * FROM practice_results ORDER BY result_id"
			).fetchall(),
			results_before,
		)
		self.assertEqual(
			self.connection.execute(
				"SELECT * FROM practice_question_attempts ORDER BY attempt_id"
			).fetchall(),
			attempts_before,
		)

	def test_progress_table_enforces_status_fk_and_timestamps(self):
		self.apply_progress_migration()
		trees_id = self.questions["Trees"]

		with self.assertRaises(sqlite3.IntegrityError):
			self.connection.execute(
				"INSERT INTO practice_question_progress (question_id, status) VALUES (?, ?)",
				(trees_id, "Done"),
			)
		self.connection.rollback()

		with self.assertRaises(sqlite3.IntegrityError):
			self.connection.execute(
				"INSERT INTO practice_question_progress (question_id, status) VALUES (?, ?)",
				("missing-question", "Completed"),
			)
		self.connection.rollback()

		self.connection.execute(
			"INSERT INTO practice_question_progress (question_id, status) VALUES (?, ?)",
			(trees_id, "Not Started"),
		)
		self.connection.commit()
		row = self.connection.execute(
			"SELECT status, created_at IS NOT NULL, updated_at IS NOT NULL "
			"FROM practice_question_progress WHERE question_id = ?",
			(trees_id,),
		).fetchone()
		self.assertEqual(row, ("Not Started", 1, 1))

	def test_defaults_and_filters(self):
		self.apply_progress_migration()
		with patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		):
			progress = practice_service.get_question_progress(
				"DSA Practice",
				topic="Arrays",
			)
			self.assertEqual(len(progress), 1)
			self.assertEqual(progress[0]["progress_status"], "Not Started")
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_progress"
				).fetchone()[0],
				0,
			)
			self.assertEqual(
				practice_service.get_question_progress(
					"DSA Practice", status="In Progress"
				),
				[],
			)
			self.assertEqual(
				practice_service.get_question_progress(
					"SQL Practice", topic="Joins"
				)[0]["progress_status"],
				"Not Started",
			)
			with self.assertRaises(ValueError):
				practice_service.get_question_progress("Unknown")
			with self.assertRaises(ValueError):
				practice_service.get_question_progress(
					"DSA Practice", status="Done"
				)

	def test_transitions_persist_one_row_and_never_create_sessions_or_attempts(self):
		self.apply_progress_migration()
		with patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		):
			arrays_id = self.questions["Arrays"]
			joins_id = self.questions["Joins"]
			self.connection.execute("DELETE FROM practice_sessions")
			self.connection.commit()
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_sessions"
				).fetchone()[0],
				0,
			)

			practice_service.set_question_progress(arrays_id, "Not Started")
			created_at = self.connection.execute(
				"SELECT created_at FROM practice_question_progress WHERE question_id = ?",
				(arrays_id,),
			).fetchone()[0]
			for status in ("In Progress", "Completed", "Not Started"):
				practice_service.set_question_progress(arrays_id, status)
				self.assertEqual(
					practice_service.get_question_progress(
						"DSA Practice", topic="Arrays"
					)[0]["progress_status"],
					status,
				)
				self.assertEqual(
					self.connection.execute(
						"SELECT COUNT(*) FROM practice_question_progress "
						"WHERE question_id = ?",
						(arrays_id,),
					).fetchone()[0],
					1,
				)
			row = self.connection.execute(
				"SELECT status, created_at, updated_at IS NOT NULL "
				"FROM practice_question_progress WHERE question_id = ?",
				(arrays_id,),
			).fetchone()
			self.assertEqual(row, ("Not Started", created_at, 1))

			practice_service.set_question_progress(joins_id, "Completed")
			self.assertEqual(
				[
					row["question_id"]
					for row in practice_service.get_question_progress(
						"SQL Practice", status="Completed"
					)
				],
				[joins_id],
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_sessions"
				).fetchone()[0],
				0,
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_attempts"
				).fetchone()[0],
				0,
			)

	def test_invalid_status_and_unavailable_question_do_not_write(self):
		self.apply_progress_migration()
		with patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		):
			arrays_id = self.questions["Arrays"]
			for invalid_status in ("Done", "completed", "", None, 123):
				with self.subTest(status=invalid_status):
					with self.assertRaises(ValueError):
						practice_service.set_question_progress(
							arrays_id, invalid_status
						)
			with self.assertRaises(ValueError):
				practice_service.set_question_progress("missing-question", "Completed")
			self.connection.execute(
				"UPDATE practice_questions SET is_active = FALSE WHERE question_id = ?",
				(arrays_id,),
			)
			self.connection.commit()
			with self.assertRaises(ValueError):
				practice_service.set_question_progress(arrays_id, "In Progress")
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_progress"
				).fetchone()[0],
				0,
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_sessions"
				).fetchone()[0],
				2,
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_attempts"
				).fetchone()[0],
				0,
			)

	def test_explicit_progress_overrides_legacy_attempt_without_modifying_it(self):
		self.apply_progress_migration()
		arrays_id = self.questions["Arrays"]
		self.connection.execute(
			"""
			INSERT INTO practice_question_attempts (
				attempt_id, session_id, question_id, attempt_number,
				submitted_answer, is_correct, attempt_status
			) VALUES (?, ?, ?, ?, ?, NULL, 'Submitted')
			""",
			("legacy-code-001", 301, arrays_id, 1, "def old_solution(): pass"),
		)
		self.connection.commit()
		with patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		):
			self.assertEqual(
				practice_service.get_question_progress(
					"DSA Practice", topic="Arrays"
				)[0]["progress_status"],
				"In Progress",
			)
			practice_service.set_question_progress(arrays_id, "Completed")
			self.assertEqual(
				practice_service.get_question_progress(
					"DSA Practice", topic="Arrays"
				)[0]["progress_status"],
				"Completed",
			)
			practice_service.set_question_progress(arrays_id, "Not Started")
			self.assertEqual(
				practice_service.get_question_progress(
					"DSA Practice", topic="Arrays"
				)[0]["progress_status"],
				"Not Started",
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT attempt_status, submitted_answer "
					"FROM practice_question_attempts WHERE attempt_id = ?",
					("legacy-code-001",),
				).fetchone(),
				("Submitted", "def old_solution(): pass"),
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_sessions"
				).fetchone()[0],
				2,
			)

	def test_mcq_submission_and_session_behavior_is_unchanged(self):
		self.apply_progress_migration()
		with patch(
			"backend.practice_service.get_connection",
			return_value=self.adapter,
		):
			mcq = practice_service.get_question_list("Technical MCQs")[0]
			question = practice_service.get_question_details(
				mcq["question_id"], reveal_answers=True
			)
			correct_option = next(
				option for option in question["options"] if option["is_correct"]
			)
			session_id = practice_service.create_practice_session(
				"Technical MCQs", mcq["topic"]
			)
			answer = practice_service.submit_mcq_attempt(
				session_id, mcq["question_id"], correct_option["option_id"]
			)
			self.assertTrue(answer["is_correct"])

			practice_service.set_question_progress(
				self.questions["Arrays"], "In Progress"
			)
			practice_service.set_question_progress(
				self.questions["Joins"], "Completed"
			)

			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_sessions"
				).fetchone()[0],
				3,
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT session_id, status FROM practice_sessions "
					"WHERE session_id = ?",
					(session_id,),
				).fetchone(),
				(session_id, "Started"),
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_attempts"
				).fetchone()[0],
				1,
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT attempt_status, is_correct FROM practice_question_attempts"
				).fetchone(),
				("Submitted", 1),
			)
			self.assertEqual(
				self.connection.execute(
					"SELECT COUNT(*) FROM practice_question_progress"
				).fetchone()[0],
				2,
			)


if __name__ == "__main__":
	unittest.main()
