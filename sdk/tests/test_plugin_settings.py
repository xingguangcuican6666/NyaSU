import json

import pytest

from ksuhook.plugin_settings import generate


def pack(root, item, **extras):
    spec = dict(schema=1, title="设备", groups=[
        dict(id="main", title="Main", items=[dict(id="key", title="Name", **item)])
    ])
    (root / "settings.json").write_text(json.dumps(spec))
    return root, dict(id="demo", abkSettings="settings.json", abkControlApi="1") | extras


def test_optional_and_deterministic(tmp_path):
    assert generate([(tmp_path, {"id": "bbg"})]) == ""
    first = pack(tmp_path, dict(type="switch", default=False))
    second = first[0], dict(first[1], id="another")
    assert generate([first, second]) == generate([second, first])
    with pytest.raises(ValueError):
        generate([first, first])


@pytest.mark.parametrize("item", [
    dict(type="switch", default=1), dict(type="shell"), dict(type="info", default=1),
    dict(type="number", min=0, max=8, step=2, default=3),
    dict(type="slider", min=0, max=9999, step=1, default=0),
    dict(type="select", default=1, options=[dict(value=0, label="A")]),
])
def test_invalid(tmp_path, item):
    with pytest.raises(ValueError):
        generate([pack(tmp_path, item)])


def test_paths_and_keys(tmp_path):
    for name in ("../settings.json", "/settings.json"):
        with pytest.raises(ValueError):
            generate([pack(tmp_path, dict(type="info"), abkSettings=name)])
    entry = pack(tmp_path, dict(type="info"))
    (tmp_path / "settings.json").write_text('{"schema":1,"schema":1}')
    with pytest.raises(ValueError, match="duplicate"):
        generate([entry])


@pytest.mark.parametrize("storage", ["runtime", "plugin", "persistent", "unsupported"])
def test_storage_policy(tmp_path, storage):
    entry = pack(tmp_path, dict(type="switch", default=False))
    path = tmp_path / "settings.json"
    spec = json.loads(path.read_text())
    spec["storage"] = storage
    path.write_text(json.dumps(spec))
    if storage == "unsupported":
        with pytest.raises(ValueError, match="storage"):
            generate([entry])
    else:
        assert storage in generate([entry])


def test_optional_display_metadata(tmp_path):
    entry = pack(tmp_path, dict(type="switch", default=False))
    path = tmp_path / "settings.json"
    spec = json.loads(path.read_text())
    spec["i18n"] = {"zh": {"Name": "开关"}}
    child = dict(id="other", title="Other", type="switch", default=True,
                 restartRequired=True, visibleWhen={"id": "key", "equals": 1})
    spec["groups"][0]["items"].append(child)
    path.write_text(json.dumps(spec))
    assert "visibleWhen" in generate([entry])
    for name, value in (("visibleWhen", {"id": "other", "equals": 1}),
                        ("visibleWhen", {"id": "key", "equals": 3}),
                        ("restartRequired", "true")):
        spec["groups"][0]["items"][1] = dict(child, **{name: value})
        path.write_text(json.dumps(spec))
        with pytest.raises(ValueError):
            generate([entry])
