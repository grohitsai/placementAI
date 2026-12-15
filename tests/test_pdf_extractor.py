import unittest

import pymupdf

from utils.pdf_extractor import (
    PDFExtractionError,
    chunk_page_texts,
    extract_pages_from_pdf_bytes,
    extract_text_from_pdf_bytes,
)


def create_pdf(text=None):
    document = pymupdf.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    pdf_bytes = document.tobytes()
    document.close()
    return pdf_bytes


def create_multi_page_pdf(page_texts):
    document = pymupdf.open()
    for text in page_texts:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    pdf_bytes = document.tobytes()
    document.close()
    return pdf_bytes


class PDFExtractorTests(unittest.TestCase):
    def test_extracts_text_from_pdf(self):
        text = extract_text_from_pdf_bytes(create_pdf("Placement drive details"))

        self.assertIn("Placement drive details", text)

    def test_invalid_pdf_is_reported(self):
        with self.assertRaisesRegex(PDFExtractionError, "not a valid PDF"):
            extract_text_from_pdf_bytes(b"not a pdf")

    def test_empty_or_textless_pdf_is_reported(self):
        with self.assertRaisesRegex(PDFExtractionError, "empty"):
            extract_text_from_pdf_bytes(b"")

        with self.assertRaisesRegex(PDFExtractionError, "No selectable text"):
            extract_text_from_pdf_bytes(create_pdf())

    def test_extracts_each_page_with_one_based_page_numbers_and_empty_pages(self):
        pages = extract_pages_from_pdf_bytes(
            create_multi_page_pdf(["First page content", "", "Third page content"])
        )

        self.assertEqual([page_number for page_number, _ in pages], [1, 2, 3])
        self.assertIn("First page content", pages[0][1])
        self.assertEqual(pages[1][1], "")
        self.assertIn("Third page content", pages[2][1])

    def test_page_chunking_respects_size_overlap_page_and_chunk_indexes(self):
        pages = [
            (2, "one two three four five six seven eight"),
            (4, "short page"),
            (5, "   "),
        ]
        chunks = chunk_page_texts(pages, chunk_size=14, overlap=5)
        page_two_chunks = [chunk for chunk in chunks if chunk["page_number"] == 2]
        page_four_chunks = [chunk for chunk in chunks if chunk["page_number"] == 4]

        self.assertGreater(len(page_two_chunks), 1)
        self.assertTrue(all(len(chunk["text"]) <= 14 for chunk in page_two_chunks))
        self.assertEqual(
            [chunk["chunk_index"] for chunk in page_two_chunks],
            list(range(len(page_two_chunks))),
        )
        self.assertEqual(page_four_chunks[0]["chunk_index"], 0)
        self.assertEqual(page_four_chunks[0]["text"], "short page")
        self.assertNotIn(5, [chunk["page_number"] for chunk in chunks])
        for previous, following in zip(page_two_chunks, page_two_chunks[1:]):
            previous_words = previous["text"].split()
            following_words = following["text"].split()
            shared_prefix = max(
                length
                for length in range(1, min(len(previous_words), len(following_words)) + 1)
                if previous_words[-length:] == following_words[:length]
            )
            self.assertGreater(shared_prefix, 0)

    def test_page_aware_extraction_rejects_empty_or_invalid_pdfs(self):
        with self.assertRaisesRegex(PDFExtractionError, "empty"):
            extract_pages_from_pdf_bytes(b"")
        with self.assertRaisesRegex(PDFExtractionError, "not a valid PDF"):
            extract_pages_from_pdf_bytes(b"not a pdf")
        with self.assertRaisesRegex(PDFExtractionError, "No selectable text"):
            extract_pages_from_pdf_bytes(create_multi_page_pdf(["", "  "]))

    def test_chunking_rejects_invalid_size_and_overlap(self):
        with self.assertRaises(ValueError):
            chunk_page_texts([(1, "text")], chunk_size=0)
        with self.assertRaises(ValueError):
            chunk_page_texts([(1, "text")], chunk_size=10, overlap=10)


if __name__ == "__main__":
    unittest.main()
