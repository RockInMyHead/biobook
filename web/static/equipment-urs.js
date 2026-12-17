(() => {
    const panel = document.querySelector('[data-equipment-alerts]');
    if (!panel) return;
    const endpoint = panel.dataset.equipmentAlerts;
    const root = endpoint.slice(0, -'/api/equipment/alerts'.length);
    panel.style.cssText = 'background:var(--glass-bg);border:1px solid #e69260;padding:1rem;border-radius:1rem;margin:0 0 1rem;overflow-wrap:anywhere;scroll-margin-top:6rem';
    let timer, busy = false, previous = '';
    function render(alerts) {
        const ids = alerts.map(a => a.id).join(',');
        if (previous === ids) return;
        previous = ids;
        panel.hidden = !alerts.length;
        panel.replaceChildren();
        for (const alert of alerts) {
            const row = document.createElement('div');
            const title = document.createElement('strong');
            title.textContent = 'Ошибка прибора · ' + alert.device + ' · ' + alert.created.slice(11, 19) + ' МСК';
            const body = document.createElement('p');
            body.textContent = alert.message;
            const link = document.createElement('a');
            link.href = root + '/inventory/equipment/' + encodeURIComponent(alert.equipment_id) + '#repair';
            link.textContent = 'Открыть ремонт';
            link.style.color = 'var(--text-accent)';
            const button = document.createElement('button');
            button.type = 'button';
            button.style.cssText = 'border:1px solid var(--glass-border);border-radius:1.5rem;padding:.4rem .8rem;margin:.5rem';
            button.textContent = 'Прочитано';
            button.onclick = async () => {
                button.disabled = true;
                try {
                    const reply = await fetch(endpoint + '/' + alert.id + '/ack', {method:'POST'});
                    if (!reply.ok) throw new Error();
                    await update();
                } catch {
                    button.disabled = false;
                    button.textContent = 'Повторить';
                }
            };
            row.append(title, body, link, button);
            panel.appendChild(row);
        }
    }
    async function update() {
        if (busy) return;
        clearTimeout(timer);
        if (document.hidden) return;
        busy = true;
        let poll = true;
        try {
            const reply = await fetch(endpoint, {cache:'no-store'});
            if (!reply.ok || reply.redirected) {
                poll = ![401, 403].includes(reply.status) && !reply.redirected;
                return;
            }
            const data = await reply.json();
            poll = data.live;
            render(data.alerts);
        } catch { /* Retry temporary connectivity errors. */ }
        finally {
            busy = false;
            if (poll) timer = setTimeout(update, 15000);
        }
    }
    document.addEventListener('visibilitychange', update);
    update();
})();
