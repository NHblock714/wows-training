"""Build-pinned conversions for the distances shown on the tactical map."""

# 15.9 is reproducible with tools/extract_units_schema.py and runtime_bundle/units_schema.json.
# For 15.10 the native BW_TO_BALLISTIC getter still returns 30. StateSystem and
# ParameterUtils in scripts/m60be0727 confirm the multiply-and-divide world-distance
# conversion and its inverse. Neither build uses the 15-metre ship-physics constant here.
_KM_PER_ENGINE_UNIT = {
    '15.9.0.13357625': 0.03,
    '15.10.0.13533378': 0.03,
}


def distance_km_per_unit(client_version: str) -> float | None:
    """Return kilometres per world unit for an exact reviewed client build."""
    return _KM_PER_ENGINE_UNIT.get(client_version.replace(',', '.')) if isinstance(client_version, str) else None
