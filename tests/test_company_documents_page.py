import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from backend import document_service


COMPANY = {
    "company_id": 7,
    "company_name": "Example Co",
    "job_role": "Engineer",
    "package": None,
    "drive_date": None,
    "application_deadline": None,
    "status": "Upcoming",
    "eligibility": None,
    "selection_process": None,
}
AMAZON = {
    **COMPANY,
    "company_id": 8,
    "company_name": "Amazon",
}

DOCUMENT = {
    "document_id": 41,
    "company_id": 7,
    "file_name": "placement-drive.pdf",
    "file_path": "uploads/7/placement-drive.pdf",
    "uploaded_at": None,
    "processing_status": document_service.STATUS_REVIEW_REQUIRED,
}


class CompanyDocumentsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page_path = str(
            Path(__file__).resolve().parents[1] / "pages" / "companies.py"
        )

    def run_page(self):
        return AppTest.from_file(self.page_path).run()

    def common_patches(self, companies=None):
        companies = companies or [COMPANY]
        companies_by_id = {
            company["company_id"]: company for company in companies
        }
        return (
            patch(
                "backend.company_service.get_companies",
                return_value=companies,
            ),
            patch(
                "backend.company_service.get_company",
                side_effect=companies_by_id.get,
            ),
            patch(
                "backend.document_service.get_company_documents",
                return_value=[DOCUMENT],
            ),
        )

    def test_upload_and_document_status_are_visible(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        self.assertEqual(len(page.file_uploader), 1)
        self.assertTrue(
            any("placement-drive.pdf" in str(frame.value) for frame in page.dataframe)
        )
        self.assertTrue(
            any("Review required" in str(frame.value) for frame in page.dataframe)
        )

    def test_empty_upload_shows_validation_message(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.upload_document"
        ) as upload_document:
            page = self.run_page()
            next(
                button
                for button in page.button
                if button.label == "Upload and extract"
            ).click()
            page = page.run()

        upload_document.assert_not_called()
        self.assertTrue(
            any("Choose a PDF file to upload" in error.value for error in page.error)
        )

    def test_review_saves_only_checked_fields(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.approve_document"
        ) as approve_document:
            page = self.run_page()
            page.session_state["company_document_review"] = {
                "document_id": 41,
                "company_id": 7,
                "details": {
                    "document_company_name": "Example Co",
                    "job_role": "Software Engineer",
                    "package": None,
                    "eligibility": None,
                    "drive_date": None,
                    "application_deadline": None,
                    "selection_process": None,
                    "status": None,
                },
            }
            page = page.run()
            page.checkbox(key="approve_document_41_job_role").set_value(True)
            page = page.run()
            next(
                button
                for button in page.button
                if button.label == "Save approved details"
            ).click()
            page = page.run()

        approve_document.assert_called_once_with(
            41,
            7,
            "Example Co",
            {"job_role": "Software Engineer"},
            confirm_identity=False,
        )
        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any(
                "Approved placement details were saved" in item.value
                for item in page.success
            )
        )

    def test_mismatch_blocks_save_until_correct_existing_company_is_selected(self):
        patches = self.common_patches([COMPANY, AMAZON])
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.approve_document"
        ) as approve_document:
            page = self.run_page()
            page.session_state["company_document_review"] = {
                "document_id": 41,
                "company_id": 7,
                "details": {
                    "document_company_name": "Amazon",
                    "job_role": "Software Engineer",
                },
            }
            page = page.run()
            page.checkbox(key="approve_document_41_job_role").set_value(True)
            page = page.run()
            save_button = page.button(key="save_approved_document_41")
            self.assertTrue(save_button.disabled)
            self.assertTrue(
                any("PDF identifies 'Amazon'" in warning.value for warning in page.warning)
            )

            page.selectbox(key="document_target_company_41").set_value(8)
            page = page.run()
            self.assertFalse(page.button(key="save_approved_document_41").disabled)
            page.button(key="save_approved_document_41").click()
            page = page.run()

        approve_document.assert_called_once_with(
            41,
            8,
            "Amazon",
            {"job_role": "Software Engineer"},
            confirm_identity=False,
        )
        self.assertEqual(len(page.exception), 0)

    def test_explicitly_creates_company_from_document_identity(self):
        companies = [COMPANY]

        def get_companies():
            return list(companies)

        def get_company(company_id):
            return next(
                (company for company in companies if company["company_id"] == company_id),
                None,
            )

        def add_new_company(company_name):
            companies.append({**AMAZON, "company_name": company_name})
            return AMAZON["company_id"]

        with patch(
            "backend.company_service.get_companies",
            side_effect=get_companies,
        ), patch(
            "backend.company_service.get_company",
            side_effect=get_company,
        ), patch(
            "backend.document_service.get_company_documents",
            return_value=[DOCUMENT],
        ), patch(
            "backend.company_service.add_company",
            side_effect=add_new_company,
        ) as add_company:
            page = self.run_page()
            page.session_state["company_document_review"] = {
                "document_id": 41,
                "company_id": 7,
                "details": {
                    "document_company_name": "Amazon",
                    "job_role": "Software Engineer",
                },
            }
            page = page.run()
            page.button(key="open_create_document_company_41").click()
            page = page.run()
            self.assertEqual(
                page.text_input(key="create_document_company_name_41").value,
                "Amazon",
            )
            page.button(key="confirm_create_document_company_41").click()
            page = page.run()

        add_company.assert_called_once_with(company_name="Amazon")
        self.assertEqual(page.selectbox(key="document_target_company_41").value, 8)
        self.assertFalse(page.button(key="save_approved_document_41").disabled)
        self.assertEqual(len(page.exception), 0)

    def test_name_mismatch_requires_explicit_confirmation_if_names_still_differ(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.approve_document"
        ) as approve_document:
            page = self.run_page()
            page.session_state["company_document_review"] = {
                "document_id": 41,
                "company_id": 7,
                "details": {
                    "document_company_name": "Amazon.com Services LLC",
                    "job_role": "Software Engineer",
                },
            }
            page = page.run()
            self.assertTrue(page.button(key="save_approved_document_41").disabled)
            page.checkbox(key="approve_document_41_job_role").set_value(True)
            page = page.run()
            page.checkbox(key="confirm_document_identity_41_7").set_value(True)
            page = page.run()
            self.assertFalse(page.button(key="save_approved_document_41").disabled)
            page.button(key="save_approved_document_41").click()
            page = page.run()

        approve_document.assert_called_once_with(
            41,
            7,
            "Amazon.com Services LLC",
            {"job_role": "Software Engineer"},
            confirm_identity=True,
        )
        self.assertEqual(len(page.exception), 0)


if __name__ == "__main__":
    unittest.main()
