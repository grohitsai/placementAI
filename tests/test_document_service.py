import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from ai import ollama_service
from backend import document_service
from utils import pdf_extractor


class FakeCursor:
    def __init__(self, fetch_results=(), fetchall_results=None, fail_on=None):
        self.fetch_results = list(fetch_results)
        self.fetchall_results = list(fetchall_results or [])
        self.fail_on = fail_on
        self.statements = []
        self.lastrowid = 41
        self.closed = False

    def execute(self, query, params=()):
        if self.fail_on and self.fail_on in query:
            raise RuntimeError("Simulated database failure.")
        self.statements.append((query, params))

    def fetchone(self):
        return self.fetch_results.pop(0)

    def fetchall(self):
        if self.fetchall_results:
            return self.fetchall_results.pop(0)
        return []

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self.db_cursor = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False
        self.transaction_started = False

    def cursor(self, **kwargs):
        return self.db_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def start_transaction(self):
        self.transaction_started = True

    def close(self):
        self.closed = True


class DocumentServiceTests(unittest.TestCase):
    def test_upload_saves_pdf_and_document_metadata(self):
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service.company_service,
            "get_company",
            return_value={"company_id": 7},
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            document_id = document_service.upload_document(
                7,
                "placement-drive.pdf",
                b"%PDF-1.7\ncontent",
            )

            self.assertEqual(document_id, 41)
            self.assertEqual(len(list(Path(temp_dir).glob("7/*.pdf"))), 1)

        query, params = cursor.statements[0]
        self.assertIn("INSERT INTO company_documents", query)
        self.assertEqual(params[0], 7)
        self.assertEqual(params[1], "placement-drive.pdf")
        self.assertTrue(params[2].startswith("uploads/7/"))
        self.assertEqual(params[3], document_service.STATUS_PENDING)
        self.assertTrue(connection.committed)
        self.assertTrue(connection.closed)

    def test_upload_rejects_non_pdf_signature_before_storage(self):
        with patch.object(document_service, "get_connection") as get_connection:
            with self.assertRaises(document_service.DocumentUploadError):
                document_service.upload_document(7, "notice.pdf", b"not a PDF")

        get_connection.assert_not_called()

    def test_upload_rejects_word_document_extensions_before_storage(self):
        with patch.object(document_service, "get_connection") as get_connection:
            for file_name in ("placement.doc", "placement.docx"):
                with self.subTest(file_name=file_name):
                    with self.assertRaisesRegex(
                        document_service.DocumentUploadError,
                        "Only PDF files",
                    ):
                        document_service.upload_document(
                            7,
                            file_name,
                            b"not a supported document",
                        )

        get_connection.assert_not_called()

    def test_processing_updates_status_and_returns_extracted_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "notice.pdf"
            pdf_path.write_bytes(b"%PDF-1.7\ncontent")
            status_updates = []
            details = {"job_role": "Engineer", "package": None}
            with patch.object(
                document_service,
                "_get_document",
                return_value={"file_path": "uploads/7/notice.pdf"},
            ), patch.object(
                document_service,
                "_set_status",
                side_effect=lambda document_id, status: status_updates.append(status),
            ), patch.object(
                document_service,
                "_resolve_stored_path",
                return_value=pdf_path,
            ), patch.object(
                pdf_extractor,
                "extract_text_from_pdf_bytes",
                return_value="Placement information",
            ), patch.object(
                ollama_service,
                "extract_company_details",
                return_value=details,
            ):
                result = document_service.process_document(19)

        self.assertEqual(result, details)
        self.assertEqual(
            status_updates,
            [
                document_service.STATUS_PROCESSING,
                document_service.STATUS_REVIEW_REQUIRED,
            ],
        )

    def test_direct_upload_extracts_without_creating_a_document_record(self):
        details = {
            "document_company_name": "Amazon",
            "job_role": "Engineer",
        }
        with patch.object(
            pdf_extractor,
            "extract_text_from_pdf_bytes",
            return_value="Placement information",
        ), patch.object(
            ollama_service,
            "extract_company_details",
            return_value=details,
        ), patch.object(document_service, "get_connection") as get_connection:
            result = document_service.extract_uploaded_pdf(
                "placement.pdf",
                b"%PDF-1.7\ncontent",
            )

        self.assertEqual(result, ("placement.pdf", details))
        get_connection.assert_not_called()

    def test_finalize_creates_company_and_associates_completed_document(self):
        cursor = FakeCursor(fetchall_results=[[]])
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            company_id = document_service.finalize_uploaded_document(
                "amazon-drive.pdf",
                b"%PDF-1.7\ncontent",
                "Amazon",
                "Amazon",
                {"job_role": "Engineer"},
                resolution="create",
                confirm_company_name=True,
            )
            stored_files = list(Path(temp_dir).glob("41/*.pdf"))

        self.assertEqual(company_id, 41)
        self.assertEqual(len(stored_files), 1)
        self.assertIn("INSERT INTO companies", cursor.statements[1][0])
        self.assertIn("INSERT INTO company_documents", cursor.statements[2][0])
        self.assertEqual(cursor.statements[2][1][0], 41)
        self.assertEqual(cursor.statements[2][1][3], document_service.STATUS_COMPLETED)
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)

    def test_finalize_updates_only_approved_existing_company_fields(self):
        cursor = FakeCursor(
            fetchall_results=[
                [{"company_id": 8, "company_name": "Amazon"}],
            ]
        )
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            company_id = document_service.finalize_uploaded_document(
                "amazon-drive.pdf",
                b"%PDF-1.7\ncontent",
                "Amazon",
                "Amazon",
                {"job_role": "Engineer"},
                resolution="update",
                existing_company_id=8,
                confirm_company_name=True,
            )

        self.assertEqual(company_id, 8)
        self.assertIn("UPDATE companies SET job_role = %s", cursor.statements[1][0])
        self.assertEqual(cursor.statements[1][1], ("Engineer", 8))
        self.assertIn("INSERT INTO company_documents", cursor.statements[2][0])
        self.assertTrue(connection.committed)

    def test_finalize_keep_option_does_not_update_company_fields(self):
        cursor = FakeCursor(
            fetchall_results=[
                [{"company_id": 8, "company_name": "Amazon"}],
            ]
        )
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            company_id = document_service.finalize_uploaded_document(
                "amazon-drive.pdf",
                b"%PDF-1.7\ncontent",
                "Amazon",
                "Amazon",
                {},
                resolution="keep",
                existing_company_id=8,
                confirm_company_name=True,
            )

        self.assertEqual(company_id, 8)
        self.assertFalse(
            any("UPDATE companies SET" in query for query, _ in cursor.statements)
        )
        self.assertTrue(connection.committed)

    def test_finalize_blocks_new_company_if_name_now_exists(self):
        cursor = FakeCursor(
            fetchall_results=[
                [{"company_id": 8, "company_name": "Amazon"}],
            ]
        )
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            with self.assertRaises(document_service.CompanyResolutionError):
                document_service.finalize_uploaded_document(
                    "amazon-drive.pdf",
                    b"%PDF-1.7\ncontent",
                    "Amazon",
                    "Amazon",
                    {},
                    resolution="create",
                    confirm_company_name=True,
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(list(Path(temp_dir).rglob("*.pdf")))

    def test_finalize_requires_explicit_company_name_confirmation(self):
        with patch.object(document_service, "get_connection") as get_connection:
            with self.assertRaises(
                document_service.CompanyIdentityMismatchError
            ):
                document_service.finalize_uploaded_document(
                    "amazon-drive.pdf",
                    b"%PDF-1.7\ncontent",
                    None,
                    "Amazon",
                    {},
                    resolution="create",
                )

        get_connection.assert_not_called()

    def test_finalize_rolls_back_and_removes_pdf_after_database_failure(self):
        cursor = FakeCursor(
            fetchall_results=[[]],
            fail_on="INSERT INTO company_documents",
        )
        connection = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            document_service,
            "UPLOADS_DIR",
            Path(temp_dir),
        ), patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            with self.assertRaisesRegex(RuntimeError, "Simulated database failure"):
                document_service.finalize_uploaded_document(
                    "amazon-drive.pdf",
                    b"%PDF-1.7\ncontent",
                    "Amazon",
                    "Amazon",
                    {},
                    resolution="create",
                    confirm_company_name=True,
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(list(Path(temp_dir).rglob("*.pdf")))

    def test_processing_failure_marks_document_failed(self):
        status_updates = []
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "notice.pdf"
            pdf_path.write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_get_document",
                return_value={"file_path": "uploads/7/notice.pdf"},
            ), patch.object(
                document_service,
                "_set_status",
                side_effect=lambda document_id, status: status_updates.append(status),
            ), patch.object(
                document_service,
                "_resolve_stored_path",
                return_value=pdf_path,
            ), patch.object(
                pdf_extractor,
                "extract_text_from_pdf_bytes",
                side_effect=pdf_extractor.PDFExtractionError("No text"),
            ):
                with self.assertRaises(document_service.DocumentProcessingError):
                    document_service.process_document(19)

        self.assertEqual(
            status_updates,
            [document_service.STATUS_PROCESSING, document_service.STATUS_FAILED],
        )

    def test_ollama_unavailability_marks_document_failed(self):
        status_updates = []
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "notice.pdf"
            pdf_path.write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_get_document",
                return_value={"file_path": "uploads/7/notice.pdf"},
            ), patch.object(
                document_service,
                "_set_status",
                side_effect=lambda document_id, status: status_updates.append(status),
            ), patch.object(
                document_service,
                "_resolve_stored_path",
                return_value=pdf_path,
            ), patch.object(
                pdf_extractor,
                "extract_text_from_pdf_bytes",
                return_value="Placement information",
            ), patch.object(
                ollama_service,
                "extract_company_details",
                side_effect=ollama_service.OllamaUnavailableError(
                    "Ollama is offline."
                ),
            ):
                with self.assertRaisesRegex(
                    document_service.DocumentProcessingError,
                    "Ollama is offline",
                ):
                    document_service.process_document(19)

        self.assertEqual(
            status_updates,
            [document_service.STATUS_PROCESSING, document_service.STATUS_FAILED],
        )

    def test_approval_updates_only_selected_fields_and_completes_document(self):
        cursor = FakeCursor(
            fetch_results=[
                {
                    "company_id": 7,
                    "processing_status": document_service.STATUS_REVIEW_REQUIRED,
                },
                {"company_id": 7, "company_name": "Amazon"},
            ]
        )
        connection = FakeConnection(cursor)
        with patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            document_service.approve_document(
                19,
                7,
                "Amazon",
                {
                    "job_role": "Software Engineer",
                    "drive_date": date(2026, 12, 20),
                },
            )

        company_update = cursor.statements[2]
        self.assertIn(
            "UPDATE companies SET job_role = %s, drive_date = %s",
            company_update[0],
        )
        self.assertEqual(
            company_update[1],
            ("Software Engineer", date(2026, 12, 20), 7),
        )
        self.assertEqual(
            cursor.statements[3][1],
            (7, document_service.STATUS_COMPLETED, 19),
        )
        self.assertTrue(connection.transaction_started)
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)

    def test_backend_blocks_mismatched_target_without_confirmation(self):
        cursor = FakeCursor(
            fetch_results=[
                {
                    "company_id": 7,
                    "processing_status": document_service.STATUS_REVIEW_REQUIRED,
                },
                {"company_id": 7, "company_name": "ADP"},
            ]
        )
        connection = FakeConnection(cursor)
        with patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            with self.assertRaises(document_service.CompanyIdentityMismatchError):
                document_service.approve_document(
                    19,
                    7,
                    "Amazon",
                    {"job_role": "Engineer"},
                )

        self.assertEqual(len(cursor.statements), 2)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)

    def test_backend_reassigns_document_after_explicit_target_resolution(self):
        cursor = FakeCursor(
            fetch_results=[
                {
                    "company_id": 7,
                    "processing_status": document_service.STATUS_REVIEW_REQUIRED,
                },
                {"company_id": 8, "company_name": "Amazon"},
            ]
        )
        connection = FakeConnection(cursor)
        with patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            document_service.approve_document(
                19,
                8,
                "Amazon",
                {"job_role": "Engineer"},
            )

        self.assertEqual(
            cursor.statements[2][1],
            ("Engineer", 8),
        )
        self.assertEqual(
            cursor.statements[3][1],
            (8, document_service.STATUS_COMPLETED, 19),
        )
        self.assertTrue(connection.committed)

    def test_backend_requires_explicit_confirmation_for_unmatched_identity(self):
        cursor = FakeCursor(
            fetch_results=[
                {
                    "company_id": 7,
                    "processing_status": document_service.STATUS_REVIEW_REQUIRED,
                },
                {"company_id": 8, "company_name": "Amazon"},
            ]
        )
        connection = FakeConnection(cursor)
        with patch.object(
            document_service,
            "get_connection",
            return_value=connection,
        ):
            document_service.approve_document(
                19,
                8,
                "Amazon.com Services LLC",
                {"job_role": "Engineer"},
                confirm_identity=True,
            )

        self.assertTrue(connection.committed)

    def test_company_names_match_after_case_spacing_and_punctuation_normalization(self):
        self.assertTrue(
            document_service.company_names_match(
                "Amazon, Inc.",
                "amazon inc",
            )
        )
        self.assertFalse(document_service.company_names_match(None, "Amazon"))


if __name__ == "__main__":
    unittest.main()
