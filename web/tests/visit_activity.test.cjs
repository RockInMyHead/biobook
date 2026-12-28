const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('../static/visit-activity.js'), 'utf8');
const endpoint = '/bio-notebook/api/visits/activity';
const token = '0123456789abcdef0123456789abcdef';

function page({ consent = true, cookie = '', hidden = false, analytics = true } = {}) {
    const now = Date.now();
    let time = 0;
    let focused = true;
    const sent = [];
    const goals = [];
    const timers = new Set();
    const events = new Map();
    const document = Object.assign(new EventTarget(), {
        cookie,
        hasFocus: () => focused,
        visibilityState: hidden ? 'hidden' : 'visible',
        currentScript: { dataset: { token, endpoint } },
    });
    const window = {
        dispatchEvent: event => fire(event.type),
        bnGoal: analytics ? name => goals.push(name) : undefined,
        addEventListener(type, fn, options) {
            const handlers = events.get(type) || new Set();
            handlers.add({ fn, once: options?.once });
            events.set(type, handlers);
        },
    };
    function fire(type, trusted = true) {
        for (const event of [...(events.get(type) || [])]) {
            if (event.once) events.get(type).delete(event);
            event.fn({ isTrusted: trusted, type });
        }
    }
    vm.runInNewContext(source, {
        window, document, Event,
        performance: { now: () => time },
        localStorage: {
            getItem(name) {
                if (!consent) throw new Error('storage unavailable');
                return name === 'biobook-cookie-consent' ? 'accepted' : String(now);
            },
        },
        setInterval(callback, delay) {
            assert.equal(delay, 10000);
            timers.add(callback);
            return callback;
        },
        clearInterval: callback => timers.delete(callback),
        async fetch(url, options) {
            sent.push({ url, options, ...JSON.parse(options.body) });
        },
    });
    return {
        sent, goals, fire, timers, last: () => sent.at(-1),
        advance(ms) { time += ms; },
        pulse(ms = 10000) {
            time += ms;
            timers.forEach(fn => fn());
        },
        focus(value) {
            focused = value;
            fire(value ? 'focus' : 'blur');
        },
        show(value) {
            document.visibilityState = value ? 'visible' : 'hidden';
            document.dispatchEvent(new Event('visibilitychange'));
        },
    };
}

test('no measurement until consent, then send only anonymous counters to the same origin', () => {
    const p = page({ consent: false });
    p.fire('click');
    p.fire('lj:photo-preview');
    p.pulse();
    assert.equal(p.sent.length, 0);
    assert.equal(p.goals.length, 0);
    p.fire('lj:consent');
    p.fire('lj:consent');
    assert.equal(p.sent.length, 1);
    assert.equal(p.last().url, endpoint);
    const opts = p.last().options;
    assert.deepEqual(JSON.parse(opts.body), { token, active_ms: 0, interacted: false, photo: false });
    assert.equal(opts.method, 'POST');
    assert.equal(opts.mode, 'same-origin');
    assert.equal(opts.keepalive, true);
    assert.equal(opts.referrerPolicy, 'strict-origin');
    assert.equal(opts.headers['Content-Type'], 'application/json');
});

test('valid cookie fallback works on pages without a banner, expired consent does not', () => {
    function withCookie(timestamp) {
        const cookie = 'other=1; biobook-cookie-consent=accepted; biobook-cookie-date=' + timestamp;
        return page({ consent: false, cookie });
    }
    assert.equal(withCookie(Date.now()).sent.length, 1);
    assert.equal(withCookie(Date.now() - 366 * 86400000).sent.length, 0);
    assert.equal(withCookie(Date.now() + 86400000).sent.length, 0);
});

test('single page reading is measured up to inactivity, real input restarts the counter', () => {
    const p = page();
    p.pulse();
    p.pulse();
    p.pulse();
    p.pulse();
    assert.deepEqual(p.sent.map(x => x.active_ms), [0, 10000, 20000, 30000]);
    p.fire('click', false);
    p.pulse();
    assert.equal(p.last().active_ms, 30000);
    assert.equal(p.last().interacted, false);
    p.fire('wheel');
    assert.equal(p.last().interacted, true);
    p.pulse();
    p.advance(1234);
    p.fire('keydown');
    p.fire('pagehide');
    assert.equal(p.last().active_ms, 41234);
    assert.deepEqual(p.goals, ['bn_active_visit']);
});

test('hidden and unfocused time, long sleep and BFCache do not inflate elapsed time', () => {
    const p = page({ hidden: true });
    p.pulse();
    assert.equal(p.sent.length, 0);
    p.show(true);
    p.advance(1203);
    p.focus(false);
    assert.equal(p.last().active_ms, 1203);
    p.show(false);
    p.fire('click');
    p.pulse(60000);
    p.show(true);
    p.pulse();
    assert.equal(p.last().interacted, false);
    p.focus(true);
    p.fire('pageshow');
    assert.equal(p.timers.size, 1);
    p.advance(123);
    p.fire('pagehide');
    p.pulse(60000);
    assert.equal(p.last().active_ms, 1326);
    p.fire('pageshow');
    p.pulse();
    assert.equal(p.last().active_ms, 11326);
    p.pulse(3600000);
    assert.ok(p.last().active_ms <= 23326);
});

test('photo preview and trusted input send immediately, once, without relying on Metrika', () => {
    for (const analytics of [true, false]) {
        const p = page({ analytics });
        p.fire('pointerdown');
        p.fire('click');
        assert.equal(p.last().interacted, true);
        assert.equal(p.last().active_ms, 0);
        p.fire('lj:photo-preview');
        p.fire('lj:photo-preview');
        assert.equal(p.last().photo, true);
        assert.equal(p.sent.length, 3);
        assert.deepEqual(p.goals, analytics ? ['bn_active_visit', 'bn_photo_preview'] : []);
        p.pulse();
        assert.equal(p.last().photo, true);
    }
});
