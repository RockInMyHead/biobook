#!/usr/bin/env bash
set -euo pipefail

assets=$(cd -- "$(dirname -- "$0")" && pwd)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

# Use the deployed interpreter so notebook/export dependencies match production.
entrypoint=$(systemctl show --property=ExecStart --value biobook | sed -n 's/.*path=\([^ ;]*\).*/\1/p')
case "$(basename -- "$entrypoint")" in
    python*) service_python="$entrypoint" ;;
    uvicorn) service_python=$(sed -n '1s/^#!//p' "$entrypoint") ;;
    *) echo "Cannot identify biobook's Python interpreter" >&2; exit 1 ;;
esac
[[ "$service_python" =~ ^/[a-zA-Z0-9_./-]+$ && -x "$service_python" ]]

install -d -m 0755 /etc/systemd/system/biobook-demo.service.d /etc/nginx/snippets
install -m 0644 "$assets/biobook-demo.service" /etc/systemd/system/biobook-demo.service
printf '[Service]\nExecStart=%s -m uvicorn app:app --app-dir /opt/bio-notebook/web --host 127.0.0.1 --port 3017\n' \
    "$service_python" > "$stage/exec.conf"
install -m 0644 "$stage/exec.conf" /etc/systemd/system/biobook-demo.service.d/exec.conf

# Load only the integrations used in the demo. SQLite owns a separate session secret.
umask 077
touch "$stage/demo.env"
if [[ -f /etc/biobook.env ]]; then
    awk '/^(AI_(API_KEY|API_URL|CHAT_MODEL|CODE_MODEL|HTTP_PROXY)|OCR_(API_KEY|API_URL|VISION_MODEL|VISION_MODELS)|PDF_EXPORT_(FONT|BOLD_FONT)|WHISPER_MODEL|EXPERIMENT_GRAPH_ENABLED|LAB_PLANNER_ENABLED)=/' \
        /etc/biobook.env > "$stage/demo.env"
fi
install -m 0600 "$stage/demo.env" /etc/biobook-demo.env

systemctl daemon-reload
systemctl restart biobook-demo
if ! code=$(curl -sS -I -o /dev/null -w '%{http_code}' --retry 8 --retry-connrefused \
    --retry-delay 2 --retry-max-time 30 --max-time 8 http://127.0.0.1:3017/demo/) || [[ "$code" != 200 ]]; then
    journalctl -u biobook-demo -n 40 --no-pager
    exit 1
fi
systemctl enable biobook-demo

# Insert a single include in the active canonical vhost.
nginx -T > "$stage/nginx.conf"
mapfile -t vhosts < <(awk '
    /^# configuration file / {
        file = $0
        sub(/^# configuration file /, "", file)
        sub(/:$/, "", file)
    }
    /^[[:space:]]*server_name[[:space:]]+labjournal\.tech;[[:space:]]*$/ { print file }
' "$stage/nginx.conf")
if [[ ${#vhosts[@]} != 1 || "${vhosts[0]}" != /etc/nginx/* ]]; then
    echo "Expected exactly one active vhost for labjournal.tech" >&2
    exit 1
fi
vhost=$(readlink -f -- "${vhosts[0]}")
snippet=/etc/nginx/snippets/labjournal-demo.conf
cp -p -- "$vhost" "$stage/vhost.before"
if [[ -f "$snippet" ]]; then
    cp -p -- "$snippet" "$stage/snippet.before"
fi
install -m 0644 "$assets/nginx-labjournal-demo.inc" "$snippet"
if ! grep -Fq "include $snippet;" "$vhost"; then
    awk -v snippet="$snippet" '
        { print }
        /^[[:space:]]*server_name[[:space:]]+labjournal\.tech;[[:space:]]*$/ {
            print "    include " snippet ";"
        }
    ' "$vhost" > "$stage/vhost.after"
    cat "$stage/vhost.after" > "$vhost"
fi
if ! nginx -t || ! systemctl reload nginx; then
    cat "$stage/vhost.before" > "$vhost"
    if [[ -f "$stage/snippet.before" ]]; then
        cp -p -- "$stage/snippet.before" "$snippet"
    else
        rm -f -- "$snippet"
    fi
    exit 1
fi
