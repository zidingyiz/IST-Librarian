"""Offline regressions for selectively adapted Flow scope and presentation patches."""
import ast
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from catalog_scope import (CATALOG_SCOPE_REGISTRY, SCOPE_RESOLVED, SCOPE_CLARIFICATION_REQUIRED,
    ScopeValidationError, normalize_scope_values, resolve_scope_with_model,
    build_scope_state, apply_scope_to_query_state)
from query_schema_v2 import QueryState, FilterOperation, field_display_label
from product_filter_v2 import filter_products, adjustment_options

class FlowIntegrationTests(unittest.TestCase):
    def test_family_scoped_aliases(self):
        for family,alias,expected in [
            ('temperature_sensor',' RTD ','RTD: Temperature sensor components'),
            ('temperature_sensor','TSIC','Calibrated Digital Temperature Sensors Components'),
            ('flow_sensor','flow component','Flow Sensor Components'),
            ('flow_sensor','FLOW MODULE','Flow Sensor Modules'),
            ('flow_sensor','evaluation kit','Flow Evaluation Kits'),
            ('humidity_sensor','humidity module','Humidity Modules'),
            ('conductivity_sensor','conductivity sensor','Conductivity Sensors'),
        ]:
            with self.subTest(family=family,alias=alias):
                self.assertEqual(normalize_scope_values([alias],CATALOG_SCOPE_REGISTRY[family].subcategories),[expected])
        with self.assertRaises(ScopeValidationError):
            normalize_scope_values(['flow module'],CATALOG_SCOPE_REGISTRY['temperature_sensor'].subcategories)

    def test_legacy_scope_entrypoint_is_deterministic_and_never_calls_model(self):
        settings=SimpleNamespace(client=lambda: self.fail('legacy Scope LLM was called'))
        scope=resolve_scope_with_model('liquid flow module','flow_sensor',settings)
        self.assertEqual(scope.status,SCOPE_RESOLVED)
        self.assertEqual(scope.subcategory.values,['Flow Sensor Modules'])

    def test_bio_keeps_existing_taxonomy_gate(self):
        self.assertEqual(build_scope_state('Bio sensor','bio_sensor').error,'taxonomy_not_ready')

    def test_conductivity_does_not_receive_medium(self):
        state=apply_scope_to_query_state(QueryState(),build_scope_state('conductivity sensor','conductivity_sensor'))
        self.assertNotIn('measurement_medium',state.structured_facets)
        from kb import CONDUCTIVITY_INDEX_DIR, load_index
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        self.assertTrue(filter_products(manifest, state))

    def test_english_filters_and_markdown_ranges(self):
        source=(Path(__file__).parents[1]/'app_query_schema.py').read_text(encoding='utf-8')
        functions=[n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name in ['condition_display_text','sanitize_markdown_ranges']]
        env={'re':re,'FilterOperation':FilterOperation,'language':'en','display_field':lambda f,label:f}
        exec(compile(ast.Module(body=functions,type_ignores=[]),'<ui-display>','exec'),env)
        label=env['condition_display_text'](FilterOperation('temperature','<=',20,source_text='不超过二十度'),{})
        self.assertEqual(label,'temperature at most 20')
        self.assertEqual(env['sanitize_markdown_ranges']('-80~20 and 1~5'),'-80–20 and 1–5')
        state=QueryState(category='conductivity_sensor',filters=[FilterOperation('conductivity_range','covers',[0,999999])])
        from kb import CONDUCTIVITY_INDEX_DIR, load_index
        manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
        options = adjustment_options(manifest, state)
        self.assertTrue(options)
        self.assertTrue(all(o.get('label_en') and not re.search(r'[\u4e00-\u9fff]',o['label_en']) for o in options))

if __name__=='__main__': unittest.main()
