"""Answer contracts, adversarial generation, and evidence authority (no API)."""
import json
from copy import deepcopy

import pytest

from answer_integrity import build_contract, render_answer, validate_model_output, answer_completion
from query_schema_v2 import QueryState


def product(vid, model='M1', name=None):
    return dict(variant_id=vid, model_id=model, model_name=model,
                product_name=name or 'Sensor '+vid, order_code='ORDER-'+vid,
                facts=[])


def hit(text, ids, scope='variant', source='document', chunk='C1'):
    return dict(record_type='knowledge', scope=scope, source=source,
                chunk_id=chunk, text=text, content_types=['application'],
                variant_ids=ids if scope=='variant' else [],
                model_ids=ids if scope!='variant' else [])


@pytest.mark.parametrize('count,limit',[(0,10),(1,10),(12,10),(14,4),(5,1),(5,20)])
def test_db_window_counts_order_and_identity(count,limit):
    ps=[product('V'+str(i),name='Same name') for i in range(count)]
    state=QueryState(category='temperature_sensor',limit=limit)
    contract=build_contract('场景',state,ps,[])
    text=render_answer('场景',state,ps,{},contract,[])
    assert contract['total_matches']==count
    assert contract['displayed_count']==min(count,limit)
    assert contract['unshown_count']==max(0,count-limit)
    assert contract['displayed_variant_ids']==[p['variant_id'] for p in ps[:limit]]
    assert text.count('| 产品名 | 订货号 |')==1
    for p in ps[:limit]:
        assert '| Same name | '+p['order_code']+' |' in text
    if count>limit:assert f'另有 {count-limit} 款目录候选' in text
    assert '工作温区不等于该温度下的精度保证' in text


def test_fourteen_db_eight_verified_never_recommended():
    ps=[product('V'+str(i)) for i in range(14)]
    hs=[hit('It is intended for wastewater applications.',['V'+str(i)],chunk=str(i)) for i in range(8)]
    c=build_contract('废水',QueryState(),ps,hs)
    assert (c['total_matches'],c['application_verified_count'],c['recommended_variant_ids'])==(14,8,[])


@pytest.mark.parametrize('scope',['category','structural_or_general','family'])
def test_general_scope_cannot_grant_variant_applications(scope):
    c=build_contract('废水',QueryState(),[product('V1')],[hit('It is intended for wastewater applications.',['M1'],scope)])
    assert not c['claims']


def test_cross_document_and_claim_isolation_for_humidity():
    ps=[product(v,'MH') for v in ['VH002','VH003','VH004','VH005']]
    hs=[hit('It is intended for measurements in oil.',['VH003'],source='A'),
        hit('It is intended for measurements in oil.',['VH005'],source='B'),
        hit('Wires support integration into detecting probes. This statement applies to the listed variants.',['VH002','VH003','VH004'],chunk='C2')]
    c=build_contract('油中',QueryState(),ps,hs)
    assert c['application_verified_variant_ids']==['VH003','VH005']
    assert {ref for claim in c['claims'] if claim['key']=='oil_measurement' for ref in claim['evidence_refs']}=={'A#C1','B#C1'}
    assert all('VH002' not in claim['allowed_variant_ids'] for claim in c['claims'] if claim['key']=='oil_measurement')


def test_other_family_collective_models_and_unbound_sibling():
    ps=[product('A','Alpha'),product('B','Beta'),product('C','Gamma'),product('D','Delta')]
    h=hit('For drinking water and wastewater, Alpha, Beta, or Gamma can be selected according to range.',['Alpha','Beta','Gamma'],'multi_model')
    c=build_contract('废水',QueryState(),ps,[h])
    assert c['application_verified_variant_ids']==['A','B','C']
    h['applicable_candidate_ids']=['A','B']
    assert build_contract('废水',QueryState(),ps,[h])['application_verified_variant_ids']==['A','B']


def test_application_label_does_not_invent_measurement_kind_across_families():
    c=build_contract('油中',QueryState(),[product('VF9')],[hit('Applications include lubrication and gear-oil systems.',['VF9'])])
    assert c['claims'][0]['key']=='oil_measurement'
    assert '湿度' not in c['claims'][0]['label']


@pytest.mark.parametrize('text',[
    'It is not suitable for wastewater applications.',
    'It is unsuitable for wastewater applications.',
    'It is intended for wastewater applications only if externally protected.',
    'Unknown suitability for wastewater applications.',
    'SpecialSubvariant is intended for wastewater applications.',
])
def test_negative_conditional_unknown_or_ambiguous_subject_not_granted(text):
    c=build_contract('废水',QueryState(),[product('V1')],[hit(text,['M1'],'model')])
    assert not c['claims'] and c['diagnostics']


def test_corrupt_scope_metadata_is_diagnostic_and_db_survives():
    h=hit('It is intended for wastewater applications.',['V1']);h['variant_ids']='V1'
    c=build_contract('废水',QueryState(),[product('V1')],[h])
    assert c['total_matches']==1 and not c['claims']
    assert c['diagnostics'][0]['code']=='INVALID_EVIDENCE_SCOPE'


def test_duplicate_reference_conflict_fail_closed():
    hs=[hit('It is intended for wastewater applications.',['V1']),hit('It is intended for wastewater applications and medical applications.',['V2'])]
    c=build_contract('废水',QueryState(),[product('V1'),product('V2')],hs)
    assert not [x for x in c['claims'] if x['key']=='wastewater']
    assert any(x['code']=='EVIDENCE_REFERENCE_CONFLICT' for x in c['diagnostics'])


@pytest.mark.parametrize('payload,code',[
    ('7款\n|假产品|\n8款\n|假产品|','UNSTRUCTURED_ANSWER_REPLACED'),
    ({'total_matches':8},'COUNT_MISMATCH'),
    ({'displayed_variant_ids':['FAKE']},'CANDIDATE_IDENTITY_OR_ORDER_MISMATCH'),
    ({'order_code':'FAKE'},'UNAUTHORIZED_ANSWER_FIELDS'),
    ({'claim_ids':['missing']},'UNKNOWN_CLAIM_REFERENCE'),
    ({'notes':['VH002适用于油介质']},'UNAUTHORIZED_NOTE'),
    ({'recommended_variant_ids':['V1']},'RECOMMENDATION_NOT_AUTHORIZED'),
])
def test_adversarial_generation_replaced_with_one_db_owned_table(payload,code):
    ps=[product('V1')];state=QueryState()
    c=build_contract('场景',state,ps,[])
    errors=validate_model_output(payload if isinstance(payload,str) else json.dumps(payload),c)
    assert code in errors
    text=render_answer('场景',state,ps,{},c,errors)
    assert text.count('| 产品名 | 订货号 |')==1 and '| Sensor V1 | ORDER-V1 |' in text
    assert '未确认（不等于不适用）' in text and code not in text


def test_scope_violation_and_missing_reference_are_reported():
    c=build_contract('废水',QueryState(),[product('V1'),product('V2')],[hit('It is intended for wastewater applications.',['V1'])])
    claim=c['claims'][0]
    raw=json.dumps({'claims':[{'claim_id':claim['claim_id'],'variant_ids':['V2'],'evidence_refs':['missing']}]})
    errors=validate_model_output(raw,c)
    assert 'CLAIM_SCOPE_VIOLATION' in errors and 'EVIDENCE_REFERENCE_MISMATCH' in errors
    assert validate_model_output(json.dumps({'claim_ids':[claim['claim_id']],'notes':[]}),c)==[]


def test_inputs_are_not_mutated():
    ps=[product('V1')];hs=[hit('It is intended for wastewater applications.',['V1'])]
    before=deepcopy((ps,hs))
    build_contract('废水',QueryState(),ps,hs)
    assert (ps,hs)==before


def test_transport_failure_is_visible_without_leaking_exception_text():
    class Broken:
        def client(self):raise RuntimeError('SECRET')
    response,errors=answer_completion(Broken(),{'total_matches':1})
    assert response is None and errors==['ANSWER_MODEL_ERROR_RuntimeError']
    with pytest.raises(RuntimeError):answer_completion(Broken(),None)
