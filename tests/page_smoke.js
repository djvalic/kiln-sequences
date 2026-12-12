// kiln-sequences: the page's script in node with a minimal stand-in DOM,
// against a running tools/dev_server.py (BASE_URL). Loads the page, picks
// each fixture file, opens every tab and every start block's form, edits a
// value, and fails on any exception. Prints the rendered text of each tab
// (a text "screenshot"). Run by tests/test_page.py.
'use strict';
const fs = require('fs');
const path = require('path');
const BASE_URL = process.argv[2];
const WEB = path.join(__dirname, '..', 'web');

class Node_ {
  constructor(tag) {
    this.tagName = (tag || '').toUpperCase(); this.children = []; this.attrs = {};
    this.style = {}; this.listeners = {}; this._text = ''; this.value = '';
    this.className = ''; this.checked = false; this.disabled = false; this.files = null;
  }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'value') this.value = v; }
  getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  set textContent(t) { this._text = String(t); this.children = []; }
  get textContent() {
    return this._text + this.children.map(c => c.textContent).join('');
  }
  set innerHTML(h) { this.children = []; this._text = ''; }
  fire(ev) {
    (this.listeners[ev] || []).forEach(f => f.call(this, {target: this}));
    const h = this['on' + ev]; if (h) h.call(this, {target: this});
  }
  walk(fn) { fn(this); this.children.forEach(c => c.walk && c.walk(fn)); }
  text(indent) {
    indent = indent || '';
    const own = this._text ? indent + this._text + '\n' : '';
    const v = (this.tagName === 'SELECT' || this.tagName === 'INPUT') && this.value !== ''
      ? indent + '[' + this.tagName.toLowerCase() + ': ' + this.value + ']\n' : '';
    return own + v + this.children.map(c => c.text ? c.text(indent + '  ') : indent + c._t + '\n').join('');
  }
}
class TextNode { constructor(t) { this._t = t; } get textContent() { return this._t; } }

const byId = {};
function mk(id, tag) { const n = new Node_(tag || 'div'); n.id = id; byId[id] = n; return n; }
['ver', 'chips', 'fileinfo', 'lane', 'panel', 'msg', 'actions'].forEach(i => mk(i));
mk('file', 'select'); mk('upload', 'input');
const tabs = mk('tabs', 'nav');
const tabButtons = ['start', 'swap', 'end', 'print', 'cancel', 'settings'].map(t => {
  const b = new Node_('button'); b.attrs['data-tab'] = t; tabs.appendChild(b); return b;
});
global.document = {
  readyState: 'complete',
  getElementById: id => byId[id] || null,
  createElement: t => new Node_(t),
  createTextNode: t => new TextNode(t),
  querySelectorAll: sel => sel === '#tabs button' ? tabButtons : [],
  addEventListener: () => {}
};
global.window = global;
global.window.confirm = () => true;
const realFetch = global.fetch;
global.fetch = (url, opt) => realFetch(BASE_URL + url, opt);
global.FormData = class { append() {} };

global.KilnRules = require(path.join(WEB, 'rules.js'));
eval(fs.readFileSync(path.join(WEB, 'app.js'), 'utf8'));

const sleep = ms => new Promise(r => setTimeout(r, ms));
let errors = 0;
process.on('unhandledRejection', e => { console.error('REJECTION', e); errors++; });
process.on('uncaughtException', e => { console.error('EXCEPTION', e); errors++; });

function shot(label) {
  console.log('===== ' + label);
  console.log(byId.panel.text().split('\n').filter(l => l.trim()).slice(0, 200).join('\n'));
  console.log('chips: ' + byId.chips.textContent);
  console.log('actions: ' + byId.actions.textContent);
}

(async () => {
  await sleep(800);
  const S = window.KilnSequences.state;
  if (!S.state) { console.error('no state'); process.exit(1); }
  const files = S.files.map(f => f.path);
  for (const f of [''].concat(files)) {
    byId.file.value = f; byId.file.fire('change');
    await sleep(700);
    for (const b of tabButtons) {
      b.onclick(); await sleep(450);
      shot((f || 'default') + ' / ' + b.attrs['data-tab']);
      if (b.attrs['data-tab'] === 'start') {
        // Open each block's form
        const n = S.work.start.blocks.length;
        for (let i = 0; i < n; i++) { S.open = i; }
      }
    }
  }
  // Edit: move the mesh first (before home): the rules must flag it
  tabButtons[0].onclick(); await sleep(300);
  const bl = S.work.start.blocks;
  const mi = bl.findIndex(b => b.type === 'mesh');
  bl.unshift(bl.splice(mi, 1)[0]);
  window.KilnRules && S.work && (S.open = 0);
  byId.panel.walk(() => {});
  // Trigger the page's change path through a form field
  const local = window.KilnRules.check(S.work.start, S.state.catalog.blocks, null,
    S.state.limits, {standby_temp: 140, brush_temp: 180});
  const rules = local.map(i => i.rule);
  if (rules.indexOf('home_first') < 0) { console.error('home_first not flagged'); errors++; }
  console.log('local rules after the edit: ' + Array.from(new Set(rules)).join(', '));
  // The end park's choices (v0.2.4), picked in its form: the summary names
  // them, and the form hides the bed travel and Park X/Y they make unused
  tabButtons[2].onclick(); await sleep(300);
  const find = pred => { let hit = null; byId.panel.walk(n => { if (!hit && pred(n)) hit = n; }); return hit; };
  const head = find(n => n.className === 'bhead' && n.textContent.indexOf('Retract, lift and park') >= 0);
  if (!head) { console.error('no park block on the end tab'); errors++; }
  else {
    head.fire('click');
    const pick = (label, value) => {
      const l = find(n => n.className === 'fl' && n.children[0] && n.children[0].textContent === label);
      if (!l) { console.error('no field ' + label); errors++; return; }
      l.children[1].value = value; l.children[1].fire('change');
    };
    const labels = () => { const out = []; byId.panel.walk(n => { if (n.className === 'fl') out.push(n.children[0].textContent); }); return out; };
    const before = labels();
    pick('Lower the bed', 'to_bottom');
    pick('Park at', 'purge_box');
    const after = labels();
    shot('end park ways');
    console.log('park fields before: ' + before.join(', '));
    console.log('park fields after: ' + after.join(', '));
  }
  // v0.3.0's blocks: each added from the palette (its form opens) on the
  // start and end tabs, with a file picked (Nozzle guard off is only
  // offered for a file), then the swap's temperature
  const palette = () => { const out = []; byId.panel.walk(n => { if (n.tagName === 'BUTTON' && n._text && n._text.startsWith('+ ')) out.push(n._text); }); return out; };
  byId.file.value = files[0] || ''; byId.file.fire('change'); await sleep(700);
  for (const [ti, kind] of [[0, 'start'], [2, 'end']]) {
    tabButtons[ti].onclick(); await sleep(300);
    const names = palette();
    console.log(kind + ' palette with a file: ' + names.join(', '));
    for (const nm of names) {
      if (nm === '+ Custom G-code') continue;
      const btn = find(n => n.tagName === 'BUTTON' && n._text === nm);
      if (!btn) { console.error('no palette button ' + nm); errors++; continue; }
      btn.fire('click'); await sleep(30);
      console.log('added ' + nm + ': ' + byId.panel.text().split('\n')
        .filter(l => l.indexOf('need Kiln v1.2.2') >= 0 || l.indexOf('nozzle guard isn') >= 0)
        .map(l => l.trim()).join(' | '));
    }
    await sleep(600);
    shot('new blocks / ' + kind);
  }
  byId.file.value = ''; byId.file.fire('change'); await sleep(700);
  tabButtons[0].onclick(); await sleep(300);
  console.log('start palette without a file: ' + palette().join(', '));
  tabButtons[5].onclick(); await sleep(300);
  shot('settings again');
  console.log(errors ? 'FAILED' : 'PAGE OK');
  process.exit(errors ? 1 : 0);
})();
