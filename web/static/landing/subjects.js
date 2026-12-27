(() => {
    const section = document.querySelector('.subjects');
    if (!section) return;
    const list = section.querySelector('.subjects-list');
    const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
    const mobile = window.matchMedia('(max-width: 1023px)');

    function syncOrientation() {
        list.setAttribute('aria-orientation', mobile.matches ? 'horizontal' : 'vertical');
    }

    function showResult(study, result) {
        study.classList.toggle('is-result', result);
        study.querySelectorAll('[data-show]').forEach(button => {
            button.setAttribute('aria-pressed', (button.dataset.show === 'result') === result);
        });
    }

    function selectTab(tab) {
        if (tab.getAttribute('aria-selected') === 'true') return;
        for (const item of tabs) {
            const active = item === tab;
            const study = document.getElementById(item.getAttribute('aria-controls'));
            item.setAttribute('aria-selected', active);
            item.tabIndex = active ? 0 : -1;
            study.hidden = !active;
            if (active) showResult(study, false);
        }
        if (mobile.matches) {
            list.scrollLeft += tab.getBoundingClientRect().left - list.getBoundingClientRect().left
                + (tab.clientWidth - list.clientWidth) / 2;
        }
    }

    list.addEventListener('keydown', event => {
        const index = tabs.indexOf(event.target);
        if (index < 0) return;
        const prev = mobile.matches ? 'ArrowLeft' : 'ArrowUp';
        const next = mobile.matches ? 'ArrowRight' : 'ArrowDown';
        const position = { [prev]: index - 1, [next]: index + 1, Home: 0, End: tabs.length - 1 }[event.key];
        if (position === undefined) return;
        event.preventDefault();
        const tab = tabs[(position + tabs.length) % tabs.length];
        selectTab(tab);
        tab.focus({ preventScroll: true });
    });

    section.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (list.contains(button)) {
            selectTab(button);
            return;
        }
        const study = button.closest('.study');
        const result = button.hasAttribute('data-toggle')
            ? !study.classList.contains('is-result')
            : button.dataset.show === 'result';
        showResult(study, result);
    });

    syncOrientation();
    mobile.addEventListener('change', syncOrientation);
})();
