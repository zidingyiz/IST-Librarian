"""Whitelist canonicalization for the four ordinary platinum classes.

Raw specifications remain authoritative and untouched. These derived keys
never infer a class from an order code or a product name.
"""
from __future__ import annotations

import re

CLASSES = {"F0.1": "Y", "F0.15": "A", "F0.3": "B", "F0.6": "C"}
VERSION = "IST_CANONICAL_V1"


def normalize_accuracy(raw: str, material: str = "UNKNOWN") -> dict:
    text = " ".join(str(raw or "").split())
    text = re.sub(r"\bIEC\s*60751\b", "IEC 60751", text, flags=re.I)
    result = dict(raw_value=raw, standard_namespace="UNKNOWN",
                  standard_display_name=None, standard_edition="UNSPECIFIED",
                  material_scope=material, ist_class=None, iec_rule_code=None,
                  accuracy_kind="UNKNOWN", canonicalization_status="AMBIGUOUS",
                  excluded_reason=None, canonical_display_value=text)
    if re.search(r"\bGOST\b", text, re.I):
        result.update(standard_namespace="GOST", excluded_reason="OTHER_STANDARD")
        return result
    if re.search(r"\bIEC 60751\b", text, re.I):
        result.update(standard_namespace="IEC_60751", standard_display_name="IEC 60751")
        edition = re.search(r"IEC 60751\s*(?::\s*|\(\s*)(\d{4})", text)
        if edition:
            result["standard_edition"] = edition[1]
    if re.search(r"\d+\s*/\s*\d+\s*(?:IEC|F0)|customer[ -]?specific|upon.request|class\s*K\b|reference\s*K\b|^K$", text, re.I):
        result.update(accuracy_kind="SPECIAL_CLASS", canonicalization_status="BLOCKED",
                      excluded_reason="SPECIAL_CLASS")
        return result
    if "±" in text or "+/-" in text:
        result.update(accuracy_kind="FIXED_ABSOLUTE", excluded_reason="FIXED_ABSOLUTE")
        return result
    found = set(re.findall(r"\bF\s*(0\.\d+)\b", text, re.I))
    codes = {"F" + value for value in found}
    if len(codes) != 1 or not codes <= CLASSES.keys():
        result["excluded_reason"] = "MULTIPLE_OR_UNKNOWN_CLASS"
        return result
    code = next(iter(codes))
    # Bare F0.x is accepted only with independently established platinum material.
    if material != "PLATINUM":
        result.update(canonicalization_status="BLOCKED",
                      excluded_reason="BLOCKED_NAMESPACE_CONFLICT" if material == "NICKEL" else "MATERIAL_NOT_PLATINUM")
        return result
    if result["standard_edition"] not in {"UNSPECIFIED", "2008"}:
        result.update(canonicalization_status="BLOCKED", excluded_reason="UNSUPPORTED_EDITION")
        return result
    label = re.search(r"\b(?:IST\s+)?class\s*([YABC])\b", text, re.I)
    if label and label[1].upper() != CLASSES[code]:
        result.update(canonicalization_status="BLOCKED", excluded_reason="CLASS_LABEL_CONFLICT")
        return result
    result.update(standard_namespace="IEC_60751", standard_display_name="IEC 60751",
                  ist_class=CLASSES[code], iec_rule_code=code, accuracy_kind="STANDARD_CLASS",
                  canonicalization_status="EXACT" if text == raw else "SAFE_ALIAS")
    return result


def material_scope(model_specs: list[dict], variant_specs: list[dict]) -> str:
    """Use material/technology facts, never class names or wire material."""
    for specs in (variant_specs, model_specs):
        values = " ".join(str(s.get("value") or "") for s in specs
                          if str(s.get("parameter") or "").casefold() in
                          {"sensor material", "sensing material variant", "sensor technology"})
        if re.search(r"nickel", values, re.I):
            return "NICKEL"
        if re.search(r"platinum", values, re.I):
            return "PLATINUM"
        if re.search(r"semiconductor|\bIC\b|TSic", values, re.I):
            return "SEMICONDUCTOR"
    return "UNKNOWN"
