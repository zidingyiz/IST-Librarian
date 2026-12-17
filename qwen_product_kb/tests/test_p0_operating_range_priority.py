"""Operating constraints use a variant's range, never a model/variant union."""
import copy
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from product_filter_v2 import _load_products, _matches, _values, filter_products
from query_schema_v2 import FilterOperation, QueryPlan, QueryState, apply_plan
from temperature_accuracy_lookup import load_lookup
from temperature_accuracy_query import parse_accuracy_request
from v2_pipeline import run_v2_state, run_v2_turn

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def manifest():
    return json.loads((ROOT / 'qwen_product_kb/data/conductivity_index/manifest.json').read_text())


@pytest.fixture(scope='module')
def catalog(manifest):
    return {p['variant_id']: p for p in _load_products(manifest, 'temperature_sensor')}


def fact(value, level='variant', unit='°C', **extra):
    return dict(parameter='Operating Temperature Range', value=value, unit=unit,
                entity_type=level, **extra)


def product(*facts):
    return dict(category='temperature_sensor', facts=list(facts))


def operation(value, operator='contains', unit='°C'):
    return FilterOperation('operating_temperature_range', operator, value, unit)


@pytest.mark.parametrize('target,expected', [(-50, True), (0, True), (200, True),
                                           (200.000001, False), (300, False), (-50.000001, False)])
def test_actual_t_v389_boundaries(catalog, target, expected):
    assert _matches(catalog['T_V389'], operation(target)) is expected


def discovered_counterexamples(catalog):
    """Independent scan from source facts and lookup, not a hard-coded 13-ID list."""
    cases = []
    for vid, record in load_lookup()['variants'].items():
        if not record['eligible']:
            continue
        p = catalog[vid]
        for f in p['facts']:
            if f.get('entity_type') != 'model' or f.get('parameter') != 'Operating Temperature Range':
                continue
            try:
                lo, hi = json.loads(f['value'])
            except (ValueError, TypeError):
                continue
            if hi > record['operating_temp_max_c']:
                cases.append((vid, (hi + record['operating_temp_max_c']) / 2))
            if lo < record['operating_temp_min_c']:
                cases.append((vid, (lo + record['operating_temp_min_c']) / 2))
    return sorted(set(cases))


def test_all_real_counterexamples_and_nonempty_control(manifest, catalog):
    cases = discovered_counterexamples(catalog)
    assert cases, 'The current data must contain real counterexamples'
    for vid, target in cases:
        state = QueryState(category='temperature_sensor', filters=[operation(target)])
        ids = {p['variant_id'] for p in filter_products(manifest, state)}
        assert ids, 'Rejecting the entire catalog would not fix the bug'
        assert vid not in ids, (vid, target)


def pytest_generate_tests(metafunc):
    if 'real_counterexample' in metafunc.fixturenames:
        data = json.loads((ROOT / 'qwen_product_kb/data/conductivity_index/manifest.json').read_text())
        products = {p['variant_id']: p for p in _load_products(data, 'temperature_sensor')}
        metafunc.parametrize('real_counterexample', discovered_counterexamples(products))


def test_each_discovered_counterexample(catalog, real_counterexample):
    vid, target = real_counterexample
    assert not _matches(catalog[vid], operation(target))


@pytest.mark.parametrize('target', [0, -5])
def test_numeric_point_never_matches_range_text_substring(target):
    assert not _matches(product(fact('[-50,-10]')), operation(target))


@pytest.mark.parametrize('model,variant,target,expected', [
    ('[-200,400]', '[-50,200]', 300, False),
    ('[-50,200]', '[-200,400]', 300, True),
    ('[-50,200]', '[-50,200]', 200, True),
    ('[-200,400]', None, 300, True),
    ('[-200,400]', '', 300, False),
    ('[-200,400]', 'bad range', 300, False),
    ('[-200,400]', '[200,-50]', 100, False),
    (None, None, 0, False),
])
def test_source_priority_and_missing_vs_invalid(model, variant, target, expected):
    facts = ([fact(model, 'model')] if model is not None else [])
    if variant is not None:
        facts.append(fact(variant))
    assert _matches(product(*facts), operation(target)) is expected


@pytest.mark.parametrize('facts', [
    [fact('[-200,400]', 'model'), fact('[-50,200]'), fact('[-50,150]')],
    [fact('[-200,400]', 'model'), fact('[-50,200]'), fact('unknown')],
    [fact('[-200,400]', 'model'), fact('[-50,200]', unit='K')],
    [fact('[-50,200]', 'model', sub_parameter='2I construction'),
     fact('[-200,400]', 'model', sub_parameter='4W construction')],
    [fact('[-10,60] ([-7,57] guaranteed)', 'model')],
])
def test_conflicting_or_unresolved_ranges_fail_closed(facts):
    assert not _matches(product(*facts), operation(20))


def test_duplicate_same_range_and_notes_are_not_conflicts():
    p = product(fact('[-200,400]', 'model'), fact('[-50,200]'), fact('[-50,200] (see notes)'))
    assert _matches(p, operation(200))
    assert not _matches(p, operation(300))
    assert _matches(product(fact('[-50,150] (see general notes 1.1)', 'model')), operation(150))


@pytest.mark.parametrize('value,op,expected', [
    (Decimal('200.0'), 'contains', True), (Decimal('200.000001'), 'contains', False),
    (300, 'covers', False), ([-20, 70], 'covers', True),
    ([-80, 20], 'covers', False), ([-20, 300], 'covers', False),
    (200, 'max>=', True), (300, 'max>=', False),
    (-50, 'min<=', True), (-80, 'min<=', False),
])
def test_interval_endpoint_and_decimal_contract(value, op, expected):
    p = product(fact('[-200,400]', 'model'), fact('[-50,200]'))
    assert _matches(p, operation(value, op)) is expected


def test_celsius_alias_but_not_kelvin_absolute():
    p = product(fact('[-200,400]', 'model'), fact('[-50,200]', unit='℃'))
    assert _matches(p, operation(200, unit='°C'))
    assert not _matches(p, operation(300, unit='℃'))
    # Existing schema distinguishes absolute Celsius from a Kelvin temperature delta.
    assert not _matches(p, operation(200, unit='K'))


def test_legitimate_actual_model_fallback_and_variant_override(catalog):
    assert _matches(catalog['T_V359'], operation(0))  # T_M023 model-only range.
    assert _matches(catalog['T_V250'], operation(150))  # Model Technical Data value.
    selected = _values(catalog['T_V389'], 'operating_temperature_range')
    assert selected and all(f['entity_type'] == 'variant' for f in selected)


def identity_state(target=300):
    return QueryState(category='temperature_sensor', filters=[
        FilterOperation('product_name', '=', 'P0K1.520.2I.A.200-3'), operation(target)],
        temperature_accuracy_request=parse_accuracy_request('精度±1°C'))


@pytest.mark.parametrize('explicit', [False, True])
def test_real_state_and_lookup_do_not_reintroduce_rejected_variant(manifest, explicit):
    state = identity_state()
    if explicit:
        state.temperature_accuracy_request = parse_accuracy_request('必须在300°C达到±1°C')
    with patch('v2_pipeline.retrieve_balanced_context') as rag, patch('v2_pipeline.answer_v2') as answer:
        text, hits, meta = run_v2_state('300°C工作，精度±1°C', state, manifest, None, None)
    assert not filter_products(manifest, state)
    assert not {h.get('variant_id') for h in hits}
    assert 'T_V389' not in text
    assert meta['ordinary_candidate_count'] == 0
    rag.assert_not_called()
    answer.assert_not_called()


def test_boundary_pipeline_and_existing_state_multiturn(manifest):
    initial = identity_state(200)
    text, hits, meta = run_v2_state('200°C工作，精度±1°C', initial, manifest, None, None)
    assert {h.get('variant_id') for h in hits} == {'T_V389'}
    assert '[-50, 200]' in text
    later = apply_plan(initial, QueryPlan(category='temperature_sensor', operations=[operation(300)]))
    assert initial.filters[-1].value == 200  # No cross-state mutation.
    assert later.temperature_accuracy_request == initial.temperature_accuracy_request
    assert not filter_products(manifest, later)
    assert not run_v2_state('改为工作300°C', later, manifest, None, None)[1]


def test_single_turn_with_isolated_planner_boundary(manifest):
    plan = QueryPlan(category='temperature_sensor', operations=[operation(300)])
    identity = SimpleNamespace(status='none')
    category = SimpleNamespace(sensor_type='temperature_sensor', category_action=None)
    # No LLM calls: only nondeterministic planning boundaries are replaced.
    with patch('v2_pipeline.resolve_product_identity', return_value=identity), \
         patch('v2_pipeline.resolve_similar_product_identity', return_value=identity), \
         patch('v2_pipeline.classify_sensor_category', return_value=category), \
         patch('v2_pipeline.plan_query', return_value=plan):
        text, state, _, hits = run_v2_turn('300°C工作，精度±1°C', QueryState(), manifest, None, None)
    ids = {p['variant_id'] for p in filter_products(manifest, state)}
    assert ids and 'T_V389' not in ids
    assert all(h.get('variant_id') != 'T_V389' for h in hits)


@pytest.mark.parametrize('category', ['flow_sensor', 'conductivity_sensor', 'humidity_sensor'])
def test_other_family_smoke_and_no_priority_semantic_change(manifest, category):
    state = QueryState(category=category, filters=[operation(20)])
    actual = filter_products(manifest, state)
    assert actual
    p = product(fact('[-200,400]', 'model'), fact('[-50,200]'))
    p['category'] = category
    assert _matches(p, operation(300))  # Other family behavior intentionally unchanged.


def test_other_parameters_are_not_changed():
    p = product(dict(parameter='Nominal Resistance', value=100, entity_type='model', unit='Ω'),
                dict(parameter='Nominal Resistance', value=1000, entity_type='variant', unit='Ω'))
    assert _matches(p, FilterOperation('nominal_resistance', '=', 100, 'Ω'))
