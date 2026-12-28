// One cumulative counter per HTML response. Repeats and late requests are safe.
(() => {
    const { token, endpoint } = document.currentScript.dataset;
    if (!token || !endpoint) return;

    function hasConsent() {
        const consent = 'biobook-cookie-consent';
        const date = 'biobook-cookie-date';
        function valid(value, time) {
            const age = Date.now() - Number(time);
            return value === 'accepted' && age >= 0 && age < 365 * 86400000;
        }
        try {
            const value = localStorage.getItem(consent);
            if (value === 'accepted') return valid(value, localStorage.getItem(date));
        } catch {}
        try {
            const cookie = name => document.cookie.match(new RegExp('(?:^|; *)' + name + '=([^;]*)'))?.[1];
            return valid(cookie(consent), cookie(date));
        } catch {
            return false;
        }
    }

    function start() {
        window.dispatchEvent(new Event('lj:analytics-ready'));
        const interval = 10000;
        const idle = 30000;
        let active = 0;
        let since = null;
        let lastInput = 0;
        let timer;
        let suspended = false;
        let interacted = false;
        let photo = false;
        let previous;

        function goal(name) {
            try { window.bnGoal?.(name); } catch {}
        }

        function send() {
            const body = JSON.stringify({ token, active_ms: Math.floor(active), interacted, photo });
            if (body === previous) return;
            previous = body;
            fetch(endpoint, {
                method: 'POST', mode: 'same-origin', credentials: 'same-origin',
                keepalive: true, referrerPolicy: 'strict-origin',
                headers: { 'Content-Type': 'application/json' }, body,
            }).catch(() => {
                if (previous === body) previous = undefined;
            });
        }

        function sample(now) {
            if (since === null) return;
            // Do not count long gaps while the browser or device was asleep.
            const end = Math.min(now, lastInput + idle);
            active += Math.max(0, Math.min(end - since, interval + 2000));
            since = now;
        }

        function visible() {
            return !suspended && document.visibilityState === 'visible' && document.hasFocus();
        }

        function pause() {
            if (since === null) return;
            sample(performance.now());
            since = null;
            clearInterval(timer);
            send();
        }

        function resume() {
            if (!visible() || since !== null) return;
            since = lastInput = performance.now();
            send();
            timer = setInterval(() => {
                if (!visible()) return pause();
                sample(performance.now());
                send();
            }, interval);
        }

        function input(event) {
            if (!event.isTrusted || !visible()) return;
            resume();
            const now = performance.now();
            sample(now);
            lastInput = now;
            if (!interacted) {
                interacted = true;
                send();
                goal('bn_active_visit');
            }
        }

        // No key values, form data, URLs or photo contents are captured.
        for (const type of ['pointerdown', 'keydown', 'click', 'wheel', 'touchstart', 'drop']) {
            window.addEventListener(type, input, { capture: true, passive: true });
        }
        window.addEventListener('lj:photo-preview', () => {
            photo = true;
            sample(performance.now());
            send();
            goal('bn_photo_preview');
        }, { once: true });
        document.addEventListener('visibilitychange', () => visible() ? resume() : pause());
        window.addEventListener('blur', pause);
        window.addEventListener('focus', resume);
        window.addEventListener('pagehide', () => { suspended = true; pause(); });
        window.addEventListener('pageshow', () => { suspended = false; resume(); });
        resume();
    }

    if (hasConsent()) start();
    else window.addEventListener('lj:consent', start, { once: true });
})();
