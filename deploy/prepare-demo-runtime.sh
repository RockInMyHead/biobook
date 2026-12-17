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
"$uv" pip install --link-mode copy --python "$host" --only-binary=:all: --target "$PWD/runtime" wasi-python==0.1.8 wasmtime==51.0.0
# Pin the same x86-64 baseline on the runner and the host. Native CPU
# auto-detection would key the cache on the runner's optional instructions.
"$host" -I -B - <<'CONFIG'
from pathlib import Path
p = Path("runtime/wasi_python/_engines.py")
src = p.read_text()
needle = "            cfg = wt.Config()"
if src.count(needle) != 1:
    raise SystemExit("Check WASI configuration for this version")
src = src.replace(needle, needle + '\n            cfg.target = "x86_64-unknown-linux-gnu"')
needle = '        mod = _compile(wt, engine, binary, digest, held)'
if src.count(needle) != 1:
    raise SystemExit("Check WASI cache miss handling")
guard = """        if (Path(__file__).resolve().parents[2] / "precompiled").is_dir():
            raise RuntimeError("Precompiled WASI module not accepted")
"""
p.write_text(src.replace(needle, guard + needle))
CONFIG
"$host" -I -B -c 'import sys; sys.path.insert(0,sys.argv[1]); import wasi_python,wasmtime' "$PWD/runtime"
echo DEMO_RUNTIME_PREPARED
