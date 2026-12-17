"""Unit tests for the deterministic Planner Constraint Integrity Guard."""

from __future__ import annotations

import unittest
import json
from types import SimpleNamespace

from kb import CONDUCTIVITY_INDEX_DIR, load_index
from answer_v2 import answer_v2
from planner_constraint_guard import guard_planner_constraints
from product_filter_v2 import filter_products
from query_schema_v2 import FilterGroup, FilterOperation, QueryPlan, QueryState, SortOperation, apply_plan, build_field_registry, plan_query


REGISTRY = {field: {} for field in ("length", "width", "height", "size", "tolerance_class", "characteristics_curve")}


class PlannerConstraintGuardTests(unittest.TestCase):
    def test_epoxy_scenario_does_not_invent_dry_environment_filters(self):
        question = "电机定子绕组需要埋入式测温，传感器需要与环氧树脂一起灌封，工作温度-50~200℃"
        plan = QueryPlan(operations=[
            FilterOperation("sensor_technology", "=", "Platinum resistance temperature detector (RTD)", source_text="电机定子绕组需要埋入式测温"),
            FilterOperation("operating_temperature_range", "covers", [-50, 200], "°C", source_text="-50~200℃"),
            FilterOperation("alternative_construction", "contains", "Customer-specific sensors available upon request", source_text="与环氧树脂一起灌封"),
            FilterOperation("special_handling_requirement", "=", "Use in dry environment only", source_text="与环氧树脂一起灌封"),
            FilterOperation("chemical_application_restriction", "=", "Use in dry environment only", source_text="与环氧树脂一起灌封"),
        ])
        guarded = guard_planner_constraints(question, plan, {})
        self.assertEqual([op.field for op in guarded.operations], ["operating_temperature_range"])
        self.assertEqual(len(guarded.raw["constraint_integrity_guard"]["removed_constraints"]), 4)

    def test_pcb_mounting_does_not_imply_smd_or_calibrated_ic(self):
        question = "开发楼宇温控面板，需要室内温度测量，要求响应快，安装在PCB上"
        plan = QueryPlan(operations=[
            FilterOperation("package_type", "=", "SMD", source_text="安装在PCB上"),
            FilterOperation("sensor_technology", "=", "Fully calibrated semiconductor temperature sensor IC", source_text="室内温度测量"),
        ])
        guarded = guard_planner_constraints(question, plan, {})
        self.assertEqual(guarded.operations, [])

    def test_explicit_smd_and_ic_requirements_remain_hard_filters(self):
        plan = QueryPlan(operations=[
            FilterOperation("package_type", "=", "SMD", source_text="SMD安装在PCB上"),
            FilterOperation("sensor_technology", "=", "Fully calibrated semiconductor temperature sensor IC", source_text="校准温度传感器IC"),
        ])
        guarded = guard_planner_constraints("需要SMD安装在PCB上的校准温度传感器IC", plan, {})
        self.assertEqual([op.field for op in guarded.operations], ["package_type", "sensor_technology"])

    def test_tsic_digital_capability_spans_multiple_product_fields(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        registry = build_field_registry(manifest, "temperature_sensor")
        plan = QueryPlan(category="temperature_sensor", operations=[
            FilterOperation("sensor_technology", "=", "Fully calibrated semiconductor temperature sensor IC", source_text="Tsic"),
            FilterOperation("output_signal", "=", "Digital ZACWire", source_text="输出信号为数字信号"),
            FilterOperation("output_signal_family", "contains", "digital", source_text="输出信号为数字信号"),
        ])
        guarded = guard_planner_constraints("帮我找一款Tsic 输出信号为数字信号的温度传感器", plan, registry)
        products = filter_products(manifest, apply_plan(QueryState(), guarded))
        self.assertEqual({p["order_code"] for p in products}, {
            "103482", "103483", "103494", "103489", "103490", "103493",
        })

    def test_answer_keeps_filtered_products_when_optional_sort_columns_are_missing(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        state = QueryState(category="temperature_sensor", filters=[
            FilterOperation("operating_temperature_range", "covers", [-40, 150], "°C"),
            FilterOperation("length", "<=", 2.5, "mm"),
            FilterOperation("width", "<=", 1.6, "mm"),
            FilterOperation("height", "<=", 1.1, "mm"),
        ], select_fields=["chip_size", "operating_temperature_range"],
            sort=[SortOperation("package_height", "asc", "min")],
            scenario="小尺寸测温")
        products = filter_products(manifest, state)
        self.assertEqual(len(products), 29)
        captured = {}
        def create(**kwargs):
            captured["messages"] = kwargs["messages"]
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="已找到候选。"))])
        settings = SimpleNamespace(chat_model="test", client=lambda: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ))
        answer_v2("小尺寸测温", state, products, [], settings, manifest)
        self.assertIn(products[0]["product_name"], captured["messages"][-1]["content"])

    def test_epoxy_answer_keeps_temperature_candidates_without_claiming_compatibility(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        state = QueryState(category="temperature_sensor", filters=[
            FilterOperation("operating_temperature_range", "covers", [-50, 200], "°C"),
        ], scenario="电机定子绕组埋入式测温，与环氧树脂一起灌封")
        products = filter_products(manifest, state)
        self.assertEqual(len(products), 792)
        answer = answer_v2(
            "电机定子绕组需要埋入式测温，传感器需要与环氧树脂一起灌封，工作温度-50~200℃",
            state, products, [], SimpleNamespace(), manifest,
        )
        self.assertIn("792 款", answer)
        self.assertIn(products[0]["product_name"], answer)
        self.assertIn("不能确认", answer)
        self.assertNotIn("长期稳定性", answer)

    def test_dimension_answer_uses_actual_dimensions_not_empty_package_columns(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        state = QueryState(category="temperature_sensor", filters=[
            FilterOperation("operating_temperature_range", "covers", [-40, 150], "°C"),
            FilterOperation("length", "<=", 2.5, "mm"),
            FilterOperation("width", "<=", 1.6, "mm"),
            FilterOperation("height", "<=", 1.1, "mm"),
        ], sort=[SortOperation("package_height", "asc", "min")], scenario="小尺寸测温")
        products = filter_products(manifest, state)
        answer = answer_v2(
            "尺寸不能超过2.5×1.6×1.1 mm，需要测量-40~150℃温度",
            state, products, [], SimpleNamespace(), manifest,
        )
        self.assertIn("29 款", answer)
        self.assertIn(products[0]["product_name"], answer)
        self.assertIn("1.6 mm", answer)
        self.assertNotIn("Package Height", answer)

    def test_sample_order_answer_does_not_invent_orderability(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        state = QueryState(category="conductivity_sensor", filters=[
            FilterOperation("order_code", "=", "103858"),
        ])
        products = filter_products(manifest, state)
        answer = answer_v2(
            "Ok, I want to order 3 pcs for samples, how can I do that",
            state, products, [], SimpleNamespace(), manifest,
        )
        self.assertIn("103858", answer)
        self.assertIn("does not specify", answer)
        self.assertIn("cannot confirm", answer)
        self.assertNotIn("supports sample ordering", answer)
        self.assertNotIn("can directly order", answer)

    def test_china_contact_answer_stays_within_documentation(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        state = QueryState(category="conductivity_sensor", filters=[
            FilterOperation("order_code", "=", "103858"),
        ])
        products = filter_products(manifest, state)
        answer = answer_v2(
            "share contact for China", state, products, [], SimpleNamespace(), manifest,
        )
        self.assertIn("does not provide", answer)
        self.assertIn("cannot be confirmed", answer)

    def test_bare_iec_standard_keeps_all_pt100_and_pt1000_classes(self):
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        question = "需要测量最高850°C的工业设备温度，并满足IEC60751标准，应该选择PT100还是PT1000?"
        for inferred_class in ("IEC 60751 F0.15", "IEC 60751"):
            with self.subTest(inferred_class=inferred_class):
                payload = {
                    "operations": [
                        {"field": "operating_temperature_range", "operator": "contains", "value": 850, "unit": "°C"},
                        {"field": "tolerance_class", "operator": "=", "value": inferred_class},
                    ],
                }
                completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                    content=json.dumps(payload, ensure_ascii=False)
                ))])
                settings = SimpleNamespace(
                    classifier_model="test",
                    client=lambda: SimpleNamespace(chat=SimpleNamespace(
                        completions=SimpleNamespace(create=lambda **_kwargs: completion)
                    )),
                )
                plan = plan_query(question, QueryState(), settings, manifest, resolved_category="temperature_sensor")
                state = apply_plan(QueryState(), plan)
                self.assertEqual(len(filter_products(manifest, state)), 12)
                self.assertNotIn("tolerance_class", {op.field for op in plan.operations})
                self.assertFalse(any(
                    condition.field == "tolerance_class"
                    for group in plan.filter_groups for condition in group.conditions
                ))

    def test_recovers_all_dimensions_from_explicit_maximum_triple(self):
        plan = guard_planner_constraints(
            "安装空间有限，尺寸不能超过2.5×1.6×1.1 mm", QueryPlan(), REGISTRY
        )
        self.assertEqual(
            [(op.field, op.operator, op.value, op.unit) for op in plan.operations],
            [("length", "<=", 2.5, "mm"), ("width", "<=", 1.6, "mm"), ("height", "<=", 1.1, "mm")],
        )
        self.assertEqual(plan.raw["constraint_integrity_guard"]["status"], "repaired")

    def test_supports_x_star_and_by_separators(self):
        for text in ("maximum 2.5 x 1.6 x 1.1 mm", "max 2.5*1.6*1.1 mm", "up to 2.5 by 1.6 by 1.1 mm"):
            with self.subTest(text=text):
                plan = guard_planner_constraints(text, QueryPlan(), REGISTRY)
                self.assertEqual({op.field for op in plan.operations}, {"length", "width", "height"})

    def test_recovers_only_missing_dimension_without_duplicates(self):
        plan = QueryPlan(operations=[
            FilterOperation("length", "<=", 2.5, "mm"),
            FilterOperation("width", "<=", 1.6, "mm"),
        ])
        guarded = guard_planner_constraints("最大尺寸2.5×1.6×1.1毫米", plan, REGISTRY)
        self.assertEqual([op.field for op in guarded.operations].count("length"), 1)
        self.assertEqual([op.field for op in guarded.operations].count("width"), 1)
        self.assertEqual([op.field for op in guarded.operations].count("height"), 1)
        self.assertEqual(len(guarded.raw["constraint_integrity_guard"]["recovered_constraints"]), 1)

    def test_complete_dimension_plan_is_unchanged(self):
        operations = [
            FilterOperation("length", "<=", 2.5, "mm"),
            FilterOperation("width", "<=", 1.6, "mm"),
            FilterOperation("height", "<=", 1.1, "mm"),
        ]
        plan = guard_planner_constraints("尺寸不得超过2.5X1.6X1.1mm", QueryPlan(operations=operations), REGISTRY)
        self.assertEqual(plan.operations, operations)
        self.assertEqual(plan.raw["constraint_integrity_guard"]["status"], "pass")

    def test_removes_size_code_for_physical_dimension_intent(self):
        plan = QueryPlan(
            operations=[FilterOperation("size", "=", "2.5×1.6×1.1 mm")],
            sort=[SortOperation("package_height", "asc", "min")],
        )
        guarded = guard_planner_constraints("尺寸不能超过2.5×1.6×1.1 mm", plan, REGISTRY)
        self.assertNotIn("size", {op.field for op in guarded.operations})
        self.assertEqual(guarded.sort, [])
        self.assertTrue(guarded.raw["constraint_integrity_guard"]["unsupported_constraints"])

    def test_removes_invented_tolerance_for_bare_iec_standard(self):
        for value in ("IEC 60751", "IEC 60751 F0.3"):
            with self.subTest(value=value):
                plan = QueryPlan(operations=[FilterOperation("tolerance_class", "=", value)])
                guarded = guard_planner_constraints("需要符合 IEC 60751 的铂电阻", plan, REGISTRY)
                self.assertEqual(guarded.operations, [])
                self.assertEqual(guarded.raw["constraint_integrity_guard"]["status"], "repaired")

    def test_removes_invented_tolerance_inside_group(self):
        plan = QueryPlan(filter_groups=[FilterGroup("t", [FilterOperation("tolerance_class", "=", "F0.3")])])
        guarded = guard_planner_constraints("IEC60751 标准温度传感器", plan, REGISTRY)
        self.assertEqual(guarded.filter_groups, [])

    def test_removes_iec_standard_mapped_to_characteristics_curve(self):
        operation = FilterOperation("characteristics_curve", "=", "IEC 60751")
        plan = guard_planner_constraints(
            "满足IEC60751标准的PT100", QueryPlan(operations=[operation]), REGISTRY
        )
        self.assertEqual(plan.operations, [])
        self.assertEqual(plan.raw["constraint_integrity_guard"]["status"], "repaired")

    def test_preserves_explicit_tolerance_class(self):
        operation = FilterOperation("tolerance_class", "=", "IEC 60751 F0.3")
        plan = guard_planner_constraints(
            "需要符合 IEC 60751 F0.3 的铂电阻", QueryPlan(operations=[operation]), REGISTRY
        )
        self.assertEqual(plan.operations, [operation])
        self.assertEqual(plan.raw["constraint_integrity_guard"]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
