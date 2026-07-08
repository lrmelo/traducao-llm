import unittest

from retry_policy import (
    RECOVERABLE_FILE_ATTEMPTS,
    RetryFailureTracker,
    can_retry_file_after_error,
    is_systemic_ollama_failure,
    is_transient_ollama_failure,
    ollama_attempt_retry_delay,
    recoverable_file_retry_delay,
    retry_error_fingerprint,
    should_skip_file_after_recovery,
    should_split_batch_after_repeated_marker_error,
)
from yml_placeholders import MarkerValidationError


class RetryPolicyTests(unittest.TestCase):
    def test_transient_and_systemic_detection(self):
        self.assertTrue(is_transient_ollama_failure("Remote end closed connection without response"))
        self.assertTrue(is_transient_ollama_failure("llama runner process has terminated"))
        self.assertFalse(is_transient_ollama_failure("model not found"))
        self.assertTrue(is_systemic_ollama_failure("model not found"))
        self.assertFalse(is_systemic_ollama_failure("Marcadores protegidos ausentes"))

    def test_retry_delays(self):
        self.assertEqual(ollama_attempt_retry_delay("Marcadores protegidos ausentes", 1), 2)
        self.assertEqual(ollama_attempt_retry_delay("timeout", 1), 5)
        self.assertEqual(ollama_attempt_retry_delay("timeout", 10), 30)
        self.assertEqual(recoverable_file_retry_delay(1), 15)
        self.assertEqual(recoverable_file_retry_delay(10), 60)

    def test_file_recovery_decisions(self):
        transient = "Remote end closed connection without response"

        self.assertTrue(can_retry_file_after_error(transient, 1, RECOVERABLE_FILE_ATTEMPTS))
        self.assertFalse(can_retry_file_after_error(transient, RECOVERABLE_FILE_ATTEMPTS, RECOVERABLE_FILE_ATTEMPTS))
        self.assertTrue(should_skip_file_after_recovery(transient, RECOVERABLE_FILE_ATTEMPTS, RECOVERABLE_FILE_ATTEMPTS))
        self.assertFalse(should_skip_file_after_recovery("model not found", RECOVERABLE_FILE_ATTEMPTS, RECOVERABLE_FILE_ATTEMPTS))

    def test_failure_tracker_counts_by_fingerprint(self):
        tracker = RetryFailureTracker()

        self.assertEqual(tracker.count("Erro   com\nespacos"), 0)
        self.assertEqual(tracker.record("Erro   com\nespacos"), 1)
        self.assertEqual(tracker.count("Erro com espacos"), 1)
        self.assertEqual(retry_error_fingerprint("Erro   com\nespacos"), "erro com espacos")

    def test_marker_split_decision(self):
        error = MarkerValidationError("Marcadores protegidos ausentes")

        self.assertFalse(
            should_split_batch_after_repeated_marker_error(
                error=error,
                batch_size=2,
                attempt=1,
                retries=5,
                repeated_count=1,
            )
        )
        self.assertTrue(
            should_split_batch_after_repeated_marker_error(
                error=error,
                batch_size=2,
                attempt=2,
                retries=5,
                repeated_count=2,
            )
        )
        self.assertFalse(
            should_split_batch_after_repeated_marker_error(
                error=error,
                batch_size=1,
                attempt=2,
                retries=5,
                repeated_count=2,
            )
        )


if __name__ == "__main__":
    unittest.main()
