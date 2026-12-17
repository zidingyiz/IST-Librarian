"""Official product-subcategory identity helpers used by converters and queries."""

from __future__ import annotations


RTD_TEMPERATURE_SUBCATEGORY = "RTD: Temperature sensor components"
TSIC_TEMPERATURE_SUBCATEGORY = (
    "Calibrated Digital Temperature Sensors Components"
)
TEMPERATURE_SUBCATEGORIES = frozenset(
    {RTD_TEMPERATURE_SUBCATEGORY, TSIC_TEMPERATURE_SUBCATEGORY}
)
CONDUCTIVITY_SUBCATEGORY = "Conductivity Sensors"
HUMIDITY_COMPONENTS_SUBCATEGORY = "Humidity Sensors, Capacitive Components"
HUMIDITY_MODULES_SUBCATEGORY = "Humidity Modules"
HUMIDITY_EVALUATION_KITS_SUBCATEGORY = "Humidity Evaluation Kits"
HUMIDITY_SUBCATEGORIES = frozenset(
    {
        HUMIDITY_COMPONENTS_SUBCATEGORY,
        HUMIDITY_MODULES_SUBCATEGORY,
        HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    }
)
FLOW_COMPONENTS_SUBCATEGORY = "Flow Sensor Components"
FLOW_MODULES_SUBCATEGORY = "Flow Sensor Modules"
FLOW_EVALUATION_KITS_SUBCATEGORY = "Flow Evaluation Kits"
FLOW_SUBCATEGORIES = frozenset({FLOW_COMPONENTS_SUBCATEGORY, FLOW_MODULES_SUBCATEGORY, FLOW_EVALUATION_KITS_SUBCATEGORY})
MEASUREMENT_MEDIA = frozenset({"gas", "liquid", "unknown"})

_ALIASES = {
    "rtd": RTD_TEMPERATURE_SUBCATEGORY,
    "rtd temperature sensor components": RTD_TEMPERATURE_SUBCATEGORY,
    "temperature sensor components": RTD_TEMPERATURE_SUBCATEGORY,
    RTD_TEMPERATURE_SUBCATEGORY.casefold(): RTD_TEMPERATURE_SUBCATEGORY,
    "tsic": TSIC_TEMPERATURE_SUBCATEGORY,
    "calibrated digital temperature sensors": TSIC_TEMPERATURE_SUBCATEGORY,
    "digital temperature sensor components": TSIC_TEMPERATURE_SUBCATEGORY,
    TSIC_TEMPERATURE_SUBCATEGORY.casefold(): TSIC_TEMPERATURE_SUBCATEGORY,
    "conductivity": CONDUCTIVITY_SUBCATEGORY,
    "conductivity sensor": CONDUCTIVITY_SUBCATEGORY,
    "conductivity sensors": CONDUCTIVITY_SUBCATEGORY,
    CONDUCTIVITY_SUBCATEGORY.casefold(): CONDUCTIVITY_SUBCATEGORY,
    "humidity component": HUMIDITY_COMPONENTS_SUBCATEGORY,
    "humidity components": HUMIDITY_COMPONENTS_SUBCATEGORY,
    "humidity element": HUMIDITY_COMPONENTS_SUBCATEGORY,
    "humidity elements": HUMIDITY_COMPONENTS_SUBCATEGORY,
    "humidity sensors capacitive components": HUMIDITY_COMPONENTS_SUBCATEGORY,
    HUMIDITY_COMPONENTS_SUBCATEGORY.casefold(): HUMIDITY_COMPONENTS_SUBCATEGORY,
    "humidity module": HUMIDITY_MODULES_SUBCATEGORY,
    "humidity modules": HUMIDITY_MODULES_SUBCATEGORY,
    HUMIDITY_MODULES_SUBCATEGORY.casefold(): HUMIDITY_MODULES_SUBCATEGORY,
    "humidity evaluation kit": HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    "humidity evaluation kits": HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    "evaluation kit": HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    "evaluation kits": HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    HUMIDITY_EVALUATION_KITS_SUBCATEGORY.casefold(): HUMIDITY_EVALUATION_KITS_SUBCATEGORY,
    "flow component": FLOW_COMPONENTS_SUBCATEGORY,
    "flow components": FLOW_COMPONENTS_SUBCATEGORY,
    FLOW_COMPONENTS_SUBCATEGORY.casefold(): FLOW_COMPONENTS_SUBCATEGORY,
    "flow module": FLOW_MODULES_SUBCATEGORY,
    "flow modules": FLOW_MODULES_SUBCATEGORY,
    FLOW_MODULES_SUBCATEGORY.casefold(): FLOW_MODULES_SUBCATEGORY,
    "flow evaluation kit": FLOW_EVALUATION_KITS_SUBCATEGORY,
    "flow evaluation kits": FLOW_EVALUATION_KITS_SUBCATEGORY,
    FLOW_EVALUATION_KITS_SUBCATEGORY.casefold(): FLOW_EVALUATION_KITS_SUBCATEGORY,
}


def normalize_subcategory(value):
    """Return a canonical official value; reject unsupported non-empty values."""

    if value is None or not str(value).strip():
        return None
    key = " ".join(str(value).split()).casefold()
    try:
        return _ALIASES[key]
    except KeyError as exc:
        raise ValueError(f"Unsupported official subcategory: {value}") from exc


def effective_subcategory(model, variant=None):
    """Variant value overrides Model; an empty Variant value inherits Model."""

    variant_value = (variant or {}).get("subcategory")
    return normalize_subcategory(variant_value or model.get("subcategory"))


def normalize_measurement_medium(value):
    """Return a canonical medium value and reject unsupported non-empty values."""

    if value is None or not str(value).strip():
        return None
    normalized = " ".join(str(value).split()).casefold()
    if normalized not in MEASUREMENT_MEDIA:
        raise ValueError(f"Unsupported measurement medium: {value}")
    return normalized


def effective_measurement_medium(model, variant=None):
    """Variant medium overrides the model default; blank values inherit."""

    variant_value = (variant or {}).get("measurement_medium")
    return normalize_measurement_medium(
        variant_value or model.get("measurement_medium")
    )


def filter_products_by_subcategory(products, requested_subcategory):
    """Apply a never-relax hard boundary to flattened product records."""

    canonical = normalize_subcategory(requested_subcategory)
    if canonical is None:
        return list(products)
    return [
        product
        for product in products
        if effective_subcategory(product["model"], product.get("variant")) == canonical
    ]
