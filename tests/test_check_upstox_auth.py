import unittest

from scripts.check_upstox_auth import extract_error_code


class UpstoxErrorCodeTests(unittest.TestCase):
    def test_extracts_provider_error_code(self):
        self.assertEqual(
            extract_error_code({"errors": [{"errorCode": "UDAPI100011"}]}),
            "UDAPI100011",
        )

    def test_extracts_nested_error_code(self):
        self.assertEqual(
            extract_error_code({"error": {"code": "UDAPI100011"}}),
            "UDAPI100011",
        )

    def test_ignores_untrusted_or_unbounded_error_text(self):
        self.assertIsNone(extract_error_code({"error": {"message": "invalid instrument"}}))
        self.assertIsNone(extract_error_code({"error": {"code": "x" * 100}}))
        self.assertIsNone(extract_error_code(None))


if __name__ == "__main__":
    unittest.main()
