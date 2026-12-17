"""Answer-only contracts: DB owns identities; scoped source clauses own claims.

This adapter does not retrieve, change bindings, or infer undocumented aliases.
Its application vocabulary and clause grammar are intentionally conservative:
unrecognized source language stays unconfirmed rather than receiving an ACL.
"""
from __future__ import annotations

import hashlib
import json
import re


# Cross-family application concepts, never product/question identifiers.
APPLICATIONS = {
    'wastewater': ('废水应用', r'\bwaste[ -]?water\b|废水'),
    'drinking_water': ('饮用水应用', r'\bdrinking[ -]water\b|饮用水'),
    'seawater': ('海水应用', r'\bsea[ -]?water\b|海水'),
    'process_water': ('过程水应用', r'\bprocess[ -]water\b|工艺水|过程水'),
    'oil_measurement': ('油介质相关应用', r'\boils?\b|油介质|油中'),
    'harsh_environment': ('严苛环境应用', r'\b(?:extreme|harsh|challenging) environments?\b|严苛环境|极端环境'),
    'probe_integration': ('探头集成', r'\b(?:detecting )?probes?\b|探头'),
    'compressed_air_billing': ('压缩空气计量', r'\bcompressed.air billing\b|压缩空气'),
    'medical': ('医疗技术应用', r'\bmedical\b|医疗'),
    'biotechnology': ('生物相关应用', r'\b(?:biological|biotechnology)\b|生物技术'),
    'hvac': ('暖通相关应用', r'\bHVAC\b|\bair conditioning\b|\bbuilding automation\b|暖通|空调'),
    'device_monitoring': ('设备监测', r'\bdevice monitoring\b|设备监测'),
    'automotive': ('汽车系统', r'\bautomotive\b|汽车系统'),
    'coolant_monitoring': ('冷却液监测', r'\bcoolant monitoring\b|冷却液监测'),
    'automation': ('自动化技术', r'\b(?:factory.automation|automation technology)\b|自动化技术'),
    'process_control': ('过程与调控技术', r'\bprocess and (?:regulation|control) technology\b|过程调控'),
    'portable_devices': ('电池供电便携设备', r'\bbattery.operated portable devices\b|电池供电便携'),
    'chemical_processing': ('化学处理', r'\bchemical (?:processing|industry)\b|化学处理'),
    'food_beverage': ('食品饮料工业', r'\bfood and beverage\b|食品饮料'),
    'water_quality': ('水质测量', r'\bwater.quality\b|水质'),
}
NOTE_TEXT = {
    'APPLICATION_PENDING': '未列明的应用断言尚未确认；没有证据不等于不适用。',
    'COMPARISON_PENDING': '缺少同工况、同基准的直接比较证据，不能据此唯一推荐或判断哪个型号更优。',
    'NEED_OPERATING_CONDITIONS': '请补充介质、工况、安装方式与验收标准，以便逐项核验应用要求。',
    'OPERATING_NOT_ACCURACY': '工作温区不等于该温度下的精度保证；IEC 等级及其精度适用温区需按现有精度规则单独核验。',
}


def application_requirement(question: str) -> str | None:
    """Keep a declared use in the answer even when the planner emits no scenario."""
    if re.search(r"哪些用途|适用于什么|应用场景有哪些|\bwhat (?:applications|is .* used for)", question, re.I):
        return None
    if re.search(r"不用于|无需核验应用|\bnot (?:for|used for)", question, re.I):
        return None
    explicit = re.search(
        r"用于\s*\S|要用在|用在|应用于|安装在|配合.{1,18}使用|"
        r"\b(?:intended|needed|suitable|used) for\s+\S|\bfor (?:use in|use with|measuring)\s+\S",
        question, re.I,
    )
    if explicit or any(re.search(pattern, question, re.I) for _, pattern in APPLICATIONS.values()):
        return question
    return None


def application_followup(category):
    return {
        "conductivity_sensor": "请提供溶液成分、预期电导率和工作温度，以便核对适用性。",
        "flow_sensor": "请提供介质组成、流量范围及工作条件，以便核对适用性。",
        "temperature_sensor": "请提供测量环境和安装方式，以便核对适用性。",
        "humidity_sensor": "请提供被测介质、湿度范围和工作温度，以便核对适用性。",
    }.get(category, "请提供实际使用环境，以便核对适用性。")


def requires_integrity(question, state):
    """Guard the existing free-form scene/product path, not Phase1/2 routes."""
    # Pure general explanations remain general; their broad factual QA is a
    # separate concern. They may not be used to certify any concrete Variant.
    identity = any(op.field in {'variant_id','model_id','model_name','product_name','order_code'} for op in state.filters)
    application = application_requirement(question) or re.search(r'场景|适用|应用|application|suitable', question, re.I)
    general = bool(re.search(r'原理|安装|维护|注意事项|区别|principle|maintenance',question,re.I))
    return bool(application or identity or state.filters or state.filter_groups or not general)


def _identities(products):
    seen=set(); result=[]
    for p in products:
        key=p.get('variant_id') or p.get('model_id')
        if not key or key in seen:
            continue
        seen.add(key);result.append(p)
    return result


def _clauses(text):
    for match in re.finditer(r'.+?(?:[.!?](?=\s|$)|[;\n]|$)', text, re.S):
        clause=match.group().strip()
        if clause:
            start=match.start()+len(match.group())-len(match.group().lstrip())
            yield start,start+len(clause),clause


def _positive_application_clause(clause):
    if re.search(r'\b(?:not|no|neither|never|cannot|unsuitable|unsupported|unverified|unconfirmed|unknown|except|unless|whereas|while|if|only|provided)\b|未确认|不适用',clause,re.I):
        return False
    return bool(re.search(
        r'application areas? include|applications? (?:include|are)|\bintended for|\bsuitable for|'
        r'can be (?:selected|used)|for .*(?:measurements?|applications?|environments?)|'
        r'support(?:s)? integration|used in|明确适用|用于',clause,re.I))


def _subject_ids(hit, clause, products, allowed):
    """Narrow existing permission; never invent a product-name relationship."""
    scope=hit.get('scope')
    linked=hit.get('variant_ids',[]) if scope=='variant' else hit.get('model_ids',[])
    # Exact Variant names/IDs restrict a clause even inside a model block.
    exact_variants=[]
    for p in products:
        for name in (p.get('variant_id'),p.get('product_name')):
            if name and len(str(name))>2 and re.search(r'(?<![\w.])'+re.escape(str(name))+r'(?![\w.])',clause,re.I):
                exact_variants.append(p['variant_id']);break
    if exact_variants:
        if len(set(exact_variants))>1 and not re.search(r'\b(?:and|or|all|both)\b',clause,re.I):
            return [],'AMBIGUOUS_CLAIM_SUBJECT'
        licensed=[v for v in allowed if v in exact_variants]
        return licensed,'exact_variant_subject' if licensed else 'CLAIM_SUBJECT_OUTSIDE_SCOPE'
    if len(linked)==1:
        # With model scope, a more specific named subject must not silently
        # grant all siblings. Pronouns and application-list clauses are safe
        # only in this single declared subject context.
        if scope in {'model','multi_model'}:
            head=re.match(r'\s*(?:The\s+)?(.+?)\s+(?:is|are|can be|has)\b',clause,re.I)
            if head:
                models={str(p.get('model_name') or '').casefold() for p in products if p.get('variant_id') in allowed}
                if head.group(1).casefold() not in models|{'it','they','these sensors','the sensors','this sensor'}:
                    return [],'AMBIGUOUS_CLAIM_SUBJECT'
        return allowed,'single_declared_subject'
    # Explicit common statement over the listed variants. This is stronger
    # than simply sharing a category/model or appearing in the same chunk.
    if scope=='variant' and re.search(r'this statement applies to the listed .{0,100}variants',hit.get('text',''),re.I):
        return allowed,'explicit_collective_variant_statement'
    # Collective alternatives: "For ..., Alpha, Beta, or Gamma can be
    # selected". Count consistency guards against a partial-subject clause.
    options=re.search(r'\bfor\b.+?,\s*((?-i:[A-Z][A-Za-z0-9._-]*)(?:\s*,\s*(?-i:[A-Z][A-Za-z0-9._-]*))*\s*,?\s+(?:or|and)\s+(?-i:[A-Z][A-Za-z0-9._-]*))\s+can be selected',clause,re.I)
    if scope in {'model','multi_model'} and options:
        names=re.findall(r'\b[A-Z][A-Za-z0-9._-]*\b',options.group(1))
        if len(set(names))==len(set(linked)):
            return allowed,'collective_options_with_curated_model_scope'
    # Exact model subjects with one shared predicate are also lawful.
    named={p.get('model_id') for p in products if p.get('model_name') and re.search(r'(?<![\w.])'+re.escape(p['model_name'])+r'(?![\w.])',clause,re.I)}
    if len(named)==1 and named<=set(hit.get('model_ids',[])):
        names={p['model_name'] for p in products if p.get('model_id') in named}
        if any(re.match(r'(?:The\s+)?'+re.escape(name)+r'\s+(?:is|are|application)',clause,re.I) for name in names):
            return [p['variant_id'] for p in products if p.get('model_id') in named and p.get('variant_id') in allowed],'exact_model_subject'
    if named and named<=set(hit.get('model_ids',[])) and re.search(r'\b(?:and|both|all)\b.+(?:suitable|intended)|applications? (?:include|are)',clause,re.I):
        return [p['variant_id'] for p in products if p.get('model_id') in named and p.get('variant_id') in allowed],'explicit_collective_model_subject'
    return [],'CLAIM_SCOPE_UNRESOLVED'


def build_contract(question, state, products, knowledge_hits):
    from retrieval_router import bind_knowledge_to_candidates
    products=_identities(products); shown=products[:state.limit]
    ordered_ids=[p.get('variant_id') or p.get('model_id') for p in products]
    shown_ids=ordered_ids[:state.limit]
    requested=[key for key,(_,pattern) in APPLICATIONS.items() if re.search(pattern,question,re.I)]
    claims=[]; diagnostics=[]
    for number,hit in enumerate(knowledge_hits):
        ref=str(hit.get('source') or 'unknown')+'#'+str(hit.get('chunk_id') or hit.get('id') or f'evidence-{number}')
        if hit.get('record_type')!='knowledge':
            continue
        if hit.get('scope') not in {'variant','model','multi_model'} or 'application' not in (hit.get('content_types') or []):
            continue
        if any(not isinstance(hit.get(field,[]),list) or any(not isinstance(v,str) for v in hit.get(field,[])) for field in ('model_ids','variant_ids')):
            diagnostics.append({'code':'INVALID_EVIDENCE_SCOPE','evidence_ref':ref});continue
        bound,reason=bind_knowledge_to_candidates(hit,shown)
        if bound is None:
            diagnostics.append({'code':'EVIDENCE_NOT_BOUND','evidence_ref':ref,'reason':reason});continue
        allowed=list(bound['applicable_candidate_ids'])
        # Respect the caller's already-bound window, including explicit empty.
        if 'applicable_candidate_ids' in hit:
            allowed=[v for v in allowed if v in (hit.get('applicable_candidate_ids') or [])]
        for index,(start,end,clause) in enumerate(_clauses(hit.get('text',''))):
            concepts=[key for key,(_,pattern) in APPLICATIONS.items() if re.search(pattern,clause,re.I)]
            if not concepts:
                continue
            if not _positive_application_clause(clause):
                diagnostics.append({'code':'APPLICATION_CLAUSE_NOT_AUTHORIZED','evidence_ref':ref,'clause_index':index});continue
            licensed,basis=_subject_ids(hit,clause,shown,allowed)
            if not licensed:
                diagnostics.append({'code':basis,'evidence_ref':ref,'clause_index':index});continue
            for key in concepts:
                claims.append({'claim_id':f'{ref}:{index}:{key}','key':key,'label':APPLICATIONS[key][0],
                    'allowed_variant_ids':licensed,'scope':hit['scope'],'subject_basis':basis,
                    'evidence_refs':[ref],'source':hit.get('source'),'page':hit.get('page'),
                    'quote_span':[start,end],'quote_sha256':hashlib.sha256(clause.encode()).hexdigest(),
                    'source_scope_sha256':hashlib.sha256(json.dumps({k:hit.get(k,[]) for k in ('scope','model_ids','variant_ids')},sort_keys=True).encode()).hexdigest(),
                    'conditions':list(hit.get('applicability_conditions') or [])})
    merged={};conflicts=set()
    for claim in claims:
        key=claim['claim_id'];previous=merged.get(key)
        if previous and any(previous[field]!=claim[field] for field in ('quote_sha256','source_scope_sha256')):
            conflicts.add(key);diagnostics.append({'code':'EVIDENCE_REFERENCE_CONFLICT','claim_id':key})
        elif previous:
            previous['allowed_variant_ids']=[v for v in ordered_ids if v in previous['allowed_variant_ids'] or v in claim['allowed_variant_ids']]
        else:merged[key]=claim
    claims=[claim for key,claim in merged.items() if key not in conflicts]
    relevant=[c for c in claims if not requested or c['key'] in requested]
    verified=[v for v in ordered_ids if any(v in c['allowed_variant_ids'] for c in relevant)]
    return {'total_matches':len(products),'displayed_variant_ids':shown_ids,'displayed_count':len(shown),
            'unshown_count':len(products)-len(shown),'db_variant_ids':ordered_ids,
            'selected_identity':[op.to_dict() for op in state.filters if op.field in {'variant_id','model_id','model_name','product_name','order_code'}],
            'requested_claim_keys':requested,'claims':claims,'application_verified_variant_ids':verified,
            'application_verified_count':len(verified),'recommended_variant_ids':[],
            'diagnostics':diagnostics,'evidence_window_variant_ids':shown_ids}


def model_instruction(contract):
    return ('本轮最终候选表、计数、具体应用断言均由外部合同渲染。你只能返回JSON对象，'
            '包含claim_ids（仅引用下列合法claim_id）和notes（仅选说明码）；不要返回自由文字、产品列表、推荐或计数。'
            'notes可用：'+json.dumps(list(NOTE_TEXT),ensure_ascii=False)+'。合法合同：'+
            json.dumps({k:contract[k] for k in ('total_matches','displayed_variant_ids','claims')},ensure_ascii=False))


def answer_completion(settings, contract, **kwargs):
    """Only guarded answers can fall back; never hide a transport failure."""
    try:
        return settings.client().chat.completions.create(**kwargs), []
    except Exception as exc:
        if contract is None:
            raise
        # Do not persist exception messages: SDK errors may contain secrets.
        return None, ['ANSWER_MODEL_ERROR_'+type(exc).__name__]


def validate_model_output(raw, contract):
    try:
        value=json.loads(raw)
    except (ValueError,TypeError):
        return ['UNSTRUCTURED_ANSWER_REPLACED']
    if not isinstance(value,dict):return ['INVALID_ANSWER_ENVELOPE']
    errors=[]
    allowed={'claim_ids','notes','claims','total_matches','displayed_count','unshown_count','displayed_variant_ids','recommended_variant_ids'}
    if set(value)-allowed:errors.append('UNAUTHORIZED_ANSWER_FIELDS')
    for field in ('total_matches','displayed_count','unshown_count'):
        if field in value and (type(value[field]) is not int or value[field]!=contract[field]):errors.append('COUNT_MISMATCH')
    if 'displayed_variant_ids' in value and value['displayed_variant_ids']!=contract['displayed_variant_ids']:errors.append('CANDIDATE_IDENTITY_OR_ORDER_MISMATCH')
    if value.get('recommended_variant_ids'):errors.append('RECOMMENDATION_NOT_AUTHORIZED')
    permitted={c['claim_id']:c for c in contract['claims']}
    refs=value.get('claim_ids',[])
    if not isinstance(refs,list) or any(not isinstance(v,str) or v not in permitted for v in refs):errors.append('UNKNOWN_CLAIM_REFERENCE')
    notes=value.get('notes',[])
    if not isinstance(notes,list) or any(not isinstance(v,str) or v not in NOTE_TEXT for v in notes):errors.append('UNAUTHORIZED_NOTE')
    assertions=value.get('claims',[])
    if not isinstance(assertions,list):errors.append('INVALID_CLAIM_LIST');assertions=[]
    for claim in assertions:
        if not isinstance(claim,dict) or not isinstance(claim.get('claim_id'),str) or claim.get('claim_id') not in permitted:
            errors.append('UNKNOWN_CLAIM_REFERENCE');continue
        authority=permitted[claim['claim_id']]
        ids=claim.get('variant_ids',[]);evidence=claim.get('evidence_refs',[])
        if not isinstance(ids,list) or any(not isinstance(v,str) or v not in authority['allowed_variant_ids'] for v in ids):errors.append('CLAIM_SCOPE_VIOLATION')
        if not isinstance(evidence,list) or any(v not in authority['evidence_refs'] for v in evidence):errors.append('EVIDENCE_REFERENCE_MISMATCH')
        if set(claim)-{'claim_id','variant_ids','evidence_refs'}:errors.append('UNAUTHORIZED_CLAIM_FIELDS')
    return list(dict.fromkeys(errors))


def render_answer(question, state, products, manifest, contract, errors):
    from product_filter_v2 import render_field_value
    from query_schema_v2 import field_display_label
    products=_identities(products); shown=products[:state.limit]
    requested=contract['requested_claim_keys']
    relevant=[c for c in contract['claims'] if not requested or c['key'] in requested]
    information=bool(re.search(r'有什么|适用于什么|适用.{0,4}场景|使用场景|应用场景|咨询|想了解|参数|规格',question,re.I)) and not re.search(r'推荐|哪(?:个|款|种)|如何选',question)
    lines=[f"找到 {contract['total_matches']} 款相关产品，本次展示 {contract['displayed_count']} 款。"]
    if contract['unshown_count']:
        lines.append(f"另有 {contract['unshown_count']} 款目录候选。")
    if relevant:
        lines.append('下表注明了各产品资料支持的用途。')
    fields=list(dict.fromkeys([op.field for op in state.sort]+list(state.select_fields)+['nominal_resistance','operating_temperature_range','tolerance_class','response_time']))
    fields=[f for f in fields if f not in {'product_name','order_code','variant_id'} and any(p.get('facts') and render_field_value(p,f)!='资料未提供' for p in shown)]
    labels=[field_display_label(f).split("（", 1)[0] for f in fields]
    lines+=['','| '+' | '.join(['产品名','订货号']+labels+['资料说明'])+' |',
            '| '+' | '.join(['---']*(3+len(fields)))+' |']
    def cell(v):return str(v).replace('|','\\|').replace('\n',' ')
    for p in shown:
        vid=p.get('variant_id') or p.get('model_id')
        rights=list(dict.fromkeys(c['label']+' ['+','.join(c['evidence_refs'])+']' for c in relevant if vid in c['allowed_variant_ids']))
        values=[p.get('product_name') or '-',p.get('order_code') or '-']+[render_field_value(p,f) for f in fields]+['；'.join(rights) or '未确认（不等于不适用）']
        lines.append('| '+' | '.join(cell(v) for v in values)+' |')
    if application_requirement(question) or (state.scenario and application_requirement(state.scenario)):
        lines += ['', application_followup(state.category)]
    elif relevant:
        lines += ['', '具体使用条件以各产品资料为准。']
    elif not information:
        lines += ['', '现有资料尚未确认具体应用条件。']
    if not information and re.search(r"比较|哪个|优于|选择",question):
        lines.append("可按工作温区、精度和安装条件比较；现有资料不足以确认哪款在您的工况中更优。")
    if re.search(r"PT100.*PT1000|PT1000.*PT100",question,re.I) and state.category=="temperature_sensor":
        lines.append("Pt100 和 Pt1000 的标称阻值不同。先按仪表支持的阻值、接线方式及测量电流选择，再核对该温度下的精度证据。")
    if state.category=='temperature_sensor':
        lines.append(NOTE_TEXT['OPERATING_NOT_ACCURACY'])
    return '\n'.join(lines)
