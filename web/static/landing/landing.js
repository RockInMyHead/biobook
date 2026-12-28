(() => {
    const nav = document.getElementById('heroNav');
    const burger = document.getElementById('heroNavBurger');
    const menu = document.getElementById('heroNavPanel');
    const info = document.getElementById('siteInfo');

    function fitPage() {
        const width = document.documentElement.clientWidth;
        document.documentElement.style.setProperty('--layout-scale', Math.min(1, width / 1440));
        document.documentElement.style.setProperty('--paper-scale', Math.min(1, (width - 32) / 560));
    }
    fitPage();
    window.addEventListener('resize', fitPage);

    function setMenu(open) {
        menu.classList.toggle('open', open);
        burger.setAttribute('aria-expanded', String(open));
        burger.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
    }
    burger.addEventListener('click', () => {
        const open = !menu.classList.contains('open');
        setMenu(open);
        if (open) menu.querySelector('a').focus({ preventScroll: true });
    });
    document.addEventListener('click', event => {
        if (!nav.contains(event.target) || event.target.closest('a')) setMenu(false);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && menu.classList.contains('open')) {
            setMenu(false);
            burger.focus();
        }
    });
    document.addEventListener('focusin', event => {
        if (!nav.contains(event.target)) setMenu(false);
    });

    // Links from the pricing page and guides also open the corresponding panel.
    function openSection() {
        const section = document.getElementById(location.hash.slice(1));
        if (!section || section.parentElement !== info) {
            info.close();
            return;
        }
        info.querySelectorAll('section').forEach(item => item.hidden = item !== section);
        if (!info.open) info.showModal();
        info.scrollTop = 0;
    }
    info.addEventListener('close', () => {
        const section = document.getElementById(location.hash.slice(1));
        if (section && section.parentElement === info) {
            history.replaceState(null, '', location.pathname + location.search);
        }
    });
    window.addEventListener('hashchange', openSection);
    openSection();

    const drop = document.getElementById('photoDrop');
    const input = document.getElementById('journalPhoto');
    const hint = document.getElementById('photoHint');
    const originalHint = hint.textContent;
    const preview = document.getElementById('photoPreview');
    const image = preview.querySelector('img');
    const error = preview.querySelector('[role="alert"]');
    const storageKey = 'journalPhoto:' + document.body.dataset.base;

    for (const dialog of [info, preview]) {
        dialog.addEventListener('click', event => {
            if (event.target !== dialog) return;
            const rect = dialog.getBoundingClientRect();
            if (event.clientX < rect.left || event.clientX > rect.right ||
                event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
        });
    }

    async function showPhoto(file) {
        if (!file) return;
        hint.classList.remove('is-error');
        hint.textContent = originalHint;
        error.textContent = '';
        try {
            if (!file.type.startsWith('image/')) throw new Error();
            const bitmap = await createImageBitmap(file);
            const scale = Math.min(1, 2048 / Math.max(bitmap.width, bitmap.height));
            const canvas = document.createElement('canvas');
            canvas.width = Math.max(1, Math.round(bitmap.width * scale));
            canvas.height = Math.max(1, Math.round(bitmap.height * scale));
            const context = canvas.getContext('2d');
            context.fillStyle = 'white';
            context.fillRect(0, 0, canvas.width, canvas.height);
            context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
            bitmap.close();
            image.src = canvas.toDataURL('image/jpeg', .9);
            preview.showModal();
            window.dispatchEvent(new Event('lj:photo-preview'));
        } catch {
            hint.classList.add('is-error');
            hint.textContent = 'Не удалось открыть фото. Выберите изображение JPEG, PNG или WebP.';
        }
    }
    drop.addEventListener('click', event => {
        if (event.target !== input) input.click();
    });
    input.addEventListener('change', () => {
        showPhoto(input.files[0]);
        input.value = '';
    });
    drop.addEventListener('dragover', event => {
        event.preventDefault();
        drop.classList.add('dragging');
    });
    drop.addEventListener('dragleave', () => drop.classList.remove('dragging'));
    drop.addEventListener('drop', event => {
        event.preventDefault();
        drop.classList.remove('dragging');
        showPhoto(event.dataTransfer.files[0]);
    });
    preview.addEventListener('close', () => image.removeAttribute('src'));
    preview.querySelectorAll('a').forEach(link => link.addEventListener('click', event => {
        try {
            // Only carry a photo across sign-in after the user confirms the preview.
            sessionStorage.setItem(storageKey, JSON.stringify({ src: image.src, time: Date.now() }));
        } catch {
            event.preventDefault();
            error.textContent = 'Не удалось сохранить фото в этой вкладке. Добавьте его в журнал после входа.';
        }
    }));
})();
