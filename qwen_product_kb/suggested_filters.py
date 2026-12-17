"""Reversible catalog-backed reference criteria. Hard user filters stay intact."""
from copy import deepcopy
from dataclasses import replace
import re

from conditional_filter import _convert, number
from product_filter_v2 import _ranges, _values, active_filter_groups, execute_filter_query
from query_schema_v2 import FilterOperation


FIELD = 'conductivity_range'
UNIT = 'mS/cm'


def _replace_candidate(state, operations):
    trial = deepcopy(state)
    fields = {op.field for op in operations}
    if any(op.field in fields for _, _, conditions in active_filter_groups(trial) for op in conditions):
        return None
    trial.filters.extend(operations)
    return trial


def try_suggestions(manifest, state, operations):
    if not operations or len({operation.field for operation in operations}) != len(operations):
        return None
    trial = _replace_candidate(state, operations)
    if trial is None:
        return None
    checked = execute_filter_query(manifest, trial)
    if checked.status != 'OK' or checked.rejected or not checked.products:
        return None
    trial.ai_suggested_fields.extend(op.field for op in operations)
    return trial


def reference_values(products):
    values = set()
    for product in products:
        for fact in _values(product, FIELD):
            converted = [_convert(number(hi), fact.get('unit'), UNIT) for _, hi in _ranges(fact.get('value'))]
            values.update(float(v) for v in converted if v is not None and v > 0)
    return sorted(values, reverse=True)


def propose_reference(question, state, plan, manifest):
    if (state.category != 'conductivity_sensor' or FIELD in state.dismissed_ai_suggestions
            or state.ai_suggested_fields
            or (plan.subcategory and plan.subcategory != state.structured_facets.get('subcategory'))
            or re.search(r'\d|或者|\bor\b|不要|不需要', question, re.I)
            or not re.search(r'高浓度|high concentration', question, re.I)
            or re.search(r'废水|混合|腐蚀|油|wastewater|oil', question, re.I)):
        return None
    errors = plan.raw.get('operation_validation', {}).get('errors') or []
    # An unrelated rejected constraint is not permission to change the request.
    if any(e.get('reason') != 'UNSUPPORTED_QUANTIFICATION'
           or (e.get('operation') or {}).get('field') != FIELD for e in errors):
        return None
    hard = execute_filter_query(manifest, state)
    if hard.status != 'OK' or not hard.products or hard.rejected:
        return None
    values = reference_values(hard.products)
    if len(values) < 2:
        return None
    # The highest documented ceiling is an initial high-range cut in this catalog,
    # and conveys no conversion between concentration and conductivity.
    op = FilterOperation(FIELD, 'max>=', values[0], UNIT, source_text=question)
    return try_suggestions(manifest, state, [op])


def without_suggestion(state, field):
    updated = deepcopy(state)
    if field in updated.ai_suggested_fields:
        updated.filters = [op for op in updated.filters if op.field != field]
        updated.ai_suggested_fields.remove(field)
        updated.dismissed_ai_suggestions.append(field)
    return updated


def adjust_suggestion(manifest, state, field, value):
    if field not in state.ai_suggested_fields:
        return None
    old = next(op for op in state.filters if op.field == field)
    hard = without_suggestion(state, field)
    if value is None:
        return hard
    trial = try_suggestions(manifest, hard, [replace(old, value=value)])
    if trial is None:
        return None
    # A user's explicit choice replaces the provisional criterion.
    trial.ai_suggested_fields.remove(field)
    return trial


def suggestion_text(state):
    op = next((op for op in state.filters if op.field == FIELD and FIELD in state.ai_suggested_fields), None)
    if op is None:
        return ''
    return (f'我先按量程上限至少 {op.value:g} {op.unit} 初筛。这个参考值来自当前候选的量程，'
            '不能从浓度直接换算得出，也不确认实际介质适用。您可以在参考条件中调整或撤销。')
