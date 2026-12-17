"""Offline semantic-boundary regressions; no remote calls or source changes."""
import copy
from unittest.mock import patch
import pytest
from answer_v2 import answer_v2
from planner_constraint_guard import guard_planner_constraints, prepare_qualitative_payload
from query_schema_v2 import QueryPlan, QueryState, FilterOperation, apply_plan


def answer(question, products, scenario=None):
    with patch('answer_v2.build_field_registry',return_value={}):
        return answer_v2(question,QueryState(category='temperature_sensor',scenario=scenario),products,[],None,{'chunks':[]})

def test_customization_inquiry_is_not_hard_filter():
    p=QueryPlan(operations=[FilterOperation('customization','=', 'Customer-specific'),FilterOperation('wire_length','=',300,'mm')])
    p=guard_planner_constraints('300mm PTFE引线，是否需要定制？',p,{})
    assert [o.field for o in p.operations]==['wire_length']
    assert p.raw.get('customization_intent')=='CUSTOMIZATION_INQUIRY'

def test_required_customization_remains_explicit():
    p=QueryPlan(operations=[FilterOperation('customization','=','Customer-specific')])
    p=guard_planner_constraints('只要定制版本',p,{})
    assert p.operations and p.raw.get('customization_intent')=='CUSTOMIZATION_REQUIRED'

@pytest.mark.parametrize('query',['给我推荐一个型号','我要PT1000，给我推荐一个型号。'])
def test_one_request_clarifies_without_arbitrary_top10(query):
    ps=[dict(variant_id=str(i),product_name='P'+str(i),model_name='M'+str(i)) for i in range(14)]
    original=copy.deepcopy(ps)
    text=answer(query,ps)
    assert '14' in text and '无法唯一' in text and '温区' in text
    assert '| P0 |' not in text and ps==original

def test_one_unique_candidate():
    text=answer('推荐一个型号',[dict(variant_id='1',product_name='Only',model_name='One')])
    assert 'Only' in text and '1' in text and '唯一' in text

def test_high_concentration_not_all_meet():
    text=answer('需要高浓度环境下的电导率传感器',[dict(product_name='A')]*14)
    assert '浓度' in text and '尚未核验' in text and '单位' in text
    assert '满足当前筛选要求' not in text and '200' not in text

def test_qualitative_stability_does_not_claim_fit():
    text=answer('燃料电池冷却液，响应尽可能快，长期稳定工作',[dict(product_name='A')]*24)
    assert '尚未核验' in text and '时间' in text
    assert '< 0.04' not in text and '满足当前筛选要求' not in text

def test_custom_required_without_evidence_not_ordinary_claim():
    text=answer('只要定制版本',[dict(product_name='Ordinary')])
    assert '尚未核验' in text and '满足当前筛选要求' not in text

def test_q20_invalid_comparison_already_protected_atomic():
    old=QueryState(category='temperature_sensor',filters=[FilterOperation('wire_length','=',300,'mm')],scenario='PCB',temperature_accuracy_request={'status':'old'})
    p=QueryPlan(reset=True,operations=[FilterOperation('response_time','<=','Fast')])
    new=apply_plan(old,p)
    assert new.filters==old.filters and new.scenario=='PCB' and new.temperature_accuracy_request==old.temperature_accuracy_request
    assert p.raw['operation_validation']['status']=='rejected'


@pytest.mark.parametrize('query,field,value',[
    ('高浓度电导率传感器','conductivity_range',[0,200]),
    ('高浓度电导率传感器','cell_constant',0.86),
    ('长期稳定工作','long_term_stability','< 0.04'),
    ('响应尽可能快','response_time',0.1),
    ('是否需要定制','alternative_construction','customer-specific'),
])
def test_prevalidation_preserves_guesses_as_evidence_not_constraints(query,field,value):
    payload={'operations':[{'field':field,'operator':'=','value':value}]}
    before=copy.deepcopy(payload)
    result=prepare_qualitative_payload(query,payload)
    assert result['operations']==[] and result['qualitative_removed_guesses']==payload['operations']
    assert result['qualitative_input_payload']==payload and payload==before


@pytest.mark.parametrize('field,operator,value',[
    ('response_time','<=','Fast'),('long_term_stability','<=','< 0.1'),
    ('response_time','=','Fast'),
])
def test_prevalidation_never_swallows_invalid_comparisons_or_valid_enum(field,operator,value):
    payload={'operations':[{'field':field,'operator':operator,'value':value}]}
    assert prepare_qualitative_payload('希望响应快而且长期稳定',payload)['operations']==payload['operations']


@pytest.mark.parametrize('query',[
    '电导率范围需覆盖0到200mS/cm', '浓度范围要求1至3mol/L',
    '只要定制版本', '响应时间不得超过20ms',
])
def test_explicit_numeric_and_custom_requirements_are_not_relaxed(query):
    payload={'operations':[{'field':'conductivity_range','operator':'covers','value':[0,200]}]}
    assert prepare_qualitative_payload(query,payload)['operations']==payload['operations']


@pytest.mark.parametrize('count',[0,2,20])
def test_tied_or_insufficient_candidates_never_arbitrary_one(count):
    text=answer('推荐一个型号',[dict(product_name='P'+str(i)) for i in range(count)])
    assert '唯一候选' not in text
    if count: assert '无法唯一' in text


def test_custom_inquiry_preserves_all_explicit_constraints_and_groups():
    from query_schema_v2 import FilterGroup
    ops=[FilterOperation('nominal_resistance','=',1000,'Ω'),FilterOperation('wire_length','=',300,'mm'),FilterOperation('connection_type','=','2-wire'),FilterOperation('wire_material','=','PTFE')]
    group=FilterGroup('class',[FilterOperation('tolerance_class','=','F0.15')])
    p=guard_planner_constraints('两线制PT1000 Class A 300mm PTFE 完全绝缘耐环氧灌封，是否需要定制？',QueryPlan(operations=copy.deepcopy(ops),filter_groups=[group]),{})
    assert p.operations==ops and p.filter_groups==[group]
    assert '完全绝缘' in p.scenario and '环氧灌封' in p.scenario


def test_other_family_no_qualitative_keyword_is_unchanged():
    payload={'operations':[{'field':'flow_rate','operator':'>=','value':3}]}
    assert prepare_qualitative_payload('流量至少3',payload)['operations']==payload['operations']


def test_retained_qualitative_session_followup_not_claimed_as_verified():
    text=answer('继续看一下',[dict(product_name='A')],scenario='高浓度环境')
    assert '浓度' in text and '尚未核验' in text


@pytest.mark.parametrize('field,value',[
    ('connection_type','2P contacts, 100% Sn tin-coated, reflow solderable'),
    ('sensor_technology','Platinum resistance temperature detector (RTD)'),
])
def test_q23_nearby_catalog_wording_is_not_an_extra_hard_constraint(field,value):
    p=QueryPlan(operations=[FilterOperation(field,'=',value,source_text='两线制PT1000'),FilterOperation('nominal_resistance','=',1000,'Ω')])
    p=guard_planner_constraints('两线制PT1000 Class A 300mm PTFE引线，是否需要定制？',p,{})
    assert [o.field for o in p.operations]==['nominal_resistance']
    assert '两线制' in p.scenario and 'PTFE' in p.scenario


@pytest.mark.parametrize('value',['0.1','+0.10',' 0.1 '])
def test_q20_unasked_numeric_string_is_not_a_malformed_literal(value):
    raw={'operations':[{'field':'long_term_stability','operator':'<=','value':value,'unit':'%','source_text':'长期稳定工作'}]}
    result=prepare_qualitative_payload('希望响应快，同时长期稳定工作',raw)
    assert result['operations']==[]
    assert result['qualitative_removed_guesses']==raw['operations']


def test_q22_pt1000_single_request_does_not_select_one_technology_spelling():
    p=QueryPlan(operations=[FilterOperation('sensor_technology','=','Platinum resistance temperature detector (RTD)'),FilterOperation('nominal_resistance','=',1000,'Ω')])
    p=guard_planner_constraints('我要PT1000，给我推荐一个型号。',p,{})
    assert [o.field for o in p.operations]==['nominal_resistance']
