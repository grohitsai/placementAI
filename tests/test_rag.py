import unittest
from unittest.mock import patch

from ai import rag


class FakeCollection:
    def __init__(self):
        self.records = {}
        self.deleted_filters = []
        self.update_calls = []
        self.query_result = None

    def delete(self, where):
        self.deleted_filters.append(where)
        document_id = where["document_id"]
        self.records = {
            record_id: record
            for record_id, record in self.records.items()
            if record["metadata"]["document_id"] != document_id
        }

    def add(self, ids, documents, metadatas, embeddings):
        for record_id, document, metadata, embedding in zip(
            ids, documents, metadatas, embeddings
        ):
            self.records[record_id] = {
                "document": document,
                "metadata": dict(metadata),
                "embedding": list(embedding),
            }

    def get(self, where, include):
        document_id = where["document_id"]
        matched = [
            (record_id, record)
            for record_id, record in self.records.items()
            if record["metadata"]["document_id"] == document_id
        ]
        return {
            "ids": [record_id for record_id, _record in matched],
            "metadatas": [record["metadata"] for _record_id, record in matched],
            "embeddings": [record["embedding"] for _record_id, record in matched]
            if "embeddings" in include
            else None,
        }

    def update(self, ids, metadatas):
        self.update_calls.append({"ids": list(ids), "metadatas": metadatas})
        for record_id, metadata in zip(ids, metadatas):
            self.records[record_id]["metadata"] = dict(metadata)

    def count(self):
        return len(self.records)

    def query(self, query_embeddings, n_results, include):
        self.query_embeddings = query_embeddings
        self.query_limit = n_results
        self.query_include = include
        if self.query_result is not None:
            return self.query_result
        ids = list(self.records)[:n_results]
        return {
            "ids": [ids],
            "documents": [[self.records[record_id]["document"] for record_id in ids]],
            "metadatas": [[self.records[record_id]["metadata"] for record_id in ids]],
            "distances": [[0.2 for _record_id in ids]],
        }


class RAGTests(unittest.TestCase):
    def setUp(self):
        self.collection = FakeCollection()
        self.collection_patch = patch.object(
            rag,
            "_get_collection",
            return_value=self.collection,
        )
        self.collection_patch.start()

    def tearDown(self):
        self.collection_patch.stop()

    def test_chunk_ids_are_stable(self):
        self.assertEqual(rag.chunk_id(15, 2, 0), "15:2:0")
        self.assertEqual(rag.chunk_id(15, 2, 1), "15:2:1")

    def test_replace_document_chunks_uses_explicit_embeddings_and_metadata(self):
        chunks = [
            {"page_number": 1, "chunk_index": 0, "text": "Eligibility: CGPA 7"},
            {"page_number": 2, "chunk_index": 0, "text": "Package: 12 LPA"},
        ]
        with patch.object(
            rag,
            "embed_texts",
            return_value=[[0.1, 0.2], [0.3, 0.4]],
        ) as embed_texts:
            rag.replace_document_chunks(15, 7, "amazon.pdf", chunks)

        embed_texts.assert_called_once_with(
            ["Eligibility: CGPA 7", "Package: 12 LPA"]
        )
        self.assertEqual(self.collection.deleted_filters, [{"document_id": 15}])
        self.assertEqual(
            set(self.collection.records),
            {"15:1:0", "15:2:0"},
        )
        first = self.collection.records["15:1:0"]
        self.assertEqual(first["document"], "Eligibility: CGPA 7")
        self.assertEqual(first["embedding"], [0.1, 0.2])
        self.assertEqual(
            first["metadata"],
            {
                "company_id": 7,
                "document_id": 15,
                "file_name": "amazon.pdf",
                "page_number": 1,
                "chunk_index": 0,
            },
        )

    def test_replace_removes_chunks_that_no_longer_belong_to_the_document(self):
        self.collection.records = {
            "15:1:0": {
                "document": "old page",
                "metadata": {"document_id": 15, "company_id": 7},
                "embedding": [1],
            },
            "16:1:0": {
                "document": "other document",
                "metadata": {"document_id": 16, "company_id": 8},
                "embedding": [2],
            },
        }
        with patch.object(rag, "embed_texts", return_value=[[0.5]]):
            rag.replace_document_chunks(
                15,
                7,
                "amazon.pdf",
                [{"page_number": 3, "chunk_index": 1, "text": "new chunk"}],
            )

        self.assertEqual(set(self.collection.records), {"16:1:0", "15:3:1"})

    def test_reindexing_same_document_replaces_previous_chunks(self):
        with patch.object(rag, "embed_texts", return_value=[[0.1]]):
            rag.replace_document_chunks(
                15,
                7,
                "amazon.pdf",
                [{"page_number": 1, "chunk_index": 0, "text": "old chunk"}],
            )
        with patch.object(rag, "embed_texts", return_value=[[0.2], [0.3]]):
            rag.replace_document_chunks(
                15,
                7,
                "amazon.pdf",
                [
                    {"page_number": 2, "chunk_index": 0, "text": "new chunk one"},
                    {"page_number": 2, "chunk_index": 1, "text": "new chunk two"},
                ],
            )

        self.assertEqual(set(self.collection.records), {"15:2:0", "15:2:1"})
        self.assertEqual(
            self.collection.records["15:2:0"]["document"],
            "new chunk one",
        )
        self.assertEqual(
            self.collection.records["15:2:1"]["embedding"],
            [0.3],
        )
        self.assertEqual(
            self.collection.deleted_filters,
            [{"document_id": 15}, {"document_id": 15}],
        )

    def test_failed_embedding_does_not_delete_existing_chunks(self):
        self.collection.records = {
            "15:1:0": {
                "document": "old page",
                "metadata": {"document_id": 15, "company_id": 7},
                "embedding": [1],
            }
        }
        with patch.object(
            rag,
            "embed_texts",
            side_effect=RuntimeError("Ollama is offline."),
        ):
            with self.assertRaisesRegex(RuntimeError, "Ollama is offline"):
                rag.replace_document_chunks(
                    15,
                    7,
                    "amazon.pdf",
                    [{"page_number": 2, "chunk_index": 0, "text": "new chunk"}],
                )

        self.assertEqual(set(self.collection.records), {"15:1:0"})
        self.assertEqual(self.collection.deleted_filters, [])

    def test_company_update_changes_metadata_without_new_embeddings(self):
        self.collection.records = {
            "15:1:0": {
                "document": "drive details",
                "metadata": {
                    "company_id": 7,
                    "document_id": 15,
                    "file_name": "amazon.pdf",
                    "page_number": 1,
                    "chunk_index": 0,
                },
                "embedding": [0.9, 0.1],
            }
        }
        with patch.object(rag, "embed_texts") as embed_texts, patch.object(
            rag, "embed_text"
        ) as embed_text:
            rag.update_document_company(15, 22)

        embed_texts.assert_not_called()
        embed_text.assert_not_called()
        self.assertEqual(self.collection.update_calls[0]["ids"], ["15:1:0"])
        self.assertNotIn("embeddings", self.collection.update_calls[0])
        updated = self.collection.records["15:1:0"]
        self.assertEqual(updated["metadata"]["company_id"], 22)
        self.assertEqual(updated["metadata"]["file_name"], "amazon.pdf")
        self.assertEqual(updated["embedding"], [0.9, 0.1])

    def test_company_update_requires_an_indexed_document(self):
        with self.assertRaises(ValueError):
            rag.update_document_company(15, 22)

    def test_retrieval_returns_query_order_and_metadata(self):
        self.collection.query_result = {
            "ids": [["15:2:0", "15:1:0"]],
            "documents": [["Package: 12 LPA", "Eligibility: CGPA 7"]],
            "metadatas": [
                [
                    {
                        "company_id": 7,
                        "document_id": 15,
                        "file_name": "amazon.pdf",
                        "page_number": 2,
                        "chunk_index": 0,
                    },
                    {
                        "company_id": 7,
                        "document_id": 15,
                        "file_name": "amazon.pdf",
                        "page_number": 1,
                        "chunk_index": 0,
                    },
                ]
            ],
            "distances": [[0.05, 0.4]],
        }
        self.collection.records["15:2:0"] = {
            "document": "Package: 12 LPA",
            "metadata": {"document_id": 15},
            "embedding": [1],
        }
        self.collection.records["15:1:0"] = {
            "document": "Eligibility: CGPA 7",
            "metadata": {"document_id": 15},
            "embedding": [0],
        }
        with patch.object(rag, "embed_text", return_value=[0.3, 0.4]) as embed_text:
            chunks = rag.retrieve_relevant_chunks("What is the package?", limit=2)

        embed_text.assert_called_once_with("What is the package?")
        self.assertEqual(self.collection.query_embeddings, [[0.3, 0.4]])
        self.assertEqual(self.collection.query_limit, 2)
        self.assertEqual(chunks[0]["id"], "15:2:0")
        self.assertEqual(chunks[0]["text"], "Package: 12 LPA")
        self.assertEqual(chunks[0]["page_number"], 2)
        self.assertEqual(chunks[0]["distance"], 0.05)
        self.assertEqual(chunks[1]["chunk_index"], 0)

    def test_retrieval_skips_embedding_when_the_index_is_empty(self):
        with patch.object(rag, "embed_text") as embed_text:
            chunks = rag.retrieve_relevant_chunks("What is the package?")

        embed_text.assert_not_called()
        self.assertEqual(chunks, [])

    def test_grounded_prompt_contains_only_retrieved_excerpts(self):
        prompt = rag.build_grounded_prompt(
            "What is the package?",
            [
                {
                    "text": "Package: 12 LPA",
                    "file_name": "amazon.pdf",
                    "page_number": 2,
                }
            ],
        )

        self.assertIn("using only the placement document excerpts", prompt)
        self.assertIn("do not contain that information", prompt)
        self.assertIn("[1] amazon.pdf, page 2\nPackage: 12 LPA", prompt)
        self.assertIn("QUESTION:\nWhat is the package?", prompt)

    def test_grounded_prompt_states_when_no_excerpts_were_retrieved(self):
        prompt = rag.build_grounded_prompt("What is the bond?", [])

        self.assertIn("No relevant placement document excerpts were found.", prompt)
        self.assertIn("QUESTION:\nWhat is the bond?", prompt)

    def test_collection_uses_persistent_storage_and_no_chroma_embedding_model(self):
        self.collection_patch.stop()
        rag._client = None

        class FakeDir:
            def mkdir(self, parents=False, exist_ok=False):
                self.created = True

            def __str__(self):
                return r"C:\placementAI\chroma_db"

        try:
            with patch.object(rag.chromadb, "PersistentClient") as client_cls, patch.object(
                rag, "CHROMA_DIR", FakeDir()
            ):
                client_cls.return_value.get_or_create_collection.return_value = (
                    self.collection
                )
                collection = rag._get_collection()
        finally:
            rag._client = None
            self.collection_patch.start()

        self.assertIs(collection, self.collection)
        self.assertTrue(
            client_cls.call_args.kwargs["path"].replace("\\", "/").endswith("chroma_db")
        )
        self.assertFalse(client_cls.call_args.kwargs["settings"].anonymized_telemetry)
        created = client_cls.return_value.get_or_create_collection.call_args.kwargs
        self.assertEqual(created["name"], "placement_pdf_chunks")
        self.assertIsNone(created["embedding_function"])


if __name__ == "__main__":
    unittest.main()
