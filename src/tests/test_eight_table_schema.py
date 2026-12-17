import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from eight_table_converter import build_knowledge, load_eight_tables
from query_core import product_documents, search_product, search_products


class EightTableSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = load_eight_tables(ROOT / "CSV")
        cls.database = build_knowledge(ROOT / "CSV")

    def test_all_eight_tables_are_loaded(self):
        self.assertEqual(set(self.tables), {"families", "models", "variants", "specifications", "dimensions", "pins", "documents", "relationships"})

    def test_converter_preserves_canonical_counts(self):
        families = self.database["families"]
        converted_models = [m for f in families for m in f["models"]]
        converted_variants = [v for m in converted_models for v in m["variants"]]
        converted_unclassified = [v for f in families for v in f["unclassified_products"]]
        self.assertEqual(len(families), len(self.tables["families"]))
        self.assertEqual(len(converted_models), len(self.tables["models"]))
        self.assertEqual(len(converted_variants) + len(converted_unclassified), len(self.tables["variants"]))
        self.assertEqual(len(self.database["documents"]), len(self.tables["documents"]))
        attached_relationships = sum(len(f.get("documents", [])) for f in families)
        attached_relationships += sum(len(m.get("documents", [])) for m in converted_models)
        attached_relationships += sum(len(v.get("documents", [])) for v in converted_variants)
        attached_relationships += sum(len(v.get("documents", [])) for v in converted_unclassified)
        self.assertEqual(attached_relationships, len(self.tables["relationships"]))

    def test_flow_demo_board_query_and_documents(self):
        product = search_product(self.database, "104018")
        self.assertEqual(product["model"]["model_id"], "MF012")
        self.assertEqual(product["variant"]["variant_id"], "VF021")
        self.assertEqual(product["variant"]["effective_subcategory"], "Flow Evaluation Kits")
        self.assertTrue(any(d["document_id"] == "CF_D019" for d in product_documents(product)))

    def test_queries_support_name_variant_id_and_hard_subcategory(self):
        self.assertEqual(search_product(self.database, "VF028")["variant"]["order_code"], "104017")
        self.assertEqual(
            search_product(self.database, "Flow Demo Board FS7 - board without sensor")["variant"]["variant_id"],
            "VF028",
        )
        self.assertIsNone(search_product(self.database, "104018", "Flow Sensor Components"))
        kits = search_products(self.database, "Flow Evaluation Kits")
        self.assertTrue(kits)
        self.assertTrue(all(p["variant"]["effective_subcategory"] == "Flow Evaluation Kits" for p in kits))

    def test_flow_measurement_medium_inheritance_and_overrides(self):
        ool_module = search_product(self.database, "153331")
        self.assertEqual(ool_module["model"]["measurement_medium"], "liquid")
        self.assertNotIn("measurement_medium", ool_module["variant"])
        self.assertEqual(ool_module["variant"]["effective_measurement_medium"], "liquid")

        liquid_board = search_product(self.database, "104021")
        gas_board = search_product(self.database, "104018")
        board_only = search_product(self.database, "108327")
        self.assertEqual(liquid_board["model"]["measurement_medium"], "unknown")
        self.assertEqual(liquid_board["variant"]["effective_measurement_medium"], "liquid")
        self.assertEqual(gas_board["variant"]["effective_measurement_medium"], "gas")
        self.assertEqual(board_only["variant"]["effective_measurement_medium"], "unknown")

    def test_queries_support_measurement_medium_as_independent_filter(self):
        liquid = search_products(self.database, measurement_medium="liquid")
        gas = search_products(self.database, measurement_medium="gas")
        unknown = search_products(self.database, measurement_medium="unknown")
        self.assertEqual(len(liquid), 6)
        self.assertEqual(len(gas), 34)
        self.assertEqual(
            len([p for p in gas if p["family"]["category"] == "flow_sensor"]),
            27,
        )
        self.assertEqual(
            len([p for p in gas if p["family"]["category"] == "humidity_sensor"]),
            7,
        )
        self.assertEqual(len(unknown), 1)
        self.assertTrue(all(p["variant"]["effective_measurement_medium"] == "liquid" for p in liquid))
        self.assertEqual(search_product(self.database, "104021", measurement_medium="liquid")["variant"]["variant_id"], "VF023")
        self.assertIsNone(search_product(self.database, "104021", measurement_medium="gas"))


if __name__ == "__main__":
    unittest.main()
