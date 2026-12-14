import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


COMPANIES = [
    {
        "company_id": 3,
        "company_name": "Acme",
        "job_role": "Software Engineer",
        "package": "12 LPA",
        "drive_date": date(2026, 3, 20),
        "application_deadline": date(2026, 4, 2),
        "status": "Upcoming",
        "created_at": datetime(2026, 1, 1, 9, 0),
        "eligibility": "All branches",
        "selection_process": "Interview",
    },
    {
        "company_id": 1,
        "company_name": "Zeta",
        "job_role": "Analyst",
        "package": None,
        "drive_date": None,
        "application_deadline": date(2026, 3, 1),
        "status": "Active",
        "created_at": datetime(2026, 2, 1, 9, 0),
        "eligibility": None,
        "selection_process": None,
    },
    {
        "company_id": 2,
        "company_name": "Beta",
        "job_role": "Engineer",
        "package": "8 LPA",
        "drive_date": date(2026, 3, 10),
        "application_deadline": None,
        "status": "Upcoming",
        "created_at": datetime(2026, 3, 1, 9, 0),
        "eligibility": "Bachelors",
        "selection_process": "Test",
    },
]
COMPANY_BY_ID = {company["company_id"]: company for company in COMPANIES}


class CompanyDirectoryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page_path = str(
            Path(__file__).resolve().parents[1] / "pages" / "companies.py"
        )

    def run_page(self):
        page = AppTest.from_file(self.page_path)
        page.session_state["company_add_method"] = "Enter manually"
        return page.run(timeout=10)

    def render_company_names(self, page):
        company_names = {company["company_name"] for company in COMPANIES}
        return [
            item.value
            for item in page.subheader
            if item.value in company_names
        ]

    def find_widget(self, page, widget_type, label):
        return next(
            widget
            for widget in getattr(page, widget_type)
            if widget.label == label
        )

    def test_page_has_directory_before_add_company(self):
        with patch(
            "backend.company_service.get_companies",
            return_value=COMPANIES,
        ), patch(
            "backend.company_service.get_company",
            side_effect=COMPANY_BY_ID.get,
        ):
            page = self.run_page()

        section_headers = [
            item.value
            for item in page.subheader
            if item.value in ("Company Directory", "Add a Company")
        ]
        self.assertEqual(section_headers, ["Company Directory", "Add a Company"])
        self.assertEqual(len(page.exception), 0)

    def test_search_matches_company_name_and_job_role(self):
        with patch(
            "backend.company_service.get_companies",
            return_value=COMPANIES,
        ), patch(
            "backend.company_service.get_company",
            side_effect=COMPANY_BY_ID.get,
        ):
            page = self.run_page()
            page.text_input(key="company_directory_search").set_value("ENGINEER")
            page = page.run(timeout=10)

        self.assertEqual(self.render_company_names(page), ["Acme", "Beta"])

        with patch(
            "backend.company_service.get_companies",
            return_value=COMPANIES,
        ), patch(
            "backend.company_service.get_company",
            side_effect=COMPANY_BY_ID.get,
        ):
            page = self.run_page()
            page.text_input(key="company_directory_search").set_value("zEtA")
            page = page.run(timeout=10)

        self.assertEqual(self.render_company_names(page), ["Zeta"])

    def test_status_filter_and_requested_sort_orders(self):
        with patch(
            "backend.company_service.get_companies",
            return_value=COMPANIES,
        ), patch(
            "backend.company_service.get_company",
            side_effect=COMPANY_BY_ID.get,
        ):
            page = self.run_page()
            page.selectbox(key="company_directory_status").set_value("Upcoming")
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Acme", "Beta"])

            page.selectbox(key="company_directory_status").set_value("All statuses")
            page.selectbox(key="company_directory_sort").set_value(
                "Drive date (ascending)"
            )
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Beta", "Acme", "Zeta"])

            page.selectbox(key="company_directory_sort").set_value(
                "Drive date (descending)"
            )
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Acme", "Beta", "Zeta"])

            page.selectbox(key="company_directory_sort").set_value(
                "Application deadline (ascending)"
            )
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Zeta", "Acme", "Beta"])

            page.selectbox(key="company_directory_sort").set_value(
                "Application deadline (descending)"
            )
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Acme", "Zeta", "Beta"])

            page.selectbox(key="company_directory_sort").set_value("Recently added")
            page = page.run(timeout=10)
            self.assertEqual(self.render_company_names(page), ["Beta", "Zeta", "Acme"])

    def test_edit_action_opens_prefilled_form_and_updates_selected_company(self):
        with patch(
            "backend.company_service.get_companies",
            return_value=COMPANIES,
        ), patch(
            "backend.company_service.get_company",
            side_effect=COMPANY_BY_ID.get,
        ) as get_company, patch(
            "backend.company_service.update_company"
        ) as update_company:
            page = self.run_page()
            page.button(key="open_edit_company_3").click()
            page = page.run(timeout=10)

            self.assertEqual(
                page.text_input(key="edit_company_name_3").value,
                "Acme",
            )
            self.assertEqual(
                page.text_input(key="edit_job_role_3").value,
                "Software Engineer",
            )
            self.assertEqual(
                page.text_input(key="edit_package_3").value,
                "12 LPA",
            )
            page.text_input(key="edit_company_name_3").set_value("Acme Updated")
            next(
                button for button in page.button if button.label == "Save changes"
            ).click()
            page = page.run(timeout=10)

        get_company.assert_called_once_with(3)
        update_company.assert_called_once_with(
            company_id=3,
            company_name="Acme Updated",
            job_role="Software Engineer",
            package="12 LPA",
            eligibility="All branches",
            drive_date=date(2026, 3, 20),
            application_deadline=date(2026, 4, 2),
            selection_process="Interview",
            status="Upcoming",
        )
        self.assertEqual(len(page.exception), 0)

    def test_manual_add_submits_all_company_fields(self):
        with patch(
            "backend.company_service.get_companies",
            return_value=[],
        ), patch(
            "backend.company_service.add_company",
            return_value=18,
        ) as add_company:
            page = self.run_page()
            self.find_widget(page, "text_input", "Company name *").set_value("New Co")
            self.find_widget(page, "text_input", "Job role").set_value("Engineer")
            self.find_widget(page, "text_input", "Package").set_value("10 LPA")
            self.find_widget(page, "text_input", "Status").set_value("Upcoming")
            self.find_widget(page, "date_input", "Drive date").set_value(
                date(2026, 5, 1)
            )
            self.find_widget(page, "date_input", "Application deadline").set_value(
                date(2026, 4, 1)
            )
            self.find_widget(page, "text_area", "Eligibility").set_value("Bachelors")
            self.find_widget(page, "text_area", "Selection process").set_value(
                "Interview"
            )
            next(
                button for button in page.button if button.label == "Add company"
            ).click()
            page = page.run(timeout=10)

        add_company.assert_called_once_with(
            company_name="New Co",
            job_role="Engineer",
            package="10 LPA",
            eligibility="Bachelors",
            drive_date=date(2026, 5, 1),
            application_deadline=date(2026, 4, 1),
            selection_process="Interview",
            status="Upcoming",
        )
        self.assertEqual(len(page.exception), 0)


if __name__ == "__main__":
    unittest.main()
