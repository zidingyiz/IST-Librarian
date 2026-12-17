from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "qwen_product_kb"))

from audit_measurement_medium import iter_records
from facet_registry import family_supports_facet


class MeasurementMediumAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        data = json.loads(
            (ROOT / "MVP_sensor_product_knowledge.json").read_text(
                encoding="utf-8-sig"
            )
        )
        documents = {
            str(item.get("document_id") or ""): item
            for item in data.get("documents") or []
        }
        cls.records = list(iter_records(data, documents))

    def test_known_humidity_product_is_consistent_model_inheritance(self) -> None:
        row = next(item for item in self.records if item["order_code"] == "150464")
        self.assertEqual("humidity_sensor", row["family"])
        self.assertEqual("MH001", row["model_id"])
        self.assertEqual("VH001", row["variant_id"])
        self.assertEqual("gas", row["canonical_effective"])
        self.assertEqual("Air/Gas", row["spec_value_raw"])
        self.assertEqual("gas", row["normalized_candidate"])
        self.assertEqual("model", row["spec_source_level"])
        self.assertEqual("CONSISTENT", row["classification"])
        self.assertIn("SH006@DOCH002", row["evidence_reference"])

    def test_all_seven_approved_humidity_records_are_consistent(self) -> None:
        approved = {
            "150464": ("model", "SH006@DOCH002"),
            "103590": ("model", "SH037@DOCH007"),
            "150466": ("variant", "SH063@DOCH012"),
            "153690": ("variant", "SH131@DOCH022"),
            "156389": ("variant", "SH165@DOCH029"),
            "154263": ("variant", "SH209@DOCH032"),
            "154775": ("variant", "SH222@DOCH038"),
        }
        rows = {item["order_code"]: item for item in self.records}
        for order_code, (source_level, evidence) in approved.items():
            with self.subTest(order_code=order_code):
                row = rows[order_code]
                self.assertEqual("humidity_sensor", row["family"])
                self.assertEqual("gas", row["canonical_effective"])
                self.assertEqual("Air/Gas", row["spec_value_raw"])
                self.assertEqual(source_level, row["spec_source_level"])
                self.assertEqual("CONSISTENT", row["classification"])
                self.assertIn(evidence, row["evidence_reference"])

    def test_three_humidity_review_records_remain_unmodified(self) -> None:
        expected = {
            "150468": "Special environment, oils",
            "150138": "Special environment, oils",
            "157475": "Air/Oil",
        }
        rows = {item["order_code"]: item for item in self.records}
        for order_code, raw_value in expected.items():
            with self.subTest(order_code=order_code):
                row = rows[order_code]
                self.assertEqual("", row["canonical_effective"])
                self.assertEqual(raw_value, row["spec_value_raw"])
                self.assertEqual("REVIEW_FIELD_NAME_OR_VALUE", row["classification"])

    def test_existing_canonical_only_and_no_value_are_preserved(self) -> None:
        canonical_only = [
            item for item in self.records if item["classification"] == "CANONICAL_ONLY"
        ]
        no_value = [
            item for item in self.records if item["classification"] == "NO_VALUE"
        ]
        self.assertTrue(canonical_only)
        self.assertTrue(no_value)
        self.assertTrue(
            all(item["proposed_action"].startswith("KEEP") for item in canonical_only)
        )
        self.assertTrue(
            all(item["proposed_action"] == "NO CHANGE" for item in no_value)
        )

    def test_measurement_medium_facet_remains_flow_only(self) -> None:
        self.assertTrue(family_supports_facet("flow_sensor", "measurement_medium"))
        for family in (
            "humidity_sensor",
            "temperature_sensor",
            "conductivity_sensor",
            "force_sensor",
            "bio_sensor",
            "bio_electronics",
        ):
            self.assertFalse(family_supports_facet(family, "measurement_medium"))


if __name__ == "__main__":
    unittest.main()
