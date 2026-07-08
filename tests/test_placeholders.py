import unittest

from yml_placeholders import (
    MarkerValidationError,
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


if __name__ == "__main__":
    unittest.main()
