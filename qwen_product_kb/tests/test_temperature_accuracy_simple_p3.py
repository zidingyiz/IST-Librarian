import json
import unittest
from unittest.mock import patch
from pathlib import Path

from query_schema_v2 import QueryState, QueryPlan, FilterOperation, FilterGroup, apply_plan
from temperature_accuracy_query import parse_accuracy_request, update_request, accuracy_results, render_accuracy_answer, remove_legacy_accuracy_filters
from temperature_accuracy_lookup import load_lookup
from product_filter_v2 import filter_products
from v2_pipeline import run_v2_state, run_v2_turn

ROOT=Path(__file__).resolve().parents[2]


class QueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest=json.loads((ROOT/'qwen_product_kb/data/conductivity_index/manifest.json').read_text())
        cls.lookup=load_lookup()

    def test_binding_and_units(self):
        for text in ['我需要在300°C工作，±0.2°C精度', '精度不超过0.2 K']:
            r=parse_accuracy_request(text)
            self.assertEqual(r['temperature_binding_mode'],'INDEPENDENT',text)
        for text in ['工作温度-20~70℃，精度要求±0.2℃', '测量600℃，同时要求±0.05℃精度', '我必须在300°C达到±0.2°C','在300℃时，精度要求±0.2℃','整个-20~70°C必须达到±0.2°C','整个-20~70℃都要保证±0.2℃','±0.2 K at 300°C']:
            self.assertEqual(parse_accuracy_request(text)['temperature_binding_mode'],'EXPLICIT',text)
        for text in ['温度0.2 K','Ni1000，891Ω@0°C','±0.2% FS流量','工作300℃','Class A Pt1000']:
            self.assertIsNone(parse_accuracy_request(text),text)
        self.assertEqual(parse_accuracy_request('±0.2 K')['threshold_abs_c'], .2)

    def test_independent_matches_and_low_threshold_empty(self):
        state=QueryState(category='temperature_sensor', filters=[FilterOperation('operating_temperature_range','covers',300,'°C')])
        ordinary=filter_products(self.manifest,state)
        request=parse_accuracy_request('300°C工作，±0.2°C精度')
        selected,meta=accuracy_results(ordinary,request,self.lookup)
        self.assertTrue(selected)
        self.assertLessEqual(len(selected),len(ordinary))
        self.assertTrue(all(r['temperature_accuracy_lookup']['effective_min_error_c']<=.2 for r in selected))
        answer=render_accuracy_answer(selected,request,meta,2)
        for phrase in ['部分温度点','精度适用温区','abs(T)']:
            self.assertIn(phrase,answer)
        low=parse_accuracy_request('300°C工作，±0.05°C精度')
        self.assertEqual(accuracy_results(ordinary,low,self.lookup)[0],[])

    def test_explicit_does_not_match_using_minimum(self):
        ordinary=filter_products(self.manifest,QueryState(category='temperature_sensor'))
        for question in ['必须在300°C达到±0.2°C','整个-20~70℃必须达到±0.2℃']:
            request=parse_accuracy_request(question)
            products,meta=accuracy_results(ordinary,request,self.lookup)
            self.assertEqual(products,[])
            self.assertEqual(meta['status'],'NO_VERIFIED_ACCURACY_MATCH')
            self.assertIn('0 款',render_accuracy_answer(products,request,meta,10))

    def test_stored_request_sidebar_and_multiturn(self):
        req=parse_accuracy_request('300°C工作，±0.2°C精度')
        state=QueryState(category='temperature_sensor',temperature_accuracy_request=req)
        later=apply_plan(state,QueryPlan(category='temperature_sensor',operations=[FilterOperation('operating_temperature_range','covers',600,'°C')]))
        self.assertEqual(later.temperature_accuracy_request,req)
        self.assertEqual(later.to_dict()['temperature_accuracy_request'],req)
        self.assertEqual(update_request('继续只看PT1000',req),req)
        self.assertEqual(update_request('在300°C能达到吗',req)['temperature_binding_mode'],'EXPLICIT')
        self.assertIsNone(update_request('取消精度要求',req))
        self.assertIsNone(apply_plan(state,QueryPlan(category='flow_sensor',category_action='replace')).temperature_accuracy_request)
        self.assertTrue(filter_products(self.manifest,state))
        state.temperature_accuracy_request=parse_accuracy_request('必须在300°C达到±0.2°C')
        self.assertEqual(filter_products(self.manifest,state),[])

    def test_removed_legacy_filters_do_not_touch_class_or_range(self):
        state=QueryState(filters=[FilterOperation('accuracy','<=',.2),FilterOperation('tolerance_class','=','IEC60751 F0.15'),FilterOperation('operating_temperature_range','covers',300)], filter_groups=[FilterGroup('g',[FilterOperation('accuracy','<=',.2)])])
        remove_legacy_accuracy_filters(state)
        self.assertEqual([o.field for o in state.filters],['tolerance_class','operating_temperature_range'])
        self.assertEqual(state.filter_groups,[])

    def test_fixed_pipeline_has_no_rag_or_answer_model_calls(self):
        state=QueryState(category='temperature_sensor',temperature_accuracy_request=parse_accuracy_request('±0.2 K'))
        with patch('v2_pipeline.retrieve_balanced_context') as rag,patch('v2_pipeline.answer_v2') as answer:
            text,hits,meta=run_v2_state('±0.2 K',state,self.manifest,None,None)
        rag.assert_not_called();answer.assert_not_called()
        self.assertIn('abs(T)',text); self.assertGreater(meta['qualified_candidate_count'],0)

    def test_existing_pipeline_with_stubbed_plan_keeps_operating_constraint(self):
        # Planner is stubbed to isolate deterministic integration; this is not a live API test.
        from types import SimpleNamespace
        plan=QueryPlan(category='temperature_sensor',operations=[FilterOperation('operating_temperature_range','covers',300,'°C'),FilterOperation('accuracy','<=',.2,'K')])
        with patch('v2_pipeline.resolve_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.classify_sensor_category',return_value=SimpleNamespace(sensor_type='temperature_sensor',category_action=None)),patch('v2_pipeline.plan_query',return_value=plan),patch('v2_pipeline.resolve_similar_product_identity',return_value=SimpleNamespace(status='none')):
            text,state,actual,hits=run_v2_turn('300°C工作，±0.2°C精度',QueryState(),self.manifest,None,None)
        self.assertEqual(state.temperature_accuracy_request['temperature_binding_mode'],'INDEPENDENT')
        self.assertEqual([o.field for o in state.filters],['operating_temperature_range'])
        self.assertGreater(actual.raw['qualified_candidate_count'],0)

    def test_class_alias_matching_and_other_families_unchanged(self):
        ids=[]
        for code in ['IEC60751 F0.15','iec\u00a060751 F0.15','F0.15']:
            ids.append({p['variant_id'] for p in filter_products(self.manifest,QueryState(category='temperature_sensor',filters=[FilterOperation('tolerance_class','=',code)]))})
        self.assertTrue(ids[0]);self.assertEqual(ids[0],ids[1]);self.assertEqual(ids[1],ids[2])
        for category in ['flow_sensor','conductivity_sensor','humidity_sensor']:
            base=filter_products(self.manifest,QueryState(category=category))
            with_req=filter_products(self.manifest,QueryState(category=category,temperature_accuracy_request=parse_accuracy_request('±0.2 K')))
            self.assertEqual(base,with_req)

    def test_nj891_stays_891_and_never_enters_ordinary_lookup(self):
        from query_schema_v2 import enforce_standard_designation_constraints, build_field_registry
        q='控制器兼容Ni1000曲线，阻值891Ω@0℃'
        plan=enforce_standard_designation_constraints(q,QueryPlan(operations=[FilterOperation('reference_temperature','=',0,'°C'),FilterOperation('sensor_technology','=','Nickel resistance temperature detector (RTD)')]),build_field_registry(self.manifest,'temperature_sensor'))
        self.assertEqual(next(o.value for o in plan.operations if o.field=='nominal_resistance'),891)
        self.assertNotIn('reference_temperature',[o.field for o in plan.operations])
        actual=filter_products(self.manifest,apply_plan(QueryState(),plan))
        self.assertEqual({p['variant_id'] for p in actual},{'T_V370','T_V385','T_V386','T_V387'})
        state=QueryState(category='temperature_sensor',filters=[FilterOperation('nominal_resistance','=',891,'Ω')])
        products=filter_products(self.manifest,state)
        self.assertEqual({p['variant_id'] for p in products},{'T_V370','T_V385','T_V386','T_V387'})
        self.assertEqual(accuracy_results(products,parse_accuracy_request('±0.2 K'),self.lookup)[0],[])
