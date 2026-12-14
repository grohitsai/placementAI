import calendar
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mysql.connector import Error as MySQLError
from streamlit.testing.v1 import AppTest


TODAY = date.today()


def calendar_event(source="manual", source_record_id=1, **overrides):
    event = {
        "event_key": f"{source}:{source_record_id}",
        "source": source,
        "source_label": "Manual" if source == "manual" else "Company",
        "source_record_id": source_record_id,
        "event_id": source_record_id if source == "manual" else None,
        "title": "Mock interview" if source == "manual" else "Acme Placement Drive",
        "event_type": "Interview" if source == "manual" else "Placement Drive",
        "event_date": TODAY,
        "description": "Prepare project notes",
        "company_id": 1,
        "company_name": "Acme",
        "editable": source == "manual",
    }
    event.update(overrides)
    return event


class CalendarPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_path = str(Path(__file__).resolve().parents[1] / "app.py")

    def run_page(self, selected_date=None):
        class Connection:
            def close(self):
                pass

        with patch(
            "database.mysql_connection.get_connection",
            return_value=Connection(),
        ):
            app = AppTest.from_file(self.app_path).run(timeout=10)
            page = app.switch_page("pages/calendar.py").run(timeout=10)
            if selected_date is not None:
                page.session_state["calendar_selected_date"] = selected_date
                page.run(timeout=10)
            return page

    def patch_calendar_data(self, events=None, upcoming=None):
        return (
            patch(
                "backend.calendar_service.get_calendar_events",
                return_value=list(events or []),
            ),
            patch(
                "backend.calendar_service.get_upcoming_events",
                return_value=list(upcoming if upcoming is not None else (events or [])),
            ),
            patch(
                "backend.calendar_service.get_company_options",
                return_value=[{"company_id": 1, "company_name": "Acme"}],
            ),
        )

    def test_calendar_renders_empty_state_navigation_and_views(self):
        patches = self.patch_calendar_data()
        with patches[0], patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertEqual(page.title[0].value, "Calendar")
        self.assertTrue(any("No events are scheduled" in item.value for item in page.info))
        self.assertTrue(any("No upcoming events" in item.value for item in page.info))
        self.assertEqual(
            {option for option in page.radio[0].options},
            {"Month", "Week", "Day"},
        )
        self.assertEqual(page.radio[0].value, "Month")
        self.assertTrue(any(button.key == "calendar_previous" for button in page.button))
        self.assertTrue(any(button.key == "calendar_next" for button in page.button))
        self.assertTrue(any(button.label == "Previous Month" for button in page.button))
        self.assertTrue(any(button.label == "Next Month" for button in page.button))

    def test_month_navigation_changes_the_displayed_month(self):
        patches = self.patch_calendar_data()
        with patches[0], patches[1], patches[2]:
            page = self.run_page()
            initial_heading = page.subheader[0].value
            page.button(key="calendar_previous").click()
            page.run()

        self.assertNotEqual(page.subheader[0].value, initial_heading)

    def test_month_grid_aligns_sunday_through_saturday_and_positions_events(self):
        event = calendar_event(
            event_date=TODAY,
            title="Mock interview",
        )
        with patch(
            "backend.calendar_service.get_calendar_events",
            return_value=[event],
        ) as get_events, patch(
            "backend.calendar_service.get_upcoming_events",
            return_value=[event],
        ), patch(
            "backend.calendar_service.get_company_options",
            return_value=[],
        ):
            page = self.run_page()

        start_date, end_date = get_events.call_args.args
        expected_weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(
            TODAY.year,
            TODAY.month,
        )
        self.assertEqual(start_date, expected_weeks[0][0])
        self.assertEqual(end_date, expected_weeks[-1][-1])
        self.assertEqual(start_date.weekday(), 6)
        self.assertEqual(end_date.weekday(), 5)
        event_markup = "\n".join(
            item.value
            for item in page.markdown
            if "calendar-event--personal" in item.value
        )
        self.assertIn(f'data-event-date="{TODAY.isoformat()}"', event_markup)
        self.assertIn("Mock interview", event_markup)

    def test_leap_february_renders_february_29_and_full_sunday_aligned_weeks(self):
        selected_date = date(2024, 2, 15)
        with patch(
            "backend.calendar_service.get_calendar_events",
            return_value=[],
        ) as get_events, patch(
            "backend.calendar_service.get_upcoming_events",
            return_value=[],
        ), patch(
            "backend.calendar_service.get_company_options",
            return_value=[],
        ):
            page = self.run_page(selected_date)

        start_date, end_date = get_events.call_args.args
        self.assertEqual(start_date, date(2024, 1, 28))
        self.assertEqual(end_date, date(2024, 3, 2))
        self.assertTrue(
            any(
                'data-calendar-date="2024-02-29"' in item.value
                for item in page.markdown
            )
        )

    def test_generated_events_are_visible_but_have_no_edit_or_delete_actions(self):
        event = calendar_event(
            source="company_drive",
            source_record_id=1,
            editable=False,
            event_id=None,
            title="Acme Placement Drive",
            event_type="Placement Drive",
        )
        patches = self.patch_calendar_data([event])
        with patches[0], patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any(
                "calendar-event--company" in item.value
                and "Acme Placement Drive" in item.value
                for item in page.markdown
            )
        )
        self.assertFalse(any(button.label == "Edit event" for button in page.button))
        self.assertFalse(any(button.label == "Delete event" for button in page.button))
        self.assertTrue(
            any("<td>Company</td>" in item.value for item in page.markdown)
        )

    def test_manual_event_exposes_edit_and_confirmed_delete_controls(self):
        event = calendar_event()
        patches = self.patch_calendar_data([event])
        with patches[0], patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(any(button.key == "edit_event_1" for button in page.button))
        self.assertTrue(any(button.key == "delete_event_1" for button in page.button))

    def test_database_failure_shows_friendly_error(self):
        patches = self.patch_calendar_data()
        with patch(
            "backend.calendar_service.get_calendar_events",
            side_effect=MySQLError("sensitive connection detail"),
        ), patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any("Calendar data could not be loaded" in item.value for item in page.error)
        )
        self.assertFalse(
            any("sensitive connection detail" in item.value for item in page.error)
        )


if __name__ == "__main__":
    unittest.main()