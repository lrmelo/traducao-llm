import unittest

from yml_placeholders import (
    MarkerValidationError,
    localization_key_refs,
    protect_text,
    unprotect_text,
    validate_protected_tokens,
)


class PlaceholderTests(unittest.TestCase):
    def test_uses_ascii_markers(self):
        masked, tokens = protect_text("War with [ROOT.Char.GetName] soon", marker_group=7)

        self.assertIn("__PH_0007_000__", masked)
        self.assertEqual(tokens, [("__PH_0007_000__", "[ROOT.Char.GetName]")])

    def test_restores_valid_translation(self):
        original = "#bold Default#! for [ROOT.Char.GetName]"
        masked, tokens = protect_text(original, marker_group=12)

        restored = unprotect_text(
            masked.replace("Default", "Padrao"),
            tokens,
            source_masked_text=masked,
        )

        self.assertEqual(restored, "#bold Padrao#! for [ROOT.Char.GetName]")
        validate_protected_tokens(original, restored)

    def test_repairs_missing_boundary_markers(self):
        original = "#bold Default#!"
        masked, tokens = protect_text(original, marker_group=1)

        restored = unprotect_text("Padrao", tokens, source_masked_text=masked)

        self.assertEqual(restored, "#bold Padrao#!")
        validate_protected_tokens(original, restored)

    def test_does_not_repair_missing_middle_marker(self):
        original = "War with [ROOT.Char.GetName] soon"
        masked, tokens = protect_text(original, marker_group=2)

        with self.assertRaises(MarkerValidationError):
            unprotect_text("Guerra em breve", tokens, source_masked_text=masked)

    def test_protects_localization_key_references_inside_text(self):
        original = "Read event_key.0001.desc:0 before continuing"
        masked, tokens = protect_text(original, marker_group=3)

        self.assertIn("__PH_0003_000__", masked)
        self.assertEqual(tokens, [("__PH_0003_000__", "event_key.0001.desc:0")])

        restored = unprotect_text(
            "Leia __PH_0003_000__ antes de continuar",
            tokens,
            source_masked_text=masked,
        )

        self.assertEqual(restored, "Leia event_key.0001.desc:0 antes de continuar")
        validate_protected_tokens(original, restored)

    def test_lists_localization_key_references(self):
        self.assertEqual(
            localization_key_refs("Use CHAVE_DE_UM_EVENTO:0 and agot.event.42.t:1"),
            ["CHAVE_DE_UM_EVENTO:0", "agot.event.42.t:1"],
        )

    def test_protects_indent_newline_command_with_argument(self):
        original = "#indent_newline:2 Achievements"
        masked, tokens = protect_text(original, marker_group=4)

        self.assertEqual(tokens, [("__PH_0004_000__", "#indent_newline:2")])

        restored = unprotect_text(
            "__PH_0004_000__ Conquistas",
            tokens,
            source_masked_text=masked,
        )

        self.assertEqual(restored, "#indent_newline:2 Conquistas")
        validate_protected_tokens(original, restored)


if __name__ == "__main__":
    unittest.main()
