import json
import pytest
from ksuhook import patchpack as pack
from ksuhook.orchestrator import ModuleInfo, ordered_modules


def test_configuration_merge(tmp_path):
    path = tmp_path / pack.DEFCONFIG
    path.parent.mkdir(parents=True)
    original = b"CONFIG_BASE=y\n"
    path.write_bytes(original)
    changes = pack.ConfigMerge()
    for key, value in (("CONFIG_A", "y"), ("CONFIG_B", "m"), ("CONFIG_A", "y")):
        pack.apply_step(tmp_path, (pack.DEFCONFIG, {"op": "config", "values": {key: value}}, None), None)
        changes.collect(tmp_path, original, key)
        assert path.read_bytes() == original
    path.write_bytes(original + b"CONFIG_A=n\n")
    with pytest.raises(ValueError, match="CONFIG_A"):
        changes.collect(tmp_path, original, "conflicting")
    path.write_bytes(original)
    changes.write(tmp_path)
    assert path.read_bytes() == original + b"CONFIG_A=y\nCONFIG_B=m\n"


def test_host_requires_explicit_registration_and_compatible_version(tmp_path):
    step = dict(op="host", name="example", path="common/.")
    (tmp_path / "patchpack.json").write_text(json.dumps(dict(format=1, kernels=["6.1"], steps=[step])))
    with pytest.raises(ValueError, match="6.6"):
        pack.plan(tmp_path, tmp_path, "android15", "6.6", print)
    _, action = pack.plan(tmp_path, tmp_path, "android14", "6.1", print)[0]
    with pytest.raises(ValueError, match="example"):
        pack.apply_step(tmp_path, action, None)
    calls = []
    pack.apply_step(tmp_path, action, None, handlers={"example": calls.append})
    assert calls == [tmp_path]


def test_dependency_precedes_priority(tmp_path):
    modules = [ModuleInfo(tmp_path, "consumer", 99, ("base",)), ModuleInfo(tmp_path, "base", 1, ())]
    assert [m.id for m in ordered_modules(modules)] == ["base", "consumer"]


def test_explicit_baseline_value_still_conflicts(tmp_path):
    path = tmp_path / pack.DEFCONFIG
    path.parent.mkdir(parents=True)
    path.write_text("CONFIG_A=y\n")
    changes = pack.ConfigMerge()
    for value in ("y", "n"):
        action = (pack.DEFCONFIG, {"op": "config", "values": {"CONFIG_A": value}}, None)
        if value == "y":
            pack.apply_step(tmp_path, action, None, configs=changes, label="first")
        else:
            with pytest.raises(ValueError, match="first / second"):
                pack.apply_step(tmp_path, action, None, configs=changes, label="second")
    assert path.read_text() == "CONFIG_A=y\n"
