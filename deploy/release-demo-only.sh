#!/usr/bin/env bash
# Run as root on the existing demo host, with a unique run ID per release.
set -euo pipefail
umask 077
action=$1
id=$2
[[ $id =~ ^[0-9a-f]{40}-[0-9]+-[0-9]+$ ]]
release=/opt/biobook-demo-releases/$id
state=/var/backups/biobook-demo/$id
override=/etc/systemd/system/biobook-demo.service.d/zz-release.conf
url=http://127.0.0.1:3017/demo
exec 9>/run/lock/biobook-demo-release.lock
flock -w 30 9
healthy() {
    curl -fsS --retry 12 --retry-delay 2 --retry-connrefused --max-time 10 "$url/" -o "$state/home"
    systemctl is-active --quiet biobook-demo
}
rollback() {
    if ! grep -Fqs -- "--app-dir $release/web " "$override"; then return 0; fi
    echo "Restoring previous demo service"
    if [[ -f $state/previous.conf ]]; then
        install -m 0644 "$state/previous.conf" "$override"
    else
        rm -f -- "$override"
    fi
    systemctl daemon-reload
    systemctl restart biobook-demo
    healthy
    echo DEMO_RESTORED
}
if [[ $action == rollback ]]; then rollback; exit 0; fi
if [[ $action == verify ]]; then
    systemctl is-active --quiet biobook
    systemctl is-active --quiet biobook-demo
    [[ $(systemctl show -p MainPID --value biobook) == "$(cat "$state/main.pid")" ]]
    grep -Fq -- "--app-dir $release/web " "$override"
    echo MAIN_PID_UNCHANGED_AFTER_WASI
    exit 0
fi
[[ $action == install ]]
systemctl is-active --quiet biobook
systemctl is-active --quiet biobook-demo
[[ $(systemctl show -p WorkingDirectory --value biobook-demo) == /var/lib/biobook-demo ]]
main_pid=$(systemctl show -p MainPID --value biobook)
[[ $main_pid =~ ^[1-9][0-9]*$ ]]
service_python=$(systemctl show -p ExecStart --value biobook-demo | sed -n 's/.*path=\([^ ;]*\).*/\1/p')
[[ $service_python =~ ^/[a-zA-Z0-9_./-]+/python[0-9.]*$ && -x $service_python ]]
[[ $(uname -m) == x86_64 ]]
"$service_python" -I -B -c 'import bs4,docx'
install -d -m 0755 /opt/biobook-demo-releases
install -d -m 0700 /var/backups/biobook-demo
available=$(df -Pk /opt/biobook-demo-releases | awk 'END {print $4}')
(( available > 1572864 ))
mkdir -m 0700 "$state"
echo "$main_pid" > "$state/main.pid"
mkdir -m 0755 "$release"
stage=$(dirname -- "$0")
bundle=$stage
if [[ -d $stage/fallback ]]; then bundle=$stage/fallback; fi
cp -a --no-preserve=ownership "$stage/web" "$bundle/python" "$bundle/runtime" "$release/"
wasi_python=$(find "$release/python" -mindepth 3 -maxdepth 3 -path '*/bin/python3.12' -print -quit)
[[ $wasi_python =~ ^/[a-zA-Z0-9_./+-]+$ && -x $wasi_python ]]
echo DEMO_RUNTIME_INSTALLED
chmod -R a+rX "$release"
test -f "$release/web/app.py"
test ! -e "$release/web/data"
# Only accept the runner's compiled module from this release.
install -d -m 0755 "$release/precompiled"
for binary in "$stage"/precompiled/*.cwasm; do
    [[ -f $binary && ! -L $binary ]]
    install -m 0644 "$binary" "$release/precompiled/"
done
(cd "$release" && sha256sum --quiet --check "$stage/manifest")
systemd-run --wait --collect --pipe -p DynamicUser=yes -p PrivateTmp=yes \
    -p ProtectSystem=strict -p ProtectHome=yes -p PrivateNetwork=yes \
    -p WorkingDirectory=/tmp -p MemoryMax=1536M -p CPUQuota=150% \
    -p RuntimeMaxSec=45 -p UMask=0077 \
    "$wasi_python" -I -B "$release/web/wasi_kernel.py" --warmup
echo DEMO_PRECOMPILE_OK
db=/var/lib/biobook-demo/data/db.sqlite
test -s "$db"
"$service_python" -I - "$db" "$state/demo.sqlite" <<'PY'
import sqlite3,sys
with sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True) as db, sqlite3.connect(sys.argv[2]) as copy:
    db.backup(copy)
    if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise SystemExit("Demo backup failed")
PY
echo DEMO_BACKUP_OK
if [[ -f $override ]]; then cp "$override" "$state/previous.conf"; fi
cat > "$state/next.conf" <<UNIT
[Service]
Environment=LABJOURNAL_WASI_PYTHON=$wasi_python RAYON_NUM_THREADS=2
TimeoutStartSec=180
MemoryMax=2G
CPUQuota=200%
ExecStartPre=$wasi_python -I -B $release/web/wasi_kernel.py --warmup
ExecStart=
ExecStart=$service_python -m uvicorn app:app --app-dir $release/web --host 127.0.0.1 --port 3017
UNIT
trap 'rc=$?; if ((rc)); then rollback; fi; exit "$rc"' EXIT
install -m 0644 "$state/next.conf" "$override"
systemctl daemon-reload
if ! systemctl restart biobook-demo; then
    systemctl show -p Result -p ExecMainStatus biobook-demo
    exit 1
fi
echo DEMO_WARMUP_PASSED
healthy
grep -Fq 'id="heroNav"' "$state/home"
grep -Fq 'Регистрация' "$state/home"
curl -fsS --max-time 10 "$url/static/project-board.js" | cmp - "$release/web/static/project-board.js"
[[ $(systemctl show -p MainPID --value biobook) == "$main_pid" ]]
curl -fsS --max-time 10 http://127.0.0.1:3001/ -o /dev/null
echo DEMO_ACTIVE_MAIN_PID_UNCHANGED
