#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0
set -euo pipefail
script="$(dirname "$0")/manifest.sh"
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
out="$dir/generated.c"
unset CUSTOM_EXTERNAL_MODULES_MANIFEST
bash "$script" "$out"
grep -q 'manifest_count = 0;' "$out"
export CUSTOM_EXTERNAL_MODULES_MANIFEST="$dir/modules.tsv"
for stage in after_patch before_build; do
  printf '%s\t%s\tlocal:demo\n' "$stage" "$dir"
done > "$CUSTOM_EXTERNAL_MODULES_MANIFEST"
cat > "$dir/module.conf" <<'CONF'
ABK_MODULE_ID=demo
ABK_MODULE_NAME="Demo"
ABK_MODULE_DESCRIPTION="
first
second
"
ABK_EXTENSION_SETTINGS_SUPPORTED=true
CONF
bash "$script" "$out"
grep -q 'manifest_count = 1;' "$out"
grep -Fq '.description = "first second"' "$out"
grep -Fq '.stage = "after_patch,before_build"' "$out"
grep -Fq '.settings_supported = true' "$out"
cp "$out" "$dir/good"
echo 'ABK_EXTENSION_OOBE_PRIORITY=invalid' >> "$dir/module.conf"
if bash "$script" "$out"; then exit 1; fi
cmp "$dir/good" "$out"
