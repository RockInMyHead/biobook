// Resume an explicitly selected photo in the same tab after sign-in.
// The regular experiment form and the editor's authenticated uploader own the writes.
(() => {
    const key = 'journalPhoto:' + document.currentScript.dataset.base;
    const preview = document.getElementById('pendingPhoto');
    const lifetime = 30 * 60 * 1000;
    let photo;
    try {
        photo = JSON.parse(sessionStorage.getItem(key));
        if (!photo) return;
        if (!photo.src.startsWith('data:image/jpeg;base64,') || Date.now() - photo.time > lifetime) {
            sessionStorage.removeItem(key);
            return;
        }
    } catch { return; }

    if (preview) {
        const form = preview.closest('form');
        const action = form.action;
        preview.querySelector('img').src = photo.src;
        preview.hidden = false;
        const clear = () => {
            if (preview.hidden) return;
            sessionStorage.removeItem(key);
            form.action = action;
            preview.hidden = true;
            preview.querySelector('img').removeAttribute('src');
            photo = null;
        };
        preview.closest('.modal').addEventListener('cancel', clear);
        preview.querySelector('button').addEventListener('click', clear);
        const expiry = setTimeout(clear, lifetime - (Date.now() - photo.time));
        form.addEventListener('submit', () => {
            if (preview.hidden) return;
            // The fragment survives the POST redirect, without going to the server.
            clearTimeout(expiry);
            photo.fragment = '#photo-' + crypto.getRandomValues(new Uint32Array(4)).join('-');
            sessionStorage.setItem(key, JSON.stringify(photo));
            form.action = action + photo.fragment;
        });
        window.addEventListener('pageshow', event => {
            if (event.persisted) clear();
        });
        openModal();
        return;
    }

    if (photo.fragment && location.hash === photo.fragment && getNoteEditor()?.isContentEditable) {
        history.replaceState(null, '', location.pathname + location.search);
        sessionStorage.removeItem(key);
        const bytes = Uint8Array.from(atob(photo.src.split(',')[1]), c => c.charCodeAt(0));
        const file = new File([bytes], 'journal.jpg', { type: 'image/jpeg' });
        uploadImage({ files: [file] });
    }
})();
