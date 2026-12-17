"""Conservative natural-language resolver for Temperature subcategories."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path


TEMPERATURE_CATEGORY = "temperature_sensor"
RTD_SUBCATEGORY = "RTD: Temperature sensor components"
CALIBRATED_DIGITAL_SUBCATEGORY = (
    "Calibrated Digital Temperature Sensors Components"
)
TEMPERATURE_SUBCATEGORIES = {
    RTD_SUBCATEGORY,
    CALIBRATED_DIGITAL_SUBCATEGORY,
}


@dataclass(frozen=True)
class SubcategoryResolution:
    status: str = "none"
    subcategory: str | None = None
    matched_phrases: list[str] = field(default_factory=list)
    resolution_type: str = "no_strong_evidence"
    confidence: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase).replace(r"\ ", r"\s+")
    if re.fullmatch(r"[A-Za-z0-9 ]+", phrase):
        return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.I)
    return re.compile(escaped, re.I)


TEMPERATURE_SUBCATEGORY_ALIASES = {
    RTD_SUBCATEGORY: (
        "RTD: Temperature sensor components",
        "resistance temperature detector",
        "resistance temperature sensor",
        "platinum resistance temperature sensor",
        "platinum resistance sensor",
        "platinum rtd",
        "rtd",
        "pt1000",
        "pt100",
        "ni1000",
        "ni100",
        "热电阻温度传感器",
        "热电阻",
        "铂电阻温度传感器",
        "电阻式温度传感器",
        "铂电阻",
    ),
    CALIBRATED_DIGITAL_SUBCATEGORY: (
        "Calibrated Digital Temperature Sensors Components",
        "calibrated temperature sensors",
        "calibrated temperature sensor",
        "semiconductor temperature sensors",
        "semiconductor temperature sensor",
        "已经标定的温度传感器",
        "标定好了的温度传感器",
        "标定好了的传感器",
        "标定好的温度传感器",
        "已标定温度传感器",
        "已经校准好的温度传感器",
        "已经校准的温度传感器",
        "校准好的温度传感器",
        "calibrated过的温度传感器",
        "calibrated 过的温度传感器",
        "半导体式温度传感器",
        "半导体温度传感器",
        "tsic",
    ),
}

_ALIAS_PATTERNS = {
    subcategory: tuple((alias, _phrase_pattern(alias)) for alias in aliases)
    for subcategory, aliases in TEMPERATURE_SUBCATEGORY_ALIASES.items()
}

_CLEAR_PATTERNS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        r"不限\s*(?:subcategory|sub-category|子类别|子分类)",
        r"(?:subcategory|sub-category|子类别|子分类)\s*不限",
        r"(?:tsic|校准|标定).{0,8}(?:和|与|或|、).{0,8}(?:rtd|铂电阻).{0,8}(?:都可以|均可|皆可)",
        r"(?:rtd|铂电阻).{0,8}(?:和|与|或|、).{0,8}(?:tsic|校准|标定).{0,8}(?:都可以|均可|皆可)",
    )
)

_CALIBRATED_DIGITAL_COMBINATION = re.compile(
    r"(?=.*(?:校准|标定|calibrat))"
    r"(?=.*(?:温度|temperature))"
    r"(?=.*(?:传感器|sensor|元件|component|芯片|\bic\b))",
    re.IGNORECASE,
)


def resolve_temperature_subcategory(question: str) -> SubcategoryResolution:
    """Resolve only strong taxonomy evidence; weak technical words return none."""
    text = str(question or "").strip()
    if not text:
        return SubcategoryResolution()
    if any(pattern.search(text) for pattern in _CLEAR_PATTERNS):
        return SubcategoryResolution(
            status="clear",
            resolution_type="explicit_clear",
            confidence=1.0,
        )

    matches: dict[str, list[str]] = {}
    for subcategory, aliases in _ALIAS_PATTERNS.items():
        found = [alias for alias, pattern in aliases if pattern.search(text)]
        if found:
            matches[subcategory] = found

    # Users often place output/range requirements between “calibrated” and
    # “temperature sensor”.  Treat the combined evidence as the official TSic
    # product form without requiring one contiguous canned phrase.
    if _CALIBRATED_DIGITAL_COMBINATION.search(text):
        matches.setdefault(CALIBRATED_DIGITAL_SUBCATEGORY, []).append(
            "calibrated + temperature sensor"
        )

    if len(matches) > 1:
        return SubcategoryResolution(
            status="conflict",
            matched_phrases=[
                phrase for phrases in matches.values() for phrase in phrases
            ],
            resolution_type="conflicting_strong_evidence",
            confidence=1.0,
        )
    if len(matches) == 1:
        subcategory, phrases = next(iter(matches.items()))
        official_exact = any(
            text.casefold() == official.casefold()
            for official in TEMPERATURE_SUBCATEGORIES
        )
        return SubcategoryResolution(
            status="resolved",
            subcategory=subcategory,
            matched_phrases=phrases,
            resolution_type=(
                "official_name_exact" if official_exact else "deterministic_alias"
            ),
            confidence=1.0,
        )
    return SubcategoryResolution()


def validate_temperature_subcategory(value: object) -> str | None:
    if value is None or not str(value).strip():
        return None
    candidate = str(value).strip()
    if candidate not in TEMPERATURE_SUBCATEGORIES:
        raise ValueError(f"非法 Temperature Subcategory：{candidate}")
    return candidate


@lru_cache(maxsize=1)
def _completed_subcategory_maps() -> tuple[dict[str, str], dict[str, str]]:
    """Read the already completed local taxonomy; never infer assignments."""
    completed_path = Path(__file__).resolve().parent.parent / "MVP_sensor_product_knowledge.json"
    if not completed_path.is_file():
        return {}, {}
    payload = json.loads(completed_path.read_text(encoding="utf-8-sig"))
    families = payload.get("families") or []
    family = next(
        (
            item
            for item in families
            if item.get("category") == TEMPERATURE_CATEGORY
        ),
        None,
    )
    if not family:
        return {}, {}
    model_map: dict[str, str] = {}
    variant_map: dict[str, str] = {}
    for model in family.get("models") or []:
        model_id = str(model.get("model_id") or "").strip()
        model_subcategory = validate_temperature_subcategory(model.get("subcategory"))
        if model_id and model_subcategory:
            model_map[model_id] = model_subcategory
        for variant in model.get("variants") or []:
            variant_id = str(variant.get("variant_id") or "").strip()
            effective = validate_temperature_subcategory(
                variant.get("effective_subcategory")
                or variant.get("subcategory")
                or model_subcategory
            )
            if variant_id and effective:
                variant_map[variant_id] = effective
    for product in family.get("unclassified_products") or []:
        variant_id = str(product.get("variant_id") or "").strip()
        effective = validate_temperature_subcategory(
            product.get("effective_subcategory") or product.get("subcategory")
        )
        if variant_id and effective:
            variant_map[variant_id] = effective
    return model_map, variant_map


def effective_temperature_subcategory(model: dict, variant: dict) -> str | None:
    """Use explicit runtime data first, then the completed local taxonomy map."""
    explicit = (
        variant.get("effective_subcategory")
        or variant.get("subcategory")
        or model.get("subcategory")
    )
    if explicit:
        return validate_temperature_subcategory(explicit)
    model_map, variant_map = _completed_subcategory_maps()
    variant_id = str(variant.get("variant_id") or "").strip()
    model_id = str(model.get("model_id") or "").strip()
    return variant_map.get(variant_id) or model_map.get(model_id)
