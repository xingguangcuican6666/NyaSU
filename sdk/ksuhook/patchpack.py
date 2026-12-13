"""Declarative patch packs. Never source or run scripts from module repositories."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path


def _file(root: Path, name: str) -> Path:
    path = Path(name)
    if not path.parts or path.is_absolute() or any(p in ("..", ".git") for p in path.parts):
        raise ValueError(f"禁止的相对路径: {name}")
    for part in path.parts:
        root = root / part
        if root.is_symlink():
            raise ValueError(f"不允许符号链接: {root}")
    return root


def _target(targets, common: Path, android: str, kernel: str) -> str:
    text = _file(common, "Makefile").read_text(encoding="utf-8")

    def number(key):
        match = re.search(rf"^{key}\s*=\s*(\d+)\s*$", text, re.M)
        if not match:
            raise ValueError(f"common/Makefile 缺少 {key}")
        return match[1]

    actual = number("VERSION") + "." + number("PATCHLEVEL")
    sub = number("SUBLEVEL")
    line = f"{android}-{kernel}"
    month = os.environ.get("ABK_INPUT_OS_PATCH_LEVEL") or os.environ.get("ABK_BUILD_OS_PATCH_LEVEL", "")
    requested = os.environ.get("ABK_INPUT_SUB_LEVEL", "")
    if actual != kernel or (requested.isdecimal() and requested != sub):
        raise ValueError(f"构建参数 {line}.{requested} 与内核源码 {actual}.{sub} 不一致")
    rows = targets.get(line, {})
    candidates = [tag for tag, levels in rows.items()
                  if int(sub) in levels and (not month or tag.startswith(f"{line}-{month}_"))]
    if len(candidates) != 1:
        raise ValueError(f"{line}.{sub} 月份 {month or '未提供'} 不受支持或不唯一，请指定匹配的月份。"
                         f"支持的目标: {', '.join(rows) or ', '.join(targets)}")
    return candidates[0]


def read_spec(root):
    spec = json.loads(_file(root, "patchpack.json").read_text(encoding="utf-8"))
    if not isinstance(spec, dict) or spec.get("format") != 1 or not isinstance(spec.get("steps"), list) or not spec["steps"]:
        raise ValueError("需要非空的 format 1 补丁包")
    for step in spec["steps"]:
        if not isinstance(step, dict) or step.get("op") not in (
            "host", "config", "reverse", "copy", "append", "replace", "drop_continuation"
        ):
            raise ValueError("无效补丁操作")
        if not isinstance(step.get("path"), str) or not step["path"].startswith(("common/", "KernelSU/")):
            raise ValueError("无效补丁目标")
        if step["op"] == "host" and not isinstance(step.get("name"), str):
            raise ValueError("缺少宿主操作名")
    return spec


def plan(root: Path, kernel_root: Path, android: str, kernel: str, log):
    spec = read_spec(root)
    if "kernels" in spec and kernel not in spec["kernels"]:
        raise ValueError(f"{root.name}: 不支持内核 {kernel}")
    tag = ""
    if "targets" in spec:
        tag = _target(spec["targets"], kernel_root / "common", android, kernel)
        log(f"{root.name}: {tag}")
    children = {step["child"] for step in spec["steps"] if "child" in step}
    selected = os.environ.get("ABK_MODULE_CHILD_ID", "") if children else ""
    if selected and selected not in children:
        raise ValueError(f"未知子模块 {selected}，可选 {sorted(children)}")
    result = []
    for step in spec["steps"]:
        if "kernels" in step and kernel not in step["kernels"]:
            continue
        if selected and step.get("child", selected) != selected:
            continue
        if "option" in step and not selected:
            option = step["option"]
            if not re.fullmatch(r"ABK_MODULE_[A-Z0-9_]+", option):
                raise ValueError(f"无效开关 {option}")
            if os.environ.get(option, "0") != "1":
                continue
        if tag in step.get("skip", []):
            log(f"{root.name}: {step.get('child', 'step')} 在 {tag} 没有差异，跳过")
            continue
        repo, name = step["path"].split("/", 1)
        if repo not in ("common", "KernelSU"):
            raise ValueError(f"无效补丁仓库 {repo}")
        if step["op"] in ("host", "config"):
            expected = "." if step["op"] == "host" else DEFCONFIG
            if repo != "common" or name != expected:
                raise ValueError(f"无效操作目标: {repo}/{name}")
        source = None
        if "source" in step:
            source = _file(root, step["source"].replace("{tag}", tag)).resolve()
            if not source.is_file() or not source.stat().st_size:
                raise ValueError(f"缺失或空文件 {source}")
        result.append((repo, (name, step, source)))
    return result


DEFCONFIG = "arch/arm64/configs/gki_defconfig"
_ASSIGN = re.compile(r"^(CONFIG_[A-Za-z0-9_]+)=(.+)$")
_UNSET = re.compile(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$")


def _setting(line):
    match = _ASSIGN.fullmatch(line) or _UNSET.fullmatch(line)
    return match[1] if match else None


def _write_settings(path, settings):
    lines = [line for line in path.read_text().splitlines() if _setting(line) not in settings]
    path.write_text("\n".join(lines + list(settings.values())) + "\n")


class ConfigMerge:
    """Extract symbol changes so two independent additions at EOF do not conflict."""

    def __init__(self):
        self.settings = {}

    def declare(self, values, label):
        # Record even settings that already equal the baseline. Otherwise another
        # pack could change an explicit request without producing a conflict.
        for key, value in values.items():
            self.record(key, f"{key}={value}", label)

    def record(self, key, line, label):
        previous = self.settings.get(key)
        if previous and previous[0] != line:
            raise ValueError(f"{key} 冲突: {previous[1]} / {label}")
        self.settings[key] = (line, label)

    def collect(self, tree, original, label):
        path = _file(tree, DEFCONFIG)
        if original is None or not path.exists() or original == path.read_bytes():
            return
        old, new = original.decode().splitlines(), path.read_text().splitlines()
        before = {key: line for line in old if (key := _setting(line))}
        after = {key: line for line in new if (key := _setting(line))}
        # Leave structural edits (including deletions) to the normal git merge.
        if before.keys() - after.keys() or (
            [l for l in old if l.strip() and not _setting(l)] !=
            [l for l in new if l.strip() and not _setting(l)]
        ):
            return
        for key, line in after.items():
            if before.get(key) == line:
                continue
            self.record(key, line, label)
        path.write_bytes(original)

    def write(self, tree):
        if self.settings:
            _write_settings(_file(tree, DEFCONFIG), {k: v[0] for k, v in self.settings.items()})


def config_snapshot(tree):
    path = _file(tree, DEFCONFIG)
    return path.read_bytes() if path.is_file() else None


def apply_step(tree: Path, action, run, *, handlers=None, configs=None, label=""):
    name, step, source = action
    op = step["op"]
    if op == "host":
        handler = (handlers or {}).get(step["name"])
        if name != "." or handler is None:
            raise ValueError(f"未注册的宿主操作: {step['name']}")
        handler(tree)
        return
    if op == "config":
        values = step["values"]
        if name != DEFCONFIG or not isinstance(values, dict) or not values:
            raise ValueError("无效 defconfig 操作")
        for key, value in values.items():
            if not re.fullmatch(r"CONFIG_[A-Za-z0-9_]+", key) or not isinstance(value, str) or not re.fullmatch(r'[^\x00-\x1f]+', value):
                raise ValueError(f"无效内核配置 {key}")
        if configs is not None:
            configs.declare(values, label)
        _write_settings(_file(tree, name), {k: f"{k}={v}" for k, v in values.items()})
        return
    if op == "reverse":
        if name != "." or source is None:
            raise ValueError("reverse 必须以仓库根目录为目标并提供补丁")
        cmd = ["git", "apply", "-R", "-p1"]
        run([*cmd, "--check", str(source)], cwd=tree)
        run([*cmd, str(source)], cwd=tree)
        return
    dest = _file(tree, name)
    if op == "copy":
        if dest.exists() or source is None:
            raise ValueError(f"复制目标已存在或缺少源文件: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        return
    for key in ("when", "unless"):
        if key in step:
            guard = step[key]
            found = guard["contains"] in _file(tree, guard["file"]).read_text(encoding="utf-8")
            if found == (key == "unless"):
                return
    text = dest.read_text(encoding="utf-8")
    if op == "append":
        if step["text"] in text:
            return
        text = text.rstrip("\n") + "\n" + step["text"] + "\n"
    elif op == "replace":
        if step["old"] not in text:
            if step.get("optional"):
                return
            raise ValueError(f"{name} 找不到锚点: {step['old']!r}")
        text = text.replace(step["old"], step["new"], 1)
    elif op == "drop_continuation":
        lines = text.splitlines(keepends=True)
        for i in range(1, len(lines)):
            if step["after"] in lines[i-1] and step["contains"] in lines[i]:
                lines[i-1], n = re.subn(r",\s*\\\s*$", ")\n", lines[i-1])
                if not n:
                    raise ValueError(f"{name}: 未识别的续行")
                del lines[i]
                break
        text = "".join(lines)
    else:
        raise ValueError(f"未知操作 {op}")
    dest.write_text(text, encoding="utf-8")
