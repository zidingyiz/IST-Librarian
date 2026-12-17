"""Regression coverage for the Flow-to-main Query Schema V2 cherry-pick."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from answer_v2 import _facet_status_notice, answer_v2
from kb import CONDUCTIVITY_INDEX_DIR, load_index
from product_filter_v2 import _matches, filter_products, sort_products
from question_classifier import classify_sensor_category
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryState,
    QueryPlan,
    SortOperation,
    apply_adjustment_option,
    apply_plan,
    build_field_registry,
    plan_query,
    remove_active_conditions,
)
from catalog_scope import apply_scope_to_query_state, apply_user_scope_selections, build_scope_state
from temperature_subcategory import RTD_SUBCATEGORY
from v2_pipeline import (
    _lock_relative_product_selection,
    _narrowing_followup_keeps_category,
    run_v2_state,
)


class _QueuedCompletions:
    def __init__(self, payloads: list[dict]):
        self.payloads = iter(payloads)

    def create(self, **_kwargs):
        content = json.dumps(next(self.payloads), ensure_ascii=False)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


class _PlanningSettings:
    classifier_model = "test-classifier"
    planner_model = "test-planner"

    def __init__(self, payloads: list[dict]):
        completions = _QueuedCompletions(payloads)
        self._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

    def client(self):
        return self._client


class QuerySchemaCherryPickRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.vectors = load_index(CONDUCTIVITY_INDEX_DIR)

    def test_temperature_query_plans_zero_celsius_as_structured_filter(self):
        settings = _PlanningSettings(
            [
                {
                    "operations": [
                        {
                            "action": "add",
                            "field": "operating_temperature_range",
                            "operator": "contains",
                            "value": 0,
                            "unit": "°C",
                            "source_text": "0摄氏度",
                        }
                    ],
                    "filter_groups": [],
                    "select_fields": [],
                    "sort": [],
                    "scenario": None,
                    "scenario_action": "keep",
                },
            ]
        )
        scope = build_scope_state("找一款可在0摄氏度工作的温度传感器", "temperature_sensor")
        apply_user_scope_selections(scope, {"subcategory": {"mode": "all", "values": []}})
        scoped_state = apply_scope_to_query_state(QueryState(), scope)
        plan = plan_query(
            "找一款可在0摄氏度工作的温度传感器",
            scoped_state,
            settings,
            self.manifest,
            resolved_category="temperature_sensor",
        )
        state = apply_plan(scoped_state, plan)
        self.assertEqual("temperature_sensor", state.category)
        self.assertTrue(
            any(
                item.field == "operating_temperature_range"
                and item.operator == "contains"
                and item.value == 0
                and item.unit == "°C"
                for item in state.filters
            )
        )
        self.assertTrue(filter_products(self.manifest, state))

    def test_english_split_contains_range_is_merged_into_one_cover_filter(self):
        settings = _PlanningSettings([{
            "operations": [
                {"field": "conductivity_range", "operator": "contains", "value": 10, "unit": "mS/cm", "source_text": "10 to 100 mS"},
                {"field": "conductivity_range", "operator": "contains", "value": 100, "unit": "mS/cm", "source_text": "10 to 100 mS"},
            ]
        }])
        plan = plan_query(
            "i need a conductivity sensor that can operate within 10 to 100 mS",
            QueryState(category="conductivity_sensor"), settings, self.manifest,
            resolved_category="conductivity_sensor",
        )
        self.assertEqual(len(plan.operations), 1)
        self.assertEqual(plan.operations[0].operator, "covers")
        self.assertEqual(plan.operations[0].value, [10.0, 100.0])

    def test_single_endpoint_from_explicit_interval_recovers_both_ends(self):
        settings = _PlanningSettings([{
            "operations": [{
                "field": "measuring_humidity_range",
                "operator": "contains",
                "value": 90,
                "unit": "%RH",
                "source_text": "测量范围覆盖 10–90 %RH",
            }]
        }])
        plan = plan_query(
            "测量范围覆盖 10–90 %RH",
            QueryState(category="humidity_sensor"), settings, self.manifest,
            resolved_category="humidity_sensor",
        )
        self.assertEqual(1, len(plan.operations))
        self.assertEqual("covers", plan.operations[0].operator)
        self.assertEqual([10.0, 90.0], plan.operations[0].value)

    def test_split_temperature_range_with_distinct_sources_is_merged(self):
        settings = _PlanningSettings([{
            "operations": [
                {
                    "field": "operating_temperature_range",
                    "operator": "contains",
                    "value": -200,
                    "unit": "°C",
                    "source_text": "-200",
                },
                {
                    "field": "operating_temperature_range",
                    "operator": "contains",
                    "value": 900,
                    "unit": "°C",
                    "source_text": "900°C",
                },
            ]
        }])
        plan = plan_query(
            "找工作温度覆盖 -200 到 900°C 的 Pt1000。",
            QueryState(category="temperature_sensor"), settings, self.manifest,
            resolved_category="temperature_sensor",
        )
        temperature_filters = [
            op for op in plan.operations
            if op.field == "operating_temperature_range"
        ]
        self.assertEqual(1, len(temperature_filters))
        self.assertEqual("covers", temperature_filters[0].operator)
        self.assertEqual([-200.0, 900.0], temperature_filters[0].value)

    def test_scalar_width_supports_range_endpoint_operator(self):
        product = {
            "facts": [{"parameter": "Width", "value": 9, "unit": "mm"}],
        }
        self.assertTrue(_matches(product, FilterOperation(
            field="width", operator="max<=", value=10, unit="mm",
        )))
        self.assertFalse(_matches(product, FilterOperation(
            field="width", operator="max<=", value=8, unit="mm",
        )))

    def test_humidity_range_recovers_both_ends_when_planner_source_has_only_upper_bound(self):
        settings = _PlanningSettings([{
            "operations": [{
                "field": "measuring_humidity_range",
                "operator": "contains",
                "value": 95,
                "unit": "%RH",
                "source_text": "95%RH",
            }]
        }])
        plan = plan_query(
            "测量范围要覆盖 20%RH 到 95%RH。",
            QueryState(category="humidity_sensor"), settings, self.manifest,
            resolved_category="humidity_sensor",
        )
        operation = next(op for op in plan.operations if op.field == "measuring_humidity_range")
        self.assertEqual("covers", operation.operator)
        self.assertEqual([20, 95], operation.value)

    def test_force_zero_to_max_range_keeps_full_interval(self):
        settings = _PlanningSettings([{
            "operations": [{
                "field": "force_range", "operator": "covers", "value": [0, 20],
                "unit": "N", "source_text": "量程覆盖 0 到 20 N",
            }]
        }])
        plan = plan_query(
            "找量程覆盖 0 到 20 N 的力传感器。",
            QueryState(category="force_sensor"), settings, self.manifest,
            resolved_category="force_sensor",
        )
        operation = next(op for op in plan.operations if op.field == "force_range")
        self.assertEqual("covers", operation.operator)
        self.assertEqual([0, 20], operation.value)
        state = apply_plan(QueryState(category="force_sensor"), plan)
        self.assertTrue(filter_products(self.manifest, state))

    def test_display_only_fields_do_not_become_guessed_filters(self):
        settings = _PlanningSettings([{
            "operations": [
                {"field": "force_range", "operator": "covers", "value": [0, 50], "unit": "N", "source_text": "量程包含 0 到 50 N"},
                {"field": "direction_of_force", "operator": "=", "value": "Perpendicular to sensor plane", "source_text": "显示受力方向"},
                {"field": "mounting", "operator": "=", "value": "Designed for installation in Ø12 mm blind hole", "source_text": "安装方式"},
            ],
            "select_fields": ["direction_of_force", "mounting"],
        }])
        plan = plan_query(
            "输液泵堵塞监测需要量程包含 0 到 50 N 的力传感器，并显示受力方向和安装方式。",
            QueryState(category="force_sensor"), settings, self.manifest,
            resolved_category="force_sensor",
        )
        self.assertEqual({"direction_of_force", "mounting"}, set(plan.select_fields))
        self.assertFalse(any(op.field in plan.select_fields for op in plan.operations))
        force = next(op for op in plan.operations if op.field == "force_range")
        self.assertEqual(("covers", [0, 50]), (force.operator, force.value))

    def test_maximum_pressure_never_becomes_supply_voltage(self):
        settings = _PlanningSettings([{
            "operations": [],
            "select_fields": [
                "maximal_supply_voltage",
                "digital_interface",
                "operating_temperature_range",
            ],
        }])
        plan = plan_query(
            "请显示最大压力、数字接口和工作温度。",
            QueryState(category="humidity_sensor"), settings, self.manifest,
            resolved_category="humidity_sensor",
        )
        self.assertNotIn("maximal_supply_voltage", plan.select_fields)
        self.assertIn("digital_interface", plan.select_fields)
        self.assertIn("operating_temperature_range", plan.select_fields)

    def test_explicit_temperature_point_is_recovered_when_planner_omits_it(self):
        settings = _PlanningSettings([{
            "operations": [],
            "sort": [{
                "field": "operating_temperature_range",
                "direction": "desc",
                "metric": "max",
            }],
        }])
        plan = plan_query(
            "哪些流量产品的工作温度范围包含 140°C？请按最高工作温度从高到低排列。",
            QueryState(category="flow_sensor"), settings, self.manifest,
            resolved_category="flow_sensor",
        )
        recovered = next(op for op in plan.operations if op.field == "operating_temperature_range")
        self.assertEqual("contains", recovered.operator)
        self.assertEqual(140, recovered.value)

    def test_temperature_upper_bound_uses_range_maximum(self):
        settings = _PlanningSettings([{
            "operations": [{
                "field": "operating_temperature_range",
                "operator": ">=",
                "value": 100,
                "unit": "°C",
                "source_text": "工作温度上限不低于 100°C",
            }]
        }])
        plan = plan_query(
            "工作温度上限不低于 100°C",
            QueryState(category="conductivity_sensor"), settings, self.manifest,
            resolved_category="conductivity_sensor",
        )
        operation = next(op for op in plan.operations if op.field == "operating_temperature_range")
        self.assertEqual("max>=", operation.operator)
        state = apply_plan(QueryState(category="conductivity_sensor"), plan)
        self.assertTrue(filter_products(self.manifest, state))

    def test_form_switch_removes_old_product_name_artifact(self):
        stale = QueryState(
            category="humidity_sensor",
            structured_facets={"subcategory": "Humidity Sensors, Capacitive Components"},
            filters=[FilterOperation(
                "product_name", "contains", "humidity sensor element",
                source_text="humidity sensor element",
            )],
        )
        updated = apply_plan(stale, QueryPlan(
            category="humidity_sensor",
            subcategory="Humidity Modules",
            subcategory_action="replace",
        ))
        self.assertEqual("Humidity Modules", updated.structured_facets["subcategory"])
        self.assertFalse(updated.filters)

    def test_s15_calibrated_words_set_temperature_subcategory(self):
        settings = _PlanningSettings([{
            "operations": [
                {
                    "field": "sensor_technology", "operator": "=",
                    "value": "Fully calibrated semiconductor temperature sensor IC",
                    "source_text": "已经校准",
                },
                {
                    "field": "output_signal_type", "operator": "=",
                    "value": "Digital", "source_text": "数字输出",
                },
                {
                    "field": "measurement_range", "operator": "contains",
                    "value": 100, "unit": "°C",
                    "source_text": "测量范围包含 -20°C 和 100°C",
                },
            ]
        }])
        plan = plan_query(
            "需要已经校准、数字输出、测量范围包含 -20°C 和 100°C 的温度传感器元件。",
            QueryState(category="temperature_sensor"), settings, self.manifest,
            resolved_category="temperature_sensor",
        )
        self.assertEqual(
            "Calibrated Digital Temperature Sensors Components",
            plan.subcategory,
        )
        self.assertEqual("replace", plan.subcategory_action)
        range_filter = next(op for op in plan.operations if op.field == "measurement_range")
        self.assertEqual("covers", range_filter.operator)
        self.assertEqual([-20.0, 100.0], range_filter.value)

    def test_humidity_element_uses_subcategory_not_product_name(self):
        settings = _PlanningSettings([{
            "operations": [{
                "field": "product_name", "operator": "contains",
                "value": "humidity sensor element",
                "source_text": "湿度传感器元件",
            }]
        }])
        plan = plan_query(
            "我需要湿度传感器元件",
            QueryState(category="humidity_sensor"), settings, self.manifest,
            resolved_category="humidity_sensor",
        )
        self.assertEqual("Humidity Sensors, Capacitive Components", plan.subcategory)
        self.assertFalse(any(op.field == "product_name" for op in plan.operations))

    def test_flow_module_uses_subcategory(self):
        settings = _PlanningSettings([{"operations": []}])
        plan = plan_query(
            "给计量泵找一个测液体的流量模块，我要模块，不要裸传感元件。",
            QueryState(category="flow_sensor"), settings, self.manifest,
            resolved_category="flow_sensor",
        )
        self.assertEqual("Flow Sensor Modules", plan.subcategory)

    def test_gas_flow_product_phrase_sets_measurement_medium(self):
        settings = _PlanningSettings([{"operations": []}])
        plan = plan_query(
            "请比较有响应时间资料的气体流量产品。",
            QueryState(category="flow_sensor"), settings, self.manifest,
            resolved_category="flow_sensor",
        )
        medium = next(op for op in plan.operations if op.field == "measurement_medium")
        self.assertEqual("gas", medium.value)

    def test_facet_status_notice_reports_all_flow_combinations(self):
        neither = _facet_status_notice(QueryState(category="flow_sensor"), "查流量传感器")
        self.assertIn("未限定产品子类别", neither)
        self.assertIn("未限定测量介质", neither)
        sub_only = _facet_status_notice(QueryState(
            category="flow_sensor", structured_facets={"subcategory": "Flow Sensor Modules"}
        ), "查流量传感器")
        self.assertIn("Flow Sensor Modules", sub_only)
        self.assertIn("未限定测量介质", sub_only)
        medium_only = _facet_status_notice(QueryState(
            category="flow_sensor", structured_facets={"measurement_medium": "gas"}
        ), "查流量传感器")
        self.assertIn("未限定产品子类别", medium_only)
        self.assertIn("测量介质为 **气体**", medium_only)
        both = _facet_status_notice(QueryState(
            category="flow_sensor", structured_facets={
                "subcategory": "Flow Sensor Modules", "measurement_medium": "liquid"
            }
        ), "查流量传感器")
        self.assertIn("Flow Sensor Modules", both)
        self.assertIn("测量介质为 **液体**", both)

    def test_non_flow_facet_status_notice_reports_selected_or_unrestricted(self):
        selected = _facet_status_notice(QueryState(
            category="humidity_sensor", structured_facets={"subcategory": "Humidity Modules"}
        ), "查湿度传感器")
        self.assertIn("Humidity Modules", selected)
        unrestricted = _facet_status_notice(QueryState(category="humidity_sensor"), "查湿度传感器")
        self.assertIn("未限定产品子类别", unrestricted)

    def test_missing_maximum_pressure_is_stated_without_voltage_substitution(self):
        state = QueryState(
            category="humidity_sensor",
            select_fields=["digital_interface", "operating_temperature_range"],
        )
        products = filter_products(self.manifest, state)
        answer = answer_v2(
            "请显示最大压力、数字接口和工作温度。",
            state,
            products,
            [],
            SimpleNamespace(),
            self.manifest,
        )
        self.assertIn("未提供统一的“最大压力”字段", answer)
        self.assertNotIn("maximal_supply_voltage", answer)

    def test_select_first_result_locks_order_code(self):
        state = QueryState(
            category="conductivity_sensor",
            sort=[SortOperation("wire_length", "desc", "max")],
        )
        expected = next(
            product for product in sort_products(filter_products(self.manifest, state), state)
            if str(product.get("order_code") or "").strip().casefold()
            not in {"", "on_request", "on request", "n/a", "-"}
        )
        plan = _lock_relative_product_selection(
            "选择排在第一位且有订货号的产品。",
            state,
            self.manifest,
            QueryPlan(category="conductivity_sensor", limit=1),
        )
        self.assertEqual(10, plan.limit)
        self.assertEqual(1, len(plan.operations))
        self.assertEqual("order_code", plan.operations[0].field)
        self.assertEqual(str(expected["order_code"]), plan.operations[0].value)

    def test_explicit_narrowing_followup_keeps_active_category(self):
        state = QueryState(category="conductivity_sensor")
        self.assertTrue(_narrowing_followup_keeps_category(
            "I want now to further narrow down to LFS sensors", state
        ))
        self.assertTrue(_narrowing_followup_keeps_category(
            "Now I want only sensors with long wires", state
        ))
        self.assertFalse(_narrowing_followup_keeps_category(
            "Now I want a flow sensor", state
        ))

    def test_operating_temperature_followup_keeps_flow_category(self):
        resolution = classify_sensor_category(
            "我想要温度工作范围在20-100°C",
            self.manifest,
            _PlanningSettings([{
                "sensor_type": "temperature_sensor",
                "category_action": None,
                "confidence": 0.9,
            }]),
            current_category="flow_sensor",
        )
        self.assertEqual(resolution.sensor_type, "flow_sensor")
        self.assertIsNone(resolution.category_action)

    def test_explicit_sensor_family_switch_replaces_category(self):
        resolution = classify_sensor_category(
            "现在改查温度传感器",
            self.manifest,
            _PlanningSettings([]),
            current_category="flow_sensor",
        )
        self.assertEqual(resolution.sensor_type, "temperature_sensor")
        self.assertEqual(resolution.category_action, "replace")

    def test_category_switch_clears_previous_family_constraints(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={
                "subcategory": "Flow Sensor Components",
                "measurement_medium": "liquid",
            },
            filters=[FilterOperation("flow_range", "contains", 5, "ml/min")],
        )
        switched = apply_plan(
            state,
            QueryPlan(
                category="temperature_sensor",
                category_action="replace",
            ),
        )
        self.assertEqual(switched.category, "temperature_sensor")
        self.assertEqual(switched.structured_facets, {})
        self.assertEqual(switched.filters, [])

    def test_multiple_groups_apply_and_selected_group_is_really_removed(self):
        state = QueryState(
            category="flow_sensor",
            filter_groups=[
                FilterGroup(
                    group_id="orders",
                    conditions=[
                        FilterOperation("order_code", "=", "155846"),
                        FilterOperation("order_code", "=", "104999"),
                    ],
                ),
                FilterGroup(
                    group_id="models",
                    conditions=[FilterOperation("model_name", "=", "SFS01")],
                ),
            ],
        )
        narrowed = filter_products(self.manifest, state)
        relaxed = remove_active_conditions(state, group_ids={"models"})
        relaxed_products = filter_products(self.manifest, relaxed)
        self.assertLessEqual(len(narrowed), len(relaxed_products))
        self.assertNotIn("models", {item.group_id for item in relaxed.filter_groups})
        self.assertIn("orders", {item.group_id for item in relaxed.filter_groups})

    def test_selected_structured_facet_is_removed_without_touching_other_conditions(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={
                "subcategory": ["Flow Sensor Modules"],
                "measurement_medium": ["gas"],
            },
            filters=[FilterOperation("flow_rate", ">=", 10)],
        )

        relaxed = remove_active_conditions(
            state,
            facet_names={"measurement_medium"},
        )

        self.assertEqual(
            {"subcategory": ["Flow Sensor Modules"]},
            relaxed.structured_facets,
        )
        self.assertEqual(1, len(relaxed.filters))
        self.assertIn("measurement_medium", state.structured_facets)

    def test_multi_turn_add_keeps_previous_condition(self):
        first = apply_plan(
            QueryState(category="temperature_sensor"),
            QueryPlan(
                category="temperature_sensor",
                operations=[
                    FilterOperation(
                        "operating_temperature_range", "contains", 0, "°C", "add"
                    )
                ],
            ),
        )
        second = apply_plan(
            first,
            QueryPlan(
                category="temperature_sensor",
                operations=[
                    FilterOperation(
                        "storage_temperature_range", "contains", -20, "°C", "add"
                    )
                ],
            ),
        )
        self.assertEqual(
            {"operating_temperature_range", "storage_temperature_range"},
            {item.field for item in second.filters},
        )
        self.assertLessEqual(
            len(filter_products(self.manifest, second)),
            len(filter_products(self.manifest, first)),
        )

    def test_adjustment_interface_is_consumed_by_answer_and_pipeline(self):
        impossible = QueryState(
            category="temperature_sensor",
            filters=[
                FilterOperation(
                    "operating_temperature_range", "contains", 10000, "°C"
                )
            ],
        )
        adjustment = {
            "label": "取消工作温度条件",
            "candidate_count": 10,
        }
        direct = answer_v2(
            "测试",
            impossible,
            [],
            [],
            SimpleNamespace(),
            self.manifest,
            adjustments=[adjustment],
            tightening=[],
        )
        self.assertIn("调整", direct)
        self.assertIn(adjustment["label"], direct)

        settings = SimpleNamespace(top_k=5)
        with patch("v2_pipeline.retrieve_balanced_context", return_value=([], [])):
            result, _hits, metadata = run_v2_state(
                "测试",
                impossible,
                self.manifest,
                self.vectors,
                settings,
            )
        self.assertIsInstance(result, str)
        self.assertIn("adjustment_options", metadata)

        adjusted = apply_adjustment_option(
            impossible,
            {
                "kind": "cancel",
                "scope": "filter",
                "index": 0,
            },
        )
        self.assertFalse(adjusted.filters)
        self.assertTrue(filter_products(self.manifest, adjusted))

    def test_temperature_subcategory_remains_an_effective_backend_filter(self):
        state = QueryState(
            category="temperature_sensor",
            structured_facets={"subcategory": [RTD_SUBCATEGORY]},
        )
        products = filter_products(self.manifest, state)
        self.assertTrue(products)
        self.assertTrue(all(item["subcategory"] == RTD_SUBCATEGORY for item in products))

    def test_public_query_schema_signatures_remain_available(self):
        registry = build_field_registry(self.manifest, "temperature_sensor")
        self.assertIn("operating_temperature_range", registry)


if __name__ == "__main__":
    unittest.main()
