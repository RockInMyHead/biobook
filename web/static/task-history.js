const taskHistory = (() => {
    const controls = document.getElementById('taskViews');
    const details = document.getElementById('taskForm');
    const panel = document.getElementById('taskHistory');
    const detailsBtn = document.getElementById('taskDetailsBtn');
    const historyBtn = document.getElementById('taskHistoryBtn');
    const message = document.getElementById('taskHistoryMessage');
    const list = document.getElementById('taskHistoryList');
    const formatter = new Intl.DateTimeFormat('ru-RU', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit', second: '2-digit', fractionalSecondDigits: 3,
    });
    let pending;

    function cancel() {
        pending?.abort();
        pending = null;
    }

    function showHistory(active) {
        cancel();
        panel.hidden = !active;
        details.hidden = active;
        detailsBtn.setAttribute('aria-pressed', String(!active));
        historyBtn.setAttribute('aria-pressed', String(active));
        panel.closest('.modal-content').scrollTop = 0;
    }

    function entry(event) {
        const row = document.createElement('li');
        const change = document.createElement('div');
        const from = document.createElement('span');
        const to = document.createElement('strong');
        const initial = {created: 'Создание', jira_api: 'Импорт из Jira', jira_file: 'Импорт файла Jira'};
        from.textContent = event.from_column || initial[event.source] || 'Начало истории';
        to.textContent = event.to_column;
        change.append(from, ' → ', to);

        const byline = document.createElement('p');
        const actor = document.createElement('span');
        actor.textContent = event.actor_name;
        if (event.actor === USER) actor.textContent += ' (вы)';
        else if (event.actor_name !== event.actor) actor.textContent += ' · @' + event.actor;
        actor.title = event.actor;
        const time = document.createElement('time');
        time.dateTime = event.changed_at;
        time.textContent = formatter.format(new Date(event.changed_at));
        byline.append(actor, ' · ', time);
        if (event.from_column && event.source !== 'board') {
            byline.append(event.source === 'repair' ? ' · Ремонт' : event.source === 'demo' ? ' · Пример' : event.source === 'jira_file' ? ' · Файл Jira' : ' · Jira API');
        }
        row.append(change, byline);
        return row;
    }

    detailsBtn.addEventListener('click', () => showHistory(false));
    historyBtn.addEventListener('click', async () => {
        showHistory(true);
        list.replaceChildren();
        message.textContent = 'Загружаем историю…';
        pending = new AbortController();
        const {signal} = pending;
        const url = BASE_PATH + '/api/projects/' + encodeURIComponent(PROJECT_ID)
            + '/tasks/' + encodeURIComponent(editingTaskId) + '/history';
        try {
            const response = await fetch(url, {signal});
            if (!response.ok) throw new Error();
            const {history} = await response.json();
            if (signal.aborted) return;
            message.textContent = history.length
                ? 'Сначала новые записи · Время на вашем устройстве'
                : 'Переходов пока нет. Здесь появятся изменения колонки.';
            for (const event of history) list.append(entry(event));
        } catch {
            if (!signal.aborted) message.textContent = 'Не удалось загрузить историю. Нажмите «История переходов» ещё раз.';
        }
    });
    function reset() {
        showHistory(false);
        controls.hidden = true;
        list.replaceChildren();
    }
    return {reset, cancel};
})();
