from pathlib import Path
import unittest
from unittest.mock import patch

from mysql.connector import Error as MySQLError
from streamlit.testing.v1 import AppTest

from backend import company_service


class FakeCursor:
    def __init__(self, company_exists=True, related_counts=None, fail_on_counts=False):
        self.company_exists = company_exists
        self.related_counts = related_counts or {
            "calendar_events": 0,
            "company_documents": 0,
            "interview_research": 0,
            "practice_sessions": 0,
            "study_plans": 0,
        }
        self.fail_on_counts = fail_on_counts
        self.statements = []
        self.rowcount = 1
        self.closed = False

    def execute(self, query, params):
        self.statements.append((query, params))
        if self.fail_on_counts and "COUNT(*)" in query:
            raise MySQLError("simulated database failure")

    def fetchone(self):
        if len(self.statements) == 1:
            return {"company_id": 42} if self.company_exists else None
        return self.related_counts

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, **cursor_options):
        self.db_cursor = FakeCursor(**cursor_options)
        self.transaction_started = False
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def start_transaction(self):
        self.transaction_started = True

    def cursor(self, **kwargs):
        if kwargs != {"dictionary": True}:
            raise AssertionError("delete must use a dictionary cursor")
        return self.db_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


class DeleteCompanyTests(unittest.TestCase):
    def run_delete(self, connection):
        with patch.object(company_service, "get_connection", return_value=connection):
            company_service.delete_company(42)

    def test_deletes_only_company_when_no_related_records_exist(self):
        connection = FakeConnection()

        self.run_delete(connection)

        statements = connection.db_cursor.statements
        self.assertEqual(len(statements), 3)
        self.assertIn("FOR UPDATE", statements[0][0])
        self.assertEqual(statements[0][1], (42,))
        self.assertIn("COUNT(*)", statements[1][0])
        for table_name in (
            "calendar_events",
            "company_documents",
            "interview_research",
            "practice_sessions",
            "study_plans",
        ):
            self.assertIn(f"FROM {table_name}", statements[1][0])
        self.assertEqual(statements[1][1], (42, 42, 42, 42, 42))
        self.assertEqual(
            statements[2],
            ("DELETE FROM companies WHERE company_id = %s", (42,)),
        )
        self.assertTrue(connection.transaction_started)
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)
        self.assertTrue(connection.db_cursor.closed)
        self.assertTrue(connection.closed)

    def test_blocks_delete_and_rolls_back_when_related_records_exist(self):
        counts = {
            "calendar_events": 0,
            "company_documents": 0,
            "interview_research": 0,
            "practice_sessions": 0,
            "study_plans": 2,
        }
        connection = FakeConnection(related_counts=counts)

        with self.assertRaises(company_service.CompanyHasRelatedRecordsError) as raised:
            self.run_delete(connection)

        self.assertEqual(raised.exception.related_counts, {"study_plans": 2})
        self.assertEqual(len(connection.db_cursor.statements), 2)
        self.assertFalse(
            any("DELETE FROM companies" in query for query, _ in connection.db_cursor.statements)
        )
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)
        self.assertTrue(connection.closed)

    def test_missing_company_is_not_deleted(self):
        connection = FakeConnection(company_exists=False)

        with self.assertRaises(company_service.CompanyNotFoundError):
            self.run_delete(connection)

        self.assertEqual(len(connection.db_cursor.statements), 1)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)

    def test_database_error_rolls_back_and_propagates(self):
        connection = FakeConnection(fail_on_counts=True)

        with self.assertRaises(MySQLError):
            self.run_delete(connection)

        self.assertEqual(len(connection.db_cursor.statements), 2)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)
        self.assertTrue(connection.closed)


class DeleteCompanyPageTests(unittest.TestCase):
    company = {
        "company_id": 42,
        "company_name": "Example Co",
        "job_role": "Engineer",
        "package": None,
        "drive_date": None,
        "application_deadline": None,
        "status": "Upcoming",
        "eligibility": None,
        "selection_process": None,
    }

    def open_delete_dialog(self):
        page_path = Path(__file__).resolve().parents[1] / "pages" / "companies.py"
        page = AppTest.from_file(str(page_path)).run()
        next(
            button
            for button in page.button
            if button.key == "open_delete_company_42"
        ).click().run()
        return page

    def test_requires_confirmation_with_company_name_and_id(self):
        with (
            patch(
                "backend.company_service.get_companies",
                return_value=[self.company],
            ),
            patch(
                "backend.company_service.get_company",
                return_value=self.company,
            ),
            patch(
                "backend.document_service.get_company_documents",
                return_value=[],
            ),
            patch("backend.company_service.delete_company") as delete,
        ):
            page = self.open_delete_dialog()
            self.assertTrue(
                any(
                    "Example Co (company ID: 42)" in warning.value
                    for warning in page.warning
                )
            )
            delete.assert_not_called()

            next(
                button
                for button in page.button
                if button.key == "confirm_delete_company_42"
            ).click().run()

            delete.assert_called_once_with(42)
            self.assertTrue(
                any("Deleted Example Co (ID: 42)" in item.value for item in page.success)
            )

    def test_related_records_are_explained_in_confirmation_dialog(self):
        blocker = company_service.CompanyHasRelatedRecordsError({"study_plans": 2})
        with (
            patch(
                "backend.company_service.get_companies",
                return_value=[self.company],
            ),
            patch(
                "backend.company_service.get_company",
                return_value=self.company,
            ),
            patch(
                "backend.document_service.get_company_documents",
                return_value=[],
            ),
            patch(
                "backend.company_service.delete_company",
                side_effect=blocker,
            ) as delete,
        ):
            page = self.open_delete_dialog()
            next(
                button
                for button in page.button
                if button.key == "confirm_delete_company_42"
            ).click().run()

            self.assertTrue(
                any(
                    "2 study plans" in error.value
                    and "No records were deleted" in error.value
                    for error in page.error
                )
            )
            delete.assert_called_once_with(42)


if __name__ == "__main__":
    unittest.main()
