import unittest
from pathlib import Path

from translate_yml_ollama_v3 import (
    build_file_completion_details,
    count_skipped_translation_lines,
)


class FileCompletionTests(unittest.TestCase):
    def test_builds_complete_completion_message(self):
        details = build_file_completion_details(
            output_file=Path("saida/game_l_spanish.yml"),
            entries_total=12,
        )

        self.assertEqual(details["completion_status"], "complete")
        self.assertIn("tradução completa", details["completion_message"])
        self.assertIn("12 linhas traduzíveis processadas", details["completion_message"])

    def test_builds_partial_completion_message_with_pending_counts(self):
        details = build_file_completion_details(
            output_file=Path("saida/game_l_spanish.yml"),
            entries_total=12,
            skipped_lines=2,
            pending_untranslated=1,
            pending_suspects=3,
        )

        self.assertEqual(details["completion_status"], "partial")
        self.assertIn("tradução parcial", details["completion_message"])
        self.assertIn("2 linhas ignoradas", details["completion_message"])
        self.assertIn("1 não traduzido pendente", details["completion_message"])
        self.assertIn("3 suspeitos pendentes", details["completion_message"])

    def test_counts_skipped_lines_using_repeated_entry_count(self):
        unique_entries = [
            {"_translation_line_count": 3},
            {"_translation_line_count": 1},
        ]
        translations_by_index = {
            0: {"id": "0", "text": "A", "skipped_due_error": True},
            1: {"id": "1", "text": "B"},
        }

        self.assertEqual(
            count_skipped_translation_lines(unique_entries, translations_by_index),
            3,
        )


if __name__ == "__main__":
    unittest.main()
