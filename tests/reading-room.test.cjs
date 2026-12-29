const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const context = require('../static/chapter-context.js');
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const html = read('index.html');
const scripts = Array.from(html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi), ([, attrs, body]) => {
    const file = attrs.match(/src="(static\/[\w.-]+\.js)/);
    return file ? read(file[1]) : body;
}).join('\n');
const ids = Array.from(html.matchAll(/\bid="([\w-]+)"/g), match => match[1]);
const idSet = new Set(ids);

test('All static button actions have a target, a submit form or a registered listener', () => {
    const buttons = [...html.matchAll(/<button\b((?:[^">]|"[^"]*")*)>([\s\S]*?)<\/button>/g)];
    assert.ok(buttons.length >= 250);
    const methods = new Set(Array.from(scripts.matchAll(/(?:function\s+|(?:const|let|var)\s+|(?:global|window|root)\.)([\w$]+)/g), m => m[1]));
    const listeners = {
        ...Object.fromEntries(['editionStop','editionRetry','editionSubmit','editionClear','sharedToggle','sharedRefresh']
            .map(id => [id, new RegExp("\\$\\('"+id+"'\\)\\.onclick\\s*=")])),
        mobileNavServerStats: /mobileNavServerStats\.onclick = function/,
        btnDownloadAllZip: /btnDownloadAllZip\.addEventListener\('click'/,
        btnPlayerPlayPause: /btnPlayerPlayPause\.addEventListener\('click'/,
        btnPlayerRewind: /btnPlayerRewind\.addEventListener\('click'/,
        btnPlayerForward: /btnPlayerForward\.addEventListener\('click'/,
        wbServerResumeButton: /getElementById\('wbServerResumeButton'\)[\s\S]{0,100}switchButton\.onclick =/,
        btnAuthSignIn: /btnAuthSignIn\.addEventListener\('click'/,
        btnAuthRegister: /btnAuthRegister\.addEventListener\('click'/,
        eg2ModalActionBtn: /getElementById\("eg2ModalActionBtn"\)\.onclick =/,
    };
    for (const [tag, attrs, body] of buttons) {
        const action = attrs.match(/\bonclick="([^"]*)"/)?.[1];
        const id = attrs.match(/\bid="([^"]+)"/)?.[1];
        const caption = body.replace(/<span[^>]*material-symbols[^>]*>.*?<\/span>|<[^>]*>/gs, '').trim();
        assert.ok(caption || /(?:aria-label|title)="[^"]+"/.test(attrs), id || tag.slice(0,100));
        if (action) {
            new vm.Script('(function(event){' + action + '})');
            for (const [, method] of action.matchAll(/(?<![\w.])(\w+)\(/g)) {
                assert.ok(method === 'if' || methods.has(method), 'Missing handler for ' + action);
            }
            for (const [, target] of action.matchAll(/(?:openModal|closeModal|getElementById)\('([^']+)'/g)) {
                assert.ok(idSet.has(target), 'Missing target ' + target);
            }
        } else if (/type="submit"/.test(attrs)) {
            const before = html.slice(0, html.indexOf(tag));
            assert.ok(before.lastIndexOf('<form ') > before.lastIndexOf('</form>'));
            assert.match(before.slice(before.lastIndexOf('<form ')), /onsubmit="/);
        } else if (attrs.includes('data-shelf-language')) {
            assert.match(scripts, /querySelectorAll\('\[data-shelf-language\]'\)[\s\S]{0,320}addEventListener\('click'/);
        } else {
            assert.ok(listeners[id], 'Unbound ' + tag.slice(0,100));
            assert.match(scripts, listeners[id]);
        }
    }
});

test('Unique page IDs, labels, disclosure controls and keyboard-accessible reader state', () => {
    assert.equal(ids.length, idSet.size);
    for (const [, id] of html.matchAll(/(?:aria-controls|<label[^>]*\bfor)="([\w-]+)"/g)) {
        assert.ok(idSet.has(id), id);
    }
    assert.equal(html.match(/data-paper-theme="/g).length, 6);
    assert.equal(html.match(/data-paper-mode="/g).length, 3);
    assert.match(html, /id="tocDrawer" inert/);
    assert.match(scripts, /tocDrawer.inert = false/);
    assert.match(scripts, /tocDrawer.inert = true/);
    assert.ok(html.indexOf('id="wbStopReason"') < html.indexOf('id="wbChunkLog"'));
    assert.match(read('static/studio-ui.css'), /data-reader-lang="ka"\] \.book-drop-cap::first-letter\s*\{\s*float: none/);
});

test('Local phrase hints handle mixed usage, negation and chapter conflicts within budget', () => {
    const chapterBrief = {polysemes: Object.entries({
        bank:'ბანკი', light:'სინათლე', charge:'ბრალდება', sentence:'წინადადება', court:'სამეფო კარი'
    }).map(([lemma,ka])=>({lemma,ka}))};
    for (const [source, expected, forbidden] of require('./georgian-phrase-cases.json')) {
        const hints = context.buildChunkTargetedHints(source,'en','ka',{chapterBrief});
        assert.ok(hints.includes(expected), source + ' ' + hints);
        if (forbidden) assert.ok(!hints.includes(forbidden), source + ' ' + hints);
        assert.ok(hints.length <= 480);
    }
    const input = 'The tennis court was empty.';
    const hints = context.buildChunkTargetedHints(input,'en','ka',{chapterBrief,bookGlossary:[{en:'court',ka:'კორტი'}]});
    assert.match(hints, /court => კორტი/);
    assert.doesNotMatch(hints, /tennis court =/);
    assert.doesNotMatch(context.buildChunkTargetedHints(input,'en','fr'), /ჩოგბურთის/);
});
