# NyaSU 内置 ABK Control

GKI 构建默认链接控制核心。迁移时从外部模块列表移除旧的
[ABK_control_module](https://github.com/xingguangcuican6666/ABK_control_module/tree/0f2947d)，
避免重复定义符号。核心、头文件、清单生成逻辑和 ioctl 接口来自该版本。
向内核 make 传入 `KSU_ABK_CONTROL=0` 可以关闭控制接口，管理器证书配置独立生效。

## 构建清单

在运行内核 make 前导出 `CUSTOM_EXTERNAL_MODULES_MANIFEST`，值为构建环境可读的
TSV 文件绝对路径。每行依次为阶段、模块目录绝对路径、仓库地址，可追加
entry_kind、group_repo_url、child_id。模块目录应包含 module.conf。
同一模块在多个阶段出现时合并阶段。示例在 ABK 仓库根目录运行。

```bash
export ZZH_PATCHES="$PWD"
export ABK_BUILD_KSU_VARIANT=NyaSU
export CUSTOM_EXTERNAL_MODULES_MANIFEST="$PWD/modules.tsv"
printf 'before_build\t%s\t%s\n' "$PWD/modules/demo" 'local:demo' > "$CUSTOM_EXTERNAL_MODULES_MANIFEST"
```

外层构建需要将环境变量和输入文件传到 Kbuild，包括使用沙箱的构建。
未传清单时静态列表为空，运行时注册仍可用。指定了不可读文件时构建失败。
构建信息还可通过 manifest.sh 中的 ABK_BUILD_* 和 ABK_FEATURE_* 变量提供。
运行 `bash kernel/abk_control/test_manifest.sh` 测试生成器。

## 运行时

外部驱动需要将 NyaSU 的 kernel/include 加入该驱动的头文件搜索路径，
包含 `<linux/abk_control.h>`，通过 `abk_control_register` 注册长期有效的
ops，在释放对象前调用 `abk_control_unregister`。回调在注册表互斥锁内执行，
不能重入控制接口。仅有清单条目时无法执行启停回调。

ABK 通过原有 GET_STATUS 和 RUN_COMMAND ioctl 读取 schema 6 状态并发送命令。
两者都使用 NyaSU 的 manager_or_root 权限检查。
