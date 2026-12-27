"""Optional Rk1 opening damping and input diagnostics for TROVIS 5573."""

from __future__ import annotations

from typing import Any

RAW_INPUTS = {"sf2": "second_storage_temperature", "ruef1": "return_temperature"}
_CONTROLS = {"opening_damping_enabled", "max_control_deviation"}


def flow_profile_available(device: Any) -> bool:
    """Older libraries lack both the exact profile check and guarded F13 writes."""
    diagnostics = getattr(device, "flow_diagnostics", None)
    return (
        getattr(diagnostics, "available", False) is True
        and device.model == 5573
        and device.info.model_code == 5573
        and device.info.firmware_version == "2.33"
        and device.info.system_code == 2.1
    )


def flow_field_supported(device: Any, field: str) -> bool:
    """Respect the exclusions of the component that owns the physical input."""
    if not flow_profile_available(device):
        return False
    if field in RAW_INPUTS:
        return device.sensors.is_field_readable(field)
    component = device.flow_diagnostics
    if not component.is_field_readable(field):
        return False
    metadata = component.metadata_for(field)
    if metadata is None or metadata.writable != (field in _CONTROLS):
        return False
    if field == "max_control_deviation":
        number = metadata.number
        return (
            number is not None
            and number.unit == "K"
            and (number.min_value, number.max_value, number.step) == (2, 10, 0.1)
        )
    if field == "return_limit_factor":
        return metadata.number is not None
    return metadata.boolean is not None


def flow_field_available(device: Any, field: str) -> bool:
    """Keep disabled inputs observable and exclude stale or invalid readings."""
    if not flow_field_supported(device, field):
        return False
    diagnostics = device.flow_diagnostics
    # F12 must select three-point operation. Editing the F13 threshold does
    # not require or imply enabling F13 itself.
    if field in _CONTROLS and diagnostics.three_point_control_enabled is not True:
        return False
    return getattr(diagnostics, RAW_INPUTS.get(field, field), None) is not None


class FlowDiagnosticMixin:
    """Recheck the profile, field and sample before publishing or writing."""

    @property
    def available(self) -> bool:
        """Invalidate the entity when its source stops being readable."""
        return super().available and flow_field_available(
            self.coordinator.device, self.entity_description.field
        )
