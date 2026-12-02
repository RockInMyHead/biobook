const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../static/ai-chat-rich.js'), 'utf8');

function createRenderer(renderToString) {
    const window = { addEventListener() {} };
    vm.runInNewContext(source, { window, katex: { renderToString } });
    return window.LabAIChatRich.formatRich;
}

test('chat messages and interactive artifacts load mhchem after the matching KaTeX version', () => {
    const template = fs.readFileSync(path.join(__dirname, '../templates/ai_chat.html'), 'utf8');
    const coreThenChemistry = /katex@([\d.]+)\/dist\/katex\.min\.js[^\n]*\n[^\n]*katex@\1\/dist\/contrib\/mhchem\.min\.js/;
    assert.match(template, coreThenChemistry);
    assert.match(source, coreThenChemistry);
});

test('superscripts after spacing have an empty base and inline parentheses stay in the formula', () => {
    const seen = [];
    const render = createRenderer((tex, options) => {
        seen.push([tex, options.displayMode]);
        return '<span class="katex">rendered</span>';
    });
    render(String.raw`Inline \(x = (2\text{–}5)\,^\circ\mathrm{C}\).
$$y^2$$`);
    assert.deepEqual(seen, [
        ['y^2', true],
        [String.raw`x = (2\text{–}5)\,{}^\circ\mathrm{C}`, false],
    ]);
});

test('TeX in code is literal and rejected TeX falls back to escaped text', () => {
    const attempted = [];
    const render = createRenderer(tex => {
        attempted.push(tex);
        throw new Error('Invalid TeX');
    });
    const html = render('Example `$x$`\n\n```tex\n$$y$$\n```\n\nBroken $a<b$.');
    assert.deepEqual(attempted, ['a<b']);
    assert.match(html, /<code>\$x\$<\/code>/);
    assert.match(html, /<code>\$\$y\$\$<\/code>/);
    assert.match(html, /a&lt;b/);
});
