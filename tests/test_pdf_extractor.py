import unittest

import pymupdf

from utils.pdf_extractor import PDFExtractionError, extract_text_from_pdf_bytes


def create_pdf(text=None):
    document = pymupdf.open()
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


if __name__ == "__main__":
    unittest.main()
