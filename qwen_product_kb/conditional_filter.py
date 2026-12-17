"""Interpret the Flow and Humidity specifications that carry conditions in source text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

FLOW_FIELDS = {"operating_measurement_range", "operating_measuring_range", "mass_flow_range"}
HUMIDITY_CURRENT = {"current_consumption", "current_consumption_nominal", "current_consumption_sleep"}
HUMIDITY_MEASUREMENT = {"resolution", "long_term_drift", "long_term_drift_humidity"}
NUM = r"[-+]?\d+(?:\.\d+)?"
BRACKET = rf"\[\s*({NUM})\s*,\s*({NUM})\s*\]"
FLOW_UNIT = r"(?:m\s*/\s*s|km\s*/\s*h|[mµμ]?l\s*/\s*min|kg\s*/\s*h|sccm|k?pa)"
FLOW_RANGE = re.compile(rf"(?P<qual>[≥>≤<])?\s*{BRACKET}\s*(?P<unit>{FLOW_UNIT})?", re.I)
CURRENT_UNIT = r"(?:[µμu]a|ma|a)"
CURRENT_VALUE = re.compile(rf"^\s*(?P<op><=|>=|[<>≤≥])?\s*(?P<num>{NUM})\s*(?P<unit>{CURRENT_UNIT})?(?=\s|;|$)", re.I)
BOUND = re.compile(rf"^\s*(<=|>=|[<>≤≥])?\s*({NUM})\s*$")
FREQUENCY = re.compile(rf"({NUM})\s*Hz\b", re.I)
CONDITIONAL_OPERATORS = {"=", "!=", "in", "<", "<=", ">", ">=", "contains", "covers",
                         "max<=", "max>=", "min<=", "min>="}


# DOCF009 p.8 lists the six ordering codes in sccm; DOCF030 p.2
# uses sccm for the inherited kit span. The CSV incorrectly says mL/min.
SCCM_SOURCE_FACTS = {
    ("DOCF009", key) for key in (
        "FSYNC_S0107", "FSYNC_S0108", "FSYNC_S0109", "FSYNC_S0143", "FSYNC_S0146", "FSYNC_S0149"
    )
} | {("DOCF030", "FSYNC_S0133")}


def source_verified_flow_facts(facts: list[dict]) -> list[dict]:
    return [
        {**fact, "recorded_unit": fact["unit"], "unit": "sccm"}
        if (fact.get("source_document_id"), fact.get("spec_id")) in SCCM_SOURCE_FACTS
        and fact.get("parameter") == "Operating Measurement Range"
        and _unit(fact.get("unit")) == "ml/min"
        else fact
        for fact in facts
    ]


def profile_for(category: str | None, field: str) -> str | None:
    if category == "flow_sensor" and field in FLOW_FIELDS:
        return "flow"
    if category == "humidity_sensor":
        if field in HUMIDITY_CURRENT:
            return "current"
        if field in HUMIDITY_MEASUREMENT:
            return "humidity_measurement"
    return None


def _tube_at_one_mm(value: str) -> bool:
    return bool(re.search(r"(?:tube\s+(?:id|diameter)|管(?:内)?径|内径)\s*[:=~≈约]*\s*1(?:\.0+)?\s*mm\b", value, re.I))


def flow_modes(value: str) -> set[str]:
    patterns = {
        "half_bridge": r"half[\s-]*bridge|半桥",
        "full_bridge": r"full[\s-]*bridge|全桥",
        "cta": r"\bcta\b|恒温差",
        "laminar": r"\blaminar\b|层流",
        "turbulent": r"\bturbulent\b|湍流",
        "water": r"\bwater\b|水(?!气|汽|分|平)",
        "di_water": r"de[- ]?ionized\s+water|deionised\s+water|去离子水",
    }
    matched = {name for name, pattern in patterns.items() if re.search(pattern, value, re.I)}
    if "di_water" in matched:
        matched.discard("water")
    if _tube_at_one_mm(value):
        matched.add("tube_1mm")
    return matched


def current_mode(text: str) -> str | None:
    if re.search(r"\bsleep\b|\bstandby\b|休眠|睡眠|待机", text, re.I):
        return "sleep"
    if re.search(r"\bpeak\b|\binrush\b|峰值|启动电流", text, re.I):
        return "peak"
    if re.search(r"\bnominal\b|\bactive\b|\boperat(?:ion|ing)\b|工作|标称|额定", text, re.I) or FREQUENCY.search(text):
        return "active"
    return None


def current_field_mode(field: str) -> str | None:
    return {"current_consumption_nominal": "active", "current_consumption_sleep": "sleep"}.get(field)


def condition_error(operation, profile: str | None) -> str | None:
    if not profile or operation.operator not in CONDITIONAL_OPERATORS:
        return None
    text = operation.source_text or ""
    if not (profile == "humidity_measurement" and operation.field in RH_DRIFT_FIELDS) and re.search(
        rf"(?:\bat\s+|在\s*){NUM}\s*(?:°\s*c|℃|%\s*rh|k?pa|mbar|bar)(?=\W|$)",
        text, re.I,
    ):
        return "UNSUPPORTED_OPERATING_CONDITION"
    if profile == "humidity_measurement":
        humidity = re.search(r"(?:\bhumidity\b|\brh\b|湿度)[ -]*(?:resolution|(?:long.term )?drift|分辨率|(?:长期)?漂移)", text, re.I)
        temperature = re.search(r"(?:\btemperature\b|温度)[ -]*(?:resolution|(?:long.term )?drift|分辨率|(?:长期)?漂移)", text, re.I)
        unit = _unit(operation.unit)
        if (humidity and temperature) or (humidity and unit.startswith(("°c", "k"))) or (temperature and unit.startswith("%rh")):
            return "MEASUREMENT_OBJECT_CONFLICT"
    if profile == "current":
        mode = current_mode(text)
        declared = current_field_mode(operation.field)
        active_maximum = (mode or declared) != "sleep" and re.search(
            r"\bmax(?:imum)?\.?[ -]*(?:operating |active )?(?:current|consumption)|最大(?:工作|运行)?电流", text, re.I
        )
        if mode == "peak" or active_maximum or (declared and mode and declared != mode):
            return "UNSUPPORTED_OPERATING_CONDITION"
        if len(set(FREQUENCY.findall(text))) > 1 or re.search(rf"{NUM}\s*(?:m?v|伏)(?=\b|\W|$)", text, re.I):
            return "UNSUPPORTED_OPERATING_CONDITION"
        if mode and re.search(r"\b(?:not|non)[ -]+(?:active|sleep|operating)|非(?:工作|休眠)", text, re.I):
            return "UNSUPPORTED_OPERATING_CONDITION"
        if FREQUENCY.search(operation.unit or "") and not literal(operation.value):
            return "UNSUPPORTED_OPERATING_CONDITION"
        if not mode and not declared and number(operation.value) is not None:
            return "CURRENT_MODE_REQUIRED"
    if profile == "flow":
        modes = flow_modes(text)
        if (({"half_bridge", "full_bridge", "cta"} & modes and
             len({"half_bridge", "full_bridge", "cta"} & modes) > 1)
            or {"laminar", "turbulent"} <= modes
            or (re.search(r"tube\s+(?:id|diameter)|管(?:内)?径|内径", text, re.I) and not _tube_at_one_mm(text))
            or re.search(r"[Δ∆]\s*t", text, re.I)
            or (modes and re.search(r"\b(?:not|non)[ -]+(?:cta|half|full|laminar|turbulent)|非(?:半桥|全桥|层流|湍流)", text, re.I))):
            return "UNSUPPORTED_OPERATING_CONDITION"
    requested = operation.value if isinstance(operation.value, (list, tuple)) else [operation.value]
    exact_text = operation.operator in {"=", "in"} and all(literal(value) for value in requested)
    if not operation.unit and not exact_text:
        return "MEASUREMENT_UNIT_REQUIRED"
    return None


def number(value) -> Decimal | None:
    if isinstance(value, bool) or not re.fullmatch(NUM, str(value).strip()):
        return None
    return Decimal(str(value).strip())


def literal(value) -> bool:
    return isinstance(value, str) and number(value) is None and bool(value.strip())


def _unit(value: str | None) -> str:
    from product_filter_v2 import _normalized_unit
    return _normalized_unit(value)


def _convert(value: Decimal, actual: str, expected: str) -> Decimal | None:
    from product_filter_v2 import _unit_info

    left, right = _unit(actual), _unit(expected)
    if not left or not right:
        return None
    if left == right:
        return value
    a, b = _unit_info(left), _unit_info(right)
    if a and b and a[0] == b[0]:
        return value * Decimal(str(a[1])) / Decimal(str(b[1]))
    return None


def _fact_context(fact: dict) -> str:
    return " ".join(str(fact.get(key) or "") for key in ("sub_parameter", "condition"))


@dataclass(frozen=True)
class FlowRange:
    lower: Decimal
    upper: Decimal
    unit: str
    conditions: frozenset[str]
    minimum_coverage: bool


def _flow_ranges(fact: dict) -> list[FlowRange]:
    raw = str(fact.get("value") or "")
    spans = list(FLOW_RANGE.finditer(raw))
    context = flow_modes(_fact_context(fact))
    result = []
    for index, span in enumerate(spans):
        # A declared unit can describe the leading range; it cannot be
        # supplied to a later parenthetical range with an independent axis.
        unit = _unit(span.group("unit") or (fact.get("unit") if index == 0 else ""))
        if not unit or re.fullmatch(r"k?pa", unit):
            continue
        if not re.fullmatch(FLOW_UNIT, unit, re.I):
            continue
        end = spans[index + 1].start() if index + 1 < len(spans) else len(raw)
        local = raw[span.end():end].split(";")[0]
        if (not flow_modes(local) and fact.get("source_document_id") in {"DOCF003", "DOCF005"}
                and unit == "m/s" and index + 1 < len(spans)):
            companion = spans[index + 1]
            companion_end = spans[index + 2].start() if index + 2 < len(spans) else len(raw)
            if _unit(companion.group("unit")) in {"ml/min", "l/min"}:
                local = raw[companion.end():companion_end].split(";")[0]
        minimum_coverage = span.group("qual") in {"≥", ">"}
        if span.group("qual") in {"<", "≤"}:
            continue
        left, right = Decimal(span.group(2)), Decimal(span.group(3))
        if left <= right:
            qualifiers = context | flow_modes(local)
            if unit in {"ml/min", "l/min"} and fact.get("source_document_id") == "DOCF003":
                qualifiers.add("tube_1mm")
            if unit == "kg/h" and fact.get("source_document_id") in {"DOCF007", "DOCF036"}:
                qualifiers.add("di_water")
            result.append(FlowRange(left, right, unit, frozenset(qualifiers), minimum_coverage))
    return result


def _current_parts(fact: dict) -> tuple[str, str, Decimal, str | None] | None:
    raw = str(fact.get("value") or "").strip()
    first = raw.split(";", 1)[0]
    m = CURRENT_VALUE.match(first)
    if not m:
        return None
    tail = first[m.end():].strip()
    # A trailing value is only understood when it is an operating-frequency qualifier.
    if tail and not re.fullmatch(rf"(?:at\s+|@\s*)?{NUM}\s*Hz(?:\s+measuring\s+rate)?", tail, re.I):
        return None
    unit_record = str(fact.get("unit") or "")
    unit = m["unit"] or re.match(CURRENT_UNIT, unit_record, re.I)
    if not isinstance(unit, str):
        unit = unit.group(0) if unit else ""
    frequency = FREQUENCY.search(" ".join((first, unit_record, _fact_context(fact))))
    return _unit(unit), m["op"] or "=", Decimal(m["num"]), frequency.group(1) if frequency else None


def measured_units(profile: str | None, facts: list[dict]) -> list[str] | None:
    if profile == "flow":
        return sorted({atom.unit for fact in facts for atom in _flow_ranges(fact)})
    if profile == "current":
        units = {parts[0] for fact in facts if (parts := _current_parts(fact)) and parts[0]}
        # Current ranges are separate, intact board specifications.
        units.update(_unit(fact.get("unit")) for fact in facts
                     if re.fullmatch(BRACKET, str(fact.get("value", "")).strip()) and fact.get("unit"))
        return sorted(units)
    return None


def _relation(left: Decimal, operator: str, right: Decimal) -> bool:
    if operator == "=":
        return left == right
    if operator == "!=":
        return left != right
    if operator == "<":
        return left < right
    if operator == "<=":
        return left <= right
    if operator == ">":
        return left > right
    if operator == ">=":
        return left >= right
    return False


def _fact_bounds_test(actual: Decimal, edge: str, op: str, threshold: Decimal) -> bool | None:
    edge = edge.replace("≤", "<=").replace("≥", ">=")
    if edge == "=":
        return _relation(actual, op, threshold)
    if edge in {"<", "<="}:
        if op in {"<", "<="}:
            return True if actual < threshold or (actual == threshold and (op == "<=" or edge == "<")) else None
        if op in {">", ">="} and (actual < threshold or (actual == threshold and (op == ">" or edge == "<"))):
            return False
    elif edge in {">", ">="}:
        if op in {">", ">="}:
            return True if actual > threshold or (actual == threshold and (op == ">=" or edge == ">")) else None
        if op in {"<", "<="} and (actual > threshold or (actual == threshold and (op == "<" or edge == ">"))):
            return False
    if op in {"=", "!="} and _fact_bounds_test(actual, edge, "<", threshold) is True:
        return op == "!="
    if op in {"=", "!="} and _fact_bounds_test(actual, edge, ">", threshold) is True:
        return op == "!="
    return None


def _combine(values) -> bool | None:
    unknown = False
    for value in values:
        if value is True:
            return True
        unknown |= value is None
    return None if unknown else False


def _flow_outcome(facts: list[dict], operation) -> bool | None:
    requested = operation.value if isinstance(operation.value, (list, tuple)) else [operation.value]
    values = [number(item) for item in requested]
    if any(value is None for value in values):
        return None
    modes = flow_modes(operation.source_text or "")
    compatible = []
    for fact in facts:
        for atom in _flow_ranges(fact):
            if modes != atom.conditions:
                continue
            lo = _convert(atom.lower, atom.unit, operation.unit)
            hi = _convert(atom.upper, atom.unit, operation.unit)
            if lo is not None and hi is not None:
                compatible.append((fact.get("entity_type"), (lo, hi, atom.minimum_coverage)))
    variants = [interval for layer, interval in compatible if layer == "variant"]
    intervals = set(variants or [interval for _, interval in compatible])
    if len(intervals) != 1:
        return None
    lo, hi, minimum_coverage = intervals.pop()
    op = operation.operator
    first = values[0]
    if op == "covers":
        covered = len(values) == 2 and lo <= first <= values[1] <= hi
        return None if minimum_coverage and not covered else covered
    if op == "contains":
        contained = lo <= first <= hi
        return None if minimum_coverage and not contained else contained
    if minimum_coverage:
        return True if op == "max>=" and hi >= first else None
    if op.startswith(("max", "min")):
        return _relation(hi if op.startswith("max") else lo, op[3:], first)
    if op in {"=", "in"}:
        return lo == hi and lo in values
    if op == "!=":
        return None
    return _relation(lo, op, first)


def _humidity_outcome(fact: dict, operation, profile: str) -> bool | None:
    if profile == "current":
        if re.search(r"\btyp(?:ical)?\b|典型", _fact_context(fact), re.I):
            return None
        parts = _current_parts(fact)
        if not parts:
            return None
        unit, edge, magnitude, frequency = parts
        text = operation.source_text or ""
        requested_mode = current_mode(text) or current_field_mode(operation.field)
        actual_mode = current_field_mode(operation.field) or current_mode(_fact_context(fact))
        if not actual_mode and frequency is not None:
            actual_mode = "active"
        requested_frequency = FREQUENCY.search(text)
        if actual_mode != requested_mode or not actual_mode:
            return None
        if requested_frequency:
            if frequency is None or Decimal(requested_frequency.group(1)) != Decimal(frequency):
                return None
        elif frequency is not None or actual_mode == "active":
            return None
    else:
        match = BOUND.fullmatch(str(fact.get("value", "")))
        if not match:
            return None
        edge, magnitude, unit = match[1] or "=", Decimal(match[2]), fact.get("unit")
    observed = _convert(magnitude, unit, operation.unit)
    if observed is None:
        return None
    op = operation.operator
    requested = operation.value if isinstance(operation.value, (list, tuple)) else [operation.value]
    if op in {"contains", "covers"}:
        return None
    comparison = op[3:] if op.startswith(("max", "min")) else "=" if op == "in" else op
    if op.startswith(("max", "min")) and edge != "=":
        return None
    return _combine(_fact_bounds_test(observed, edge, comparison, value) if value is not None else None
                    for value in map(number, requested))


def _literal_context_matches(fact: dict, operation, profile: str) -> bool:
    """An exact record selection cannot override a separately requested condition."""
    text = operation.source_text or ""
    if profile == "flow":
        modes = flow_modes(text)
        return not modes or any(modes == atom.conditions for atom in _flow_ranges(fact))
    if profile != "current":
        return True
    requested = FREQUENCY.search(text)
    mode = current_mode(text)
    if not requested and not mode:
        return True
    parsed = _current_parts(fact)
    if not parsed:
        return False
    _, _, _, frequency = parsed
    actual = current_field_mode(operation.field) or current_mode(_fact_context(fact))
    if not actual and frequency is not None:
        actual = "active"
    return ((not mode or mode == actual)
            and (not requested or (frequency is not None and Decimal(frequency) == Decimal(requested.group(1)))))


def outcome_for_facts(facts: list[dict], operation, profile: str, variant_id=None) -> bool | None:
    """True proves the predicate, False disproves it, None lacks comparable evidence."""
    if profile == "humidity_measurement" and operation.field in RH_DRIFT_FIELDS:
        matching = [fact for fact in facts if _unit(fact.get("unit")) == _unit(operation.unit)]
        selected = [fact for fact in matching if fact.get("entity_type") == "variant"] or matching
        facts = [fact for fact in selected if drift_context_supported(fact, operation, variant_id)]
    if operation.operator in {"=", "in"}:
        requested = operation.value if isinstance(operation.value, (list, tuple)) else [operation.value]
        exact = {re.sub(r"\s+", " ", str(value).strip().casefold()) for value in requested if literal(value)}
        if exact:
            from product_filter_v2 import _unit_compatible

            if any(re.sub(r"\s+", " ", str(fact.get("value", "")).strip().casefold()) in exact
                   and _unit_compatible(fact, operation)
                   and _literal_context_matches(fact, operation, profile) for fact in facts):
                return True
    if profile == "flow":
        return _flow_outcome(facts, operation)
    if profile == "humidity_measurement":
        # Prefer an explicit Variant record for the requested measurement object.
        # A missing or different-unit Variant record does not displace another object.
        matching = [fact for fact in facts if _unit(fact.get("unit")) == _unit(operation.unit)]
        if operation.unit:
            variants = [fact for fact in matching if fact.get("entity_type") == "variant"]
            facts = variants or matching
    results = [_humidity_outcome(fact, operation, profile) for fact in facts]
    if True in results and any(result is not True for result in results) and profile == "humidity_measurement":
        return None
    return _combine(results) if results else None

# Only these ratings have verified environmental conditions in this phase.
DRIFT_VARIANTS = frozenset({"VH013", "VH014", "VH015"})
DRIFT_SOURCE = ("DOCH017", "SH077")
VOLTAGE_SOURCES = {("CF_D004", "FSYNC_S0324"), ("CF_D006", "FSYNC_S0289")}
DELTA_CUE = r"(?:[Δ∆]\s*t|delta\s*t|温差|temperature difference)"
SPEED_CUE = r"(?:气速|流速|风速|(?:gas |air )?(?:speed|velocity))"
SPEED_UNIT = r"(?:km\s*/\s*h|m\s*/\s*s)"
OTHER_SPEED = r"(?:mph|fts?|ft\s*/\s*s|cm\s*/\s*s)"
SPAN = rf"({NUM})(?:\s*(?:\.{{2,3}}|[–—~～至到-]|\bto\b)\s*({NUM}))?"
VOC = r"\bVOCs?\b|挥发性有机"
SYNTHETIC = r"synthetic\s+air|合成空气"
RH_DRIFT_FIELDS = {"long_term_drift", "long_term_drift_humidity"}
VOLTAGE_FIELDS = {"nominal_voltage_range", "voltage_range_nominal", "maximum_heater_voltage"}


def rating_field(family, field):
    return ((family == "flow_sensor" and field in VOLTAGE_FIELDS)
            or (family == "humidity_sensor" and field in RH_DRIFT_FIELDS))


def rating_requirement(family, text):
    """Look for operating context in the utterance independently of Planner snippets."""
    if family == "flow_sensor":
        return bool(re.search(rf"{DELTA_CUE}|{SPEED_CUE}|{NUM}\s*{SPEED_UNIT}|"
                              rf"{NUM}\s*(?:°\s*c|℃|[km]?pa|[mµμ]?l/min|sccm|{OTHER_SPEED})(?![a-z])|工况", text, re.I))
    if family == "humidity_sensor":
        # % RH/a and °C/a are measured drift units, not environmental inputs.
        return bool(re.search(rf"{VOC}|{SYNTHETIC}|环境|environment|ambient|有机溶剂|solvent|"
                              rf"{NUM}\s*(?:°\s*c|℃|%\s*rh)(?!\s*[/／])(?![a-z/])", text, re.I))
    return False


def _span(match):
    return Decimal(match[1]), Decimal(match[2] or match[1])


def _speed_supported(text, upper):
    cues = list(re.finditer(SPEED_CUE, text, re.I))
    spans = list(re.finditer(rf"{SPAN}\s*({SPEED_UNIT})", text, re.I))
    if not spans:
        return not cues
    comparison = r"[<>≤≥]|高于|低于|超过|以上|以下|more than|less than|higher than|lower than|above|below|over|under"
    if len(spans) != 1 or re.search(rf"(?:{comparison})\s*{NUM}\s*{SPEED_UNIT}", text, re.I):
        return False
    match = spans[0]
    lo, hi = _span(match)
    # km/h and m/s are the velocity units already in the field contract.
    if _unit(match[3]) == "km/h":
        hi /= Decimal("3.6")
        lo /= Decimal("3.6")
    return 0 <= lo <= hi <= upper


def voltage_context_supported(fact, operation):
    text = operation.source_text or ""
    if not rating_requirement("flow_sensor", text):
        return True
    if operation.field == "maximum_heater_voltage":
        # The rated heater limit is an independent measurement at zero speed.
        context = _fact_context(fact) + " " + str(fact.get("value") or "")
        return bool(re.search(r"(?<![\d.])0\s*m/s", context, re.I)
                    and re.search(rf"{NUM}\s*{SPEED_UNIT}", text, re.I)
                    and _speed_supported(text, 0) and not re.search(DELTA_CUE, text, re.I))
    key = fact.get("source_document_id"), fact.get("spec_id")
    if key not in VOLTAGE_SOURCES:
        return False
    delta = list(re.finditer(DELTA_CUE, text, re.I))
    values = re.findall(rf"{DELTA_CUE}\s*(?:为|=|是|:|：)?\s*({NUM})\s*(?:K|°\s*C|℃)(?![a-z/])", text, re.I)
    if len(values) != len(delta) or any(Decimal(value) != 30 for value in values):
        return False
    unrelated = re.sub(rf"{DELTA_CUE}\s*(?:为|=|是|:|：)?\s*{NUM}\s*(?:K|°\s*C|℃)", "", text, flags=re.I)
    if re.search(rf"{NUM}\s*(?:°\s*c|℃|[km]?pa|[mµμ]?l/min|sccm|{OTHER_SPEED})(?![a-z])|工况|或者|\bor\b", unrelated, re.I):
        return False
    has_speed = re.search(rf"{SPEED_CUE}|{NUM}\s*{SPEED_UNIT}", text, re.I)
    return bool(delta or has_speed) and _speed_supported(text, 100)


def rated_drift_fact(fact):
    return (fact.get("source_document_id"), fact.get("spec_id")) == DRIFT_SOURCE


def drift_context_supported(fact, operation, variant_id):
    text = operation.source_text or ""
    specified = rating_requirement("humidity_sensor", text)
    if not specified:
        return True
    if variant_id not in DRIFT_VARIANTS:
        return False
    if (not rated_drift_fact(fact) or re.search(rf"{VOC}|或者|\bor\b", text, re.I)
            or not re.search(SYNTHETIC, text, re.I)
            or re.search(rf"{NUM}\s*(?:k?pa|mbar|bar)(?![a-z])", text, re.I)):
        return False
    temperature = list(re.finditer(rf"{SPAN}\s*(?:°\s*c|℃)(?!\s*[/／])(?![a-z/])", text, re.I))
    humidity = list(re.finditer(rf"{SPAN}\s*%\s*rh(?!\s*[/／])(?![a-z/])", text, re.I))
    if re.search(rf"(?:[<>≤≥]|高于|低于|超过|以上|以下|more than|less than|higher than|lower than|above|below|over|under)\s*{NUM}\s*(?:°\s*c|℃|%\s*rh)(?!\s*[/／])", text, re.I):
        return False
    return (len(temperature) <= 1 and all(_span(m) == (23, 23) for m in temperature)
            and len(humidity) <= 1 and all(30 <= _span(m)[0] <= _span(m)[1] <= 70 for m in humidity))

def verified_rating_context(fact):
    if rated_drift_fact(fact):
        return "DOCH017 第 2 页：23 °C、30–70 % RH、合成空气；VOC 可增大 RH 年漂移"
    if (fact.get("source_document_id"), fact.get("spec_id")) in VOLTAGE_SOURCES:
        return f"{fact['source_document_id']}：ΔT=30 K、气速 0–100 m/s"
    if fact.get("spec_id") in {"FSYNC_S0290", "FSYNC_S0325"}:
        return f"{fact['source_document_id']}：最大加热器电压，气速 0 m/s"
    return ""
