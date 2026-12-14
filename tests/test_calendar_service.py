import sqlite3
import unittest
from datetime import date
from unittest.mock import patch

from backend import calendar_service


TODAY = date(2026, 12, 14)


class SQLiteCursorAdapter:
    def __init__(self, cursor):
        self.cursor = cursor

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
        query = query.replace("%s", "?").replace(" FOR UPDATE", "")
        self.cursor.execute(query, parameters)

    def _row_to_dict(self, row):
        if row is None:
            return None
        values = dict(zip((column[0] for column in self.cursor.description), row))
        for key in ("event_date", "drive_date", "application_deadline", "task_date"):
            if values.get(key):
                values[key] = date.fromisoformat(values[key])
        return values

    def fetchone(self):
        return self._row_to_dict(self.cursor.fetchone())

    def fetchall(self):
        return [self._row_to_dict(row) for row in self.cursor.fetchall()]

    def close(self):
        self.cursor.close()


class SQLiteConnectionAdapter:
    def __init__(self, connection):
        self.connection = connection

    def cursor(self, dictionary=False):
        if dictionary:
            return SQLiteCursorAdapter(self.connection.cursor())
        return SQLiteCursorAdapter(self.connection.cursor())

    def start_transaction(self):
        self.connection.execute("BEGIN")

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        pass


def create_calendar_database():
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE companies (
            company_id INTEGER PRIMARY KEY,
            company_name TEXT NOT NULL,
            job_role TEXT,
            status TEXT,
            drive_date DATE,
            application_deadline DATE
        );
        CREATE TABLE study_plans (
            plan_id INTEGER PRIMARY KEY,
            company_id INTEGER,
            plan_name TEXT NOT NULL
        );
        CREATE TABLE study_tasks (
            task_id INTEGER PRIMARY KEY,
            plan_id INTEGER NOT NULL,
            task_title TEXT NOT NULL,
            topic TEXT,
            status TEXT,
            task_date DATE
        );
        CREATE TABLE calendar_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER,
            event_title TEXT NOT NULL,
            event_type TEXT,
            event_date DATE NOT NULL,
            description TEXT,
            FOREIGN KEY (company_id) REFERENCES companies(company_id)
        );
        INSERT INTO companies VALUES
            (1, 'Acme', 'Engineer', 'Upcoming', '2026-12-16', '2026-12-18'),
            (2, 'Other Co', NULL, 'Applied', NULL, NULL);
        INSERT INTO study_plans VALUES (10, 1, 'Acme Preparation');
        INSERT INTO study_tasks VALUES
            (20, 10, 'Review graphs', 'DSA', 'Pending', '2026-12-17');
        INSERT INTO calendar_events (
            event_id, company_id, event_title, event_type, event_date, description
        ) VALUES
            (30, 2, 'Mock interview', 'Interview', '2026-12-15', 'Practice answers');
        """
    )
    connection.commit()
    return connection


class CalendarServiceTests(unittest.TestCase):
    def setUp(self):
        self.database = create_calendar_database()
        self.connection_patch = patch(
            "backend.calendar_service.get_connection",
            side_effect=lambda: SQLiteConnectionAdapter(self.database),
        )
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.database.close)

    def test_calendar_events_include_all_sources_and_stable_source_keys(self):
        events = calendar_service.get_calendar_events()

        self.assertEqual(
            {(event["source"], event["source_record_id"]) for event in events},
            {
                ("manual", 30),
                ("company_drive", 1),
                ("application_deadline", 1),
                ("study_task", 20),
            },
        )
        self.assertEqual(len({event["event_key"] for event in events}), 4)
        self.assertEqual(
            {event["source"]: event["editable"] for event in events},
            {
                "manual": True,
                "company_drive": False,
                "application_deadline": False,
                "study_task": False,
            },
        )

    def test_deduplication_uses_source_and_record_id_not_title_or_date(self):
        manual = {
            "source": "manual",
            "source_record_id": 1,
            "title": "Same title",
            "event_date": TODAY,
        }
        company = {
            "source": "company_drive",
            "source_record_id": 1,
            "title": "Same title",
            "event_date": TODAY,
        }
        duplicate_manual = dict(manual)

        events = calendar_service._deduplicate_events(
            [manual, company, duplicate_manual]
        )

        self.assertEqual(events, [manual, company])

    def test_calendar_events_accept_date_range(self):
        events = calendar_service.get_calendar_events(
            start_date=date(2026, 12, 16),
            end_date=date(2026, 12, 17),
        )

        self.assertEqual(
            {(event["source"], event["event_date"]) for event in events},
            {
                ("company_drive", date(2026, 12, 16)),
                ("study_task", date(2026, 12, 17)),
            },
        )

    def test_upcoming_events_are_sorted_and_limited(self):
        events = calendar_service.get_upcoming_events(today=TODAY, limit=2)

        self.assertEqual(len(events), 2)
        self.assertEqual(
            [event["event_date"] for event in events],
            [date(2026, 12, 15), date(2026, 12, 16)],
        )

    def test_company_options_are_sorted(self):
        self.assertEqual(
            calendar_service.get_company_options(),
            [
                {"company_id": 1, "company_name": "Acme"},
                {"company_id": 2, "company_name": "Other Co"},
            ],
        )

    def test_add_update_and_delete_manual_event(self):
        event_id = calendar_service.add_calendar_event(
            "Technical interview",
            "Interview",
            date(2026, 12, 20),
            company_id=1,
            description="Review project notes",
        )
        self.assertGreater(event_id, 30)

        calendar_service.update_calendar_event(
            event_id,
            "Final interview",
            "Interview",
            date(2026, 12, 21),
            company_id=None,
            description="Updated details",
        )
        updated = self.database.execute(
            "SELECT event_title, event_date, company_id, description "
            "FROM calendar_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        self.assertEqual(
            updated,
            ("Final interview", "2026-12-21", None, "Updated details"),
        )

        calendar_service.delete_calendar_event(event_id)
        self.assertIsNone(
            self.database.execute(
                "SELECT event_id FROM calendar_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        )

    def test_missing_manual_event_cannot_be_updated_or_deleted(self):
        with self.assertRaises(calendar_service.CalendarEventNotFoundError):
            calendar_service.update_calendar_event(
                999,
                "Missing",
                "Other",
                TODAY,
            )
        with self.assertRaises(calendar_service.CalendarEventNotFoundError):
            calendar_service.delete_calendar_event(999)

    def test_event_validation_rejects_empty_title_and_invalid_range(self):
        with self.assertRaises(ValueError):
            calendar_service.add_calendar_event("  ", "Other", TODAY)
        with self.assertRaises(ValueError):
            calendar_service.get_calendar_events(
                start_date=date(2026, 12, 18),
                end_date=date(2026, 12, 17),
            )


if __name__ == "__main__":
    unittest.main()