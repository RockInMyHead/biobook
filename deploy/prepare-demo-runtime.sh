#!/usr/bin/env bash
# Build the WASI host in a temporary directory without changing system packages.
set -euo pipefail
cd "$(dirname -- "$0")"
python=$1
export UV_PYTHON_INSTALL_DIR=$PWD/python UV_PYTHON_BIN_DIR=$PWD/bin UV_CACHE_DIR=$PWD/cache
export PIP_DISABLE_PIP_VERSION_CHECK=1
"$python" -I -m pip install --quiet --no-cache-dir --only-binary=:all: --target "$PWD/tools" uv==0.10.12
uv="$PWD/tools/bin/uv"
"$uv" python install 3.12 --no-bin
host=$(find "$PWD/python" -mindepth 3 -maxdepth 3 -path '*/bin/python3.12' -print -quit)
test -x "$host"
"$uv" pip install --python "$host" --only-binary=:all: --target "$PWD/runtime" wasi-python==0.1.8 wasmtime==51.0.0
"$host" -I -B -c 'import sys; sys.path.insert(0,sys.argv[1]); import wasi_python,wasmtime' "$PWD/runtime"
echo DEMO_RUNTIME_PREPARED
