import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


EMPTY_DASHBOARD_DATA = {
    "today": date(2026, 12, 18),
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


class AppNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project_root = Path(__file__).resolve().parents[1]
        cls.app_path = str(cls.project_root / "app.py")

    def test_root_opens_dashboard_and_sidebar_lists_only_existing_pages(self):
        with patch(
            "backend.dashboard_service.get_dashboard_data",
            return_value=EMPTY_DASHBOARD_DATA,
        ):
            page = AppTest.from_file(self.app_path).run(timeout=10)

        self.assertEqual(len(page.exception), 0)
        self.assertEqual([title.value for title in page.title], ["PlacementAI Dashboard"])

        registered_pages = list(page._registered_pages.values())
        self.assertEqual(
            [entry["page_name"] for entry in registered_pages],
            [
                "Dashboard",
                "Companies",
                "Calendar",
                "Study Planner",
                "Practice",
                "AI Assistant",
            ],
        )
        self.assertNotIn("app", {entry["page_name"] for entry in registered_pages})

        dashboard_page = registered_pages[0]
        self.assertEqual(dashboard_page["url_pathname"], "")
        self.assertEqual(
            Path(dashboard_page["script_path"]).resolve(),
            (self.project_root / "pages" / "dashboard.py").resolve(),
        )
        for entry in registered_pages:
            self.assertTrue(Path(entry["script_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
