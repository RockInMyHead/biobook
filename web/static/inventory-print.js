(() => {
    'use strict';

    const page = document.getElementById('label-page');
    const button = document.getElementById('label-usb');
    const status = document.getElementById('label-status');

    function message(text, error = false) {
        status.textContent = text;
        status.dataset.error = String(error);
    }

    async function labelBytes() {
        const url = new URL(page.dataset.labelUrl, location.href);
        url.searchParams.set('format', 'tspl');
        const response = await fetch(url, { cache: 'no-store' });
        if (!response.ok || !response.headers.get('Content-Type')?.startsWith('application/octet-stream')) {
            throw new Error('Не удалось подготовить этикетку. Проверьте подключение и повторите.');
        }
        return response.arrayBuffer();
    }

    async function sendLabel(device, bytes) {
        await device.open();
        try {
            if (!device.configuration) {
                await device.selectConfiguration(device.configurations[0].configurationValue);
            }
            const candidates = device.configuration.interfaces.flatMap(iface => iface.alternates
                .filter(alt => [7, 255].includes(alt.interfaceClass))
                .flatMap(alt => alt.endpoints.filter(endpoint => endpoint.direction === 'out' && endpoint.type === 'bulk')
                    .map(endpoint => ({ iface, alt, endpoint }))));
            const channel = candidates.find(({ alt }) => alt.interfaceClass === 7) || candidates[0];
            if (!channel) throw new Error('У выбранного устройства нет доступного USB-канала печати.');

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
    }

    button.addEventListener('click', async () => {
        if (!navigator.usb?.requestDevice) {
            message('Этот браузер не поддерживает прямое USB-подключение. Откройте карточку в Chrome или Edge.', true);
            return;
        }

        button.disabled = true;
        try {
            message('Выберите термопринтер в списке устройств.');
            const device = await navigator.usb.requestDevice({ filters: [] });
            const bytes = await labelBytes();
            message('Отправляем этикетку на USB-принтер…');
            await sendLabel(device, bytes);
            message('TSPL отправлен на USB-принтер. Проверьте этикетку.');
        } catch (error) {
            if (error.name === 'NotFoundError' || error.name === 'AbortError') {
                message('Принтер не выбран.');
            } else {
                message(error.message || 'Не удалось отправить этикетку.', true);
            }
        } finally {
            button.disabled = false;
        }
    });
})();
