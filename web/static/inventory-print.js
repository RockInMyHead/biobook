(() => {
    'use strict';

    const page = document.getElementById('label-page');
    const code = document.getElementById('label-code');
    const print = document.getElementById('label-print');
    const share = document.getElementById('label-share');
    const shareResult = document.getElementById('share-result');
    const serialForm = document.getElementById('serial-form');
    const serialResult = document.getElementById('serial-result');
    const serialHelp = document.getElementById('serial-help');
    const copyLink = document.getElementById('copy-print-link');

    function result(element, message, error = false) {
        element.textContent = message;
        element.dataset.error = String(error);
    }

    async function labelFile(format, dpi = '203') {
        const url = new URL(page.dataset.labelUrl, window.location.href);
        url.searchParams.set('format', format);
        url.searchParams.set('dpi', dpi);
        const response = await fetch(url, { cache: 'no-store' });
        const expectedType = format === 'png' ? 'image/png' : 'application/octet-stream';
        if (!response.ok || !response.headers.get('Content-Type')?.startsWith(expectedType)) {
            throw new Error('label');
        }
        return response;
    }

    function enablePrint() { print.disabled = !code.naturalWidth; }
    code.addEventListener('load', enablePrint);
    enablePrint();
    print.addEventListener('click', () => window.print());

    if (typeof navigator.share === 'function' && typeof navigator.canShare === 'function') {
        // Prepare the file before the click so the native share sheet retains user activation.
        result(shareResult, 'Подготавливаем этикетку…');
        labelFile('png').then(async response => {
            const file = new File([await response.blob()], 'biolab-label.png', { type: 'image/png' });
            const data = { files: [file] };
            if (!navigator.canShare(data)) {
                result(shareResult, 'Этот браузер не передаёт файлы. Скачайте PNG и откройте его в приложении принтера.');
                return;
            }
            result(shareResult, '');
            share.disabled = false;
            share.addEventListener('click', async () => {
                share.disabled = true;
                try {
                    await navigator.share(data);
                    result(shareResult, 'Этикетка передана в меню телефона.');
                } catch (error) {
                    if (error.name !== 'AbortError') {
                        result(shareResult, 'Не удалось передать этикетку. Можно скачать PNG.', true);
                    }
                } finally {
                    share.disabled = false;
                }
            });
        }).catch(() => result(shareResult, 'Не удалось подготовить этикетку. Попробуйте обновить страницу.', true));
    } else {
        result(shareResult, 'Скачайте PNG и откройте его в приложении принтера.');
    }

    if (typeof navigator.serial?.requestPort === 'function' && window.isSecureContext) {
        serialHelp.hidden = true;
        serialForm.hidden = false;
        result(serialResult, '');
        serialForm.addEventListener('submit', async event => {
            event.preventDefault();
            const settings = new FormData(serialForm);
            const button = serialForm.querySelector('[type="submit"]');
            if (button.disabled) return;
            button.disabled = true;
            let port;
            let opened = false;
            let writer;
            let sent = false;
            let stage = 'selection';
            try {
                result(serialResult, 'Выберите Serial-порт термопринтера в окне браузера.');
                port = await navigator.serial.requestPort();
                stage = 'download';
                const response = await labelFile(settings.get('protocol'), settings.get('dpi'));
                const payload = new Uint8Array(await response.arrayBuffer());
                stage = 'open';
                await port.open({
                    baudRate: Number(settings.get('baud')),
                    flowControl: settings.get('flow'),
                });
                opened = true;
                stage = 'write';
                writer = port.writable.getWriter();
                result(serialResult, 'Отправляем этикетку в порт…');
                for (let offset = 0; offset < payload.length; offset += 1024) {
                    await writer.write(payload.subarray(offset, offset + 1024));
                }
                await writer.close();
                sent = true;
            } catch (error) {
                if (stage === 'selection' && (error.name === 'NotFoundError' || error.name === 'AbortError')) {
                    result(serialResult, 'Порт не выбран. Если его нет в списке, проверьте кабель и драйвер USB‑Serial.');
                } else if (stage === 'selection' && error.name === 'SecurityError') {
                    result(serialResult, 'Браузер заблокировал доступ к порту. Откройте страницу в отдельной вкладке Chrome и разрешите доступ к порту.', true);
                } else if (stage === 'open') {
                    result(serialResult, 'Не удалось открыть порт. Закройте другие программы, использующие его, и проверьте настройки подключения.', true);
                } else if (stage === 'download') {
                    result(serialResult, 'Не удалось загрузить этикетку. Обновите страницу и попробуйте снова.', true);
                } else {
                    result(serialResult, 'Передача прервалась. Проверьте подключение и этикетку перед повтором.', true);
                }
            } finally {
                if (writer) writer.releaseLock();
                if (opened) {
                    try {
                        await port.close();
                    } catch {
                        result(serialResult, 'Не удалось закрыть порт. Проверьте, напечаталась ли этикетка.', true);
                        sent = false;
                    }
                }
                if (sent) result(serialResult, 'Данные отправлены в порт. Проверьте этикетку на принтере.');
                button.disabled = false;
            }
        });
    } else if (typeof navigator.clipboard?.writeText === 'function') {
        copyLink.hidden = false;
        copyLink.addEventListener('click', async () => {
            try {
                await navigator.clipboard.writeText(window.location.origin + window.location.pathname);
                result(serialResult, 'Адрес скопирован. Вставьте его в Chrome.');
            } catch {
                result(serialResult, 'Скопируйте адрес из адресной строки и откройте его в Chrome.');
            }
        });
    }
})();
