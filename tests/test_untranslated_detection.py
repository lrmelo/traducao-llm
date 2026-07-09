import unittest

from untranslated_detection import (
    CATEGORY_ACCEPTED_EQUAL,
    CATEGORY_SUSPECT,
    CATEGORY_UNTRANSLATED,
    classify_untranslated_match,
    find_untranslated_issues,
    issue_counts,
    retryable_untranslated_issues,
)


class UntranslatedDetectionTests(unittest.TestCase):
    def test_long_english_phrase_equal_is_untranslated(self):
        result = classify_untranslated_match(
            "Your armies will unlock this option when the war starts",
            "Your armies will unlock this option when the war starts",
        )

        self.assertEqual(result["category"], CATEGORY_UNTRANSLATED)
        self.assertGreaterEqual(result["word_count"], 5)

    def test_short_titlecase_name_equal_is_accepted(self):
        result = classify_untranslated_match("House Stark", "House Stark")

        self.assertEqual(result["category"], CATEGORY_ACCEPTED_EQUAL)

    def test_short_english_term_equal_is_suspect(self):
        result = classify_untranslated_match("Default", "Default")

        self.assertEqual(result["category"], CATEGORY_SUSPECT)

    def test_different_translation_is_not_issue(self):
        self.assertIsNone(classify_untranslated_match("Your war starts", "Sua guerra começa"))

    def test_find_issues_excludes_accepted_by_default(self):
        unique_entries = [
            {"line_index": 0, "text": "Your armies will unlock this option when the war starts"},
            {"line_index": 1, "text": "House Stark"},
            {"line_index": 2, "text": "Default"},
        ]
        translations = {
            0: {"text": "Your armies will unlock this option when the war starts"},
            1: {"text": "House Stark"},
            2: {"text": "Default"},
        }

        issues = find_untranslated_issues(unique_entries, translations)
        counts = issue_counts(issues)

        self.assertEqual(counts["untranslated"], 1)
        self.assertEqual(counts["suspect"], 1)
        self.assertEqual(counts["accepted_equal"], 0)
        self.assertEqual(len(retryable_untranslated_issues(issues)), 1)


if __name__ == "__main__":
    unittest.main()
