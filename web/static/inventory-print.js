(() => {
    'use strict';

    const byId = id => document.getElementById(id);
    const page = byId('label-page');
    const settings = byId('printer-dialog');
    const templateDialog = byId('template-dialog');
    const templateSelect = byId('label-template');
    const preview = byId('label-preview');
    const serialForm = byId('serial-form');
    const rawForm = byId('label-raw');
    const serial = navigator.serial;
    const usb = navigator.usb;
    const names = { serial: 'Serial', usb: 'USB', raw: 'Wi‑Fi RAW', system: 'системный принтер', 'bridge-serial': 'Serial через Print Bridge' };
    let serialPort, usbDevice, shareData, pickedMethod = '', templates = [], deviceBusy = false;

    function readLocal(key, fallback) {
        try { return JSON.parse(localStorage.getItem('lab-journal-print.' + key)) ?? fallback; }
        catch { return fallback; }
    }

    function saveLocal(key, value) {
        try { localStorage.setItem('lab-journal-print.' + key, JSON.stringify(value)); }
        catch { /* Printing still works if browser storage is disabled. */ }
    }

    function message(text, error = false) {
        const status = byId(settings.open ? 'label-dialog-status' : 'label-status');
        status.textContent = text;
        status.dataset.error = String(error);
    }

    function size() {
        const { width, height } = templateSelect.selectedOptions[0].dataset;
        return { width: Number(width), height: Number(height) };
    }

    function labelUrl(format, options = {}) {
        const url = new URL(page.dataset.labelUrl, location.href);
        url.search = new URLSearchParams({ ...size(), ...options, format });
        return url.href;
    }

    async function labelBytes(format, options = {}) {
        const result = await fetch(labelUrl(format, options), { cache: 'no-store' });
        const contentType = format === 'png' ? 'image/png' : 'application/octet-stream';
        if (!result.ok || !result.headers.get('Content-Type')?.startsWith(contentType)) {
            throw new Error('Не удалось подготовить этикетку. Проверьте подключение и повторите.');
        }
        return result.arrayBuffer();
    }

    function selectMethod(method) {
        pickedMethod = method;
        saveLocal('method', method);
        byId('label-destination').textContent = names[method]
            ? 'Принтер: ' + names[method] : 'Выберите принтер в настройках или при печати.';
    }

    function addTemplate(template) {
        if (typeof template?.name !== 'string' || !template.name.trim() || template.name.length > 60
            || typeof template.id !== 'string' || !/^custom-[a-f0-9-]{36}$/.test(template.id)
            || !Number.isInteger(template.width) || template.width < 30 || template.width > 100
            || !Number.isInteger(template.height) || template.height < 20 || template.height > 100) return;
        if ([...templateSelect.options].some(option => option.value === template.id)) return;
        const choice = new Option(template.name + ' · ' + template.width + ' × ' + template.height + ' мм', template.id);
        choice.dataset.width = template.width;
        choice.dataset.height = template.height;
        templateSelect.add(choice);
        templates.push(template);
    }

    const savedTemplates = readLocal('templates', []);
    if (Array.isArray(savedTemplates)) savedTemplates.slice(0, 100).forEach(addTemplate);
    const lastTemplate = readLocal('template', '');
    if ([...templateSelect.options].some(option => option.value === lastTemplate)) templateSelect.value = lastTemplate;

    const sheet = document.createElement('div');
    sheet.id = 'label-print-sheet';
    const printable = new Image();
    printable.alt = preview.alt;
    sheet.append(printable);
    document.body.append(sheet);
    const pageStyle = document.createElement('style');
    document.head.append(pageStyle);

    function refreshTemplate() {
        const { width, height } = size();
        saveLocal('template', templateSelect.value);
        const png = labelUrl('png');
        if (preview.src !== png) preview.src = png;
        printable.src = png;
        preview.width = width * 6;
        preview.height = height * 6;
        pageStyle.textContent = '@media print { @page { size: ' + width + 'mm ' + height
            + 'mm; margin: 0; } #label-print-sheet { width: ' + width + 'mm; height: ' + height + 'mm; } }';
        byId('label-pdf').href = labelUrl('pdf', { download: 'true' });
        byId('label-png').href = labelUrl('png', { download: 'true' });
        const share = byId('label-share');
        shareData = null;
        share.hidden = true;
        if (typeof navigator.share !== 'function' || typeof navigator.canShare !== 'function') return;
        const current = templateSelect.value;
        labelBytes('png').then(bytes => {
            if (templateSelect.value !== current) return;
            const candidate = { files: [new File([bytes], 'lab-journal-label.png', { type: 'image/png' })] };
            if (navigator.canShare(candidate)) {
                shareData = candidate;
                share.hidden = false;
            }
        }).catch(() => { /* The PNG download remains available. */ });
    }

    templateSelect.addEventListener('change', refreshTemplate);
    byId('label-add-template').addEventListener('click', () => {
        byId('label-template-status').textContent = '';
        templateDialog.showModal();
    });
    byId('label-template-form').addEventListener('submit', event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const template = {
            id: 'custom-' + crypto.randomUUID(), name: fields.get('name').trim(),
            width: Number(fields.get('width')), height: Number(fields.get('height')),
        };
        const status = byId('label-template-status');
        status.dataset.error = 'true';
        if (!template.name) return void (status.textContent = 'Введите название шаблона.');
        if (templates.length >= 100) return void (status.textContent = 'Достигнут лимит в 100 шаблонов.');
        addTemplate(template);
        saveLocal('templates', templates);
        templateSelect.value = template.id;
        refreshTemplate();
        templateDialog.close();
    });
    byId('label-browser').addEventListener('click', async () => {
        try {
            if (!printable.complete || !printable.naturalWidth) await printable.decode();
            window.print();
        } catch { message('Не удалось загрузить этикетку для печати.', true); }
    });
    byId('label-copy').addEventListener('click', async () => {
        try {
            await navigator.clipboard.writeText(page.dataset.qrTarget);
            message('Ссылка QR скопирована.');
        } catch {
            window.prompt('Ссылка QR', page.dataset.qrTarget);
        }
    });
    byId('label-share').addEventListener('click', async () => {
        if (!shareData) return;
        try { await navigator.share(shareData); }
        catch (error) { if (error.name !== 'AbortError') message('Скачайте PNG и откройте его в приложении принтера.', true); }
    });

    async function deviceAction(action) {
        if (deviceBusy) return;
        deviceBusy = true;
        try { await action(); }
        catch (error) {
            if (error.name === 'AbortError' || error.name === 'NotFoundError') {
                message('Устройство не выбрано.');
            } else {
                message(error.message || 'Не удалось отправить этикетку.', true);
            }
        } finally { deviceBusy = false; }
    }

    async function printSerial(diagnostic, choose = false) {
        if (!serial?.requestPort) return sendViaBridge('serial', diagnostic ? 'test' : 'print');
        if (choose || !serialPort) {
            if (!choose) {
                const known = await serial.getPorts();
                if (known.length === 1) serialPort = known[0];
            }
            if (choose || !serialPort) serialPort = await serial.requestPort();
        }
        const port = serialPort;
        const fields = new FormData(serialForm);
        const options = Object.fromEntries(fields);
        saveLocal('serial', options);
        const bytes = new Uint8Array(await labelBytes(options.protocol, { dpi: options.dpi, diagnostic }));
        await port.open({ baudRate: Number(options.baud), flowControl: options.flow });
        let writer;
        try {
            writer = port.writable.getWriter();
            for (let offset = 0; offset < bytes.length; offset += 1024) await writer.write(bytes.subarray(offset, offset + 1024));
            await writer.close();
        } finally {
            if (writer) writer.releaseLock();
            await port.close();
        }
        selectMethod('serial');
        message('Данные отправлены в Serial-порт. Проверьте этикетку на принтере.');
    }

    async function printUsb(diagnostic, choose = false) {
        if (!usb?.requestDevice) {
            if (!settings.open) settings.showModal();
            message('Прямое USB-подключение доступно в Chrome и Edge. Можно использовать Print Bridge.', true);
            return;
        }
        if (choose || !usbDevice) {
            if (!choose) {
                const known = await usb.getDevices();
                if (known.length === 1) usbDevice = known[0];
            }
            if (choose || !usbDevice) usbDevice = await usb.requestDevice({ filters: [] });
        }
        const device = usbDevice;
        const bytes = await labelBytes('tspl', { diagnostic });
        await device.open();
        try {
            if (!device.configuration) await device.selectConfiguration(device.configurations[0].configurationValue);
            const candidates = device.configuration.interfaces.flatMap(iface => iface.alternates
                .filter(alt => [7, 255].includes(alt.interfaceClass))
                .flatMap(alt => alt.endpoints.filter(endpoint => endpoint.direction === 'out' && endpoint.type === 'bulk')
                    .map(endpoint => ({ iface, alt, endpoint }))));
            const channel = candidates.find(({ alt }) => alt.interfaceClass === 7) || candidates[0];
            if (!channel) throw new Error('У принтера нет доступного USB-канала печати. Для USB‑Serial выберите Serial.');
            const { iface, alt, endpoint } = channel;
            await device.claimInterface(iface.interfaceNumber);
            if (iface.alternate.alternateSetting !== alt.alternateSetting) {
                await device.selectAlternateInterface(iface.interfaceNumber, alt.alternateSetting);
            }
            const result = await device.transferOut(endpoint.endpointNumber, bytes);
            if (result.status !== 'ok' || result.bytesWritten !== bytes.byteLength) {
                throw new Error('USB-принтер не принял этикетку полностью.');
            }
        } finally {
            await device.close();
        }
        selectMethod('usb');
        message('TSPL отправлен на USB-принтер. Проверьте этикетку.');
        updateDiagnostics();
    }

    const bridgeMessages = {
        offline: 'Запустите Print Bridge и подключите его по коду из настроек.',
        busy: 'Мост выполняет другое задание. Дождитесь его окончания.',
        'relay-busy': 'Сервис подключения занят. Повторите чуть позже.',
        'job-missing': 'Задание недоступно. Проверьте принтер перед повтором.',
        'job-timeout': 'Мост не подтвердил печать. Проверьте принтер перед повтором.',
        settings: 'Проверьте параметры принтера. Для RAW требуется локальный IP-адрес.',
        port: 'Порт отключён. Проверьте кабель и обновите список Serial-портов.',
        serial: 'Мост не смог записать данные в Serial. Проверьте кабель, протокол и скорость.',
        queues: 'Не удалось отправить этикетку в очередь печати. Проверьте принтер.',
        network: 'Сетевой принтер не ответил. Проверьте его IP, порт и подключение к сети.',
        session: 'Войдите в Lab-Journal и снова откройте настройки печати.',
    };
    const bridgeStates = {
        unpaired: 'Print Bridge не подключён.',
        waiting: 'Ожидаем ввод кода в Print Bridge.',
        offline: 'Print Bridge не отвечает. Проверьте, открыто ли его окно.',
        online: 'Print Bridge подключён.',
        busy: 'Print Bridge выполняет задание.',
    };
    const serialSelect = byId('label-serial-port');
    const queueSelect = byId('label-system-printer');
    let bridgeBusy = false;
    let pairing = false;
    let pairingTimer;

    async function bridgeRequest(path, method = 'GET', body) {
        const response = await fetch(page.dataset.bridgeUrl + path, {
            method, cache: 'no-store', signal: AbortSignal.timeout?.(10000),
            headers: { 'Content-Type': 'application/json', 'X-Lab-Journal-Print': '1' },
            body: body === undefined ? undefined : JSON.stringify(body),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(response.status === 401 ? 'session' : data.detail);
        return data;
    }

    function showBridgeState(state) {
        byId('label-bridge-state').textContent = bridgeStates[state];
        byId('label-pair-start').hidden = state === 'online' || state === 'busy';
        byId('label-pair-stop').hidden = state === 'unpaired';
        if (state !== 'waiting') {
            byId('label-bridge-code').hidden = true;
            byId('label-pair-code').textContent = '';
        }
    }

    async function refreshBridgeState() {
        clearTimeout(pairingTimer);
        const { state } = await bridgeRequest('/status');
        showBridgeState(state);
        if (state === 'waiting' && settings.open) {
            pairingTimer = setTimeout(() => refreshBridgeState().catch(showBridgeError), 1500);
        }
        return state;
    }

    function showBridgeError(error) {
        message(bridgeMessages[error.message] || 'Не удалось связаться с Print Bridge. Проверьте подключение и повторите.', true);
    }

    function openPrinterSettings() {
        if (!settings.open) settings.showModal();
        updateDiagnostics();
        return refreshBridgeState();
    }

    async function onPair(method) {
        if (pairing) return;
        pairing = true;
        clearTimeout(pairingTimer);
        try {
            const response = await bridgeRequest('/pair', method);
            if (method === 'POST') {
                byId('label-pair-code').textContent = response.code;
                byId('label-bridge-code').hidden = false;
            }
            await refreshBridgeState();
        } catch (error) {
            showBridgeError(error);
        } finally {
            pairing = false;
        }
    }

    byId('label-pair-start').addEventListener('click', () => onPair('POST'));
    byId('label-pair-stop').addEventListener('click', () => onPair('DELETE'));
    byId('label-pair-copy').addEventListener('click', async () => {
        const code = byId('label-pair-code').textContent;
        if (!code) return;
        try {
            await navigator.clipboard.writeText(code);
            message('Код скопирован.');
        } catch {
            window.prompt('Код подключения Print Bridge', code);
        }
    });
    settings.addEventListener('close', () => clearTimeout(pairingTimer));

    function fillOptions(select, items, placeholder, saved) {
        const previous = select.value || saved;
        select.replaceChildren(new Option(placeholder, ''));
        for (const { id, name } of items) {
            select.add(new Option(name && name !== id ? id + ' · ' + name : id, id));
        }
        if (items.some(item => item.id === previous)) select.value = previous;
    }

    function showPrinters({ ports, printers, queues_unavailable: unavailable }) {
        fillOptions(serialSelect, ports, 'Выберите порт принтера', readLocal('bridge-port', ''));
        byId('label-serial-device').hidden = false;
        byId('label-serial-hint').textContent = ports.length
            ? 'Выберите порт термопринтера и параметры из его настроек.'
            : 'Serial-порт принтера не найден. Проверьте питание, кабель с передачей данных и драйвер USB‑Serial. Если принтер есть в системе, выберите системную очередь.';
        fillOptions(queueSelect, printers.map(name => ({ id: name, name })), 'Выберите очередь', readLocal('bridge-queue', ''));
        byId('label-system-device').hidden = !printers.length;
        byId('label-printers').textContent = unavailable
            ? 'Список очередей недоступен. На macOS и Linux проверьте, запущена ли служба CUPS.'
            : printers.length ? 'Выберите очередь, настроенную для термопринтера.'
            : 'Системные принтеры не найдены.';
    }

    async function bridgeJob(mode, action = 'print', target = {}) {
        const { id } = await bridgeRequest('/job', 'POST', {
            mode, action, kind: page.dataset.kind, item_id: page.dataset.itemId, ...size(), ...target,
        });
        const deadline = Date.now() + 480000;
        let elapsed = 0;
        while (Date.now() < deadline) {
            const interval = elapsed < 15000 ? 600 : 2500;
            await new Promise(resolve => setTimeout(resolve, interval));
            elapsed += interval;
            const { result } = await bridgeRequest('/job/' + id);
            if (result) {
                if (!result.ok) throw new Error(result.error);
                return result;
            }
            if (elapsed === 15000) message('Ожидаем ответ Print Bridge. Проверьте, что принтер включён.');
        }
        throw new Error('job-timeout');
    }

    async function sendViaBridge(mode, action = 'print', target = {}) {
        if (bridgeBusy) return;
        bridgeBusy = true;
        try {
            const { state } = await bridgeRequest('/status');
            if (state !== 'online') {
                if (state === 'busy') throw new Error('busy');
                if (!settings.open) settings.showModal();
                showBridgeState(state);
                byId('label-bridge').scrollIntoView({ block: 'nearest' });
                throw new Error('offline');
            }
            if (mode === 'discover' || (mode === 'serial' && !serialSelect.value)
                || (mode === 'system' && !queueSelect.value)) {
                if (!settings.open) settings.showModal();
                message('Запрашиваем список принтеров у Print Bridge…');
                showPrinters(await bridgeJob('discover'));
                if (mode === 'discover') return message('Список принтеров обновлён.');
                const select = mode === 'serial' ? serialSelect : queueSelect;
                if (!select.value) {
                    if (mode === 'serial') byId('label-serial-device').scrollIntoView({ block: 'nearest' });
                    select.focus();
                    return message(mode === 'serial' && select.options.length === 1
                        ? 'Термопринтер не найден среди Serial-портов.'
                        : 'Выберите принтер в списке.');
                }
            }
            if (mode === 'serial') {
                const options = Object.fromEntries(new FormData(serialForm));
                target = { ...options, baud: Number(options.baud), dpi: Number(options.dpi), serial_port: serialSelect.value };
            } else if (mode === 'system') {
                target = { queue: queueSelect.value };
            } else {
                target = { ...target, port: Number(target.port) };
            }
            message(action === 'check' ? 'Проверяем подключение к сетевому принтеру…' : 'Передаём этикетку в Print Bridge…');
            await bridgeJob(mode, action, target);
            if (mode === 'raw') {
                saveLocal('raw', target);
                selectMethod('raw');
            } else if (mode === 'system') {
                saveLocal('bridge-queue', target.queue);
                selectMethod('system');
            } else {
                saveLocal('bridge-port', target.serial_port);
                saveLocal('serial', Object.fromEntries(new FormData(serialForm)));
                selectMethod('bridge-serial');
            }
            const success = {
                system: 'Этикетка отправлена в системную очередь.',
                serial: 'Данные переданы в Serial-порт. Проверьте этикетку на принтере.',
                raw: action === 'check' ? 'Сетевой принтер доступен.' : 'Данные отправлены на сетевой принтер.',
            };
            message(success[mode]);
        } catch (error) {
            showBridgeError(error);
        } finally {
            bridgeBusy = false;
        }
    }

    async function updateDiagnostics(expand = false) {
        const [ports, devices] = await Promise.allSettled([serial?.getPorts?.(), usb?.getDevices?.()]);
        const usbNames = (devices.value || []).map(device => device.productName || 'USB-устройство');
        byId('label-usb-devices').textContent = usbNames.join(', ') || 'Нет USB-устройств, разрешённых в браузере.';
        const panel = byId('label-diag-result');
        if (expand) panel.hidden = !panel.hidden;
        panel.replaceChildren();
        const diagnostics = {
            'Web Serial': serial ? 'Доступен. Разрешённых портов: ' + (ports.value?.length || 0) : 'Доступ через Print Bridge',
            WebUSB: usb ? 'Доступен. Разрешённых устройств: ' + usbNames.length : 'Доступ через системную очередь Print Bridge',
            'Защищённая страница': window.isSecureContext ? 'Да' : 'Нет',
        };
        for (const [label, value] of Object.entries(diagnostics)) {
            const term = document.createElement('dt');
            const detail = document.createElement('dd');
            term.textContent = label;
            detail.textContent = value;
            panel.append(term, detail);
        }
    }

    const savedSerial = readLocal('serial', {});
    for (const input of serialForm.querySelectorAll('select')) {
        if ([...input.options].some(option => option.value === savedSerial?.[input.name])) input.value = savedSerial[input.name];
    }
    const lastNetwork = readLocal('raw', {});
    rawForm.elements.host.value = lastNetwork?.host || '';
    rawForm.elements.port.value = lastNetwork?.port || '9100';
    byId('serial-connect').hidden = !serial?.requestPort;
    if (!usb?.requestDevice) {
        byId('label-usb-connect').disabled = true;
        byId('label-usb-info').textContent = 'Для прямого USB-подключения откройте Chrome или Edge. В Safari используйте Print Bridge.';
    }
    byId('label-settings').addEventListener('click', () => openPrinterSettings().catch(showBridgeError));
    byId('label-diagnostics').addEventListener('click', () => updateDiagnostics(true));
    byId('serial-connect').addEventListener('click', () => deviceAction(() => printSerial(true, true)));
    byId('bridge-print').addEventListener('click', () => sendViaBridge('serial'));
    byId('label-refresh-ports').addEventListener('click', () => sendViaBridge('discover'));
    byId('label-scan').addEventListener('click', () => sendViaBridge('discover'));
    byId('label-system-print').addEventListener('click', () => sendViaBridge('system'));
    byId('label-usb-connect').addEventListener('click', () => deviceAction(() => printUsb(true, true)));
    byId('label-usb').addEventListener('click', () => deviceAction(() => printUsb(false, true)));
    rawForm.addEventListener('submit', event => {
        event.preventDefault();
        const target = { host: rawForm.elements.host.value.trim(), port: rawForm.elements.port.value };
        sendViaBridge('raw', event.submitter?.value || 'check', target);
    });
    byId('label-print').addEventListener('click', () => {
        if (pickedMethod === 'raw') return sendViaBridge('raw', 'print', readLocal('raw', {}));
        if (pickedMethod === 'bridge-serial') return sendViaBridge('serial');
        if (pickedMethod === 'usb') return deviceAction(() => printUsb(false, !usbDevice));
        if (pickedMethod === 'serial') return deviceAction(() => printSerial(false, !serialPort));
        if (pickedMethod === 'system') return sendViaBridge('system');
        openPrinterSettings().catch(showBridgeError);
        message('Выберите способ подключения принтера.');
    });
    const savedMethod = readLocal('method', '');
    selectMethod(Object.hasOwn(names, savedMethod) ? savedMethod : '');
    refreshTemplate();
})();
