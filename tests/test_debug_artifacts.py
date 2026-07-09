import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import translate_yml_ollama_v3 as translator


def make_placeholder_item():
    return {
        "id": "0",
        "text": "War with __PH_0000_000__ soon",
        "_original_text": "War with [ROOT.Char.GetName] soon",
        "_tokens": [("__PH_0000_000__", "[ROOT.Char.GetName]")],
        "_translation_line_count": 1,
        "_line_index": 0,
        "_line_indexes": [0],
        "_source_line": 'war_key:0 "War with [ROOT.Char.GetName] soon"',
    }


class DebugArtifactTests(unittest.TestCase):
    def test_does_not_save_invalid_response_when_retry_succeeds(self):
        invalid_response = json.dumps({"items": [{"id": "0", "text": "Guerra em breve"}]})
        valid_response = json.dumps(
            {"items": [{"id": "0", "text": "Guerra com __PH_0000_000__ em breve"}]}
        )
        responses = [invalid_response, valid_response]

        def fake_request_chat_content(**kwargs):
            return responses.pop(0)

        with tempfile.TemporaryDirectory() as temp_dir:
            debug_dir = Path(temp_dir)
            with patch.object(translator, "request_chat_content", side_effect=fake_request_chat_content):
                with patch.object(translator.time, "sleep", return_value=None):
                    result = translator.call_ollama(
                        model="fake",
                        batch=[make_placeholder_item()],
                        temperature=0,
                        num_ctx=4096,
                        retries=2,
                        debug_dir=debug_dir,
                        strict_placeholders=True,
                    )

            self.assertEqual(
                result,
                [{"id": "0", "text": "Guerra com [ROOT.Char.GetName] em breve"}],
            )
            self.assertEqual(list(debug_dir.glob("ollama_resposta_invalida_*")), [])
            self.assertFalse((debug_dir / "linhas_problematicas_ignoradas.txt").exists())

    def test_final_skipped_item_report_keeps_last_invalid_response(self):
        invalid_response = json.dumps({"items": [{"id": "0", "text": "Guerra em breve"}]})

        def fake_request_chat_content(**kwargs):
            return invalid_response

        with tempfile.TemporaryDirectory() as temp_dir:
            debug_dir = Path(temp_dir)
            with patch.object(translator, "request_chat_content", side_effect=fake_request_chat_content):
                with patch.object(translator.time, "sleep", return_value=None):
                    result = translator.translate_chunk_with_fallback(
                        model="fake",
                        batch=[make_placeholder_item()],
                        temperature=0,
                        num_ctx=4096,
                        retries=1,
                        debug_dir=debug_dir,
                        strict_placeholders=True,
                        input_file=Path("input.yml"),
                        skip_failed_items=True,
                    )

            self.assertEqual(
                result,
                [
                    {
                        "id": "0",
                        "text": "War with [ROOT.Char.GetName] soon",
                        "skipped_due_error": True,
                    }
                ],
            )
            self.assertEqual(list(debug_dir.glob("ollama_resposta_invalida_*")), [])

            report_path = debug_dir / "linhas_problematicas_ignoradas.txt"
            self.assertTrue(report_path.exists())
            report = report_path.read_text(encoding="utf-8")
            self.assertIn("Ultima resposta invalida do modelo:", report)
            self.assertIn(invalid_response, report)


if __name__ == "__main__":
    unittest.main()
