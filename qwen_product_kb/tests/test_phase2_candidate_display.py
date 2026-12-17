"""DB_MATCH display boundaries, without API calls or application guarantees."""
from copy import deepcopy
from unittest.mock import patch
import re

import pytest

from answer_v2 import answer_v2
from query_schema_v2 import QueryState, FilterOperation, SortOperation

def product(index, **fields):
    labels={'conductivity_range':'Conductivity Range','response_time':'Response Time',
            'long_term_stability':'Long-term Stability','length':'Length','width':'Width',
            'height':'Height','operating_temperature_range':'Operating Temperature Range'}
    return dict(variant_id=f'V{index}',product_name=f'Catalog {index}',order_code=f'O{index}',
                facts=[dict(parameter=labels[k],value=v,unit='') for k,v in fields.items()])

def run(question,state,products,hits=None):
    before=deepcopy((state.to_dict(),products,hits))
    with patch('answer_v2.build_field_registry',return_value={}), patch('answer_v2._invalid_candidate_names',return_value=[]):
        answer=answer_v2(question,state,products,hits or [],None,{'chunks':[]})
    assert (state.to_dict(),products,hits)==before
    return answer

def ids(text):
    return ['V'+n for n in re.findall(r'^\|\s*Catalog \d+\s*\|\s*O(\d+)\s*\|',text,re.M)]

def test_dimensions_and_range_show_current_subset_without_application_claim():
    state=QueryState(category='temperature_sensor',limit=2,filters=[
        FilterOperation('length','<=',2.5,'mm'),FilterOperation('width','<=',1.6,'mm'),
        FilterOperation('height','<=',1.1,'mm'),FilterOperation('operating_temperature_range','covers',[-40,150],'°C')])
    ps=[product(i,length='1.6',width='1.2',height='0.6',operating_temperature_range='[-50,150]') for i in range(4)]
    text=run('尺寸三维加温区，请推荐',state,ps)
    assert ids(text)==['V0','V1']
    assert '候选共 4 款' in text and '本次展示 2 款' in text
    assert '场景适用性尚未核验' in text and '下一步请补充' in text
    assert all(value in text for value in ['1.6','1.2','0.6','[-50,150]'])

def test_high_concentration_displays_ranges_without_converting_concentration():
    ps=[product(i,conductivity_range='[0.1,200] mS/cm') for i in range(14)]
    text=run('高浓度环境的电导率传感器',QueryState(category='conductivity_sensor'),ps)
    assert len(ids(text))==10 and '候选共 14 款' in text
    assert '[0.1,200] mS/cm' in text and '不能直接换算' in text
    assert '满足当前筛选要求' not in text and '尚未核验' in text

@pytest.mark.parametrize('query',['响应尽可能快，长期稳定，燃料电池冷却液','PCB安装，响应快'])
def test_fast_is_sample_not_numeric_ranking_or_compatibility(query):
    state=QueryState(category='temperature_sensor',filters=[FilterOperation('response_time','=','Fast')],sort=[SortOperation('response_time')])
    ps=[product(1,response_time='Fast'),product(2,response_time='< 1.5 s')]
    text=run(query,state,ps)
    assert ids(text)==['V1','V2']
    assert '不代表性能优劣排序' in text and '不能与秒数直接比较' in text
    assert '结果已按' not in text and '最佳' not in text
    if 'PCB' in query: assert 'PCB 安装适配尚未核验' in text
    else: assert '冷却液介质兼容性及该应用场景适配尚未核验' in text

@pytest.mark.parametrize('query,filters',[
    ('我需要温度传感器，请帮我选型',[]),
    ('我要PT1000，给我推荐一个型号',[FilterOperation('sensor_material','=','Platinum'),FilterOperation('nominal_resistance','=',1000,'Ω')]),
])
def test_identity_or_vague_request_keeps_clarification(query,filters):
    text=run(query,QueryState(category='temperature_sensor',filters=filters),[product(i) for i in range(20)])
    assert '请补充' in text and '唯一候选' not in text
    if filters:
        assert ids(text)==[f'V{i}' for i in range(10)] and '20 款' in text
    else:
        assert not ids(text) and '当前展示 0 款' in text

def test_no_objective_preference_values_still_clarifies():
    text=run('高浓度电导率传感器',QueryState(category='conductivity_sensor'),[product(1)])
    assert not ids(text) and '请先补充' in text

def test_empty_db_never_reintroduces_product_from_evidence():
    state=QueryState(category='temperature_sensor',filters=[FilterOperation('operating_temperature_range','contains',900,'°C')])
    text=run('测量900℃，响应快，请推荐',state,[],[dict(record_type='knowledge',variant_ids=['V99'],text='其它型号')])
    assert not ids(text) and '未找到候选' in text and 'V99' not in text

def test_general_chunk_cannot_upgrade_variant_or_add_outside_db():
    ps=[product(1,response_time='Fast')]
    text=run('PCB上响应快，推荐温度传感器',QueryState(category='temperature_sensor'),ps,
             [dict(record_type='knowledge',binding_basis='category_general_only',text='所有产品适用于PCB',variant_ids=['V99'])])
    assert ids(text)==['V1'] and 'V99' not in text
    assert 'PCB 安装适配尚未核验' in text

def test_customization_does_not_become_ordinary_shortlist():
    state=QueryState(category='temperature_sensor',filters=[FilterOperation('wire_length','=',300,'mm')])
    text=run('300mm PTFE，是否需要定制？',state,[product(1)])
    assert not ids(text) and '定制需求尚未核验' in text

def test_duplicate_chunks_keep_variant_rows_unique():
    p=product(1,conductivity_range='[0.1,200]')
    text=run('高浓度电导率传感器',QueryState(category='conductivity_sensor'),[p,deepcopy(p)])
    assert ids(text)==['V1'] and '候选共 1 款' in text and '本次展示 1 款' in text
