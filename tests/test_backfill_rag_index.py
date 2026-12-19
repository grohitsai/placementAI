import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import document_service
from scripts import backfill_rag_index


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []
        self.closed = False
        self.dictionary = False

    def execute(self, query, params=()):
        self.statements.append((query, params))

    def fetchall(self):
        return list(self.rows)

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self.db_cursor = cursor
        self.closed = False

    def cursor(self, dictionary=False):
        self.db_cursor.dictionary = dictionary
        return self.db_cursor

    def close(self):
        self.closed = True


class BackfillRagIndexTests(unittest.TestCase):
    def make_record(self, document_id, company_id, file_name, file_path):
        return {
            "document_id": document_id,
            "company_id": company_id,
            "file_name": file_name,
            "file_path": file_path,
        }

    def resolve_to_directory(self, directory):
        return lambda file_path: Path(directory) / Path(file_path).name

    def test_load_document_records_reads_only_required_columns_and_closes(self):
        rows = [
            self.make_record(3, 7, "amazon.pdf", "uploads/7/amazon.pdf"),
        ]
        cursor = FakeCursor(rows)
        connection = FakeConnection(cursor)
        with patch.object(
            backfill_rag_index,
            "get_connection",
            return_value=connection,
        ):
            records = backfill_rag_index.load_document_records()

        self.assertEqual(records, rows)
        self.assertTrue(cursor.dictionary)
        self.assertTrue(cursor.closed)
        self.assertTrue(connection.closed)
        query, params = cursor.statements[0]
        self.assertIn("SELECT document_id, company_id, file_name, file_path", query)
        self.assertIn("FROM company_documents", query)
        self.assertIn("ORDER BY document_id", query)
        self.assertEqual(params, ())
        self.assertNotIn("UPDATE", query.upper())
        self.assertNotIn("INSERT", query.upper())
        self.assertNotIn("DELETE", query.upper())

    def test_backfill_indexes_valid_pdf_and_preserves_ids(self):
        pdf_bytes = b"%PDF-1.7\ncontent"
        chunks = [
            {"page_number": 1, "chunk_index": 0, "text": "Eligibility: CGPA 7"},
            {"page_number": 2, "chunk_index": 0, "text": "Package: 12 LPA"},
        ]
        records = [
            self.make_record(15, 7, "amazon.pdf", "uploads/7/amazon.pdf"),
        ]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "amazon.pdf").write_bytes(pdf_bytes)
            with patch.object(
                document_service,
                "_resolve_stored_path",
                side_effect=self.resolve_to_directory(temp_dir),
            ) as resolve_path, patch.object(
                backfill_rag_index.pdf_extractor,
                "extract_pages_from_pdf_bytes",
                return_value=[(1, "Eligibility: CGPA 7"), (2, "Package: 12 LPA")],
            ) as extract_pages, patch.object(
                backfill_rag_index.pdf_extractor,
                "chunk_page_texts",
                return_value=chunks,
            ) as chunk_page_texts, patch.object(
                backfill_rag_index.rag,
                "replace_document_chunks",
            ) as replace_chunks:
                report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )

        resolve_path.assert_called_once_with("uploads/7/amazon.pdf")
        extract_pages.assert_called_once_with(pdf_bytes)
        chunk_page_texts.assert_called_once_with(
            [(1, "Eligibility: CGPA 7"), (2, "Package: 12 LPA")]
        )
        replace_chunks.assert_called_once_with(
            15,
            7,
            "amazon.pdf",
            chunks,
        )
        self.assertEqual(
            report,
            {"processed": 1, "skipped": 0, "failed": 0, "chunks_indexed": 2},
        )
        text = output.getvalue()
        self.assertIn("Processed document 15: indexed 2 chunks", text)
        self.assertIn("Documents processed: 1", text)
        self.assertIn("Documents skipped: 0", text)
        self.assertIn("Documents failed: 0", text)
        self.assertIn("Total chunks indexed: 2", text)

    def test_backfill_uses_database_records_when_none_are_supplied(self):
        records = [
            self.make_record(3, 7, "amazon.pdf", "uploads/7/amazon.pdf"),
        ]
        output = io.StringIO()
        with patch.object(
            backfill_rag_index,
            "load_document_records",
            return_value=records,
        ) as load_records, patch.object(
            backfill_rag_index,
            "backfill_document",
            return_value=4,
        ) as backfill_document:
            report = backfill_rag_index.backfill_documents(output=output)

        load_records.assert_called_once_with()
        backfill_document.assert_called_once_with(records[0])
        self.assertEqual(report["chunks_indexed"], 4)

    def test_missing_pdf_is_skipped_without_stopping_other_documents(self):
        chunks = [{"page_number": 1, "chunk_index": 0, "text": "Valid chunk"}]
        records = [
            self.make_record(1, 7, "missing.pdf", "uploads/7/missing.pdf"),
            self.make_record(2, 7, "present.pdf", "uploads/7/present.pdf"),
        ]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "present.pdf").write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_resolve_stored_path",
                side_effect=self.resolve_to_directory(temp_dir),
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "extract_pages_from_pdf_bytes",
                return_value=[(1, "Valid chunk")],
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "chunk_page_texts",
                return_value=chunks,
            ), patch.object(
                backfill_rag_index.rag,
                "replace_document_chunks",
            ) as replace_chunks:
                report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )

        replace_chunks.assert_called_once_with(
            2,
            7,
            "present.pdf",
            chunks,
        )
        self.assertEqual(
            report,
            {"processed": 1, "skipped": 1, "failed": 0, "chunks_indexed": 1},
        )
        text = output.getvalue()
        self.assertIn("Skipped document 1: PDF file not found", text)
        self.assertIn("Documents skipped: 1", text)

    def test_extraction_and_indexing_failures_are_reported_and_continue(self):
        chunks = [{"page_number": 1, "chunk_index": 0, "text": "Third chunk"}]
        records = [
            self.make_record(1, 7, "first.pdf", "uploads/7/first.pdf"),
            self.make_record(2, 7, "second.pdf", "uploads/7/second.pdf"),
            self.make_record(3, 7, "third.pdf", "uploads/7/third.pdf"),
        ]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            for name in ("first.pdf", "second.pdf", "third.pdf"):
                (Path(temp_dir) / name).write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_resolve_stored_path",
                side_effect=self.resolve_to_directory(temp_dir),
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "extract_pages_from_pdf_bytes",
                side_effect=[
                    backfill_rag_index.pdf_extractor.PDFExtractionError(
                        "No selectable text was found."
                    ),
                    [(1, "Second chunk")],
                    [(1, "Third chunk")],
                ],
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "chunk_page_texts",
                side_effect=[
                    [{"page_number": 1, "chunk_index": 0, "text": "Second chunk"}],
                    chunks,
                ],
            ), patch.object(
                backfill_rag_index.rag,
                "replace_document_chunks",
                side_effect=[
                    RuntimeError("ChromaDB is unavailable."),
                    None,
                ],
            ) as replace_chunks:
                report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )

        self.assertEqual(replace_chunks.call_count, 2)
        self.assertEqual(
            report,
            {"processed": 1, "skipped": 0, "failed": 2, "chunks_indexed": 1},
        )
        text = output.getvalue()
        self.assertIn("Failed document 1: No selectable text was found.", text)
        self.assertIn("Failed document 2: ChromaDB is unavailable.", text)
        self.assertIn("Processed document 3: indexed 1 chunks", text)
        self.assertIn("Documents processed: 1", text)
        self.assertIn("Documents failed: 2", text)
        self.assertIn("Total chunks indexed: 1", text)

    def test_invalid_metadata_and_unsafe_paths_are_skipped(self):
        records = [
            self.make_record(0, 7, "bad.pdf", "uploads/7/bad.pdf"),
            self.make_record(2, 7, "escape.pdf", "../outside.pdf"),
        ]
        output = io.StringIO()
        with patch.object(
            document_service,
            "_resolve_stored_path",
            side_effect=document_service.DocumentProcessingError(
                "The stored PDF path is invalid."
            ),
        ) as resolve_path, patch.object(
            backfill_rag_index.rag,
            "replace_document_chunks",
        ) as replace_chunks:
            report = backfill_rag_index.backfill_documents(
                records=records,
                output=output,
            )

        resolve_path.assert_called_once_with("../outside.pdf")
        replace_chunks.assert_not_called()
        self.assertEqual(
            report,
            {"processed": 0, "skipped": 2, "failed": 0, "chunks_indexed": 0},
        )
        text = output.getvalue()
        self.assertIn("Skipped document 0", text)
        self.assertIn("Skipped document 2: The stored PDF path is invalid.", text)

    def test_empty_chunks_fail_without_replacing_existing_chunks(self):
        records = [
            self.make_record(5, 7, "blank.pdf", "uploads/7/blank.pdf"),
        ]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "blank.pdf").write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_resolve_stored_path",
                side_effect=self.resolve_to_directory(temp_dir),
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "extract_pages_from_pdf_bytes",
                return_value=[(1, "   ")],
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "chunk_page_texts",
                return_value=[],
            ), patch.object(
                backfill_rag_index.rag,
                "replace_document_chunks",
            ) as replace_chunks:
                report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )

        replace_chunks.assert_not_called()
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["chunks_indexed"], 0)
        self.assertIn(
            "Failed document 5: No indexable text chunks were extracted",
            output.getvalue(),
        )

    def test_rerunning_backfill_replaces_same_document_chunks(self):
        chunks = [{"page_number": 1, "chunk_index": 0, "text": "Chunk"}]
        records = [
            self.make_record(15, 7, "amazon.pdf", "uploads/7/amazon.pdf"),
        ]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "amazon.pdf").write_bytes(b"%PDF-1.7\ncontent")
            with patch.object(
                document_service,
                "_resolve_stored_path",
                side_effect=self.resolve_to_directory(temp_dir),
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "extract_pages_from_pdf_bytes",
                return_value=[(1, "Chunk")],
            ), patch.object(
                backfill_rag_index.pdf_extractor,
                "chunk_page_texts",
                return_value=chunks,
            ), patch.object(
                backfill_rag_index.rag,
                "replace_document_chunks",
            ) as replace_chunks:
                first_report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )
                second_report = backfill_rag_index.backfill_documents(
                    records=records,
                    output=output,
                )

        self.assertEqual(replace_chunks.call_count, 2)
        for call in replace_chunks.call_args_list:
            self.assertEqual(
                call.args,
                (15, 7, "amazon.pdf", chunks),
            )
        self.assertEqual(first_report["chunks_indexed"], 1)
        self.assertEqual(second_report["chunks_indexed"], 1)

    def test_main_returns_failure_status_when_any_document_fails(self):
        with patch.object(
            backfill_rag_index,
            "backfill_documents",
            return_value={
                "processed": 1,
                "skipped": 0,
                "failed": 1,
                "chunks_indexed": 2,
            },
        ), patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(backfill_rag_index.main(), 1)

        with patch.object(
            backfill_rag_index,
            "backfill_documents",
            return_value={
                "processed": 1,
                "skipped": 1,
                "failed": 0,
                "chunks_indexed": 2,
            },
        ):
            self.assertEqual(backfill_rag_index.main(), 0)


if __name__ == "__main__":
    unittest.main()
