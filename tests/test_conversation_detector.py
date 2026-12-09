import unittest
from unittest.mock import patch

from conversation_detector import ConversationDetector


class ConversationDetectorTests(unittest.TestCase):
    @patch("conversation_detector.time.monotonic")
    def test_starts_only_after_both_sides_speak_within_window(self, monotonic):
        detector = ConversationDetector()

        monotonic.return_value = 10.0
        self.assertIsNone(detector.observe("OPERATOR", True, False))
        self.assertIsNone(detector.observe("OPERATOR", True, False))

        monotonic.return_value = 14.0
        self.assertEqual(detector.observe("CALLER", True, False), "start")

    @patch("conversation_detector.time.monotonic")
    def test_does_not_start_when_first_side_is_outside_window(self, monotonic):
        detector = ConversationDetector()

        monotonic.return_value = 10.0
        self.assertIsNone(detector.observe("OPERATOR", True, False))

        monotonic.return_value = 20.1
        self.assertIsNone(detector.observe("CALLER", True, False))

    @patch("conversation_detector.time.monotonic")
    def test_ends_after_fifteen_seconds_without_speech(self, monotonic):
        detector = ConversationDetector()

        monotonic.return_value = 100.0
        detector.session_started()
        monotonic.return_value = 114.9
        self.assertIsNone(detector.observe("CALLER", False, True))
        monotonic.return_value = 115.0
        self.assertEqual(detector.observe("OPERATOR", False, True), "end")


if __name__ == "__main__":
    unittest.main()
