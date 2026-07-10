import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from repair_yml_key_refs import (
    repair_key_references_in_text,
    repair_translation_tree,
)


class RepairYmlKeyRefsTests(unittest.TestCase):
    def test_repairs_changed_key_like_reference(self):
        repaired, info = repair_key_references_in_text(
            "Original text event_key.0001.desc:0 more text",
            "Texto traduzido chave_evento.0001.desc:0 mais texto",
        )

        self.assertEqual(
            repaired,
            "Texto traduzido event_key.0001.desc:0 mais texto",
        )
        self.assertEqual(info["status"], "corrigido")
        self.assertFalse(info["needs_review"])

    def test_appends_missing_reference_and_marks_for_review(self):
        repaired, info = repair_key_references_in_text(
            "Original text event_key.0001.desc:0 more text",
            "Texto traduzido sem a referencia",
        )

        self.assertEqual(
            repaired,
            "Texto traduzido sem a referencia event_key.0001.desc:0",
        )
        self.assertEqual(info["status"], "corrigido_revisar")
        self.assertTrue(info["needs_review"])

    def test_retranslates_problematic_lines_into_new_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            original = root / "original" / "localization" / "english"
            translated = root / "translated" / "localization" / "spanish"
            output = root / "output"
            debug = root / "debug"
            original.mkdir(parents=True)
            translated.mkdir(parents=True)

            original_file = original / "events_l_english.yml"
            translated_file = translated / "events_l_spanish.yml"
            original_file.write_text(
                'l_english:\n event_desc:0 "Read event_key.0001.desc:0 now"\n',
                encoding="utf-8",
            )
            translated_file.write_text(
                'l_spanish:\n event_desc:0 "Leia chave_evento.0001.desc:0 agora"\n',
                encoding="utf-8",
            )

            def fake_translate_chunk_with_fallback(**kwargs):
                batch = kwargs["batch"]
                self.assertEqual(batch[0]["_original_text"], "Read event_key.0001.desc:0 now")
                return [{"id": batch[0]["id"], "text": "Leia event_key.0001.desc:0 agora"}]

            with patch(
                "repair_yml_key_refs.translate_chunk_with_fallback",
                side_effect=fake_translate_chunk_with_fallback,
            ):
                summary = repair_translation_tree(
                    original_root=root / "original",
                    translated_root=root / "translated",
                    output_root=output,
                    target_language="spanish",
                    debug_dir=debug,
                )

            repaired_file = output / "localization" / "spanish" / "events_l_spanish.yml"
            self.assertTrue(repaired_file.exists())
            self.assertIn(
                'event_desc:0 "Leia event_key.0001.desc:0 agora"',
                repaired_file.read_text(encoding="utf-8"),
            )
            self.assertEqual(summary["files_repaired"], 1)
            self.assertEqual(summary["lines_detected"], 1)
            self.assertEqual(summary["lines_retranslated"], 1)
            self.assertEqual(summary["fallback_repairs"], 0)
            self.assertTrue((debug / "reparo_referencias_chaves.txt").exists())

    def test_uses_mechanical_fallback_when_retranslation_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            original = root / "original" / "localization" / "english"
            translated = root / "translated" / "localization" / "spanish"
            output = root / "output"
            debug = root / "debug"
            original.mkdir(parents=True)
            translated.mkdir(parents=True)

            original_file = original / "events_l_english.yml"
            translated_file = translated / "events_l_spanish.yml"
            original_file.write_text(
                'l_english:\n event_desc:0 "Read event_key.0001.desc:0 now"\n',
                encoding="utf-8",
            )
            translated_file.write_text(
                'l_spanish:\n event_desc:0 "Leia chave_evento.0001.desc:0 agora"\n',
                encoding="utf-8",
            )

            def fake_translate_chunk_with_fallback(**kwargs):
                batch = kwargs["batch"]
                return [
                    {
                        "id": batch[0]["id"],
                        "text": batch[0]["_original_text"],
                        "skipped_due_error": True,
                    }
                ]

            with patch(
                "repair_yml_key_refs.translate_chunk_with_fallback",
                side_effect=fake_translate_chunk_with_fallback,
            ):
                summary = repair_translation_tree(
                    original_root=root / "original",
                    translated_root=root / "translated",
                    output_root=output,
                    target_language="spanish",
                    debug_dir=debug,
                )

            repaired_file = output / "localization" / "spanish" / "events_l_spanish.yml"
            self.assertIn(
                'event_desc:0 "Leia event_key.0001.desc:0 agora"',
                repaired_file.read_text(encoding="utf-8"),
            )
            self.assertEqual(summary["lines_retranslated"], 0)
            self.assertEqual(summary["fallback_repairs"], 1)
            self.assertEqual(summary["lines_needing_review"], 1)


if __name__ == "__main__":
    unittest.main()
