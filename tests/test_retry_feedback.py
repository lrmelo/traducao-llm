import unittest

from ollama_retry_feedback import (
    build_retry_feedback,
    classify_retry_error,
    retry_error_fingerprint,
    retry_feedback_mode,
)
from yml_placeholders import MarkerValidationError


class RetryFeedbackTests(unittest.TestCase):
    def test_classifies_marker_error(self):
        error = MarkerValidationError("Marcadores protegidos ausentes na resposta: ['__PH_0001_000__']")

        self.assertEqual(classify_retry_error(error), "marcadores")

    def test_marker_feedback_changes_by_attempt(self):
        error = MarkerValidationError("Marcadores protegidos ausentes na resposta: ['__PH_0001_000__']")

        first_retry = build_retry_feedback(error, attempt=2, repeated_count=1)
        second_retry = build_retry_feedback(error, attempt=3, repeated_count=1)
        repeated_retry = build_retry_feedback(error, attempt=3, repeated_count=2)

        self.assertIn("O erro foi em marcadores protegidos.", first_retry)
        self.assertIn("CHECKLIST OBRIGATORIO DE MARCADORES", second_retry)
        self.assertIn("MODO REPARO DE MARCADORES", repeated_retry)
        self.assertNotEqual(first_retry, second_retry)
        self.assertNotEqual(second_retry, repeated_retry)

    def test_json_feedback_changes_by_attempt(self):
        error = ValueError("A resposta nao contem JSON valido com items.")

        first_retry = build_retry_feedback(error, attempt=2, repeated_count=1)
        second_retry = build_retry_feedback(error, attempt=3, repeated_count=1)

        self.assertIn("O erro foi no formato JSON.", first_retry)
        self.assertIn("CHECKLIST OBRIGATORIO DE JSON", second_retry)
        self.assertNotEqual(first_retry, second_retry)

    def test_fingerprint_is_stable_for_whitespace(self):
        self.assertEqual(
            retry_error_fingerprint("Erro   com\nespacos"),
            retry_error_fingerprint("Erro com espacos"),
        )

    def test_feedback_mode_is_deterministic(self):
        self.assertEqual(retry_feedback_mode(retry_number=1, repeated_count=1), "direto")
        self.assertEqual(retry_feedback_mode(retry_number=2, repeated_count=1), "checklist")
        self.assertEqual(retry_feedback_mode(retry_number=3, repeated_count=1), "reparo")
        self.assertEqual(retry_feedback_mode(retry_number=2, repeated_count=2), "reparo")


if __name__ == "__main__":
    unittest.main()
