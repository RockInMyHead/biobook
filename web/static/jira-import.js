(() => {
    const dialog = document.getElementById('jiraDialog');
    const heading = document.getElementById('jiraHeading');
    const form = document.getElementById('jiraImportForm');
    const input = document.getElementById('jiraFile');
    const submit = form.querySelector('[type=submit]');
    const close = document.getElementById('jiraClose');
    const error = document.getElementById('jiraError');
    const report = document.getElementById('jiraReport');
    const filename = document.getElementById('jiraFilename');
    const prompt = filename.textContent;
    let refresh = false;

    function reset() {
        form.reset();
        form.hidden = false;
        report.hidden = error.hidden = true;
        heading.textContent = 'Импорт из Jira';
        filename.textContent = prompt;
        submit.disabled = true;
        dialog.scrollTop = 0;
    }

    document.getElementById('jiraOpen').addEventListener('click', () => {
        reset();
        dialog.showModal();
        input.focus();
    });
    document.getElementById('jiraRetry').addEventListener('click', () => {
        reset();
        input.focus();
    });
    dialog.querySelectorAll('[data-dismiss], #jiraClose').forEach(button => {
        button.addEventListener('click', () => dialog.close());
    });
    dialog.addEventListener('cancel', event => {
        if (input.disabled) event.preventDefault();
    });
    dialog.addEventListener('close', () => {
        if (refresh) location.reload();
    });

    input.addEventListener('change', () => {
        const file = input.files[0];
        filename.textContent = file?.name || prompt;
        error.hidden = true;
        if (file && (!/\.(csv|json)$/i.test(file.name) || file.size > 5 * 1024 * 1024 || !file.size)) {
            error.textContent = 'Выберите непустой файл CSV или JSON размером до 5 МБ.';
            error.hidden = false;
        }
        submit.disabled = !file || !error.hidden;
    });

    function showReport(data, json) {
        refresh ||= data.created + data.updated > 0;
        form.hidden = true;
        heading.textContent = 'Результат импорта';
        document.getElementById('jiraCreated').textContent = data.created;
        document.getElementById('jiraUpdated').textContent = data.updated;
        document.getElementById('jiraUnchanged').textContent = data.unchanged;
        document.getElementById('jiraFailed').textContent = data.errors.length;
        document.getElementById('jiraExternal').hidden = !data.external;
        document.getElementById('jiraMine').hidden = !document.getElementById('onlyMyTasks').checked;
        document.getElementById('jiraProblems').hidden = !data.errors.length;
        const rows = document.getElementById('jiraRows');
        rows.replaceChildren();
        for (const failure of data.errors) {
            const row = document.createElement('li');
            const title = document.createElement('strong');
            title.textContent = [(json ? 'Запись ' : 'Строка ') + failure.row, failure.key, failure.title]
                .filter(Boolean).join(' · ');
            row.append(title, failure.reason);
            rows.append(row);
        }
        report.hidden = false;
        rows.scrollTop = dialog.scrollTop = 0;
        heading.focus();
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (submit.disabled) return;
        const body = new FormData(form);
        error.hidden = true;
        input.disabled = submit.disabled = close.disabled = form.querySelector('[data-dismiss]').disabled = true;
        submit.textContent = 'Загрузка…';
        try {
            const response = await fetch(form.action, {method: 'POST', body});
            const data = await response.json().catch(() => null);
            if (!response.ok || !Array.isArray(data?.errors)) {
                error.textContent = typeof data?.detail === 'string' ? data.detail : 'Не удалось загрузить файл. Повторите попытку.';
                error.hidden = false;
                return;
            }
            showReport(data, /\.json$/i.test(input.files[0].name));
        } catch {
            error.textContent = 'Не удалось получить результат. Проверьте соединение и повторите импорт.';
            error.hidden = false;
        } finally {
            input.disabled = submit.disabled = close.disabled = form.querySelector('[data-dismiss]').disabled = false;
            submit.textContent = 'Импортировать';
        }
    });
})();
