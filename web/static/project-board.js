(() => {
    const board = document.getElementById('kanbanBoard');
    const columns = [...board.querySelectorAll('.kanban-col')];
    const mine = document.getElementById('onlyMyTasks');
    const feedback = document.getElementById('boardFeedback');
    const error = document.getElementById('boardError');
    const filterKey = JSON.stringify(['myTasks', BASE_PATH, USER, PROJECT_ID]);

    const query = document.getElementById('boardQuery');
    const category = document.getElementById('boardCategory');
    const version = document.getElementById('boardVersion');
    const urgent = document.getElementById('boardUrgent');
    for (const [select,field] of [[category,'category'],[version,'version']]) {
        const values = new Set([...board.querySelectorAll('.task-card')].map(card => card.dataset[field]).filter(Boolean));
        for (const v of [...values].sort()) select.add(new Option(v,v));
    }
    for (const el of [query, category, version, urgent]) el.addEventListener('input',updateBoard);
    function updateBoard() {
        for (const column of columns) {
            let count = 0;
            for (const card of column.querySelectorAll('.task-card')) {
                card.hidden = (mine.checked && card.dataset.assignee !== USER)
                    || (urgent.checked && card.dataset.priority !== 'Высокий')
                    || (category.value && card.dataset.category !== category.value)
                    || (version.value && card.dataset.version !== version.value)
                    || !card.textContent.toLowerCase().includes(query.value.trim().toLowerCase());
                if (!card.hidden) count++;
            }
            column.querySelector('.board-count').textContent = count;
        }
    }

    // Keep this project's filter through the task editor's page reload.
    try { mine.checked = sessionStorage.getItem(filterKey) === '1'; } catch {}
    mine.addEventListener('change', () => {
        try { sessionStorage.setItem(filterKey, mine.checked ? '1' : '0'); } catch {}
        updateBoard();
    });
    updateBoard();

    async function move(card, destination) {
        const source = card.closest('.kanban-col');
        if (!destination || source === destination || card.ariaBusy === 'true') return;
        const select = card.querySelector('select');
        const title = card.querySelector('.board-title');
        const status = destination.dataset.status;
        const taskId = card.dataset.taskId;
        const url = BASE_PATH + '/api/projects/' + encodeURIComponent(PROJECT_ID) + '/tasks/' + encodeURIComponent(taskId);
        error.hidden = true;
        card.ariaBusy = 'true';
        card.draggable = false;
        select.disabled = title.disabled = true;
        feedback.textContent = 'Сохраняем статус…';
        try {
            const response = await fetch(url, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ status }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok || !data.ok) {
                throw new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось сохранить статус.');
            }
            destination.querySelector('.board-cards').append(card);
            const gantt = GANTT_TASKS.find(t => t.id === taskId);
            if (gantt) gantt.status = status;
            updateBoard();
            feedback.textContent = 'Задача перенесена в колонку «' + destination.querySelector('h3').textContent + '».';
        } catch (e) {
            feedback.textContent = '';
            error.textContent = (e instanceof TypeError ? 'Нет связи с сервером.' : e.message) + ' Повторите попытку.';
            error.hidden = false;
        } finally {
            select.value = card.closest('.kanban-col').dataset.status;
            card.ariaBusy = 'false';
            card.draggable = true;
            select.disabled = title.disabled = false;
        }
    }

    board.addEventListener('click', event => {
        const target = event.target;
        if (target.closest('.board-add')) openTaskModal(target.closest('.kanban-col').dataset.status);
        if (target.closest('.board-title')) editTask(target.closest('.task-card').dataset.taskId);
    });
    board.addEventListener('change', async event => {
        const select = event.target;
        if (!select.matches('.board-move select')) return;
        const card = select.closest('.task-card');
        await move(card, columns.find(c => c.dataset.status === select.value));
        if (document.activeElement === document.body && !card.hidden) select.focus();
    });

    let dragged;
    function clearDrag() {
        dragged?.classList.remove('dragging');
        dragged = null;
        board.querySelector('.drop-target')?.classList.remove('drop-target');
    }
    board.addEventListener('dragstart', event => {
        const card = event.target.closest('.task-card');
        if (!card || !card.draggable) return;
        dragged = card;
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', card.dataset.taskId);
        card.classList.add('dragging');
    });
    board.addEventListener('dragend', clearDrag);
    for (const column of columns) {
        column.addEventListener('dragover', event => {
            if (!dragged || column.contains(dragged)) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = 'move';
            column.classList.add('drop-target');
        });
        column.addEventListener('dragleave', event => {
            if (!column.contains(event.relatedTarget)) column.classList.remove('drop-target');
        });
        column.addEventListener('drop', event => {
            if (!dragged) return;
            event.preventDefault();
            move(dragged, column);
            clearDrag();
        });
    }
})();
