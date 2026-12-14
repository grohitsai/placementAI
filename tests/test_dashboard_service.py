import sqlite3
import unittest
from datetime import date, datetime
from unittest.mock import patch

from backend import dashboard_service


TODAY = date(2026, 12, 12)


class SQLiteCursorAdapter:
    def __init__(self, cursor):
        self.cursor = cursor
        self.closed = False

    def execute(self, query, params=()):
        parameters = tuple(
            value.isoformat() if isinstance(value, date) else value
            for value in params
        )
        self.cursor.execute(query.replace("%s", "?"), parameters)

    def _row_to_dict(self, row):
        if row is None:
            return None
        values = dict(zip((column[0] for column in self.cursor.description), row))
        for key in ("drive_date", "application_deadline", "task_date"):
            if values.get(key):
                values[key] = date.fromisoformat(values[key])
        if values.get("session_date"):
            values["session_date"] = datetime.fromisoformat(values["session_date"])
        return values

    def fetchone(self):
        return self._row_to_dict(self.cursor.fetchone())

    def fetchall(self):
        return [self._row_to_dict(row) for row in self.cursor.fetchall()]

    def close(self):
        self.cursor.close()
        self.closed = True


class SQLiteConnectionAdapter:
    def __init__(self, connection):
        self.connection = connection
        self.closed = False
        self.db_cursor = None

    def cursor(self, dictionary=False):
        if not dictionary:
            raise AssertionError("dashboard reads should use dictionary rows")
        self.db_cursor = SQLiteCursorAdapter(self.connection.cursor())
        return self.db_cursor

    def close(self):
        self.connection.close()
        self.closed = True


def create_dashboard_database():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """
        CREATE TABLE companies (
            company_id INTEGER PRIMARY KEY,
            company_name TEXT NOT NULL,
            job_role TEXT,
            package TEXT,
            drive_date DATE,
            application_deadline DATE,
            status TEXT,
            created_at TIMESTAMP
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE study_plans (
            plan_id INTEGER PRIMARY KEY,
            company_id INTEGER,
            plan_name TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE study_tasks (
            task_id INTEGER PRIMARY KEY,
            plan_id INTEGER NOT NULL,
            task_title TEXT NOT NULL,
            topic TEXT,
            task_date DATE,
            status TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE practice_sessions (
            session_id INTEGER PRIMARY KEY,
            company_id INTEGER,
            session_type TEXT,
            topic TEXT,
            started_at TIMESTAMP,
            completed_at TIMESTAMP,
            status TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE practice_results (
            result_id INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL,
            score REAL,
            created_at TIMESTAMP
        )
        """
    )

    companies = [
        (1, "Acme", "Engineer", "12 LPA", "2026-12-14", "2026-12-16", "Upcoming", "2026-12-01"),
        (2, "Past Drive Co", "Analyst", None, "2026-12-11", "2026-12-11", "Upcoming", "2026-12-08"),
        (3, "Completed Co", "Developer", "10 LPA", "2026-12-20", "2026-12-20", "Completed", "2026-12-09"),
        (4, "Today Co", "Associate", "8 LPA", "2026-12-12", "2026-12-12", "Applied", "2026-12-10"),
        (5, "Recent Co", None, None, None, None, "Upcoming", "2026-12-11"),
        (6, "Newest Co", "Engineer", "15 LPA", None, None, "Upcoming", "2026-12-12"),
    ]
    connection.executemany(
        """
        INSERT INTO companies (
            company_id, company_name, job_role, package, drive_date,
            application_deadline, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        companies,
    )
    connection.executemany(
        "INSERT INTO study_plans (plan_id, company_id, plan_name) VALUES (?, ?, ?)",
        [
            (1, 1, "Acme Preparation"),
            (2, 4, "Today Preparation"),
            (3, 1, "Interview Preparation"),
        ],
    )
    connection.executemany(
        """
        INSERT INTO study_tasks (
            task_id, plan_id, task_title, topic, task_date, status
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (1, 1, "Review arrays", "DSA", "2026-12-12", "Completed"),
            (2, 1, "Practice SQL", "SQL", "2026-12-12", "Pending"),
            (3, 2, "Study graphs", "DSA", "2026-12-13", "In Progress"),
            (4, 3, "Review interview notes", "Interview", "2026-12-12", "Scheduled"),
        ],
    )
    connection.executemany(
        """
        INSERT INTO practice_sessions (
            session_id, company_id, session_type, topic, started_at, completed_at, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (1, 1, "DSA", "Arrays", "2026-12-10 10:00:00", "2026-12-10 11:00:00", "Completed"),
            (2, None, "SQL", "Joins", "2026-12-12 09:00:00", None, "Started"),
        ],
    )
    connection.executemany(
        """
        INSERT INTO practice_results (result_id, session_id, score, created_at)
        VALUES (?, ?, ?, ?)
        """,
        [
            (1, 1, 75.0, "2026-12-10 10:30:00"),
            (2, 1, 90.0, "2026-12-10 11:30:00"),
        ],
    )
    connection.commit()
    return connection


class DashboardQueryTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SQLiteConnectionAdapter(create_dashboard_database())
        self.connection_patch = patch(
            "backend.dashboard_service.get_connection",
            return_value=self.adapter,
        )
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)

    def get_data(self):
        return dashboard_service.get_dashboard_data(TODAY)

    def test_summary_and_dynamic_status_progress_are_calculated_from_records(self):
        data = self.get_data()

        self.assertEqual(data["summary"]["total_companies"], 6)
        self.assertEqual(data["summary"]["upcoming_drives"], 2)
        self.assertEqual(data["summary"]["pending_tasks"], 1)
        self.assertEqual(data["summary"]["total_tasks"], 4)
        self.assertEqual(data["summary"]["completed_tasks"], 1)
        self.assertEqual(data["summary"]["preparation_progress"], 25)
        self.assertEqual(
            {row["status"]: row["task_count"] for row in data["task_status_counts"]},
            {"Completed": 1, "In Progress": 1, "Pending": 1, "Scheduled": 1},
        )

    def test_drives_and_deadlines_filter_expired_and_completed_drives_and_sort(self):
        data = self.get_data()

        self.assertEqual(
            [row["company_name"] for row in data["upcoming_drives"]],
            ["Today Co", "Acme"],
        )
        self.assertEqual(
            [row["company_name"] for row in data["upcoming_deadlines"]],
            ["Today Co", "Acme", "Completed Co"],
        )
        self.assertTrue(
            all(row["application_deadline"] >= TODAY for row in data["upcoming_deadlines"])
        )

    def test_today_tasks_include_plan_and_company_and_use_today_parameter(self):
        data = self.get_data()

        self.assertEqual(
            [row["task_title"] for row in data["todays_tasks"]],
            ["Review arrays", "Practice SQL", "Review interview notes"],
        )
        self.assertEqual(data["todays_tasks"][0]["plan_name"], "Acme Preparation")
        self.assertEqual(data["todays_tasks"][0]["company_name"], "Acme")
        self.assertEqual(data["todays_tasks"][2]["company_name"], "Acme")
        self.assertTrue(self.adapter.closed)
        self.assertTrue(self.adapter.db_cursor.closed)

    def test_recent_companies_and_practice_scores_include_missing_results(self):
        data = self.get_data()

        self.assertEqual(
            [row["company_name"] for row in data["recent_companies"]],
            ["Newest Co", "Recent Co", "Today Co", "Completed Co", "Past Drive Co"],
        )
        self.assertEqual(
            [row["session_type"] for row in data["recent_practice_activity"]],
            ["SQL", "DSA"],
        )
        self.assertIsNone(data["recent_practice_activity"][0]["score"])
        self.assertEqual(float(data["recent_practice_activity"][1]["score"]), 90.0)

    def test_recommendations_use_database_results_and_date_window(self):
        data = self.get_data()

        recommendations = dashboard_service.build_recommendations(data)

        self.assertTrue(any("Today Co's placement drive is today" in item for item in recommendations))
        self.assertTrue(any("Today Co's application deadline is today" in item for item in recommendations))
        self.assertFalse(any("pending study tasks" in item for item in recommendations))

    def test_empty_database_returns_zero_summary_and_safe_empty_sections(self):
        for table_name in (
            "practice_results",
            "practice_sessions",
            "study_tasks",
            "study_plans",
            "companies",
        ):
            self.adapter.connection.execute(f"DELETE FROM {table_name}")
        self.adapter.connection.commit()

        data = self.get_data()

        self.assertEqual(data["summary"]["total_companies"], 0)
        self.assertEqual(data["summary"]["upcoming_drives"], 0)
        self.assertEqual(data["summary"]["pending_tasks"], 0)
        self.assertEqual(data["summary"]["total_tasks"], 0)
        self.assertEqual(data["summary"]["preparation_progress"], 0)
        self.assertEqual(data["task_status_counts"], [])
        self.assertEqual(data["todays_tasks"], [])
        self.assertEqual(data["upcoming_drives"], [])
        self.assertEqual(data["upcoming_deadlines"], [])
        self.assertEqual(data["recent_companies"], [])
        self.assertEqual(data["recent_practice_activity"], [])
        self.assertIn(
            "No study tasks have been scheduled yet.",
            dashboard_service.build_recommendations(data),
        )


class TaskStatusUpdateTests(unittest.TestCase):
    class Cursor:
        def __init__(self, task_exists=True, fail_update=False):
            self.task_exists = task_exists
            self.fail_update = fail_update
            self.statements = []
            self.closed = False

        def execute(self, query, params):
            self.statements.append((query, params))
            if self.fail_update and query.startswith("UPDATE"):
                raise RuntimeError("simulated update failure")

        def fetchone(self):
            return {"task_id": 8} if self.task_exists else None

        def close(self):
            self.closed = True

    class Connection:
        def __init__(self, task_exists=True, fail_update=False):
            self.db_cursor = TaskStatusUpdateTests.Cursor(task_exists, fail_update)
            self.started = False
            self.committed = False
            self.rolled_back = False
            self.closed = False

        def start_transaction(self):
            self.started = True

        def cursor(self):
            return self.db_cursor

        def commit(self):
            self.committed = True

        def rollback(self):
            self.rolled_back = True

        def close(self):
            self.closed = True

    def test_updates_status_with_parameterized_sql_and_commits(self):
        connection = self.Connection()
        with patch(
            "backend.dashboard_service.get_connection",
            return_value=connection,
        ):
            dashboard_service.update_task_status(8, "Completed")

        self.assertEqual(
            connection.db_cursor.statements[1],
            ("UPDATE study_tasks SET status = %s WHERE task_id = %s", ("Completed", 8)),
        )
        self.assertTrue(connection.started)
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)
        self.assertTrue(connection.closed)

    def test_rejects_unsupported_status_before_connecting(self):
        with patch("backend.dashboard_service.get_connection") as get_connection:
            with self.assertRaises(ValueError):
                dashboard_service.update_task_status(8, "In Progress")
        get_connection.assert_not_called()

    def test_missing_task_rolls_back(self):
        connection = self.Connection(task_exists=False)
        with patch(
            "backend.dashboard_service.get_connection",
            return_value=connection,
        ):
            with self.assertRaises(dashboard_service.TaskNotFoundError):
                dashboard_service.update_task_status(99, "Pending")
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)

    def test_update_failure_rolls_back(self):
        connection = self.Connection(fail_update=True)
        with patch(
            "backend.dashboard_service.get_connection",
            return_value=connection,
        ):
            with self.assertRaises(RuntimeError):
                dashboard_service.update_task_status(8, "Pending")
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)


if __name__ == "__main__":
    unittest.main()
