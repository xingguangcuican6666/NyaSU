"""模块清单解析：`hooks.toml`。

模块是**纯构建期源码包**，不产出任何可刷入的 ZIP：

    <module>/
      module.prop        # id / 版本 / 优先级（与 KernelSU 模块同格式的超集）
      hooks.toml         # hook 声明
      src/*.c            # C 载荷
      tests/             # 模块单测（devkit 使用）
      patches/           # 可选：按内核版本分化的源码补丁（由编排器消费）

`patches/<android>-<kernel>/` 目录结构在这里不做解析，只校验其存在性；
具体补丁由 `ksuhook.orchestrator` 在构建期读取并应用。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import SpecError

if sys.version_info >= (3, 11):
    import tomllib as _tomllib
else:  # pragma: no cover - 仅在 3.10 触发
    _tomllib = None

MODES = ("inject", "replace")
VALID_IDENT = __import__("re").compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _load_toml(text: str, origin: str) -> dict[str, Any]:
    if _tomllib is None:
        raise SpecError("需要 Python 3.11+ 才能解析 hooks.toml", origin)
    try:
        return _tomllib.loads(text)
    except Exception as exc:
        raise SpecError(f"TOML 解析失败: {exc}", origin) from exc


def _req(table: dict[str, Any], key: str, where: str) -> Any:
    if key not in table:
        raise SpecError(f"缺少必填字段 '{key}'", where)
    return table[key]


def _ident(value: str, where: str, what: str = "标识符") -> str:
    if not VALID_IDENT.match(value):
        raise SpecError(f"{what} '{value}' 不是合法的 C 标识符", where)
    return value


@dataclass(frozen=True)
class Hook:
    module_id: str
    id: str
    target: str  # 要包装的 KernelSU 函数名
    entry: str  # 模块提供的入口函数名
    mode: str
    order: int
    source: Path  # 模块内 C 文件，None 时取 src/*.c 全部

    @property
    def key(self) -> str:
        return f"{self.module_id}/{self.id}"


@dataclass(frozen=True)
class Module:
    root: Path
    id: str
    name: str
    version: str
    version_code: int
    priority: int
    description: str
    author: str
    hooks: tuple[Hook, ...]
    sources: tuple[Path, ...]
    patches_dir: Path | None
    tests_dir: Path | None
    # 可选依赖：构建期编排器（ksuhook.orchestrator）据此分组；SDK 自身不强制依赖存在。
    depends: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default=None, repr=False)  # type: ignore[assignment]


def _read_prop(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise SpecError("缺少 module.prop", str(path))
    props: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        props[key.strip()] = value.strip()
    return props


def _parse_depends(props: dict[str, str], where: str) -> tuple[str, ...]:
    """解析可选 ``depends=id_a,id_b``；只校验标识符格式，不校验存在性。"""
    raw = props.get("depends", "")
    if not raw.strip():
        return ()
    seen: list[str] = []
    for item in raw.split(","):
        name = item.strip()
        if not name:
            continue
        seen.append(_ident(name, where, "depends 模块 id"))
    # 去重但保留首次出现顺序，便于编排方稳定复现。
    return tuple(dict.fromkeys(seen))


def parse_module(root: Path) -> Module:
    """解析一个模块目录，返回校验后的描述。"""
    root = root.resolve()
    if not root.is_dir():
        raise SpecError("模块目录不存在", str(root))

    props = _read_prop(root / "module.prop")
    where_prop = str(root / "module.prop")
    module_id = _ident(str(_req(props, "id", where_prop)), where_prop, "模块 id")

    hooks_file = root / "hooks.toml"
    declarative = (root / "patchpack.json").is_file()
    if declarative:
        from .patchpack import read_spec
        try:
            read_spec(root)
        except (OSError, ValueError) as exc:
            raise SpecError(str(exc), str(root / "patchpack.json")) from exc
    if hooks_file.is_file():
        raw = _load_toml(hooks_file.read_text(encoding="utf-8"), str(hooks_file))
    elif declarative:
        raw = {}
    else:
        raise SpecError("缺少 hooks.toml", str(hooks_file))

    hooks: list[Hook] = []
    for item in raw.get("hook", []):
        if not isinstance(item, dict):
            raise SpecError("每个 [[hook]] 必须是表", str(hooks_file))
        hook_id = _ident(str(_req(item, "id", "[[hook]]")), "[[hook]]", "hook id")
        target = _ident(str(_req(item, "target", f"[[hook]] {hook_id}")), f"hook {hook_id}", "target")
        entry = _ident(str(_req(item, "entry", f"[[hook]] {hook_id}")), f"hook {hook_id}", "entry")
        mode = str(item.get("mode", "inject"))
        if mode not in MODES:
            raise SpecError(f"mode 必须是 {MODES} 之一", f"hook {hook_id}")
        order = int(item.get("order", 100))
        source = root / str(item["source"]) if "source" in item else None
        if source is not None and not source.is_file():
            raise SpecError(f"source '{item['source']}' 不存在", f"hook {hook_id}")
        hooks.append(
            Hook(
                module_id=module_id,
                id=hook_id,
                target=target,
                entry=entry,
                mode=mode,
                order=order,
                source=source if source is not None else Path(),
            )
        )

    if not hooks and hooks_file.is_file():
        raise SpecError("至少需要一个 [[hook]]", str(hooks_file))

    seen: dict[str, str] = {}
    targets: dict[str, str] = {}
    for hook in hooks:
        if hook.id in seen:
            raise SpecError(f"hook id '{hook.id}' 重复", str(hooks_file))
        seen[hook.id] = hook.target
        if hook.target in targets:
            raise SpecError(
                f"target '{hook.target}' 同时被 '{targets[hook.target]}' 与 '{hook.id}' hook；"
                "请合并成一个 hook",
                str(hooks_file),
            )
        targets[hook.target] = hook.id

    sources = tuple(sorted((root / "src").glob("*.c"))) if (root / "src").is_dir() else ()
    if not sources and hooks:
        raise SpecError("src/ 下没有 C 源文件", str(root))

    patches_dir = root / "patches" if (root / "patches").is_dir() else None
    tests_dir = root / "tests" if (root / "tests").is_dir() else None

    return Module(
        root=root,
        id=module_id,
        name=str(_req(props, "name", where_prop)),
        version=str(_req(props, "version", where_prop)),
        version_code=int(props.get("versionCode", "1")),
        priority=int(props.get("priority", "50")),
        description=str(props.get("description", "")),
        author=str(props.get("author", "")),
        hooks=tuple(hooks),
        sources=sources,
        patches_dir=patches_dir,
        tests_dir=tests_dir,
        depends=_parse_depends(props, where_prop),
        raw=raw,
    )


def discover(packs: list[Path], check_depends: bool = False) -> list[Module]:
    """接受模块目录或其父目录，展开成模块列表。

    ``check_depends=True`` 时额外校验每条 ``depends`` 都能在本次发现的集合里找到；
    默认关闭，保持单模块独立开发时依赖可以缺席的既有语义。
    """
    modules: list[Module] = []
    for pack in packs:
        pack = pack.resolve()
        if (pack / "module.prop").is_file():
            modules.append(parse_module(pack))
            continue
        for child in sorted(pack.iterdir()):
            if child.is_dir() and (child / "module.prop").is_file():
                modules.append(parse_module(child))
    if not modules:
        raise SpecError("没有找到任何模块", ", ".join(str(p) for p in packs))
    ids = [m.id for m in modules]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise SpecError(f"模块 id 重复: {sorted(dupes)}")
    if check_depends:
        known = set(ids)
        for module in modules:
            missing = [dep for dep in module.depends if dep not in known]
            if missing:
                raise SpecError(
                    f"模块 {module.id} 的依赖不存在: {sorted(missing)}",
                    str(module.root / "module.prop"),
                )
    return modules
