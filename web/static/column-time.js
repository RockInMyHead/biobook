(() => {
    const form = document.getElementById('columnReportForm');
    const result = document.getElementById('columnReportResult');
    const notice = document.getElementById('columnReportNotice');
    const start = document.getElementById('reportStart');
    const end = document.getElementById('reportEnd');
    const assignee = document.getElementById('reportAssignee');
    let pending;

    function clear(message) {
        pending?.abort();
        result.replaceChildren();
        notice.hidden = false;
        notice.textContent = message;
    }

    form.addEventListener('input', () => {
        clear('Нажмите «Показать», чтобы обновить отчёт.');
    });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (start.value > end.value) {
            clear('Дата начала не может быть позже даты окончания.');
            return;
        }
        const query = new URLSearchParams(new FormData(form));
        if (assignee.selectedOptions[0].hasAttribute('data-unassigned')) {
            query.delete('assignee');
            query.set('unassigned', 'true');
        }
        clear('Считаем время по задачам…');
        pending = new AbortController();
        const {signal} = pending;
        try {
            const response = await fetch(form.action + '?' + query, {cache: 'no-store', signal});
            if (!response.ok || response.redirected) throw new Error();
            const fragment = await response.text();
            if (signal.aborted) return;
            result.innerHTML = fragment;
            notice.hidden = true;
        } catch {
            if (!signal.aborted) notice.textContent = 'Не удалось получить отчёт. Повторите попытку.';
        }
    });
})();
