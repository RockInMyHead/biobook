(() => {
    'use strict';

    const site = document.querySelector('meta[name=biolab-site]').content;
    const token = document.querySelector('meta[name=biolab-bridge]').content;
    const opener = window.opener;
    if (!opener) return;

    const byId = id => document.getElementById(id);
    const status = byId('status');
    let task;

    function show(message, error = false) {
        status.textContent = message;
        status.dataset.error = String(error);
    }

    function getPreference(field) {
        try { return localStorage.getItem('lab-journal-bridge.' + field); }
        catch { return null; }
    }

    function savePreference(field, value) {
        try { localStorage.setItem('lab-journal-bridge.' + field, value); }
        catch { /* Local permissions may disable persistence. */ }
    }

    function tellSite(type, fields = {}) {
        opener.postMessage({ type, id: task?.id, ...fields }, site);
    }

    async function refreshList(mode) {
        const queue = mode === 'system';
        const form = byId(mode);
        const refresh = byId(queue ? 'refresh-printers' : 'refresh-ports');
        const submit = form.querySelector('[type=submit]');
        const select = form.elements[queue ? 'name' : 'port'];
        refresh.disabled = submit.disabled = true;
        try {
            const response = await fetch(queue ? '/printers' : '/ports');
            if (!response.ok) throw new Error('list');
            const records = await response.json();
            const choices = queue ? records.map(name => ({ id: name, name })) : records;
            const previous = select.value || getPreference(select.name);
            select.replaceChildren(new Option(queue ? 'Выберите принтер' : 'Выберите Serial-порт', ''));
            for (const { id, name } of choices) {
                select.add(new Option(name && name !== id ? id + ' · ' + name : id, id));
            }
            if (choices.some(choice => choice.id === previous)) select.value = previous;
            submit.disabled = choices.length === 0;
            if (queue) tellSite('biolab-bridge-printers', { printers: records });
            show(choices.length ? '' : queue ? 'Системные принтеры не найдены.' : 'Порты не найдены. Проверьте драйвер USB‑Serial.');
        } catch {
            show(queue ? 'Не удалось получить очереди печати. На macOS и Linux проверьте CUPS.' : 'Не удалось получить список Serial-портов.', true);
        } finally {
            refresh.disabled = false;
        }
    }

    function receiveLabel(protocol, dpi) {
        return new Promise((resolve, reject) => {
            const id = task.id;
            const timer = setTimeout(() => {
                window.removeEventListener('message', receive);
                reject(new Error('label'));
            }, 12000);
            function receive(event) {
                const message = event.data;
                if (event.origin !== site || event.source !== opener || message?.id !== id
                    || message.type !== 'biolab-bridge-label') return;
                clearTimeout(timer);
                window.removeEventListener('message', receive);
                if (message.bytes instanceof ArrayBuffer) resolve(message.bytes);
                else reject(new Error('label'));
            }
            window.addEventListener('message', receive);
            tellSite('biolab-bridge-request', { protocol, dpi });
        });
    }

    window.addEventListener('message', event => {
        const message = event.data;
        if (event.origin !== site || event.source !== opener || task
            || message?.type !== 'biolab-bridge-start' || typeof message.id !== 'string') return;
        const mode = ['serial', 'system', 'raw'].includes(message.mode) ? message.mode : 'serial';
        task = { ...message, mode, action: message.action || 'print' };
        const titles = { serial: 'Печать через Serial-порт', system: 'Системные принтеры', raw: 'Сетевой принтер RAW' };
        const hints = {
            serial: 'Выберите порт и параметры термопринтера.',
            system: 'Выберите очередь печати, добавленную в систему.',
            raw: 'Подтвердите действие для указанного принтера.',
        };
        byId('heading').textContent = titles[mode];
        byId('instructions').textContent = hints[mode];
        const form = byId(mode);
        form.hidden = false;
        if (mode === 'raw') {
            byId('raw-target').textContent = task.target.host + ':' + task.target.port;
            const actions = { check: 'Проверить подключение', text: 'Распечатать тестовый текст', test: 'Распечатать тестовую этикетку', print: 'Отправить этикетку на принтер' };
            form.querySelector('button').textContent = actions[task.action];
        } else {
            if (mode === 'serial') {
                for (const input of form.querySelectorAll('select:not([name=port])')) {
                    const value = getPreference(input.name);
                    if ([...input.options].some(option => option.value === value)) input.value = value;
                }
            }
            refreshList(mode);
        }
    });

    byId('refresh-ports').addEventListener('click', () => refreshList('serial'));
    byId('refresh-printers').addEventListener('click', () => refreshList('system'));

    async function submitJob(event) {
        event.preventDefault();
        const form = event.currentTarget;
        const submit = form.querySelector('[type=submit]');
        if (submit.disabled) return;
        const buttons = [...form.querySelectorAll('button')];
        buttons.forEach(button => { button.disabled = true; });
        const fields = Object.fromEntries(new FormData(form));
        const { mode, action, paper, target } = task;
        try {
            const endpoint = { serial: '/print', system: '/system', raw: '/raw' }[mode];
            const query = mode === 'serial' ? { port: fields.port, baud: fields.baud, flow: fields.flow }
                : mode === 'system' ? { name: fields.name, width: paper.width, height: paper.height }
                : { host: target.host, port: target.port, action };
            let bytes = new ArrayBuffer(0);
            if (mode !== 'raw' || action === 'print' || action === 'test') {
                show('Загружаем этикетку…');
                bytes = await receiveLabel(fields.protocol, fields.dpi || '203');
            }
            show(action === 'check' ? 'Проверяем подключение…' : 'Отправляем на принтер…');
            const response = await fetch(endpoint + '?' + new URLSearchParams(query), {
                method: 'POST',
                headers: { 'Content-Type': 'application/octet-stream', 'X-BioLab-Bridge': token },
                body: bytes,
            });
            if (!response.ok) throw new Error((await response.json()).error);
            for (const [field, value] of Object.entries(fields)) savePreference(field, value);
            show(action === 'check' ? 'Принтер доступен.' : mode === 'system' ? 'Этикетка отправлена в очередь.' : 'Данные отправлены. Проверьте принтер.');
            tellSite('biolab-bridge-sent');
        } catch (error) {
            const messages = {
                label: 'Этикетка недоступна. Вернитесь в Lab-Journal и повторите.',
                port: 'Порт отключён. Подключите принтер и обновите список.',
                busy: 'Мост занят другим заданием. Дождитесь окончания и повторите.',
                serial: 'Проверьте порт, скорость и управление потоком.',
                queues: 'Проверьте, что принтер доступен в системной очереди.',
                network: 'Принтер не ответил. Проверьте его IP, порт и подключение к сети.',
                settings: 'Проверьте параметры принтера. Для RAW используйте локальный IP-адрес.',
            };
            show(messages[error.message] || 'Не удалось отправить этикетку.', true);
        } finally {
            buttons.forEach(button => { button.disabled = false; });
        }
    }

    for (const form of document.forms) form.addEventListener('submit', submitJob);
    tellSite('biolab-bridge-ready', { version: 2 });
})();
