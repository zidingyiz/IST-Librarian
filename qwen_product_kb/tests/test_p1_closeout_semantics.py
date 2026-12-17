"""Semantic provenance, not counts, controls admission of hard predicates."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from planner_constraint_guard import guard_planner_constraints
from query_schema_v2 import (QueryState, QueryPlan, FilterOperation as Op,
    FilterGroup, build_field_registry, apply_plan,
    enforce_standard_designation_constraints, enforce_tolerance_class_constraints)
from product_filter_v2 import filter_products, _values

@pytest.fixture(scope='module')
def manifest():
    return json.loads((Path(__file__).resolve().parents[2]/'qwen_product_kb/data/conductivity_index/manifest.json').read_text())

def guarded(question,plan,manifest):
    registry=build_field_registry(manifest,'temperature_sensor')
    plan=enforce_standard_designation_constraints(question,plan,registry)
    plan=enforce_tolerance_class_constraints(question,plan,registry)
    return guard_planner_constraints(question,plan,registry)

@pytest.mark.parametrize('source',['Pt1000','Pt1000热电阻','RTD','工作温度范围-200~300℃，A级或以上，Pt1000热电阻',''])
@pytest.mark.parametrize('technology',['Platinum resistance temperature detector (RTD)','Platinum RTD','Platinum thin film RTD'])
def test_generic_pt_request_does_not_admit_exact_technology(source,technology,manifest):
    q='工作温度范围-200~300℃，A级或以上，Pt1000热电阻'
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('operating_temperature_range','covers',[-200,300],'°C'),Op('sensor_technology','=',technology,source_text=source)]),manifest)
    state=apply_plan(QueryState(),p)
    assert state.category=='temperature_sensor'
    assert not any(o.field=='sensor_technology' for o in state.filters)
    assert any(o.field=='operating_temperature_range' and o.value==[-200,300] for o in state.filters)
    assert any(o.field=='nominal_resistance' and o.value==1000 for o in state.filters)
    assert any(g.conditions and all(o.field=='tolerance_class' for o in g.conditions) for g in state.filter_groups)
    assert p.raw['operation_validation']['status']=='partial'
    assert any(e['reason']=='UNSUPPORTED_RTD_TECHNOLOGY_LITERAL' for e in p.raw['operation_validation']['rejected_operations'])

@pytest.mark.parametrize('q,value',[
    ('Pt1000，必须薄膜工艺','Platinum thin film RTD'),
    ('Pt1000，必须圆形陶瓷外壳','Platinum RTD in round ceramic housing'),
    ('Pt1000，技术必须为Platinum RTD','Platinum RTD'),
])
def test_explicit_technology_still_strictly_filters(q,value,manifest):
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('sensor_technology','=',value,source_text=q)]),manifest)
    state=apply_plan(QueryState(),p);ps=filter_products(manifest,state)
    assert any(o.field=='sensor_technology' and o.value==value for o in state.filters)
    assert ps and all(any(str(f['value']).casefold()==value.casefold() for f in _values(x,'sensor_technology')) for x in ps)

@pytest.mark.parametrize('wording',['完全绝缘结构','整体绝缘','fully insulated assembly','300mm PTFE引线、完全绝缘结构'])
@pytest.mark.parametrize('value',['Insulated wire','Insulated stranded wire'])
def test_body_insulation_is_not_a_wire_predicate(wording,value,manifest):
    q='PT1000，'+wording+'，是否需要定制？'
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('wire_length','=',300,'mm'),Op('wire_construction','=',value,source_text=wording)]),manifest)
    s=apply_plan(QueryState(),p)
    assert not any(o.field=='wire_construction' for o in s.filters)
    assert any(o.field=='wire_length' and o.value==300 for o in s.filters)
    assert q==s.scenario
    assert p.raw['semantic_pending_requirements'][0]['status']=='UNKNOWN'
    assert any(e['reason']=='UNVERIFIED_STRUCTURE_TO_WIRE_INSULATION' for e in p.raw['operation_validation']['rejected_operations'])

@pytest.mark.parametrize('wording',['绝缘导线','引线绝缘','insulated wire','wire insulation'])
def test_explicit_wire_insulation_is_allowed(wording,manifest):
    q='PT1000，要求'+wording
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('wire_construction','=','Insulated wire',source_text=wording)]),manifest)
    s=apply_plan(QueryState(),p)
    assert any(o.field=='wire_construction' for o in s.filters)
    assert 'semantic_pending_requirements' not in p.raw

def test_bad_or_is_rejected_whole_and_prior_state_is_immutable(manifest):
    prior=QueryState(category='temperature_sensor',filters=[Op('wire_length','=',300,'mm')]);before=deepcopy(prior.to_dict())
    p=guarded('Pt1000完全绝缘结构',QueryPlan(category='temperature_sensor',filter_groups=[FilterGroup('mixed',[Op('wire_construction','=','Insulated wire'),Op('response_time','=','Fast')])]),manifest)
    s=apply_plan(prior,p)
    assert not s.filter_groups and not any(o.field=='response_time' for o in s.filters)
    assert any(o.field=='wire_length' for o in s.filters)
    assert prior.to_dict()==before
    assert any(e.get('group_id')=='mixed' for e in p.raw['operation_validation']['rejected_operations'])

def test_removal_does_not_get_semantic_rejected(manifest):
    p=guarded('Pt1000，取消导线结构条件',QueryPlan(category='temperature_sensor',operations=[Op('wire_construction',action='remove')]),manifest)
    s=apply_plan(QueryState(category='temperature_sensor',filters=[Op('wire_construction','=','Insulated wire')]),p)
    assert not any(o.field=='wire_construction' for o in s.filters)

@pytest.mark.parametrize('question',['Pt1000，不要绝缘导线','Pt1000, no insulated wire'])
def test_negated_wire_wording_does_not_authorize_positive_predicate(question,manifest):
    p=guarded(question,QueryPlan(category='temperature_sensor',operations=[Op('wire_construction','=','Insulated wire')]),manifest)
    s=apply_plan(QueryState(),p)
    assert not any(o.field=='wire_construction' for o in s.filters)

def test_conflicting_resistance_stays_unknown_data_not_repaired(manifest):
    q='-200~300℃，A级或以上，Pt1000热电阻'
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('operating_temperature_range','covers',[-200,300],'°C')]),manifest)
    ps=filter_products(manifest,apply_plan(QueryState(),p))
    conflicts={x['variant_id'] for x in ps if len({f['value'] for f in _values(x,'nominal_resistance')})>1}
    assert conflicts=={'T_V746','T_V747'}
    assert all(len({f['value'] for f in _values(x,'nominal_resistance')})==2 for x in ps if x['variant_id'] in conflicts)

@pytest.mark.parametrize('designation',['Pt100','Pt500','Pt1000'])
def test_generic_installation_context_is_not_a_technology_qualifier(designation,manifest):
    q=designation+'热电阻，安装在设备上'
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('sensor_technology','=','Platinum resistance temperature detector (RTD)',source_text=q)]),manifest)
    s=apply_plan(QueryState(),p)
    assert not any(o.field=='sensor_technology' for o in s.filters)

def test_bare_english_rtd_synonym_does_not_mean_exact_catalog_literal(manifest):
    p=guarded('Pt1000 Platinum RTD',QueryPlan(category='temperature_sensor',operations=[Op('sensor_technology','=','Platinum RTD')]),manifest)
    assert not any(o.field=='sensor_technology' for o in apply_plan(QueryState(),p).filters)

@pytest.mark.parametrize('source',['两线制','PTFE引线',''])
def test_wire_count_cannot_leave_a_contact_type_or_arm_behind(source,manifest):
    q='两线制PT1000 Class A 300mm PTFE引线，完全绝缘结构，耐环氧灌封，是否需要定制？'
    group=FilterGroup('contact',[Op('connection_type','=','2P contacts, 100% Sn tin-coated, reflow solderable',source_text=source),Op('connection_type','=','Wire',source_text=source)])
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('wire_length','=',300,'mm')],filter_groups=[group]),manifest)
    s=apply_plan(QueryState(),p)
    assert not any(o.field=='connection_type' for g in s.filter_groups for o in g.conditions)
    assert any(o.field=='wire_length' for o in s.filters)
    assert any(e['reason']=='UNVERIFIED_WIRE_COUNT_TO_CONNECTION_TYPE' for e in p.raw['operation_validation']['rejected_operations'])

def test_explicit_catalog_connection_value_is_not_disabled(manifest):
    q='Pt1000两线制，connection_type=Wire'
    p=guarded(q,QueryPlan(category='temperature_sensor',operations=[Op('connection_type','=','Wire',source_text='connection_type=Wire')]),manifest)
    assert any(o.field=='connection_type' for o in apply_plan(QueryState(),p).filters)
