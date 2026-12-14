import copy
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mysql.connector import Error as MySQLError
from streamlit.testing.v1 import AppTest


TODAY = date(2026, 12, 12)


def dashboard_data():
    return {
        "today": TODAY,
        "summary": {
            "total_companies": 4,
            "upcoming_drives": 2,
            "pending_tasks": 1,
            "total_tasks": 3,
            "completed_tasks": 1,
            "preparation_progress": 33,
        },
        "task_status_counts": [
            {"status": "Completed", "task_count": 1},
            {"status": "In Progress", "task_count": 1},
            {"status": "Pending", "task_count": 1},
        ],
        "todays_tasks": [
            {
                "task_id": 8,
                "task_title": "Practice arrays",
                "topic": "DSA",
                "task_date": TODAY,
                "status": "Pending",
                "plan_name": "TCS preparation",
                "company_name": "TCS",
            }
        ],
        "upcoming_drives": [
            {
                "company_id": 2,
                "company_name": "Acme",
                "job_role": "Engineer",
                "package": "12 LPA",
                "drive_date": date(2026, 12, 14),
                "status": "Upcoming",
            }
        ],
        "upcoming_deadlines": [
            {
                "company_id": 2,
                "company_name": "Acme",
                "application_deadline": date(2026, 12, 15),
            }
        ],
        "recent_companies": [
            {
                "company_id": 2,
                "company_name": "Acme",
                "job_role": "Engineer",
                "package": "12 LPA",
                "drive_date": date(2026, 12, 14),
                "status": "Upcoming",
            }
        ],
        "recent_practice_activity": [
            {
                "session_id": 1,
                "session_type": "DSA",
                "topic": "Arrays",
                "session_date": TODAY,
                "status": "Completed",
                "score": 90.0,
            },
            {
                "session_id": 2,
                "session_type": "SQL",
                "topic": "Joins",
                "session_date": TODAY,
                "status": "Started",
                "score": None,
            },
        ],
    }


def empty_dashboard_data():
    return {
        "today": TODAY,
        "summary": {
            "total_companies": 0,
            "upcoming_drives": 0,
            "pending_tasks": 0,
            "total_tasks": 0,
            "completed_tasks": 0,
            "preparation_progress": 0,
        },
        "task_status_counts": [],
        "todays_tasks": [],
        "upcoming_drives": [],
        "upcoming_deadlines": [],
        "recent_companies": [],
        "recent_practice_activity": [],
    }


class DashboardPageTests(unittest.TestCase):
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
            app = AppTest.from_file(self.app_path).run()
            return app.switch_page("pages/dashboard.py").run()

    def test_dashboard_renders_database_sections_and_summary_metrics(self):
        with patch(
            "backend.dashboard_service.get_dashboard_data",
            return_value=dashboard_data(),
        ):
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        metrics = {metric.label: str(metric.value) for metric in page.metric}
        self.assertEqual(metrics["Total Companies"], "4")
        self.assertEqual(metrics["Upcoming Drives"], "2")
        self.assertEqual(metrics["Pending Tasks"], "1")
        self.assertEqual(metrics["Preparation Progress"], "33%")
        self.assertEqual(len(page.get("plotly_chart")), 1)
        self.assertTrue(any(button.key == "complete_task_8" for button in page.button))

    def test_empty_database_shows_friendly_empty_states(self):
        with patch(
            "backend.dashboard_service.get_dashboard_data",
            return_value=empty_dashboard_data(),
        ):
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(any("No study tasks are scheduled" in item.value for item in page.info))
        self.assertTrue(any("No upcoming placement drives" in item.value for item in page.info))
        self.assertTrue(any("No upcoming application deadlines" in item.value for item in page.info))
        self.assertTrue(any("No companies have been added" in item.value for item in page.info))
        self.assertTrue(any("No practice activity" in item.value for item in page.info))
        self.assertTrue(any("No study tasks have been scheduled yet" in item.value for item in page.info))
        self.assertEqual(len(page.get("plotly_chart")), 0)

    def test_task_status_action_updates_and_refreshes_dashboard_data(self):
        original_data = dashboard_data()
        refreshed_data = copy.deepcopy(original_data)
        refreshed_data["summary"]["pending_tasks"] = 0
        refreshed_data["summary"]["completed_tasks"] = 2
        refreshed_data["summary"]["preparation_progress"] = 67
        refreshed_data["todays_tasks"][0]["status"] = "Completed"
        class Connection:
            def close(self):
                pass

        with patch(
            "database.mysql_connection.get_connection",
            return_value=Connection(),
        ), patch(
            "backend.dashboard_service.get_dashboard_data",
            side_effect=[original_data, original_data, refreshed_data],
        ) as load_dashboard, patch(
            "backend.dashboard_service.update_task_status"
        ) as update_status:
            page = AppTest.from_file(self.app_path).run()
            page = page.switch_page("pages/dashboard.py").run()
            complete_button = next(
                button
                for button in page.button
                if button.key == "complete_task_8"
            )
            complete_button.click()
            page.run()

        update_status.assert_called_once_with(8, "Completed")
        self.assertEqual(load_dashboard.call_count, 3)
        metrics = {metric.label: str(metric.value) for metric in page.metric}
        self.assertEqual(metrics["Pending Tasks"], "0")
        self.assertEqual(metrics["Preparation Progress"], "67%")

    def test_database_failure_shows_safe_error(self):
        with patch(
            "backend.dashboard_service.get_dashboard_data",
            side_effect=MySQLError("sensitive connection detail"),
        ):
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any("Dashboard data could not be loaded" in item.value for item in page.error)
        )
        self.assertFalse(
            any("sensitive connection detail" in item.value for item in page.error)
        )


if __name__ == "__main__":
    unittest.main()
