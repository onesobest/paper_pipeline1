import unittest

from paper_web.storage import classify_error_category


class FailureCategoryTest(unittest.TestCase):
    def test_rate_limit(self):
        self.assertEqual(
            classify_error_category("failed", "OpenAlex query failed: 429 Too Many Requests"),
            "rate_limit_429",
        )

    def test_no_pdf_link(self):
        self.assertEqual(
            classify_error_category("failed", "GET page did not find PDF link"),
            "no_pdf_link",
        )

    def test_pdf_validation_failure(self):
        self.assertEqual(
            classify_error_category("broken", "PDF file is too small"),
            "pdf_validation_broken",
        )


if __name__ == "__main__":
    unittest.main()
