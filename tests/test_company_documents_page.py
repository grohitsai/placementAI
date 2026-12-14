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

    def run_page(self, add_method="Enter manually", history_company_id=7):
        page = AppTest.from_file(self.page_path)
        page.session_state["company_add_method"] = add_method
        page.session_state["document_history_company_id"] = history_company_id
        return page.run(timeout=10)

    def common_patches(self, companies=None, documents=None):
        companies = companies or [COMPANY]
        if documents is None:
            documents = [DOCUMENT]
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
                return_value=documents,
            ),
        )

    def test_upload_and_document_status_are_visible(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2]:
            page = self.run_page("Upload a document")

        self.assertEqual(len(page.exception), 0)
        self.assertEqual(len(page.file_uploader), 1)
        self.assertEqual(page.file_uploader[0].proto.type, [".pdf"])
        self.assertTrue(
            any("placement-drive.pdf" in str(item.value) for item in page.markdown)
        )
        self.assertTrue(
            any(
                ":orange-badge[Review required]" in str(item.value)
                for item in page.markdown
            )
        )

    def test_pdf_upload_does_not_require_a_company_selection(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2]:
            page = self.run_page("Upload a document", history_company_id=None)

        self.assertEqual(len(page.exception), 0)
        self.assertEqual(len(page.file_uploader), 1)
        self.assertEqual(page.file_uploader[0].proto.type, [".pdf"])
        self.assertFalse(
            any(item.label == "Company for this document" for item in page.selectbox)
        )
        self.assertIsNone(page.selectbox(key="document_history_company_id").value)

    def test_missing_extracted_company_name_requires_user_confirmation(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2]:
            page = AppTest.from_file(self.page_path)
            page.session_state["company_add_method"] = "Upload a document"
            page.session_state["document_history_company_id"] = None
            page.session_state["company_pending_pdf_review"] = {
                "upload_id": "pending-test",
                "file_name": "placement.pdf",
                "file_bytes": b"%PDF-1.7\ncontent",
                "details": {
                    "document_company_name": None,
                    "job_role": "Engineer",
                },
                "resolution_ready": False,
            }
            page = page.run(timeout=10)
            self.assertTrue(
                any(
                    "did not provide a confident company name" in item.value
                    for item in page.warning
                )
            )
            next(
                button
                for button in page.button
                if button.label == "Check company and continue"
            ).click()
            page = page.run()
            self.assertTrue(
                any(
                    "Enter or correct the company name" in item.value
                    for item in page.error
                )
            )

            page.text_input(key="pending_company_name_pending-test").set_value("Amazon")
            page.checkbox(key="pending_confirm_company_pending-test").set_value(True)
            page.checkbox(key="pending_approve_pending-test_job_role").set_value(True)
            next(
                button
                for button in page.button
                if button.label == "Check company and continue"
            ).click()
            page = page.run()

        self.assertEqual(len(page.exception), 0)
        self.assertTrue(
            any("No saved company named Amazon" in item.value for item in page.info)
        )
        self.assertEqual(
            page.session_state["company_pending_pdf_review"]["approved_fields"],
            {"job_role": "Engineer"},
        )
        self.assertTrue(
            any(button.label == "Save approved document" for button in page.button)
        )

    def test_existing_company_review_requires_update_or_keep_decision(self):
        patches = self.common_patches([COMPANY, AMAZON])
        pending = {
            "upload_id": "existing-test",
            "file_name": "amazon-placement.pdf",
            "file_bytes": b"%PDF-1.7\ncontent",
            "details": {
                "document_company_name": "Amazon",
                "job_role": "Software Engineer",
            },
            "company_name": "Amazon",
            "approved_fields": {"job_role": "Software Engineer"},
            "matching_company_ids": [8],
            "resolution_ready": True,
        }
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.finalize_uploaded_document",
            return_value=8,
        ) as finalize:
            page = AppTest.from_file(self.page_path)
            page.session_state["company_add_method"] = "Upload a document"
            page.session_state["document_history_company_id"] = None
            page.session_state["company_pending_pdf_review"] = pending
            page = page.run(timeout=10)

            self.assertTrue(
                any("Existing company record" in item.value for item in page.markdown)
            )
            page.radio(key="pending_resolution_existing-test").set_value(
                "Update placement information"
            )
            page = page.run()
            page.button(key="finalize_pending_document_existing-test").click()
            page = page.run()

        finalize.assert_called_once_with(
            "amazon-placement.pdf",
            b"%PDF-1.7\ncontent",
            "Amazon",
            "Amazon",
            {"job_role": "Software Engineer"},
            resolution="update",
            existing_company_id=8,
            confirm_company_name=True,
        )
        self.assertEqual(len(page.exception), 0)

    def test_company_cards_show_readable_labels_and_optional_values(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2]:
            page = self.run_page()

        self.assertEqual(len(page.exception), 0)
        rendered_labels = [item.value for item in page.caption]
        for label in (
            "Package",
            "Status",
            "Drive date",
            "Application deadline",
        ):
            self.assertIn(label, rendered_labels)
        self.assertTrue(any("Not set" in str(item.value) for item in page.markdown))
        self.assertEqual(len(page.dataframe), 0)

    def test_document_statuses_render_with_distinct_badges(self):
        statuses = (
            document_service.STATUS_COMPLETED,
            document_service.STATUS_FAILED,
            document_service.STATUS_PENDING,
            document_service.STATUS_PROCESSING,
            document_service.STATUS_REVIEW_REQUIRED,
        )
        documents = [
            {
                **DOCUMENT,
                "document_id": index,
                "file_name": f"placement-{index}.pdf",
                "processing_status": status,
            }
            for index, status in enumerate(statuses, start=1)
        ]
        patches = self.common_patches(documents=documents)
        with patches[0], patches[1], patches[2]:
            page = self.run_page("Upload a document")

        rendered_markdown = "\n".join(str(item.value) for item in page.markdown)
        for color, status in (
            ("green", document_service.STATUS_COMPLETED),
            ("red", document_service.STATUS_FAILED),
            ("gray", document_service.STATUS_PENDING),
            ("blue", document_service.STATUS_PROCESSING),
            ("orange", document_service.STATUS_REVIEW_REQUIRED),
        ):
            self.assertIn(f":{color}-badge[{status}]", rendered_markdown)

    def test_empty_upload_shows_validation_message(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.extract_uploaded_pdf"
        ) as extract_uploaded_pdf:
            page = self.run_page("Upload a document")
            next(
                button
                for button in page.button
                if button.label == "Upload and extract"
            ).click()
            page = page.run()

        extract_uploaded_pdf.assert_not_called()
        self.assertTrue(
            any("Choose a PDF file to upload" in error.value for error in page.error)
        )

    def test_review_saves_only_checked_fields(self):
        patches = self.common_patches()
        with patches[0], patches[1], patches[2], patch(
            "backend.document_service.approve_document"
        ) as approve_document:
            page = self.run_page("Upload a document")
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
            page = self.run_page("Upload a document")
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
                any(
                    "document identifies 'Amazon'" in warning.value
                    for warning in page.warning
                )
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
            page = self.run_page("Upload a document")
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
            page = self.run_page("Upload a document")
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
