"""Phase 1 invariants: independent units, immutable prior state, scope locks."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from query_schema_v2 import (QueryState, QueryPlan, FilterOperation, FilterGroup,
    _source_numbers, apply_plan, normalize_plan, validate_plan_operations, build_field_registry)
from planner_constraint_guard import prepare_qualitative_payload
from product_filter_v2 import filter_products

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture(scope='module')
def manifest():
    return json.loads((ROOT/'qwen_product_kb/data/conductivity_index/manifest.json').read_text())

def normalize(payload, manifest, family='temperature_sensor', question=None):
    registry = build_field_registry(manifest, family)
    plan = normalize_plan(payload, registry, {family}, planner_category=family)
    return validate_plan_operations(plan, registry, question)

@pytest.mark.parametrize('text', ['-200℃-300摄氏度', '[-200, 300]', '−200～300°C'])
def test_negative_range_separator(text, manifest):
    assert _source_numbers(text) == [-200, 300]
    plan = normalize({'category':'temperature_sensor', 'operations':[dict(field='operating_temperature_range', operator='covers', value=[-200,300],unit='°C',source_text=text)]},manifest,question=text)
    state = apply_plan(QueryState(), plan)
    assert state.filters[0].value == [-200,300]
    assert plan.raw['operation_validation']['status']=='pass'

@pytest.mark.parametrize('text,expected', [('-80~20℃',[-80,20]),('-40~150℃',[-40,150]),('-200℃--50℃',[-200,-50]),('−40°C',[-40])])
def test_signs_preserved(text,expected):
    assert _source_numbers(text)==expected

def test_invented_endpoint_still_rejected(manifest):
    plan=normalize({'category':'temperature_sensor','operations':[dict(field='operating_temperature_range',operator='covers',value=[-200,400],unit='°C',source_text='-200℃-300摄氏度')]},manifest,question='-200℃-300摄氏度')
    state=apply_plan(QueryState(),plan)
    assert state.category=='temperature_sensor' and not state.filters
    assert plan.raw['operation_validation']['status']=='partial'

def test_independent_bad_operation_retains_family_and_range(manifest):
    plan=normalize({'category':'temperature_sensor','operations':[
        dict(field='operating_temperature_range',operator='covers',value=[-80,20],unit='°C',source_text='-80~20℃'),
        dict(field='long_term_stability',operator='<=',value=0.1,unit='%',source_text='高稳定性')]},manifest,question='-80~20℃，高稳定性')
    state=apply_plan(QueryState(),plan)
    assert state.category=='temperature_sensor'
    assert [op.field for op in state.filters]==['operating_temperature_range']
    assert plan.raw['operation_validation']['status']=='partial'
    assert plan.raw['operation_validation']['rejected_operations']
    assert filter_products(manifest,state)

def test_bad_or_rejects_entire_group_but_not_independent(manifest):
    plan=normalize({'category':'temperature_sensor','operations':[dict(field='order_code',value='100748')], 'filter_groups':[dict(group_id='r', conditions=[dict(field='nominal_resistance',value=100,unit='Ω'),dict(field='response_time',operator='<=',value='Fast')])]},manifest)
    state=apply_plan(QueryState(),plan)
    assert not state.filter_groups
    assert [(op.field,op.value) for op in state.filters]==[('order_code','100748')]

def test_same_field_bad_replace_does_not_remove_old(manifest):
    prior=QueryState(category='temperature_sensor',filters=[FilterOperation('response_time','=','Fast')])
    before=deepcopy(prior.to_dict())
    plan=normalize({'operations':[dict(field='response_time',action='remove'),dict(field='response_time',action='replace',operator='<=',value='Fast'),dict(field='order_code',value='100748')]},manifest)
    later=apply_plan(prior,plan)
    assert later.filters[0].value=='Fast'
    assert len(later.filters)==2
    assert prior.to_dict()==before

@pytest.mark.parametrize('ops',[
    [FilterOperation('nominal_resistance','=',100,action='replace'),FilterOperation('nominal_resistance','=',1000,action='replace')],
    [FilterOperation('response_time','>',10,'s',action='add'),FilterOperation('response_time','<',5,'s',action='add')],
    [FilterOperation('nominal_resistance',action='remove'),FilterOperation('nominal_resistance','=',1000,action='replace')],
])
def test_conflicting_field_is_one_unit(ops):
    prior=QueryState(category='temperature_sensor',filters=[FilterOperation('nominal_resistance','=',100)])
    plan=QueryPlan(operations=ops+[FilterOperation('order_code','=','100748')])
    later=apply_plan(prior,plan)
    assert later.filters[0].value==100 and later.filters[-1].field=='order_code'
    assert plan.raw['operation_validation']['status']=='partial'

def test_all_invalid_preserves_state(manifest):
    prior=QueryState(category='temperature_sensor',filters=[FilterOperation('order_code','=','100748')])
    plan=normalize({'operations':[dict(field='missing',value=1)]},manifest)
    later=apply_plan(prior,plan)
    assert later.filters==prior.filters
    assert plan.raw['operation_validation']['status']=='rejected'

def test_unknown_dependency_and_reset_fail_closed(manifest):
    for extra in ({'dependencies':{'a':['b']}},{'reset':True}):
        prior=QueryState(category='temperature_sensor',filters=[FilterOperation('order_code','=','100748')])
        plan=normalize({'category':'temperature_sensor','operations':[dict(field='missing',value=1),dict(field='nominal_resistance',value=1000,unit='Ω')],**extra},manifest)
        assert apply_plan(prior,plan).filters==prior.filters
        assert plan.raw['operation_validation']['fatal_errors']

def test_partial_does_not_mutate_previous_or_group():
    group=FilterGroup('r',[FilterOperation('nominal_resistance','=',100)])
    prior=QueryState(category='temperature_sensor',filter_groups=[group])
    before=deepcopy(prior.to_dict())
    plan=QueryPlan(filter_groups=[FilterGroup('r',[FilterOperation('nominal_resistance','=',1000)],action='add')])
    later=apply_plan(prior,plan)
    assert len(later.filter_groups[0].conditions)==2
    assert prior.to_dict()==before

def locked_state(family='flow_sensor'):
    from catalog_scope import build_scope_state, apply_user_scope_selections, apply_scope_to_query_state
    scope=build_scope_state('流量传感器' if family=='flow_sensor' else '温度传感器',family)
    scope=apply_user_scope_selections(scope,{name:{'mode':'all','values':[]} for name in scope.unresolved_fields})
    return apply_scope_to_query_state(QueryState(),scope)

def test_locked_scope_all_blocks_planner_but_ui_override_allowed():
    from catalog_scope import apply_user_scope_override, apply_scope_to_query_state, CATALOG_SCOPE_REGISTRY
    prior=locked_state()
    chosen=CATALOG_SCOPE_REGISTRY['flow_sensor'].subcategories.canonical_values[0]
    plan=QueryPlan(category='flow_sensor',subcategory=chosen,subcategory_action='replace',operations=[FilterOperation('measurement_medium','=','liquid'),FilterOperation('order_code','=','103705')])
    later=apply_plan(prior,plan)
    assert later.structured_facets==prior.structured_facets
    assert later.filters[-1].field=='order_code'
    reasons={e['reason'] for e in plan.raw['operation_validation']['errors']}
    assert {'LOCKED_SUBCATEGORY','LOCKED_MEDIUM'}<=reasons
    override=apply_user_scope_override(prior.scope_state,'subcategory',[chosen])
    user_state=apply_scope_to_query_state(deepcopy(prior),override)
    assert user_state.structured_facets['subcategory']==[chosen]

def test_locked_family_cannot_be_overridden():
    prior=locked_state()
    later=apply_plan(prior,QueryPlan(category='temperature_sensor',operations=[FilterOperation('nominal_resistance','=',1000)]))
    assert later.category=='flow_sensor' and not later.filters

def test_locked_scope_reset_cannot_bypass_authority():
    prior=locked_state()
    plan=QueryPlan(category='flow_sensor',reset=True,operations=[FilterOperation('order_code','=','103705')])
    later=apply_plan(prior,plan)
    assert later.scope_state.to_dict()==prior.scope_state.to_dict()
    assert plan.raw['operation_validation']['status']=='rejected'

def test_selected_subcategory_and_medium_remain_locked():
    from catalog_scope import build_scope_state, apply_user_scope_selections, apply_scope_to_query_state, CATALOG_SCOPE_REGISTRY
    scope=build_scope_state('流量传感器','flow_sensor')
    config=CATALOG_SCOPE_REGISTRY['flow_sensor']
    sub=config.subcategories.canonical_values[0]
    scope=apply_user_scope_selections(scope,{'subcategory':{'mode':'selected','values':[sub]},'medium':{'mode':'selected','values':['liquid']}})
    prior=apply_scope_to_query_state(QueryState(),scope)
    plan=QueryPlan(category='flow_sensor',subcategory=config.subcategories.canonical_values[-1],subcategory_action='replace',operations=[FilterOperation('measurement_medium','=','gas'),FilterOperation('order_code','=','153331')])
    later=apply_plan(prior,plan)
    assert later.structured_facets==prior.structured_facets
    assert later.filters[-1].value=='153331'

def test_equality_and_bound_conflict_rejected():
    plan=QueryPlan(category='temperature_sensor',operations=[FilterOperation('nominal_resistance','=',100,action='add'),FilterOperation('nominal_resistance','>',1000,action='add')])
    later=apply_plan(QueryState(),plan)
    assert later.category=='temperature_sensor' and not later.filters

def test_or_guess_removed_before_normalizer_still_rejects_whole_group(manifest):
    payload=prepare_qualitative_payload('高稳定性',{'category':'temperature_sensor','filter_groups':[dict(group_id='r',conditions=[dict(field='long_term_stability',operator='<=',value=0.1,unit='%',source_text='高稳定性'),dict(field='nominal_resistance',value=1000,unit='Ω')])]})
    plan=normalize(payload,manifest)
    later=apply_plan(QueryState(),plan)
    assert not later.filter_groups
    assert any(e.get('group_id')=='r' for e in plan.raw['operation_validation']['errors'])

def test_full_question_source_temperature_does_not_authorize_stability(manifest):
    text='-80~20℃，高稳定性低漂移'
    payload=prepare_qualitative_payload(text,{'category':'temperature_sensor','operations':[dict(field='long_term_stability',operator='<=',value=20,unit='%',source_text=text)]})
    assert not payload['operations'] and payload['qualitative_rejections']

def test_group_cannot_bypass_locked_scope():
    prior=locked_state()
    plan=QueryPlan(category='flow_sensor',filter_groups=[FilterGroup('medium',[FilterOperation('measurement_medium','=','gas')])],operations=[FilterOperation('order_code','=','103705')])
    later=apply_plan(prior,plan)
    assert not later.filter_groups
    assert later.filters[-1].field=='order_code'

def test_existing_or_filters_alias_not_lost(manifest):
    payload=prepare_qualitative_payload('Pt100或Pt1000',{'category':'temperature_sensor','filter_groups':[{'group_id':'r','filters':[{'field':'nominal_resistance','value':100,'unit':'Ω'},{'field':'nominal_resistance','value':1000,'unit':'Ω'}]}]})
    later=apply_plan(QueryState(),normalize(payload,manifest))
    assert len(later.filter_groups[0].conditions)==2

def test_wastewater_does_not_gain_medium_when_planner_omits_it(manifest):
    from query_schema_v2 import _preserve_explicit_catalog_facets, _flow_medium_evidence
    assert not _flow_medium_evidence('我需要一款用于废水的流量传感器')
    assert _flow_medium_evidence('用于废水，需要测量液体流量')
    plan=_preserve_explicit_catalog_facets('我需要一款用于废水的流量传感器','flow_sensor',QueryPlan(category='flow_sensor'))
    assert not any(op.field=='measurement_medium' for op in plan.operations)

def test_invalid_medium_alias_and_valid_peer_stay_one_unit(manifest):
    plan=normalize({'category':'flow_sensor','operations':[dict(field='medium',value='liquid',source_text='废水'),dict(field='measurement_medium',value='gas',source_text='测量气体流量')]},manifest,'flow_sensor')
    state=apply_plan(QueryState(),plan)
    assert state.category=='flow_sensor'
    assert 'measurement_medium' not in state.structured_facets

def test_conductivity_never_accepts_flow_medium():
    plan=QueryPlan(category='conductivity_sensor',operations=[FilterOperation('measurement_medium','=','liquid'),FilterOperation('order_code','=','103850')])
    state=apply_plan(QueryState(),plan)
    assert state.category=='conductivity_sensor'
    assert not state.structured_facets and [op.field for op in state.filters]==['order_code']

def test_q13_other_numbers_do_not_authorize_stability_threshold(manifest):
    question='-80~20℃，要求高稳定性和低漂移'
    payload=prepare_qualitative_payload(question,{'category':'temperature_sensor','operations':[dict(field='long_term_stability',operator='<=',value=0.1,unit='%',source_text='高稳定性和低漂移'),dict(field='operating_temperature_range',operator='covers',value=[-80,20],unit='°C',source_text='-80~20℃')]})
    plan=normalize(payload,manifest,question=question)
    state=apply_plan(QueryState(),plan)
    assert [op.field for op in state.filters]==['operating_temperature_range']
    assert plan.raw['operation_validation']['rejected_operations']

def test_real_orchestration_partial_notice(manifest):
    from types import SimpleNamespace
    from v2_pipeline import run_v2_turn
    plan=normalize({'category':'flow_sensor','operations':[dict(field='measurement_medium',value='liquid',source_text='废水')]},manifest,'flow_sensor','废水流量传感器')
    none=SimpleNamespace(status='none')
    with patch('v2_pipeline.resolve_product_identity',return_value=none),patch('v2_pipeline.resolve_similar_product_identity',return_value=none),patch('v2_pipeline.classify_sensor_category',return_value=SimpleNamespace(sensor_type='flow_sensor',category_action=None)),patch('v2_pipeline.plan_query',return_value=plan),patch('v2_pipeline.run_v2_state',return_value=('现有回答',[],{})):
        answer,state,actual,_=run_v2_turn('废水流量传感器',QueryState(),manifest,None,None)
    assert state.category=='flow_sensor' and '介质成分' in answer
    assert not state.filters and actual.raw['unresolved_filters']
    assert not actual.raw.get('applied_filters') and actual.raw.get('status') == 'INVALID_FILTER_UPDATE'
