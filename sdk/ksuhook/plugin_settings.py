"""Compile optional, provider-independent ABK device settings into a C catalog."""
import json
import re
import sys
from pathlib import Path

from .patchpack import _file


def check(ok, name):
    if not ok:
        raise ValueError(f"invalid plugin setting: {name}")


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate field")
    return result


def text(value, key):
    check(isinstance(value, str) and value.strip() and len(value) <= 256 and
          all(ord(c) >= 32 for c in value), key)
    return value


def identifier(value):
    check(re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", text(value, "id")), "id")
    return value


def integer(value):
    check(type(value) is int and -2147483648 <= value <= 2147483647, "integer")
    return value


def fields(obj, allowed):
    check(isinstance(obj, dict) and obj.keys() <= set(allowed.split()), allowed)


def items(value, limit):
    check(isinstance(value, list) and 0 < len(value) <= limit, "list size")
    return value


def validate_item(item):
    check(isinstance(item, dict), "item")
    kind = item.get("type")
    common = "id title type description unit visibleWhen restartRequired"
    check(type(item.get("restartRequired", False)) is bool, "restartRequired")
    if item.get("restartRequired"):
        check(kind != "info", "restartRequired")
    text(item.get("title"), "title")
    for key in ("description", "unit"):
        if key in item:
            text(item[key], key)
    default = item.get("default")
    choices = []
    low, high, step = -2147483648, 2147483647, 1
    if kind == "switch":
        fields(item, common + " default")
        check(type(default) is bool, "boolean")
        low, high = 0, 1
    elif kind == "select":
        fields(item, common + " default options")
        for option in items(item.get("options"), 32):
            fields(option, "label value")
            text(option.get("label"), "label")
            choices.append(integer(option.get("value")))
        check(len(set(choices)) == len(choices) and integer(default) in choices, "options")
    elif kind in ("slider", "number"):
        fields(item, common + " min max step default")
        low, high, step = (integer(item.get(k)) for k in ("min", "max", "step"))
        check(low < high and 0 < step and (high - low) % step == 0, "range")
        check(low <= integer(default) <= high and (default - low) % step == 0, "default")
        if kind == "slider":
            check((high - low) // step <= 1000, "slider steps")
    else:
        check(kind == "info", "type")
        fields(item, common)
    key = identifier(item.get("id"))
    values = ", ".join(map(str, choices)) or "0"
    return (f'{{ "{key}", {low}, {high}, {step}, {int(default or 0)}, '
            f'{int(kind == "info")}, {len(choices)}, {{ {values} }} }}')


def compile_pack(root, props):
    name = props.get("abkSettings")
    if name is None:
        return None
    check(props.get("abkControlApi") == "1", "abkControlApi")
    plugin = identifier(props.get("id"))
    path = _file(root, name)
    check(path.is_file() and path.stat().st_size <= 32768, "settings file")
    spec = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    fields(spec, "schema title groups storage i18n")
    translations = spec.get("i18n", {})
    check(isinstance(translations, dict) and len(translations) <= 16, "i18n")
    for locale, labels in translations.items():
        check(re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", locale), "locale")
        check(isinstance(labels, dict), "labels")
        for original, label in labels.items():
            text(original, "original")
            text(label, "translation")
    check(integer(spec.get("schema")) == 1, "schema")
    check(spec.get("storage", "runtime") in ("runtime", "plugin", "persistent"), "storage")
    text(spec.get("title"), "title")
    keys, groups, rules = {}, set(), []
    for group in items(spec.get("groups"), 12):
        fields(group, "id title items")
        text(group.get("title"), "title")
        gid = identifier(group.get("id"))
        check(gid not in groups, gid)
        groups.add(gid)
        for item in items(group.get("items"), 32):
            rules.append(validate_item(item))
            key = item["id"]
            check(key not in keys, key)
            if "visibleWhen" in item:
                when = item["visibleWhen"]
                fields(when, "id equals")
                source = keys.get(identifier(when.get("id")))
                value = integer(when.get("equals"))
                check(source and source["type"] in ("switch", "select"), "visibleWhen source")
                valid = (0, 1) if source["type"] == "switch" else [o["value"] for o in source["options"]]
                check(value in valid, "visibleWhen value")
            keys[key] = item
    check(len(rules) <= 32, "item count")
    spec.update(id=plugin, version=text(props.get("version", "1"), "version"))
    raw = json.dumps(spec, separators=(",", ":"), ensure_ascii=True)
    check(len(raw) <= 8192, "descriptor size")
    # Escape a second time for C, including trigraph prefixes.
    literal = json.dumps(raw).replace("?", r"\?")
    row = (f'{{ "{plugin}", {literal}, {len(rules)}, (const struct abk_rule[]) {{\n'
           + ",\n".join(rules) + "\n} }")
    return plugin, row, len(raw) + 32 * len(rules) + 64


def generate(packs):
    rows = {}
    size = 0
    for root, props in packs:
        result = compile_pack(root, props)
        if result:
            plugin, row, length = result
            check(plugin not in rows, plugin)
            rows[plugin] = row
            size += length
    check(size <= 60000 and len(rows) <= 32, "catalog size")
    return "".join(rows[key] + ",\n" for key in sorted(rows))


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    lines = (directory / "module.prop").read_text(encoding="utf-8").splitlines()
    props = unique([tuple(part.strip() for part in line.split("=", 1))
                    for line in lines if "=" in line and not line.lstrip().startswith("#")])
    print(generate([(directory, props)]), end="")
