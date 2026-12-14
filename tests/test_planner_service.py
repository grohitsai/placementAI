import sqlite3
import unittest
from datetime import date
from unittest.mock import patch

from backend import calendar_service, dashboard_service, planner_service


TODAY = date(2026, 12, 14)


class SQLiteCursorAdapter:
    def __init__(self, cursor):
        self.cursor = cursor
        self.closed = False

    @property
    def lastrowid(self):
        return self.cursor.lastrowid

    @property
    def rowcount(self):
        return self.cursor.rowcount

    def execute(self, query, parameters=()):
        parameters = tuple(
            value.isoformat() if isinstance(value, date) else value
            for value in parameters
        )
        query = query.replace("%s", "?").replace("FOR UPDATE", "")
        self.cursor.execute(query, parameters)

    def _row_to_dict(self, row):
        if row is None:
            return None
        values = dict(zip((column[0] for column in self.cursor.description), row))
        for key in ("start_date", "end_date", "task_date", "drive_date", "application_deadline"):
            if values.get(key):
                values[key] = date.fromisoformat(values[key])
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
        self.db_cursor = SQLiteCursorAdapter(self.connection.cursor())
        return self.db_cursor

    def start_transaction(self):
        self.connection.execute("BEGIN")

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.closed = True


def create_planner_database():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE companies (
            company_id INTEGER PRIMARY KEY,
            company_name TEXT NOT NULL,
            job_role TEXT,
            package TEXT,
            drive_date DATE,
            application_deadline DATE,
            eligibility TEXT,
            selection_process TEXT,
            status TEXT,
            created_at TIMESTAMP
        );
        CREATE TABLE study_plans (
            plan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER,
            plan_name TEXT NOT NULL,
            plan_type TEXT,
            start_date DATE,
            end_date DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (company_id) REFERENCES companies(company_id)
                ON DELETE CASCADE
        );
        CREATE TABLE study_tasks (
            task_id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL,
            task_title TEXT NOT NULL,
            topic TEXT,
            task_date DATE,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (plan_id) REFERENCES study_plans(plan_id)
                ON DELETE CASCADE
        );
        CREATE TABLE calendar_events (
            event_id INTEGER PRIMARY KEY,
            company_id INTEGER,
            event_title TEXT NOT NULL,
            event_type TEXT,
            event_date DATE NOT NULL,
            description TEXT,
            created_at TIMESTAMP
        );
        CREATE TABLE practice_sessions (
            session_id INTEGER PRIMARY KEY,
            company_id INTEGER,
            session_type TEXT,
            topic TEXT,
            started_at TIMESTAMP,
            completed_at TIMESTAMP,
            status TEXT
        );
        CREATE TABLE practice_results (
            result_id INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL,
            score REAL,
            created_at TIMESTAMP
        );
        INSERT INTO companies (
            company_id, company_name, status, created_at
        ) VALUES (1, 'Acme', 'Upcoming', '2026-01-01');
        """
    )
    connection.commit()
    return connection


class PlannerServiceTests(unittest.TestCase):
    def setUp(self):
        self.database = create_planner_database()
        self.connection_patch = patch(
            "backend.planner_service.get_connection",
            side_effect=lambda: SQLiteConnectionAdapter(self.database),
        )
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.database.close)

    def test_create_general_and_company_specific_plans(self):
        general_id = planner_service.create_study_plan(
            "General DSA",
            "General",
            start_date=date(2026, 12, 1),
            end_date=date(2027, 1, 31),
        )
        company_id = planner_service.create_study_plan(
            "Acme preparation",
            "Company-specific",
            company_id=1,
        )

        plans = planner_service.get_study_plans()
        self.assertEqual([plan["plan_id"] for plan in plans], [general_id, company_id])
        self.assertIsNone(plans[0]["company_id"])
        self.assertEqual(plans[0]["plan_type"], "General")
        self.assertEqual(plans[1]["company_name"], "Acme")
        self.assertEqual(plans[1]["plan_type"], "Company-specific")

    def test_plan_validation_rejects_blank_invalid_dates_and_wrong_company_link(self):
        invalid_values = (
            (" ", "General", None, None, None),
            ("Plan", "Other", None, None, None),
            ("Plan", "Company-specific", None, None, None),
            ("Plan", "General", 1, None, None),
            ("Plan", "General", None, date(2026, 12, 20), date(2026, 12, 19)),
        )
        with patch("backend.planner_service.get_connection") as get_connection:
            for values in invalid_values:
                with self.subTest(values=values), self.assertRaises(ValueError):
                    planner_service.create_study_plan(*values)
        get_connection.assert_not_called()

    def test_missing_company_is_rejected(self):
        with self.assertRaises(planner_service.CompanyNotFoundError):
            planner_service.create_study_plan(
                "Missing company plan",
                "Company-specific",
                company_id=999,
            )
        self.assertEqual(self.database.execute("SELECT COUNT(*) FROM study_plans").fetchone()[0], 0)

    def test_update_plan_and_get_company_options(self):
        plan_id = planner_service.create_study_plan("Old name", "General")
        planner_service.update_study_plan(
            plan_id,
            "New name",
            "Company-specific",
            company_id=1,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )

        plan = planner_service.get_study_plans()[0]
        self.assertEqual(plan["plan_name"], "New name")
        self.assertEqual(plan["company_name"], "Acme")
        self.assertEqual(
            planner_service.get_company_options(),
            [{"company_id": 1, "company_name": "Acme"}],
        )

    def test_add_update_status_and_delete_tasks(self):
        plan_id = planner_service.create_study_plan(
            "Bounded plan",
            "General",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )
        task_id = planner_service.create_study_task(
            plan_id,
            "Review graphs",
            "DSA",
            TODAY,
        )
        planner_service.update_study_task(task_id, "Review trees", "DSA", date(2026, 12, 20))
        planner_service.update_study_task_status(task_id, "Completed")

        tasks = planner_service.get_plan_tasks(plan_id)
        self.assertEqual(tasks[0]["task_title"], "Review trees")
        self.assertEqual(tasks[0]["topic"], "DSA")
        self.assertEqual(tasks[0]["task_date"], date(2026, 12, 20))
        self.assertEqual(tasks[0]["status"], "Completed")

        planner_service.delete_study_task(task_id)
        self.assertEqual(planner_service.get_plan_tasks(plan_id), [])

    def test_task_dates_must_be_inside_configured_plan_bounds(self):
        plan_id = planner_service.create_study_plan(
            "Bounded plan",
            "General",
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 20),
        )
        with self.assertRaises(ValueError):
            planner_service.create_study_task(
                plan_id,
                "Too early",
                None,
                date(2026, 12, 9),
            )
        with self.assertRaises(ValueError):
            planner_service.create_study_task(
                plan_id,
                "Too late",
                None,
                date(2026, 12, 21),
            )
        with self.assertRaises(ValueError):
            planner_service.create_study_task(plan_id, "No date", None, None)

    def test_plan_cannot_be_narrowed_around_existing_scheduled_tasks(self):
        plan_id = planner_service.create_study_plan(
            "Bounded plan",
            "General",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
        )
        planner_service.create_study_task(plan_id, "Scheduled", None, TODAY)

        with self.assertRaisesRegex(ValueError, "would exclude scheduled tasks"):
            planner_service.update_study_plan(
                plan_id,
                "Bounded plan",
                "General",
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 10),
            )

        self.assertEqual(
            self.database.execute(
                "SELECT end_date FROM study_plans WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()[0],
            "2026-12-31",
        )

    def test_task_status_rejects_unsupported_in_progress_value(self):
        with patch("backend.planner_service.get_connection") as get_connection:
            with self.assertRaises(ValueError):
                planner_service.update_study_task_status(1, "In Progress")
        get_connection.assert_not_called()

    def test_progress_percent_handles_tasks_and_zero_task_plans(self):
        plan_id = planner_service.create_study_plan("Progress", "General")
        empty_plan_id = planner_service.create_study_plan("Empty", "General")
        first_id = planner_service.create_study_task(plan_id, "One", None, TODAY)
        planner_service.create_study_task(plan_id, "Two", None, TODAY)
        planner_service.update_study_task_status(first_id, "Completed")

        self.assertEqual(
            planner_service.get_plan_progress(plan_id),
            {
                "total_tasks": 2,
                "completed_tasks": 1,
                "pending_tasks": 1,
                "progress_percent": 50,
            },
        )
        self.assertEqual(
            planner_service.get_plan_progress(empty_plan_id),
            {
                "total_tasks": 0,
                "completed_tasks": 0,
                "pending_tasks": 0,
                "progress_percent": 0,
            },
        )

    def test_plan_delete_cascades_to_tasks(self):
        plan_id = planner_service.create_study_plan("Delete me", "General")
        planner_service.create_study_task(plan_id, "Cascade task", None, TODAY)
        planner_service.delete_study_plan(plan_id)

        self.assertEqual(self.database.execute("SELECT COUNT(*) FROM study_plans").fetchone()[0], 0)
        self.assertEqual(self.database.execute("SELECT COUNT(*) FROM study_tasks").fetchone()[0], 0)

    def test_calendar_and_dashboard_read_task_changes_without_duplicate_events(self):
        plan_id = planner_service.create_study_plan("Integrated", "General")
        task_id = planner_service.create_study_task(plan_id, "Study SQL", "SQL", TODAY)
        with patch(
            "backend.calendar_service.get_connection",
            side_effect=lambda: SQLiteConnectionAdapter(self.database),
        ), patch(
            "backend.dashboard_service.get_connection",
            side_effect=lambda: SQLiteConnectionAdapter(self.database),
        ):
            calendar_events = calendar_service.get_calendar_events(TODAY, TODAY)
            self.assertEqual(
                [(event["source"], event["source_record_id"]) for event in calendar_events],
                [("study_task", task_id)],
            )
            self.assertEqual(
                dashboard_service.get_dashboard_data(TODAY)["summary"]["preparation_progress"],
                0,
            )
            planner_service.update_study_task_status(task_id, "Completed")
            self.assertEqual(
                dashboard_service.get_dashboard_data(TODAY)["summary"]["preparation_progress"],
                100,
            )
            planner_service.update_study_task(task_id, "Study SQL", "SQL", date(2026, 12, 15))
            self.assertEqual(calendar_service.get_calendar_events(TODAY, TODAY), [])
            self.assertEqual(
                len(calendar_service.get_calendar_events(date(2026, 12, 15), date(2026, 12, 15))),
                1,
            )
            planner_service.delete_study_task(task_id)
            self.assertEqual(
                calendar_service.get_calendar_events(date(2026, 12, 15), date(2026, 12, 15)),
                [],
            )
        self.assertEqual(
            self.database.execute("SELECT COUNT(*) FROM calendar_events").fetchone()[0],
            0,
        )

    def test_empty_plan_list_and_missing_records(self):
        self.assertEqual(planner_service.get_study_plans(), [])
        with self.assertRaises(planner_service.StudyPlanNotFoundError):
            planner_service.get_plan_tasks(999)
        with self.assertRaises(planner_service.StudyPlanNotFoundError):
            planner_service.get_plan_progress(999)
        with self.assertRaises(planner_service.StudyTaskNotFoundError):
            planner_service.update_study_task_status(999, "Completed")


if __name__ == "__main__":
    unittest.main()