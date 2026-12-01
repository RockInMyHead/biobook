(() => {
    'use strict';

    const site = document.querySelector('meta[name=biolab-site]').content;
    const token = document.querySelector('meta[name=biolab-bridge]').content;
    const opener = window.opener;
    if (!opener) return;

    const form = document.querySelector('form');
    const instructions = document.getElementById('instructions');
    const portSelect = form.elements.port;
    const submit = form.querySelector('[type=submit]');
    const refresh = document.getElementById('refresh-ports');
    const status = document.getElementById('status');
    let requestId;

    function show(message, error = false) {
        status.textContent = message;
        status.dataset.error = String(error);
    }

    async function listPorts() {
        refresh.disabled = submit.disabled = true;
        try {
            const response = await fetch('/ports');
            if (!response.ok) throw new Error('ports');
            const ports = await response.json();
            const previousPort = portSelect.value;
            portSelect.replaceChildren(new Option('Выберите порт принтера', ''));
            for (const { id, name } of ports) {
                portSelect.add(new Option(name && name !== id ? id + ' · ' + name : id, id));
            }
            if (ports.some(port => port.id === previousPort)) portSelect.value = previousPort;
            submit.disabled = ports.length === 0;
            show(ports.length ? '' : 'Порты не найдены. Проверьте подключение принтера и драйвер USB‑Serial.');
        } catch {
            show('Не удалось получить список Serial-портов.', true);
        } finally {
            refresh.disabled = false;
        }
    }

    function receiveLabel(protocol, dpi) {
        return new Promise((resolve, reject) => {
            const id = requestId;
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
            opener.postMessage({ type: 'biolab-bridge-request', id, protocol, dpi }, site);
        });
    }

    window.addEventListener('message', event => {
        const message = event.data;
        if (event.origin !== site || event.source !== opener || requestId
            || message?.type !== 'biolab-bridge-start' || typeof message.id !== 'string') return;
        requestId = message.id;
        instructions.textContent = 'Выберите порт термопринтера и параметры, указанные в его настройках.';
        form.hidden = false;
        listPorts();
    });

    refresh.addEventListener('click', listPorts);
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (submit.disabled) return;
        submit.disabled = refresh.disabled = true;
        const id = requestId;
        const settings = new FormData(form);
        try {
            show('Загружаем этикетку из BioLab…');
            const bytes = await receiveLabel(settings.get('protocol'), settings.get('dpi'));
            const query = new URLSearchParams({
                port: settings.get('port'), baud: settings.get('baud'), flow: settings.get('flow'),
            });
            show('Отправляем этикетку в порт…');
            const response = await fetch('/print?' + query, {
                method: 'POST',
                headers: { 'Content-Type': 'application/octet-stream', 'X-BioLab-Bridge': token },
                body: bytes,
            });
            if (!response.ok) {
                const { error } = await response.json();
                throw new Error(error);
            }
            show('Данные отправлены в порт. Проверьте этикетку на принтере.');
            opener.postMessage({ type: 'biolab-bridge-sent', id }, site);
        } catch (error) {
            const messages = {
                label: 'Не удалось получить этикетку. Вернитесь в BioLab и снова нажмите «Печать через Print Bridge».',
                port: 'Порт отключён. Подключите принтер и обновите список.',
                busy: 'Мост уже отправляет этикетку. Дождитесь окончания и повторите.',
                serial: 'Не удалось передать данные. Проверьте порт, скорость и управление потоком.',
            };
            show(messages[error.message] || 'Не удалось отправить этикетку. Проверьте, запущен ли Print Bridge.', true);
        } finally {
            submit.disabled = refresh.disabled = false;
        }
    });

    opener.postMessage({ type: 'biolab-bridge-ready' }, site);
})();
