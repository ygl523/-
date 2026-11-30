#!/usr/bin/env bash
set -euo pipefail
CCF_PACKAGE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_PACKAGE_ROOT"
echo '此命令核对原始交付版本。目录已整理或配置已修改时，出现差异属于预期；运行检查请使用 bash 工具/检查.sh --offline。'
sha256sum --check --quiet 文档/交付记录/SHA256SUMS
echo '交付文件 SHA256 校验通过'
