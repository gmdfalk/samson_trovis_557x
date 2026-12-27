"""Profile and entity contracts for the optional 5573 diagnostic component."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

COMPONENT = (
    Path(__file__).resolve().parents[1] / "custom_components" / "samson_trovis_557x"
)
FIELDS = {
    "sensor": {
        "sensor_sf2": "sf2",
        "sensor_ruef1": "ruef1",
        "rk1_return_limit_factor": "return_limit_factor",
    },
    "binary_sensor": {
        "rk1_return_sensor_enabled": "return_sensor_enabled",
        "return_limit_p_only": "return_limit_p_only",
        "rk4_second_storage_sensor_enabled": "second_storage_sensor_enabled",
    },
    "switch": {"rk1_opening_damping_enabled": "opening_damping_enabled"},
    "number": {"rk1_max_control_deviation": "max_control_deviation"},
}


class Component(SimpleNamespace):
    def is_field_readable(self, name):
        return name not in self.excluded

    def metadata_for(self, name):
        return self.metadata.get(name)


def _device():
    number = SimpleNamespace(min_value=2, max_value=10, step=0.1, unit="K")
    fields = Component(
        available=True,
        excluded=set(),
        opening_damping_enabled=False,
        max_control_deviation=2.5,
        three_point_control_enabled=True,
        return_sensor_enabled=False,
        return_limit_factor=1.5,
        return_limit_p_only=False,
        second_storage_sensor_enabled=False,
        return_temperature=34.5,
        second_storage_temperature=43.2,
        metadata={},
    )
    for platform, keys in FIELDS.items():
        for name in keys.values():
            fields.metadata[name] = SimpleNamespace(
                writable=platform in ("number", "switch"),
                boolean=True if platform in ("switch", "binary_sensor") else None,
                number=number if platform == "number" else None,
            )
    fields.metadata["return_limit_factor"].number = SimpleNamespace(unit=None)
    return SimpleNamespace(
        model=5573,
        info=SimpleNamespace(model_code=5573, firmware_version="2.33", system_code=2.1),
        flow_diagnostics=fields,
        sensors=Component(excluded=set()),
    )


@pytest.fixture
def flow():
    """Execute the integration's selection and availability rules with HA doubles."""
    path = COMPONENT / "flow_diagnostics.py"
    assert path.is_file(), "Optional profile selection must guard all four platforms"
    tree = ast.parse(path.read_text())
    tree.body = [
        n
        for n in tree.body
        if not isinstance(n, ast.ImportFrom) or n.module == "__future__"
    ]
    ns = {}
    exec(compile(tree, str(path), "exec"), ns)
    return SimpleNamespace(**ns)


def test_no_profile_on_older_library_or_different_controller(flow):
    device = _device()
    assert flow.flow_profile_available(device)
    for obj, attr, wrong in (
        (device, "model", 5578),
        (device.info, "model_code", 5576),
        (device.info, "firmware_version", "2.34"),
        (device.info, "system_code", 2.2),
        (device.flow_diagnostics, "available", False),
    ):
        old = getattr(obj, attr)
        setattr(obj, attr, wrong)
        assert not flow.flow_profile_available(device)
        setattr(obj, attr, old)
    del device.flow_diagnostics
    assert not flow.flow_profile_available(device)


@pytest.mark.parametrize(
    "field", [field for keys in FIELDS.values() for field in keys.values()]
)
def test_controller_exclusions_and_required_metadata(flow, field):
    device = _device()
    assert flow.flow_field_supported(device, field)
    if field in {"ruef1", "sf2"}:
        device.sensors.excluded.add(field)
        assert not flow.flow_field_supported(device, field)
        return
    component = device.flow_diagnostics
    component.excluded.add(field)
    assert not flow.flow_field_supported(device, field)
    component.excluded.clear()
    if field in {"max_control_deviation", "opening_damping_enabled"}:
        component.metadata[field].writable = False
        assert not flow.flow_field_supported(device, field)
        component.metadata[field].writable = True
    del component.metadata[field]
    assert not flow.flow_field_supported(device, field)


def test_damping_contract_and_independent_measurements(flow):
    device = _device()
    diagnostics = device.flow_diagnostics
    assert flow.flow_field_available(device, "max_control_deviation")
    assert flow.flow_field_available(device, "opening_damping_enabled")
    diagnostics.three_point_control_enabled = False
    assert not flow.flow_field_available(device, "max_control_deviation")
    assert not flow.flow_field_available(device, "opening_damping_enabled")
    assert flow.flow_field_available(device, "sf2")
    assert flow.flow_field_available(device, "ruef1")
    diagnostics.second_storage_temperature = None
    assert not flow.flow_field_available(device, "sf2")
    assert flow.flow_field_available(device, "ruef1")
    diagnostics.three_point_control_enabled = True
    diagnostics.metadata["max_control_deviation"].number.step = 1
    assert not flow.flow_field_supported(device, "max_control_deviation")
    diagnostics.available = False
    assert not flow.flow_field_available(device, "ruef1")


@pytest.mark.parametrize("language", ["en", "de"])
def test_profile_translations(language):
    labels = json.loads((COMPONENT / f"translations/{language}.json").read_text())
    for domain, keys in FIELDS.items():
        for key in keys:
            translation = f"{key}_raw" if key.startswith("sensor_") else key
            name = labels["entity"][domain][translation]["name"]
            assert name
            if key.startswith("sensor_"):
                assert ("Roh" if language == "de" else "raw") in name


def _platform(name, flow):
    """Run optional platform setup with the normal entity constructors stubbed."""
    path = COMPONENT / f"{name}.py"
    tree = ast.parse(path.read_text())
    tree.body = [
        n
        for n in tree.body
        if (
            isinstance(n, ast.ImportFrom)
            and n.module == "__future__"
            or isinstance(n, (ast.ClassDef, ast.FunctionDef))
            and n.name.startswith("_Flow")
            or isinstance(n, ast.FunctionDef)
            and n.name == "_flow_entities"
        )
    ]

    class Entity:
        available = True

        def __init__(self, coordinator, desc, **kw):
            self.coordinator = coordinator
            self.entity_description = desc

    def description(component, field, name, **kw):
        return SimpleNamespace(component=component, field=field, name=name, **kw)

    ns = dict(
        vars(flow),
        TrovisSensor=Entity,
        TrovisNumber=Entity,
        TrovisSwitch=Entity,
        TrovisBinarySensor=Entity,
        _number=description,
        _number_sensor=description,
        _switch=description,
        _binary=description,
    )
    exec(compile(tree, str(path), "exec"), ns)
    assert "_flow_entities" in ns
    return ns["_flow_entities"]


@pytest.mark.parametrize("domain", FIELDS)
def test_entities_use_stable_keys_and_expire_with_profile(flow, domain):
    coordinator = SimpleNamespace(device=_device())
    setup = _platform(domain, flow)
    entities = list(setup(coordinator))
    assert {
        e.entity_description.key: e.entity_description.field for e in entities
    } == FIELDS[domain]
    for entity in entities:
        assert entity.available
    if domain == "sensor":
        by_key = {e.entity_description.key: e for e in entities}
        assert by_key["sensor_sf2"].native_value == 43.2
        assert by_key["sensor_ruef1"].native_value == 34.5
        coordinator.device.flow_diagnostics.second_storage_temperature = None
        assert by_key["sensor_sf2"].native_value is None
        assert not by_key["sensor_sf2"].available
    coordinator.device.flow_diagnostics.available = False
    assert not list(setup(coordinator))
    assert not any(e.available for e in entities)
    del coordinator.device.flow_diagnostics
    assert not list(setup(coordinator))
