import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from paper_web.remote_ocr import RemotePaddleOCRClient, _selected_page_indexes


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.content = b"{}"

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class RemoteOcrTests(unittest.TestCase):
    def test_selected_pages_include_front_middle_and_end(self):
        pages = _selected_page_indexes(50, 20)
        self.assertEqual(len(pages), 20)
        self.assertEqual(pages[:8], list(range(8)))
        self.assertEqual(pages[-4:], [46, 47, 48, 49])

    def test_layout_parsing_result_is_cached_by_pdf_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pdf = root / "scan.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=300, height=300)
            with pdf.open("wb") as handle:
                writer.write(handle)
            page_text = "# Methods\nELISA antigen antibody detection was used. " * 160
            response = FakeResponse(
                {
                    "errorCode": 0,
                    "errorMsg": "Success",
                    "result": {
                        "layoutParsingResults": [
                            {"markdown": {"text": page_text}},
                        ]
                    },
                }
            )
            client = RemotePaddleOCRClient(root / "cache", "http://ocr.example/layout-parsing")
            with patch("paper_web.remote_ocr.requests.post", return_value=response) as request:
                first = client.extract_pdf(pdf)
                second = client.extract_pdf(pdf)
            self.assertEqual(first["quality"], "complete")
            self.assertFalse(first["cached"])
            self.assertTrue(second["cached"])
            self.assertIn("ELISA", second["text"])
            self.assertEqual(request.call_count, 1)

    def test_ocr_cache_replaces_invalid_surrogates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            client = RemotePaddleOCRClient(root / "cache", "http://ocr.example/layout-parsing")
            cache = root / "cache" / "ocr.json"
            client._write_cache(
                cache,
                {
                    "text": "OCR\udfc1text",
                    "quality": "complete",
                    "cache_version": "paddleocr-vl-layout-parsing-v1",
                },
            )
            restored = client._read_cache(cache)
            self.assertEqual(restored["text"], "OCR\ufffdtext")
            restored["text"].encode("utf-8")


if __name__ == "__main__":
    unittest.main()
