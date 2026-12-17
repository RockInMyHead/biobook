"""One isolated demo cell in WebAssembly. No host paths or callbacks are granted to the guest."""
import json
from pathlib import Path
import sys

# The Linux demo bundles pinned dependencies outside the shared server environment.
runtime = Path(__file__).resolve().parents[1] / "runtime"
if runtime.is_dir():
    sys.path.insert(0, str(runtime))
import wasi_python as wasi


class CsvInput:
    """The guest root contains only a snapshot of the selected experiment file."""

    def __init__(self, path):
        self.data = Path(path).read_bytes()

    def stat(self, path):
        if path == "/":
            return wasi.Stat("dir")
        if path == "/input.csv":
            return wasi.Stat("file", len(self.data))
        return wasi.Errno.ENOENT

    def list(self, path):
        return [("input.csv", "file")] if path == "/" else wasi.Errno.ENOTDIR

    def read(self, path):
        return self.data if path == "/input.csv" else wasi.Errno.ENOENT


# This bootstrap executes exclusively in WebAssembly. Keep user code and the
# original filename in JSON, never interpolate them into the runner's source.
BOOTSTRAP = """
import json, sys
cell = json.load(sys.stdin)
scope = dict(cell['meta'], __name__='__main__')
exec(compile(cell['code'], '<cell>', 'exec'), scope)
"""


def execute(payload, cache, source):
    mounts = [wasi.Mount(CsvInput(source), "/")] if source else []
    result = wasi.run(
        ["-c", BOOTSTRAP], stdin=payload, mounts=mounts, cache_dir=cache,
        env={"CSV_PATH": "/input.csv"} if source else {},
        deadline_s=15, memory_bytes=512 * 1024**2, output_bytes=128 * 1024,
    )
    if result.trapped:
        return ("Превышено время выполнения (15 с)." if result.trapped == "deadline"
                else "Выполнение остановлено изолированной средой Python."), True
    if result.truncated:
        return "Вывод слишком большой. Выведите только итог расчёта.", True
    output = b"\n".join(part for part in (result.stdout, result.stderr) if part)
    return output.decode("utf-8", errors="replace"), result.exit_code != 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--warmup"]:
        cache = (Path("data") / ".wasi-cache").resolve()
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        compiled = runtime.parent / "precompiled"
        if compiled.is_dir():
            import os
            import shutil
            import tempfile
            for binary in compiled.glob("*.cwasm"):
                with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
                    with binary.open("rb") as src:
                        shutil.copyfileobj(src, tmp)
                os.replace(tmp.name, cache / binary.name)
        output, error = execute(b'{"code":"print(42)","meta":{}}', str(cache), "")
        if error or output.strip() != "42":
            raise SystemExit("Demo WASI warmup failed")
        if compiled.is_dir():
            from wasi_python.runner import stats
            counts = stats()
            if counts.get("loaded") != 1 or counts.get("compiled", 0):
                raise SystemExit("WASI cache could not be reused")
            print("WASI: loaded=1 compiled=0")
        sys.exit(0)
    output, error = execute(sys.stdin.buffer.read(), *sys.argv[1:])
    print(json.dumps({"output": output, "error": error}, ensure_ascii=False))
