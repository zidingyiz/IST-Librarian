from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from validate_variant_integrity import (  # noqa: E402
    DEFAULT_CSV,
    DEFAULT_JSON,
    DEFAULT_MANIFEST,
    index_variant_ids,
    json_variant_ids,
    validate,
)


EXPECTED_UNCLASSIFIED_TEMPERATURE_IDS = {
    f"T_V{number}" for number in range(349, 359)
}


class VariantDataIntegrityTests(unittest.TestCase):
    def test_csv_json_and_index_product_sets_match(self) -> None:
        result = validate(DEFAULT_CSV, DEFAULT_JSON, DEFAULT_MANIFEST)
        self.assertTrue(result["pass"], result)
        # main's M007 / V015 supplementation adds order code 103867.
        self.assertEqual(1046, result["csv_count"])
        self.assertEqual(1046, result["json_count"])
        self.assertEqual(1046, result["index_count"])
        self.assertIn("V015", json_variant_ids(DEFAULT_JSON))
        self.assertIn("V015", index_variant_ids(DEFAULT_MANIFEST))

    def test_intentionally_unclassified_temperature_products_are_indexed(self) -> None:
        self.assertTrue(
            EXPECTED_UNCLASSIFIED_TEMPERATURE_IDS.issubset(
                json_variant_ids(DEFAULT_JSON)
            )
        )
        self.assertTrue(
            EXPECTED_UNCLASSIFIED_TEMPERATURE_IDS.issubset(
                index_variant_ids(DEFAULT_MANIFEST)
            )
        )


if __name__ == "__main__":
    unittest.main()
