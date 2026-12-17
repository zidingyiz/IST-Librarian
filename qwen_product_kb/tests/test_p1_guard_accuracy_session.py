"""Offline P1 contracts. No Qwen, SQLite or source-data mutation."""
import copy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from query_schema_v2 import QueryState, QueryPlan, FilterOperation, normalize_plan, apply_plan, build_field_registry
from temperature_accuracy_query import parse_accuracy_request, update_request
from product_filter_v2 import filter_products
from v2_pipeline import run_v2_state

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def manifest():
    return json.loads((ROOT/'qwen_product_kb/data/conductivity_index/manifest.json').read_text())


@pytest.fixture(scope='module')
def registry(manifest):
    return build_field_registry(manifest, 'temperature_sensor')


def plan_for(op, registry, **extra):
    return normalize_plan(dict(target_entity=dict(category='temperature_sensor'), operations=[op], **extra), registry, {'temperature_sensor'}, planner_category='temperature_sensor')


@pytest.mark.parametrize('field,operator,value,unit', [
    ('response_time','<=','Fast',None),
    ('long_term_stability','<=','< 0.1','%'),
    ('accuracy','<=',None,'K'), ('accuracy','<=','','K'),
    ('response_time','<=',True,'s'), ('response_time','<=',float('nan'),'s'),
    ('response_time','<=',{'value':1},'s'), ('response_time','<=',[1,2],'s'),
    ('response_time','~=',1,'s'), ('no_such_field','=',1,None),
    ('operating_temperature_range','covers',[70,-20],'°C'),
    ('operating_temperature_range','covers',[0],'°C'),
    ('response_time','<=',1,'mm'), ('response_time','<=',1,{'unit':'s'}),
    ('response_time','=','High',None),
])
def test_G01_G04_illegal_patch_is_atomic_and_diagnostic(registry, manifest, field, operator, value, unit):
    prior=QueryState(category='temperature_sensor', filters=[FilterOperation('product_name','contains','P0K1')], temperature_accuracy_request=parse_accuracy_request('±0.2°C'))
    before=copy.deepcopy(prior.to_dict())
    plan=plan_for(dict(field=field,operator=operator,value=value,unit=unit),registry,reset=True)
    assert not plan.operations
    assert plan.raw.get('operation_validation',{}).get('status')=='rejected'
    later=apply_plan(prior,plan)
    assert later.filters==prior.filters
    assert later.temperature_accuracy_request==prior.temperature_accuracy_request
    assert prior.to_dict()==before
    assert later.compatibility_warnings
    with patch('v2_pipeline.retrieve_balanced_context') as rag, patch('v2_pipeline.answer_v2') as answer:
        text,hits,meta=run_v2_state('无效条件更新',later,manifest,None,None)
    assert meta['status']=='INVALID_FILTER_UPDATE'
    assert '未执行' in text and '条件' in text
    rag.assert_not_called();answer.assert_not_called()


@pytest.mark.parametrize('op',[
    dict(field='operating_temperature_range',operator='contains',value=300,unit='°C',source_text='300°C'),
    dict(field='response_time',operator='<=',value=20,unit='ms',source_text='20ms'),
    dict(field='response_time',operator='=',value='Fast'),
    dict(field='product_name',operator='contains',value='P0K1'),
    dict(field='order_code',operator='=',value='100748'),
])
def test_G05_G07_legal_types_and_text_preserved(registry,op):
    plan=plan_for(op,registry)
    assert len(plan.operations)==1
    prior=QueryState(category='temperature_sensor',filters=[FilterOperation('model_name','=','150 °C Series')])
    assert len(apply_plan(prior,plan).filters)==2


def test_bad_OR_group_rejected_independent_peer_commits(registry):
    payload=dict(operations=[dict(field='product_name',value='P0K1',operator='contains')],filter_groups=[dict(group_id='g',conditions=[dict(field='response_time',operator='<=',value='Fast')])])
    plan=normalize_plan(payload,registry,planner_category='temperature_sensor')
    prior=QueryState(category='temperature_sensor',filters=[FilterOperation('order_code','=','100748')])
    later=apply_plan(prior,plan)
    assert later.filters[:1]==prior.filters
    assert later.filters[-1].field=='product_name'
    assert not later.filter_groups
    assert plan.raw['operation_validation']['status']=='partial'
    assert plan.raw['operation_validation']['errors']


def test_dropped_unfounded_numeric_catalog_literal_has_diagnostic(registry):
    p=plan_for(dict(field='long_term_stability',operator='=',value='< 0.04',unit='%',source_text='长期稳定工作'),registry)
    assert not p.operations
    assert p.raw['operation_validation']['errors']


def test_successful_patch_clears_only_previous_guard_notice(registry):
    old=QueryState(category='temperature_sensor',compatibility_warnings=['FILTER_UPDATE_REJECTED: bad','other warning'])
    new=apply_plan(old,plan_for(dict(field='order_code',operator='=',value='100748'),registry))
    assert new.compatibility_warnings==['other warning']


def test_q20_quantitative_guess_cannot_hide_by_omitting_source_text(registry):
    from query_schema_v2 import validate_plan_operations
    p=plan_for(dict(field='long_term_stability',operator='=',value='< 0.04',unit='%'),registry)
    p=validate_plan_operations(p,registry,question='希望响应快且长期稳定工作')
    assert p.raw['operation_validation']['status']=='rejected'


@pytest.mark.parametrize('query,mode,target', [
    ('300°C工作，±0.2°C','INDEPENDENT',None),
    ('600°C，同时要求±0.05°C','INDEPENDENT',None),
    ('在300°C必须达到±0.2°C','EXPLICIT',300),
    ('300°C下精度必须优于±0.2°C','EXPLICIT',300),
    ('300°C时必须满足±0.2°C','EXPLICIT',300),
    ('±0.2°C @ 300°C','EXPLICIT',300),
    ('±0.2 K at 300°C','EXPLICIT',300),
    ('保证±0.2°C在300°C','EXPLICIT',300),
    ('整个-20～70°C都要保证±0.2°C','EXPLICIT',[-20,70]),
])
def test_A01_A06_binding_with_structured_target(query,mode,target):
    request=parse_accuracy_request(query)
    assert request['temperature_binding_mode']==mode
    if target is not None:
        assert request['temperature_target']['value_c']==target
        assert request['binding_evidence']['source_text']==query
    else:
        assert not request.get('temperature_target')


def test_A07_threshold_patch_retains_target_and_evidence():
    previous=parse_accuracy_request('必须在300°C达到±0.2°C')
    updated=update_request('精度改成±0.3°C',previous)
    assert updated['threshold_abs_c']==0.3
    assert updated['temperature_binding_mode']=='EXPLICIT'
    assert updated['temperature_target']==previous['temperature_target']
    assert updated['binding_evidence']==previous['binding_evidence']
    assert previous['threshold_abs_c']==0.2


def test_A08_followup_target_replaces_without_faking_evidence():
    old=parse_accuracy_request('必须在300°C达到±0.2°C')
    new=update_request('在100°C达到前面的精度',old)
    assert new['threshold_abs_c']==0.2
    assert new['temperature_target']['value_c']==100
    assert new['binding_evidence']['source_text']=='在100°C达到前面的精度'
    assert '±0.2' not in new['binding_evidence']['source_text']


@pytest.mark.parametrize('query',['无需在该温度保证精度','温度还是300°C，但精度不用限定在这个温度点'])
def test_A09_explicit_release(query):
    new=update_request(query,parse_accuracy_request('必须在300°C达到±0.2°C'))
    assert new['temperature_binding_mode']=='INDEPENDENT'
    assert not new.get('temperature_target') and not new.get('binding_evidence')


def test_A10_clear_does_not_revive():
    old=parse_accuracy_request('必须在300°C达到±0.2°C')
    cleared=update_request('取消精度要求',old)
    assert cleared is None
    assert update_request('温度改为100°C',cleared) is None
    assert update_request('清空精度条件',old) is None


def test_A11_invalid_precision_patch_keeps_old():
    old=parse_accuracy_request('必须在300°C达到±0.2°C')
    diagnostics=[]
    assert update_request('精度改为±无效°C',old,diagnostics=diagnostics)==old
    assert diagnostics
    diagnostics=[]
    assert update_request('切换Explicit模式',old,diagnostics=diagnostics)==old
    assert diagnostics


def test_contextual_whole_range_is_opt_in_not_automatic_operating_target():
    old=parse_accuracy_request('±0.2°C')
    context=[FilterOperation('operating_temperature_range','covers',[-20,70],'°C')]
    assert update_request('工作温度还是-20～70°C',old,operating_context=context)==old
    new=update_request('整个之前那个工作区间都要保证精度',old,operating_context=context)
    assert new['temperature_target']['value_c']==[-20,70]
    assert new['binding_evidence']['target_origin']=='OPERATING_CONTEXT_REFERENCE'


def test_A12_sidebar_operating_edit_does_not_change_accuracy_target(manifest):
    old=QueryState(category='temperature_sensor',temperature_accuracy_request=parse_accuracy_request('在100°C达到±0.2°C'))
    later=apply_plan(old,QueryPlan(operations=[FilterOperation('operating_temperature_range','contains',300,'°C')]))
    assert later.temperature_accuracy_request==old.temperature_accuracy_request
    text,hits,meta=run_v2_state('调整目录筛选',later,manifest,None,None)
    assert meta['status']=='NO_VERIFIED_ACCURACY_MATCH' and not hits


@pytest.mark.parametrize('explicit',[False,True])
def test_A13_A14_pcb_requirement_visible_and_never_claimed_verified(manifest,explicit):
    request=parse_accuracy_request('在300°C达到±0.2°C' if explicit else '±0.2°C')
    state=QueryState(category='temperature_sensor',scenario='需要PCB安装的温度传感器',temperature_accuracy_request=request)
    text,_,_=run_v2_state('调整目录筛选',state,manifest,None,None)
    assert 'PCB' in text and '尚未核验' in text
    state.scenario=None
    clean,_,_=run_v2_state('只查精度',state,manifest,None,None)
    assert 'PCB' not in clean


def test_guard_rejection_does_not_reset_accuracy_via_real_turn(manifest,registry):
    from types import SimpleNamespace
    from v2_pipeline import run_v2_turn
    old=QueryState(category='temperature_sensor',temperature_accuracy_request=parse_accuracy_request('在300°C达到±0.2°C'))
    bad=plan_for(dict(field='response_time',operator='<=',value='Fast'),registry,reset=True)
    with patch('v2_pipeline.resolve_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.resolve_similar_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.classify_sensor_category',return_value=SimpleNamespace(sensor_type='temperature_sensor',category_action=None)),patch('v2_pipeline.plan_query',return_value=bad):
        answer,new,_,_=run_v2_turn('精度改成±0.3°C',old,manifest,None,None)
    assert new.temperature_accuracy_request==old.temperature_accuracy_request
    assert '未执行' in answer


def test_missing_explicit_target_with_threshold_is_rejected():
    old=parse_accuracy_request('在300°C达到±0.2°C')
    notes=[]
    assert update_request('Explicit精度改为±0.3°C',old,diagnostics=notes)==old
    assert notes


def test_invalid_accuracy_reset_patch_is_atomic(manifest):
    from types import SimpleNamespace
    from v2_pipeline import run_v2_turn
    old=QueryState(category='temperature_sensor',filters=[FilterOperation('operating_temperature_range','contains',300,'°C')],temperature_accuracy_request=parse_accuracy_request('在300°C达到±0.2°C'))
    with patch('v2_pipeline.resolve_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.resolve_similar_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.classify_sensor_category',return_value=SimpleNamespace(sensor_type='temperature_sensor',category_action=None)),patch('v2_pipeline.plan_query',return_value=QueryPlan(category='temperature_sensor',reset=True)):
        text,new,_,_=run_v2_turn('切换Explicit模式，精度±无效°C',old,manifest,None,None)
    assert new.temperature_accuracy_request==old.temperature_accuracy_request
    assert new.filters==old.filters
    assert new.compatibility_warnings


def test_legacy_accuracy_filter_clear_and_pcb_persistence_through_turn(manifest):
    from types import SimpleNamespace
    from v2_pipeline import run_v2_turn
    old=QueryState(category='temperature_sensor',filters=[FilterOperation('accuracy','<=',0.2,'K')],temperature_accuracy_request=parse_accuracy_request('±0.2°C'))
    def turn(q,state,plan):
        with patch('v2_pipeline.resolve_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.resolve_similar_product_identity',return_value=SimpleNamespace(status='none')),patch('v2_pipeline.classify_sensor_category',return_value=SimpleNamespace(sensor_type='temperature_sensor',category_action=None)),patch('v2_pipeline.plan_query',return_value=plan),patch('v2_pipeline.retrieve_balanced_context',return_value=([],[])),patch('v2_pipeline.answer_v2',return_value='ordinary answer'):
            return run_v2_turn(q,state,manifest,None,SimpleNamespace(top_k=3))
    _,cleared,_,_=turn('清空精度条件',old,QueryPlan(category='temperature_sensor'))
    assert cleared.temperature_accuracy_request is None and not cleared.filters
    text,pcb,_,_=turn('需要PCB安装，精度±0.2°C',QueryState(category='temperature_sensor'),QueryPlan(category='temperature_sensor'))
    assert 'PCB' in pcb.scenario and '尚未核验' in text
    assert 'PCB' in run_v2_state('调整目录筛选',pcb,manifest,None,None)[0]
    transient,_,_,_=turn('需要PCB安装，精度±0.2°C',QueryState(category='temperature_sensor'),QueryPlan(category='temperature_sensor',scenario='温度选型',scenario_action='transient'))
    assert 'PCB' in transient and '尚未核验' in transient
