# 声明式构建操作

实现计划和接口约定

- `ksuhook/orchestrator.py:ordered_modules` 拓扑排序，先执行依赖，同批按 priority 降序、id 升序。缺失依赖和环在创建工作树之前失败。
- `ksuhook/patchpack.py:plan` 先校验可选的 `kernels` 版本列表。每一步可用 `kernels` 选择适用版本。已有 format 1 与精确月份 targets 保持兼容。
- `apply_step` 支持 `{"op":"config","path":"common/arch/arm64/configs/gki_defconfig","values":{"CONFIG_EXAMPLE":"y"}}`。合并相同赋值，冲突报错。可用 `{"op":"host","path":"common/.","name":"example"}` 请求宿主预装操作。宿主通过 apply_modules 的 handlers 字典显式注册回调，回调只接收隔离工作树路径。默认无操作可用，不从模块路径导入脚本。
- `patchpack.ConfigMerge` 在每组差异生成前提取 defconfig 修改，按符号合并，保留无关行。组间冲突、缺少资源或操作失败均停止构建，不回填冲突树。禁用对应包即可回退。
- 仅影响构建工具，不注入内核函数，不改变 userspace、启动逻辑或 supercall ABI。

- `ksuhook/patchpack.py:read_spec` 与 `ksuhook/spec.py:parse_module` 共用清单格式检查，允许没有 hooks.toml 的声明式包进入 validate。validate 不下载资源、不执行宿主操作，具体目标和宿主能力在编排时检查。
