"""Candidate contracts using captured real plans and local adversarial clients.

No new model response, network, UI, SQLite, or source data mutation.
"""
import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from answer_v2 import answer_v2
from planner_constraint_guard import guard_planner_constraints
from product_filter_v2 import filter_products, sort_products, _values
from query_schema_v2 import (QueryState, QueryPlan, FilterOperation, FilterGroup,
    SortOperation, apply_plan, build_field_registry, plan_query)
from v2_pipeline import _state_for_answer

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / 'Reports/Validation/20261026/Q02_Q20_Q22_Q23_CLASSIC25'


def decode(cls, data):
    d = copy.deepcopy(data)
    for name, kind in [('filters', FilterOperation), ('operations', FilterOperation), ('sort', SortOperation)]:
        if name in d:
            d[name] = [kind(**x) for x in d[name]]
    d['filter_groups'] = [FilterGroup(**{**g, 'conditions': [FilterOperation(**x) for x in g['conditions']]}) for g in d.get('filter_groups', [])]
    return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@pytest.fixture(scope='module')
def manifest():
    return json.loads((ROOT / 'qwen_product_kb/data/conductivity_index/manifest.json').read_text())


@pytest.fixture(scope='module')
def records():
    return {r['case_id']: r for r in json.loads((OLD / 'CLASSIC_25_REAL_RESULTS.json').read_text())['records']}


class Client:
    chat_model = 'offline-answer'
    planner_model = 'offline-planner'

    def __init__(self, body='全部327款均无Pt1000；4个F0.1不合格；已列出10款但只列6款。'):
        self.body = body
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.body))])

    def client(self):
        return SimpleNamespace(chat=SimpleNamespace(completions=self))


def run(record, manifest, products=None, question=None, state=None, hits=None, client=None):
    state = state or _state_for_answer(decode(QueryState, record['state']), decode(QueryPlan, record['plan']))
    products = products if products is not None else sort_products(filter_products(manifest, state), state)
    client = client or Client()
    original = copy.deepcopy((state.to_dict(), products))
    text = answer_v2(question or record['query'], state, products, hits or [], client, manifest)
    assert (state.to_dict(), products) == original
    return text, products, client


def table_ids(text):
    return [line.split('|')[1].strip() for line in text.splitlines() if re.match(r'^\|\s*(?:T_V\d+|V\d+)\s*\|', line)]


def assert_contract(text, products, limit):
    unique = list(dict.fromkeys(p['variant_id'] for p in products))
    expected = unique[:limit]
    assert table_ids(text) == expected
    assert f'共有 {len(unique)} 个普通参数候选' in text
    assert f'本次列出 {len(expected)} 个' in text
    assert '尚未核验' in text
    assert '均无Pt1000' not in text and 'F0.1不合格' not in text


def test_q17_real_fixture_transient_clarifies(records, manifest):
    r = records['q17']
    assert r['state']['scenario'] is None
    assert _state_for_answer(decode(QueryState, r['state']), decode(QueryPlan, r['plan'])).scenario
    text, ps, client = run(r, manifest)
    assert len(ps) == len({p['variant_id'] for p in ps})
    assert '请补充' in text and '工作温区' in text and '精度' in text and '安装' in text
    assert not any(line.startswith('|') for line in text.splitlines())
    assert not client.calls
    assert '全部铂' not in text and '没有TSic' not in text


@pytest.mark.parametrize('question', ['温度传感器有什么工作原理？', 'PT100和PT1000有什么区别？'])
def test_knowledge_is_not_selection(question, records, manifest):
    s = decode(QueryState, records['q17']['state']); s.scenario = question
    client = Client('这是普通知识说明。')
    text, _, client = run(records['q17'], manifest, question=question, state=s, client=client)
    assert client.calls and '这是普通知识说明' in text and '请补充' not in text
    # Empty filters/groups still supply total and visible-window metadata.
    assert '结构化筛选共找到' in client.calls[0]['messages'][-1]['content']


def test_explicit_identity_not_generic_clarification(records, manifest):
    r = records['q17']; ps = filter_products(manifest, decode(QueryState, r['state']))[:1]
    s = QueryState(category='temperature_sensor', filters=[FilterOperation('variant_id', '=', ps[0]['variant_id'])])
    text, _, _ = run(r, manifest, products=ps, question='这个型号的参数', state=s)
    assert '请补充' not in text and ps[0]['product_name'] in text


def test_session_followup_with_real_state_patch(records, manifest):
    r = records['q17']; prior = decode(QueryState, r['state'])
    first, _, _ = run(r, manifest)
    assert '请补充' in first
    plan = QueryPlan(operations=[FilterOperation('operating_temperature_range', 'covers', [0, 200], '°C'), FilterOperation('tolerance_class', '=', 'F0.15')], scenario='0到200℃，Class A，陶瓷封装，推荐合适型号', scenario_action='transient')
    state = apply_plan(prior, plan)
    execution = _state_for_answer(state, plan)
    text, ps, _ = run(r, manifest, question=plan.scenario, state=execution)
    assert state.filters and prior.filters == []
    assert_contract(text, ps, state.limit)
    assert '请补充工作温区' not in text


def test_known_range_not_reasked(records, manifest):
    s = QueryState(category='temperature_sensor', filters=[FilterOperation('operating_temperature_range', 'covers', [0, 200], '°C')], scenario='0到200℃，请帮我选型')
    text, _, _ = run(records['q17'], manifest, question='0到200℃，请帮我选型', state=s)
    assert '已提供' in text and '精度' in text and '安装' in text
    assert '请补充工作温区' not in text


@pytest.mark.parametrize('body', ['全部327款均无Pt1000。', '已列出10款，只有6款；F0.1不合格。', '| 伪造型号 | 000 |'])
def test_old_q19_state_independent_of_guard_and_bad_llm(records, manifest, body):
    client = Client(body)
    text, ps, client = run(records['q19'], manifest, client=client)
    assert_contract(text, ps, decode(QueryState, records['q19']['state']).limit)
    assert not client.calls  # Deterministic ownership: injected body is never consumed.
    assert '实验室' in text and body not in text
    allowed_f01 = [p['variant_id'] for p in ps[:decode(QueryState, records['q19']['state']).limit] if 'F0.1' in str(_values(p, 'tolerance_class'))]
    assert allowed_f01 and set(allowed_f01) <= set(table_ids(text))
    assert any('1000' in str(_values(p, 'nominal_resistance')) for p in ps)


@pytest.mark.parametrize('total', [0, 2, 4, 7])
def test_boundary_unique_variant_and_duplicate_chunks(records, manifest, total):
    s = _state_for_answer(decode(QueryState, records['q19']['state']), decode(QueryPlan, records['q19']['plan'])); s.limit = 4
    source = filter_products(manifest, s)[0]
    ps = [{**copy.deepcopy(source), 'variant_id': f'V{i}', 'product_name': 'Same Name', 'model_id': 'Same Model'} for i in range(total)]
    dup = ps + ps[:1]
    text, _, _ = run(records['q19'], manifest, products=dup, state=s, hits=[{'record_type': 'knowledge', 'text': '通用', 'binding_basis': 'category_general_only'}] * 3)
    assert_contract(text, ps, s.limit)


def test_conflicting_nominal_remains_unknown(records, manifest):
    s = _state_for_answer(decode(QueryState, records['q19']['state']), decode(QueryPlan, records['q19']['plan']))
    ps = filter_products(manifest, s)
    conflicts = [p for p in ps if len({str(x['value']) for x in _values(p, 'nominal_resistance')}) > 1]
    assert conflicts
    text, _, _ = run(records['q19'], manifest, products=conflicts, state=s)
    assert_contract(text, conflicts, s.limit)
    assert '阻值来源冲突' in text and 'UNKNOWN' in text and '待核' in text


def test_actual_sorted_order_and_no_stale_total(records, manifest):
    s = _state_for_answer(decode(QueryState, records['q19']['state']), decode(QueryPlan, records['q19']['plan']))
    s.sort = [SortOperation('nominal_resistance', 'desc', 'value')]
    ps = sort_products(filter_products(manifest, s), s)
    text, _, _ = run(records['q19'], manifest, products=ps, state=s)
    assert_contract(text, ps, s.limit)
    assert '最优' not in text and '订货号排序' not in text
    second, _, _ = run(records['q19'], manifest, products=ps[:2], state=s)
    assert_contract(second, ps[:2], s.limit)


def test_q19_guard_only_removes_unsupported_technology(records, manifest):
    r = records['q19']; plan = decode(QueryPlan, r['plan']); before = copy.deepcopy(plan)
    result = guard_planner_constraints(r['query'], plan, build_field_registry(manifest, 'temperature_sensor'))
    expected = [o for o in before.operations if o.field != 'sensor_technology']
    assert result.operations == expected
    assert result.filter_groups == before.filter_groups
    assert result.scenario == before.scenario and result.subcategory == before.subcategory
    assert result.raw['constraint_integrity_guard']['removed_constraints']


@pytest.mark.parametrize('explicit', ['薄膜', '厚膜', '绕线', '陶瓷封装', '表面贴装', 'thin film', 'wire wound', 'round ceramic housing', '4-wire', '特殊工艺'])
def test_guard_preserves_independent_technology_requirement(records, manifest, explicit):
    r = records['q19']; p = decode(QueryPlan, r['plan']); old = copy.deepcopy(p.operations)
    q = r['query'] + '要求' + explicit
    p = guard_planner_constraints(q, p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.operations == old


@pytest.mark.parametrize('source', ['', '来自某段资料', '温度传感器'])
def test_guard_conservative_when_provenance_not_demonstrable(records, manifest, source):
    p = decode(QueryPlan, records['q19']['plan'])
    for op in p.operations:
        if op.field == 'sensor_technology': op.source_text = source
    old = copy.deepcopy(p.operations)
    p = guard_planner_constraints(records['q19']['query'], p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.operations == old


def test_actual_planner_pipeline_captured_raw_payload(records, manifest):
    r = records['q19']; payload = r['plan']['raw']
    # raw is the captured Planner JSON, not a new generated plan.
    client = Client(json.dumps(payload, ensure_ascii=False))
    state = decode(QueryState, r['state'])
    p = plan_query(r['query'], state, client, manifest)
    assert not any(o.field == 'sensor_technology' for o in p.operations)
    new = apply_plan(QueryState(category='temperature_sensor'), p)
    ps = sort_products(filter_products(manifest, new), new)
    text, _, _ = run(r, manifest, products=ps, state=_state_for_answer(new, p))
    assert_contract(text, ps, new.limit)


@pytest.mark.parametrize('family', ['flow_sensor', 'conductivity_sensor', 'humidity_sensor', 'force_sensor', 'bio_sensor'])
def test_other_family_filter_is_not_mutated(family, manifest):
    state = QueryState(category=family)
    ps = filter_products(manifest, state)
    assert ps
    before = [p.get('variant_id') for p in ps]
    with patch('answer_v2.build_field_registry', return_value={}):
        answer_v2('列出产品', state, ps, [], Client(), manifest)
    assert [p.get('variant_id') for p in filter_products(manifest, state)] == before


@pytest.mark.parametrize('designation', ['PT100或PT1000', 'Pt100/Pt1000', 'Pt100', 'PT1000'])
def test_designation_spellings_use_existing_material_and_resistance_contract(designation, records, manifest):
    from query_schema_v2 import enforce_standard_designation_constraints
    p = QueryPlan(operations=[FilterOperation('sensor_technology', 'in', ['Platinum RTD'], source_text=designation)])
    q = '请推荐合适的' + designation + '型号'
    registry = build_field_registry(manifest, 'temperature_sensor')
    p = enforce_standard_designation_constraints(q, p, registry)
    kept = copy.deepcopy([o for o in p.operations if o.field != 'sensor_technology'])
    groups = copy.deepcopy(p.filter_groups)
    p = guard_planner_constraints(q, p, registry)
    assert p.operations == kept and p.filter_groups == groups


def test_guard_retains_exact_literal_and_mixed_OR(records, manifest):
    r = records['q19']; p = decode(QueryPlan, r['plan']); before = copy.deepcopy(p.operations)
    p = guard_planner_constraints(r['query'] + '，技术限定Platinum RTD', p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.operations == before
    p = decode(QueryPlan, r['plan'])
    tech = p.operations.pop(0)
    p.filter_groups.append(FilterGroup('mixed', [tech, FilterOperation('package_type', '=', 'ceramic')]))
    groups = copy.deepcopy(p.filter_groups)
    p = guard_planner_constraints(r['query'], p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.filter_groups == groups


def test_guard_requires_existing_structured_designation_facts(records, manifest):
    p = decode(QueryPlan, records['q19']['plan'])
    p.operations = [o for o in p.operations if o.field != 'sensor_material']
    before = copy.deepcopy(p.operations)
    p = guard_planner_constraints(records['q19']['query'], p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.operations == before


def test_known_technology_is_not_described_as_unrestricted(records, manifest):
    s = QueryState(category='temperature_sensor', filters=[FilterOperation('sensor_technology', '=', 'Platinum RTD')], scenario='我要铂RTD，请帮我选型')
    text, _, _ = run(records['q17'], manifest, question=s.scenario, state=s)
    assert '已提供' in text and '技术路线尚未限定' not in text


def test_single_request_preserves_literal_technology_list(records, manifest):
    p = decode(QueryPlan, records['q19']['plan']); before = copy.deepcopy(p.operations)
    q = 'PT100或PT1000，技术限定Platinum RTD，推荐一个型号'
    p = guard_planner_constraints(q, p, build_field_registry(manifest, 'temperature_sensor'))
    assert p.operations == before
