// kiln-sequences: the editor page. Plain JavaScript, no build step, nothing
// from the internet: served by the printer's Moonraker
// (moonraker/components/kiln_sequences.py), works offline on the LAN and on
// a phone.
//
// This file may be distributed under the terms of the GNU GPLv3 license.
(function () {
  'use strict';
  var BASE = '/server/kiln_sequences/';
  var KIND_NAME = {start: 'print start', swap: 'colour change', end: 'print end'};
  var USE_LABEL = {start: 'start', swap: 'colour change', end: 'end'};
  var WHEN_TEXT = {always: '', change: 'only when the first colour changes',
    no_change: 'only when the first colour is already loaded'};
  var S = {
    state: null, files: [], file: '', fdata: null, tab: 'start',
    work: null, saved: null, checks: {}, local: {}, open: null,
    change: null, busy: false, msg: '', msgLevel: ''
  };
  var timers = {};

  // --- small helpers ---------------------------------------------------
  function $(id) { return document.getElementById(id); }
  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.slice(0, 2) === 'on') e.addEventListener(k.slice(2), v);
      else if (k === 'style') e.setAttribute('style', v);
      else if (k === 'value') e.value = v;
      else if (k === 'checked') e.checked = !!v;
      else e.setAttribute(k, v === true ? '' : v);
    });
    (kids || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return e;
  }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function fmtTime(s) {
    if (s === null || s === undefined) return '?';
    s = Math.round(s);
    if (s < 60) return s + ' s';
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    if (h) return h + ' h ' + m + ' min';
    return m + ' min' + (r ? ' ' + r + ' s' : '');
  }
  function fmtClock(s) {
    s = Math.round(s || 0);
    var m = Math.floor(s / 60), r = s % 60;
    return m + ':' + (r < 10 ? '0' : '') + r;
  }
  function fmtMM(mm) {
    if (!mm) return '0 mm';
    return mm >= 1000 ? (mm / 1000).toFixed(2) + ' m' : Math.round(mm) + ' mm';
  }
  function grams(g) { return g ? g.toFixed(g < 10 ? 1 : 0) + ' g' : '0 g'; }
  function catalog() { return S.state.catalog.blocks; }

  function api(path, body) {
    var opt = body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)
    };
    return fetch(BASE + path, opt).then(function (r) {
      return r.text().then(function (t) {
        var j = null;
        try { j = JSON.parse(t); } catch (e) { /* not JSON */ }
        if (!r.ok) {
          var m = j && j.error ? (j.error.message || j.error) : (t || r.statusText);
          throw new Error(typeof m === 'string' ? m : JSON.stringify(m));
        }
        return j && j.result !== undefined ? j.result : j;
      });
    });
  }
  function say(text, level) {
    S.msg = text || ''; S.msgLevel = level || '';
    var m = $('msg');
    m.textContent = S.msg;
    m.className = 'msg ' + S.msgLevel;
  }

  // --- loading ---------------------------------------------------------
  function loadState() {
    return api('state').then(function (st) { S.state = st; });
  }
  function loadFiles() {
    return api('files').then(function (r) { S.files = r.files || []; });
  }
  function selectFile(name) {
    S.file = name || '';
    S.open = null;
    S.checks = {};
    if (!S.file) {
      S.fdata = null;
      S.work = clone(S.state.defaults);
      S.saved = clone(S.work);
      renderAll();
      checkAll();
      return Promise.resolve();
    }
    say('Reading ' + S.file + '...');
    return api('file?filename=' + encodeURIComponent(S.file)).then(function (d) {
      S.fdata = d;
      S.work = clone(d.sequences);
      S.saved = clone(S.work);
      say('');
      renderAll();
      checkAll();
    }).catch(function (e) { say(e.message, 'error'); });
  }
  function refresh(keepFile) {
    return Promise.all([loadState(), loadFiles()]).then(function () {
      return selectFile(keepFile ? S.file : '');
    });
  }

  // --- checking --------------------------------------------------------
  function fileInfo() { return S.fdata ? S.fdata.info : null; }
  function settingsDefaults() {
    var o = {};
    var st = S.state.catalog.settings;
    Object.keys(st).forEach(function (k) { o[k] = st[k]['default']; });
    return o;
  }
  function checkLocal(kind) {
    if (!window.KilnRules) return;
    S.local[kind] = window.KilnRules.check(S.work[kind], catalog(), fileInfo(),
      S.state.limits, settingsDefaults(), S.fdata ? S.fdata.slots : null);
  }
  // Who reported the plugin API (service.api_source)
  var API_FROM = {'klippy': 'Python klippy', 'kiln-host': 'kiln-host',
    'klipper': 'Klipper', 'os-release': 'os-release'};
  function readOnly() { return !!(S.state && S.state.read_only); }
  function checkAll() { ['start', 'swap', 'end'].forEach(scheduleCheck); }
  function scheduleCheck(kind) {
    checkLocal(kind);
    clearTimeout(timers[kind]);
    timers[kind] = setTimeout(function () {
      var body = {kind: kind, sequence: S.work[kind]};
      if (S.file) body.filename = S.file;
      if (S.change !== null && kind === 'start') body.change = S.change;
      api('check', body).then(function (r) {
        S.checks[kind] = r;
        if (S.tab === kind || S.tab === 'print' || S.tab === 'cancel') renderPanel();
        renderActions();
      }).catch(function (e) { say(e.message, 'error'); });
    }, 250);
  }
  function issuesFor(kind) {
    var c = S.checks[kind];
    // The server's answer for the current sequence, else the page's own
    if (c && c.sequence && same(c.sequence.blocks, S.work[kind].blocks) &&
        same(c.sequence.settings || {}, S.work[kind].settings || {}))
      return c.issues;
    if (c && !c.ok && !c.sequence) return c.issues;
    return S.local[kind] || [];
  }
  function hasErrors(kind) {
    return issuesFor(kind).some(function (i) { return i.level === 'error'; });
  }
  function edited(kind) {
    var k = kind || S.tab;
    if (!S.work || !S.saved || !S.work[k]) return false;
    return !same(S.work[k], S.saved[k]);
  }
  function changed(kind) {
    edited(kind);
    scheduleCheck(kind);
    renderPanel();
    renderActions();
  }

  // --- header, file, lane ----------------------------------------------
  function renderChips() {
    var st = S.state, c = $('chips');
    c.innerHTML = '';
    $('ver').textContent = 'v' + st.version;
    var on = ['start', 'swap', 'end'].filter(function (k) { return st.use[k]; });
    c.appendChild(el('span', {class: 'chip ' + (on.length ? 'ok' : 'off'),
      text: on.length ? 'In use: ' + on.map(function (k) { return USE_LABEL[k]; })
        .join(', ') : 'Kiln\'s own sequences run',
      title: on.length ? 'These run the sequences saved here (Settings)'
        : 'Nothing saved here runs until you switch it on in Settings'}));
    if (st.read_only)
      c.appendChild(el('span', {class: 'chip warn',
        text: st.device && st.device.ad5x === false ? 'Read-only: not an AD5X' : 'Read-only',
        title: st.read_only_reason}));
    if (st.printing)
      c.appendChild(el('span', {class: 'chip warn', text: 'Printing'}));
    if (st.restart_needed)
      c.appendChild(el('span', {class: 'chip warn', text: 'Restart to apply'}));
  }

  function renderFileSelect() {
    var sel = $('file');
    sel.innerHTML = '';
    sel.appendChild(el('option', {value: '', text: 'Default (every file)'}));
    S.files.forEach(function (f) {
      var mark = {current: ' • own sequence', stale: ' • own sequence (older version)',
        missing: ' • own sequence (file gone)'}[f.sequence] || '';
      sel.appendChild(el('option', {value: f.path, text: f.path + mark,
        disabled: f.sequence === 'missing' ? true : null}));
    });
    sel.value = S.file;
  }

  function swatch(color, label) {
    return el('span', {class: 'sw', style: 'background:' + (color || 'transparent'),
      title: label || color || 'unknown'});
  }

  function renderFileInfo() {
    var box = $('fileinfo');
    box.innerHTML = '';
    if (!S.fdata) {
      box.appendChild(el('p', {class: 'muted', text: 'The default runs for ' +
        'every file without its own sequence. Pick a file to see its colours, ' +
        'tools and the whole print, or to save a sequence just for it.'}));
      return;
    }
    var i = S.fdata.info;
    if (S.fdata.status === 'stale')
      box.appendChild(el('div', {class: 'banner warn', text: 'Saved for an ' +
        'older version of this file (sliced again since). At print start the ' +
        'default runs instead, until you save it again.'}));
    box.appendChild(el('code', {class: 'startline',
      text: i.start ? i.start.line : 'No PRINT_START / START_PRINT line found'}));
    var tools = el('div', {class: 'tools'});
    (i.tools_used || []).forEach(function (t) {
      tools.appendChild(el('span', {class: 'tool'}, [swatch(i.colors[t]),
        'T' + t + ' ' + (i.types[t] || '?') + ' ' + (i.colors[t] || '')]));
    });
    box.appendChild(tools);
    var facts = [];
    if (i.slicer) facts.push(i.slicer);
    if (i.nozzle) facts.push('nozzle ' + i.nozzle + ' C');
    if (i.bed !== null) facts.push('bed ' + i.bed + ' C');
    if (i.layers) facts.push(i.layers + ' layers');
    facts.push((i.changes || []).length + ' colour change' +
      ((i.changes || []).length === 1 ? '' : 's'));
    if (i.model_time) facts.push('model ' + fmtTime(i.model_time));
    if (i.prime_tower !== null) facts.push(i.prime_tower ? 'prime tower' : 'no prime tower');
    box.appendChild(el('p', {class: 'muted', text: facts.join(' · ')}));
  }

  function renderLane() {
    var lane = S.fdata ? S.fdata.lane : S.state.lane, box = $('lane');
    box.innerHTML = '';
    if (!S.state.has_ifs) {
      box.appendChild(el('p', {class: 'muted', text: 'No IFS on this printer ' +
        '(or Klipper isn\'t running).'}));
      return;
    }
    var slots = el('div', {class: 'slots'});
    lane.slots.forEach(function (s) {
      var inNoz = lane.nozzle === s.slot;
      slots.appendChild(el('div', {class: 'slot' + (inNoz ? ' innoz' : '') +
        (s.filament === false ? ' empty' : '')}, [
        el('div', {class: 'slotnum', text: String(s.slot)}),
        swatch(s.color),
        el('div', {class: 'slottype', text: s.filament === false ? 'empty' :
          (s.type || '?') + (s.name ? ' ' + s.name : '')}),
        inNoz ? el('div', {class: 'badge', text: 'in the nozzle' +
          (lane.nozzle_source === 'adopted' ? ' (guessed)' : '')}) : null
      ]));
    });
    box.appendChild(slots);
    if (!lane.nozzle)
      box.appendChild(el('p', {class: 'muted', text: 'Nothing known in the nozzle.'}));
    if (lane.tools && lane.tools.length) {
      var list = el('div', {class: 'toolmap'});
      lane.tools.forEach(function (t) {
        var s = lane.slots[t.slot - 1] || {};
        var row = el('div', {class: 'maprow' + (t.problems.length ? ' bad' : '')}, [
          el('span', {class: 'tool'}, [swatch(t.color), 'T' + t.tool + ' ' +
            (t.type || '?')]),
          el('span', {class: 'arrow', text: '→'}),
          el('span', {class: 'tool'}, [swatch(s.color), 'slot ' + t.slot + ' ' +
            (s.filament === false ? 'empty' : (s.type || '?'))])
        ]);
        if (t.problems.length)
          row.appendChild(el('div', {class: 'problems', text: t.problems.join('; ')}));
        if (t.suggest)
          row.appendChild(el('button', {class: 'btn small', text: 'Map T' + t.tool +
            ' to slot ' + t.suggest, disabled: S.state.printing ? true : null,
            onclick: function () { mapTool(t.tool, t.suggest); }}));
        list.appendChild(row);
      });
      box.appendChild(list);
      lane.warnings.filter(function (w) { return w.indexOf(' all load slot') > 0; })
        .forEach(function (w) {
          box.appendChild(el('p', {class: 'warn-text', text: w}));
        });
      box.appendChild(el('p', {class: 'muted small', text: 'The tool map is ' +
        'for the next print; Kiln resets it after every print.'}));
    }
  }

  function mapTool(tool, slot) {
    api('map_tool', {tool: tool, slot: slot}).then(function (r) {
      say('Sent ' + r.sent + '.', 'ok');
      setTimeout(function () { selectFile(S.file); }, 800);
    }).catch(function (e) { say(e.message, 'error'); });
  }

  // --- block descriptions ----------------------------------------------
  function tempText(v, heater) {
    var i = fileInfo();
    var st = S.work.start.settings || {};
    if (v === 'print') {
      var n = i ? (heater === 'nozzle' ? i.nozzle : i.bed) : null;
      return 'print' + (n !== null && n !== undefined ? ' (' + n + ' C)' : '');
    }
    if (v === 'standby') return 'standby (' + st.standby_temp + ' C)';
    if (v === 'brush') return 'brush (' + st.brush_temp + ' C)';
    if (v === 'target') return 'its setting';
    if (v === 'off') return 'off';
    return v + ' C';
  }
  // Kiln's saved Z mode (KILN_Z_MODE, plugin API 1.14) as the generated
  // start reads it (service.z_mode)
  function zMode() {
    return (S.state && S.state.z_mode) || {mode: 'mesh', probe: 'stock', auto_max: 0.3,
      text: 'Kiln\'s Z mode: unknown'};
  }
  function zModeText() { return zMode().text; }
  function probeText(probe) {
    if (probe === 'auto') return 'the drift applied within ' + zMode().auto_max.toFixed(2) +
      ' mm, else a mesh of the print area';
    if (probe === 'drift') return 'the drift applied between -0.5 and 2.0 mm (apply_drift)';
    return 'as stock: the drift shown, not applied';
  }
  function describe(b) {
    var p = b.params;
    switch (b.type) {
      case 'heat':
        var w = {none: 'no wait', reach: 'wait until at least ' + tempText(p.wait_temp, p.heater),
          settle: 'wait until it settles', cool: 'wait until at most ' +
            tempText(p.wait_temp, p.heater)}[p.wait];
        return (p.heater === 'bed' ? 'Bed' : 'Nozzle') + ' to ' +
          tempText(p.target, p.heater) + ', ' + w +
          (p.wait !== 'none' && p.fan !== 'off' ? ', fan ' + p.fan.replace('_', ' ') : '');
      case 'soak':
        return (p.mode === 'probe' ? 'Probe until Z settles' : 'Time') + ', ' +
          (p.seconds === 'auto' ? 'from the calibration (else ' + p.per_degree +
            ' s per degree)' : p.seconds + ' s') + ', at most ' + p.max + ' s';
      case 'park_box': return 'Z ' + p.z + ' mm';
      case 'purge_box': return p.length + ' mm at ' + p.speed + ' mm/min';
      case 'swap':
        var i = fileInfo(), lane = S.fdata ? S.fdata.lane : null;
        var t = i && i.start_tool !== null ? 'T' + i.start_tool : 'The first tool';
        var slot = lane && i && i.start_tool !== null ? lane.map[String(i.start_tool)] : null;
        return t + (slot ? ' from slot ' + slot : '') + ', flush ' +
          (p.flush === 'auto' ? 'auto' : p.flush + ' mm');
      case 'mesh':
        if (p.mode !== 'auto') return (p.mode === 'full' ? 'Whole bed' : 'Print area') +
          ', whatever Kiln\'s Z mode';
        return zModeText() + ': ' + {mesh: 'a mesh of the ' +
          (zMode().adaptive === 0 ? 'whole bed' : 'print area'),
          auto: 'the centre probe (' + probeText('auto') + ')',
          stock: 'the centre probe (' + probeText(zMode().probe) + ')'}[zMode().mode] +
          '. A file\'s LEVEL= wins for that print';
      case 'zcheck':
        return 'Centre probe, ' + probeText(zMode().mode === 'auto' ? 'auto' :
          zMode().probe) + ' (' + zModeText() + ')';
      case 'dwell': return p.seconds + ' s';
      case 'custom': return (p.gcode || '').split('\n').length + ' line(s)';
      case 'park_end':
        // lower/where: missing in an end saved before v0.2.4 (the defaults)
        return (p.lower === 'to_bottom' ? 'Bed down to the bottom switch' :
          'Bed ' + p.lift + ' mm down') + ', head ' +
          (p.where === 'purge_box' ? 'into the purge box' : 'to X' + p.x + ' Y' + p.y);
      case 'heaters_off': return {both: 'Nozzle and bed', nozzle: 'Nozzle', bed: 'Bed'}[p.which];
      case 'ifs_swap':
        return 'Flush ' + (p.flush === 'auto' ? 'auto' : p.flush + ' mm') + ', rounds ' +
          p.rounds + ', ' + {auto: 'prime only when the slicer purges',
            purge: 'always purge at the box', prime: 'prime only'}[p.purge] +
          (p.temp !== undefined && p.temp !== 'auto' ? ', nozzle ' + p.temp + ' C' : '');
      case 'brush': case 'brush_end':
        return passesText(p.passes);
      case 'prime_line':
        if (p.line === 'off') return 'Off: no line (the slicer\'s own purge line, if any, draws)';
        return (p.length === 'auto' || p.length === undefined ? 'Kiln\'s length' : p.length + ' mm') +
          (p.speed !== undefined && p.speed !== 'auto' ? ' at ' + p.speed + ' mm/min' : '') +
          (p.flow !== undefined && p.flow !== 'auto' ? ', flow ' + p.flow : '');
      case 'check_spools':
        var maps = [0, 1, 2, 3].filter(function (t) { return p['t' + t] !== 'keep'; })
          .map(function (t) { return 'T' + t + ' to slot ' + p['t' + t]; });
        return (maps.length ? 'Maps ' + maps.join(', ') + ', then checks ' : 'Checks ') +
          (S.file ? 'each tool of this file' : 'the first tool') + ': material' +
          (p.colour === 'check' ? ' and colour (within ' + p.tolerance + ')' : '');
      case 'purge_full':
        var pg = S.state.purge || {};
        return 'Stops over ' + p.limit + ' mm (about ' + Math.round(pg.mm || 0) + ' mm now)';
      case 'z_nudge':
        return (p.mm > 0 ? '+' : '') + Number(p.mm).toFixed(2) + ' mm for this print, not saved';
      case 'guard_off': return 'The nozzle guard stays off for this file';
      case 'shake': return p.times + ' time(s) into the box and back';
      case 'light': return 'Chamber light ' + p.brightness + ' %';
      case 'sound': return p.sound === 'beep' ? 'Beep (M300)' : 'Sound: ' + p.sound;
      case 'aux_fan': return 'Aux fan ' + p.speed + ' %';
      case 'unload': return 'IFS_UNLOAD while hot (skipped when another plugin drives the IFS)';
      case 'cool_bed':
        return 'Bed off, wait until at most ' + p.temp + ' C (at most ' + p.minutes +
          ' min)' + (p.fan === 'on' ? ', part fan on' : '') + (p.beep === 'on' ? ', beep' : '');
      case 'notify':
        return '"' + p.message + (p.file === 'yes' ? ': <file>' : '') + '"' +
          (p.photo === 'yes' ? ', photo' : p.photo === 'no' ? ', no photo' : '') +
          (p.snapshot === 'yes' ? ', camera snapshot' : '');
      default: return catalog()[b.type].help || '';
    }
  }

  function passesText(v) {
    var t = v === undefined || v === 'auto' ? 'Kiln\'s number of passes' : v + ' pass(es)';
    if (v !== undefined && v !== 'auto' && !S.state.api_118)
      t += ' (this Kiln brushes its own number: passes need v1.2.2, plugin API 1.18)';
    return t;
  }

  // --- the block editor ------------------------------------------------
  function field(spec, value, onchange) {
    var t = spec.type;
    if (t === 'choice') {
      var s = el('select', {onchange: function () {
        var v = s.value, n = Number(v);
        onchange(spec.choices.indexOf(n) >= 0 && v !== '' ? n : v);
      }});
      spec.choices.forEach(function (c) {
        s.appendChild(el('option', {value: String(c), text: String(c).replace('_', ' ')}));
      });
      s.value = String(value);
      return s;
    }
    if (t === 'temp') {
      var wrap = el('span', {class: 'temp'});
      var sel = el('select');
      spec.words.forEach(function (w) { sel.appendChild(el('option', {value: w, text: w})); });
      sel.appendChild(el('option', {value: '#', text: 'C...'}));
      var num = el('input', {type: 'number', min: 0, max: S.state.limits.nozzle_max,
        step: 1, value: typeof value === 'number' ? value : '', class: 'num'});
      sel.value = typeof value === 'number' ? '#' : value;
      num.style.display = sel.value === '#' ? '' : 'none';
      sel.onchange = function () {
        num.style.display = sel.value === '#' ? '' : 'none';
        if (sel.value !== '#') onchange(sel.value);
        else if (num.value !== '') onchange(Number(num.value));
      };
      num.oninput = function () { if (num.value !== '') onchange(Number(num.value)); };
      wrap.appendChild(sel); wrap.appendChild(num);
      return wrap;
    }
    if (t === 'int' || t === 'float') {
      var inp = el('input', {type: 'number', min: spec.min, max: spec.max,
        step: t === 'int' ? 1 : 'any', value: value, class: 'num'});
      inp.oninput = function () { if (inp.value !== '') onchange(Number(inp.value)); };
      return inp;
    }
    if (t === 'text') {
      var tx = el('input', {type: 'text', maxlength: 60, value: value});
      tx.oninput = function () { onchange(tx.value); };
      return tx;
    }
    if (t === 'int_or_auto' || t === 'float_or_auto') {
      var w2 = el('span', {class: 'temp'});
      var auto = el('input', {type: 'checkbox', checked: value === 'auto'});
      var n2 = el('input', {type: 'number', min: spec.min, max: spec.max,
        step: t === 'int_or_auto' ? 1 : 'any',
        class: 'num', value: value === 'auto' ? '' : value});
      n2.style.display = value === 'auto' ? 'none' : '';
      auto.onchange = function () {
        n2.style.display = auto.checked ? 'none' : '';
        if (auto.checked) onchange('auto');
        else if (n2.value !== '') onchange(Number(n2.value));
      };
      n2.oninput = function () { if (n2.value !== '') onchange(Number(n2.value)); };
      w2.appendChild(el('label', {class: 'inline'}, [auto, ' auto']));
      w2.appendChild(n2);
      return w2;
    }
    if (t === 'gcode') {
      var ta = el('textarea', {rows: 4, spellcheck: 'false', value: value});
      ta.oninput = function () { onchange(ta.value); };
      return ta;
    }
    return el('span', {text: String(value)});
  }

  // A start's "live" names follow Kiln's PRINT_START variables at run time
  // (blocks.py); a value changed here is the user's own from then on.
  function liveName(b, k) {
    return (catalog_live() || {})[b.type + '.' + k] || null;
  }
  function catalog_live() { return S.state.catalog.live_params; }
  function unlive(seq, name) {
    if (seq && seq.live) seq.live = seq.live.filter(function (x) { return x !== name; });
  }
  function liveNote(seq, name) {
    return seq && seq.live && seq.live.indexOf(name) >= 0 ?
      ' (follows PRINT_START\'s ' + name + ' in Kiln\'s macros or local.cfg; ' +
      'change it here to fix it)' : '';
  }

  function blockForm(kind, i) {
    var b = S.work[kind].blocks[i], cat = catalog()[b.type];
    var f = el('div', {class: 'form'});
    f.appendChild(el('p', {class: 'muted small', text: cat.help}));
    Object.keys(cat.params).forEach(function (k) {
      var spec = cat.params[k];
      if (b.type === 'heat' && (k === 'wait_temp' || k === 'fan') &&
          b.params.wait === 'none') return;
      if (b.type === 'park_end' && ((k === 'lift' && b.params.lower === 'to_bottom') ||
          ((k === 'x' || k === 'y') && b.params.where === 'purge_box'))) return;
      if (b.type === 'prime_line' && k !== 'line' && b.params.line === 'off') return;
      if (b.type === 'check_spools' && k === 'tolerance' && b.params.colour !== 'check') return;
      f.appendChild(el('label', {class: 'fl'}, [
        el('span', {text: spec.label || k}),
        // a setting added after the sequence was saved shows its default
        field(spec, k in b.params ? b.params[k] : spec['default'], function (v) {
          b.params[k] = v;
          if (kind === 'start' && liveName(b, k)) unlive(S.work.start, liveName(b, k));
          changed(kind);
        }),
        (spec.help || (kind === 'start' && liveName(b, k) &&
                       liveNote(S.work.start, liveName(b, k)))) ?
          el('small', {class: 'muted', text: (spec.help || '') +
            (kind === 'start' && liveName(b, k) ? liveNote(S.work.start, liveName(b, k)) : '')}) : null
      ]));
    });
    var note = blockNote(b);
    if (note) f.appendChild(el('div', {class: 'banner warn', text: note}));
    if (kind === 'start' && !cat.file_only) {
      f.appendChild(el('label', {class: 'fl'}, [el('span', {text: 'Runs'}),
        field({type: 'choice', choices: ['always', 'change', 'no_change']}, b.when,
          function (v) { b.when = v; changed(kind); }),
        el('small', {class: 'muted', text: 'change: only when the file\'s first ' +
          'colour isn\'t in the nozzle (the IFS loads it at the start)'})]));
      var stx = el('input', {type: 'text', maxlength: 60,
        value: b.status !== undefined ? b.status : (cat.status || ''),
        placeholder: 'shown on the screen'});
      stx.oninput = function () { b.status = stx.value; changed(kind); };
      f.appendChild(el('label', {class: 'fl'}, [el('span', {text: 'Step text'}), stx]));
    }
    return f;
  }

  // What a block can't do on this Kiln, or what to know before using it
  function blockNote(b) {
    var p = b.params, st = S.state;
    if ((b.type === 'brush' || b.type === 'brush_end') && p.passes !== 'auto' &&
        p.passes !== undefined && !st.api_118)
      return 'Passes need Kiln v1.2.2 (plugin API 1.18). This Kiln (' +
        (st.api_version || 'unknown') + ') brushes its own number of passes.';
    if (b.type === 'guard_off')
      return 'Nothing stops this print when the nozzle hits it or the bed: the ' +
        'nozzle guard isn\'t armed for this file. Only for a print the guard stops by mistake.';
    if (b.type === 'z_nudge' && p.mm < 0)
      return 'Negative: the nozzle comes closer to the bed for the first layer. ' +
        'Start small (-0.02 mm); too close scrapes the bed.';
    if (b.type === 'unload' && st.ifs_owner)
      return st.ifs_owner + ' drives the IFS: this block does nothing.';
    if (b.type === 'purge_full')
      return 'The count is an estimate (this plugin\'s purge estimate per print, ' +
        'added when a print ends). Empty the box, then Reset it under Settings ' +
        '(or run KILN_SEQ_PURGE_EMPTIED).';
    return '';
  }

  function move(kind, i, d) {
    var bl = S.work[kind].blocks, j = i + d;
    if (j < 0 || j >= bl.length) return;
    var x = bl[i]; bl[i] = bl[j]; bl[j] = x;
    S.open = S.open === i ? j : S.open;
    changed(kind);
  }
  function remove(kind, i) {
    S.work[kind].blocks.splice(i, 1);
    S.open = null;
    changed(kind);
  }
  function addBlock(kind, type) {
    var cat = catalog()[type], p = {};
    Object.keys(cat.params).forEach(function (k) { p[k] = cat.params[k]['default']; });
    var b = {type: type, when: 'always', params: p};
    var bl = S.work[kind].blocks;
    var at = S.open !== null ? S.open + 1 : bl.length;
    bl.splice(at, 0, b);
    S.open = at;
    changed(kind);
  }

  function nozzleRail(kind) {
    // The slot in the nozzle before each block along the shown path
    var lane = S.fdata ? S.fdata.lane : S.state.lane, i = fileInfo();
    var now = lane ? lane.nozzle : 0, out = [];
    var target = i && i.start_tool !== null && lane ? lane.map[String(i.start_tool)] : null;
    var change = currentChange();
    S.work[kind].blocks.forEach(function (b) {
      out.push(now);
      var runs = b.when === 'always' || (b.when === 'change') === change;
      if (b.type === 'swap' && runs) now = target || -1;
    });
    return out;
  }
  function currentChange() {
    var c = S.checks.start;
    if (S.change !== null) return S.change;
    if (c && c.change !== undefined) return c.change;
    return true;
  }
  function slotColor(n) {
    var lane = S.fdata ? S.fdata.lane : S.state.lane;
    if (!lane || n <= 0) return '';
    var s = lane.slots[n - 1];
    return s ? s.color : '';
  }

  function renderBlocks(kind) {
    var panel = $('panel'), seq = S.work[kind], cat = catalog();
    var issues = issuesFor(kind);
    var est = S.checks[kind] && S.checks[kind].estimate;
    var estRows = est && S.checks[kind].sequence &&
      same(S.checks[kind].sequence.blocks, seq.blocks) ? est.blocks : null;
    if (kind === 'start') panel.appendChild(startHead(est, estRows));
    var general = issues.filter(function (x) { return x.block === null; });
    general.forEach(function (x) {
      panel.appendChild(el('div', {class: 'banner ' + (x.level === 'error' ? 'err' : 'warn'),
        text: x.message}));
    });
    var rail = kind === 'start' ? nozzleRail(kind) : null;
    var list = el('ol', {class: 'flow'});
    seq.blocks.forEach(function (b, i) {
      var c = cat[b.type], row = estRows ? estRows[i] : null;
      var its = issues.filter(function (x) { return x.block === i; });
      var lvl = its.some(function (x) { return x.level === 'error'; }) ? ' err' :
        (its.length ? ' warn' : '');
      var skipped = row && !row.runs;
      var li = el('li', {class: 'blk' + lvl + (skipped ? ' skipped' : '') +
        (S.open === i ? ' open' : '')});
      if (rail) {
        var n = rail[i];
        li.appendChild(el('div', {class: 'rail', title: n > 0 ? 'slot ' + n +
          ' in the nozzle' : 'nothing known in the nozzle',
          style: n > 0 && slotColor(n) ? 'background:' + slotColor(n) : null},
          [el('span', {text: n > 0 ? String(n) : '?'})]));
      }
      var head = el('div', {class: 'bhead', onclick: function () {
        S.open = S.open === i ? null : i; renderPanel();
      }}, [
        el('span', {class: 'bnum', text: String(i + 1)}),
        el('div', {class: 'btitle'}, [
          el('strong', {text: c.title}),
          b.when !== 'always' ? el('span', {class: 'when', text: WHEN_TEXT[b.when]}) : null,
          el('div', {class: 'bdesc', text: describe(b)})
        ]),
        el('div', {class: 'btime'}, row ? [
          el('span', {class: 'dur', text: skipped ? 'skipped' : (row.estimate ?
            '+' + fmtTime(row.time) : '?')}),
          !skipped && row.at !== undefined ? el('span', {class: 'at', text: 'at ' + fmtClock(row.at)}) : null,
          row.filament ? el('span', {class: 'fil', text: fmtMM(row.filament)}) : null,
          !skipped && row.source ? el('span', {class: 'src muted small',
            text: row.source === 'learned' ? 'learned (' + row.samples + ' prints)'
              : 'default',
            title: row.source === 'learned' ? 'This printer\'s median for this block'
              : 'Measured on one AD5X; this printer\'s own time from ' +
                S.state.learned.min_samples + ' completed prints on (' +
                (row.samples || 0) + ' so far)'}) : null
        ] : [])
      ]);
      li.appendChild(head);
      if (row && row.note && !skipped)
        li.appendChild(el('div', {class: 'note', text: row.note}));
      its.forEach(function (x) {
        li.appendChild(el('div', {class: 'issue ' + x.level, text: x.message}));
      });
      if (S.open === i && !readOnly()) {
        li.appendChild(el('div', {class: 'tools-row'}, [
          el('button', {class: 'btn small ghost', text: '↑ Up', onclick: function () { move(kind, i, -1); }}),
          el('button', {class: 'btn small ghost', text: '↓ Down', onclick: function () { move(kind, i, 1); }}),
          el('button', {class: 'btn small danger', text: 'Remove', onclick: function () { remove(kind, i); }})
        ]));
        li.appendChild(blockForm(kind, i));
      } else if (S.open === i) {
        li.appendChild(blockForm(kind, i));
      }
      list.appendChild(li);
    });
    panel.appendChild(list);
    if (readOnly()) {
      if (est) panel.appendChild(totalLine(est));
      return;
    }
    var pal = el('div', {class: 'palette'}, [el('span', {class: 'muted', text:
      'Add a block' + (S.open !== null ? ' after ' + (S.open + 1) : '') + ':'})]);
    Object.keys(cat).forEach(function (t) {
      var c = cat[t];
      if (c.kinds.indexOf(kind) < 0) return;
      if (c.advanced && !S.state.advanced) return;
      if (c.file_only && !S.file) return;
      pal.appendChild(el('button', {class: 'btn small ghost', text: '+ ' + c.title,
        onclick: function () { addBlock(kind, t); }}));
    });
    panel.appendChild(pal);
    if (est) panel.appendChild(totalLine(est));
  }
  function totalLine(est) {
    return el('p', {class: 'total'}, [
      el('strong', {text: 'Total ' + fmtTime(est.time)}),
      ' · ' + fmtMM(est.filament) + ' of filament (' + grams(est.grams) + ')',
      el('span', {class: 'muted small', text: ' — estimates'})]);
  }

  function startHead(est) {
    var box = el('div', {class: 'starthead'});
    var seq = S.work.start, sets = S.state.catalog.settings;
    var det = el('details', {class: 'settings'}, [el('summary', {text: 'Sequence settings'})]);
    Object.keys(sets).forEach(function (k) {
      det.appendChild(el('label', {class: 'fl'}, [el('span', {text: sets[k].label}),
        field(sets[k], seq.settings[k], function (v) {
          seq.settings[k] = v; unlive(seq, k); changed('start');
        }),
        el('small', {class: 'muted', text: sets[k].help + liveNote(seq, k)})]));
    });
    box.appendChild(det);
    var ch = currentChange();
    var auto = S.fdata && S.fdata.change !== null && S.change === null;
    var tog = el('div', {class: 'pathtoggle'}, [
      el('span', {class: 'muted', text: 'Path shown: '}),
      el('button', {class: 'btn small' + (ch ? '' : ' ghost'), text: 'first colour changes',
        onclick: function () { S.change = true; scheduleCheck('start'); renderPanel(); }}),
      el('button', {class: 'btn small' + (!ch ? '' : ' ghost'), text: 'already loaded',
        onclick: function () { S.change = false; scheduleCheck('start'); renderPanel(); }}),
      auto ? el('span', {class: 'muted small', text: ' (from the IFS now)'}) : null
    ]);
    box.appendChild(tog);
    var zm = zMode();
    box.appendChild(el('p', {class: 'muted small zmode', text: zm.text + '. Bed mesh blocks ' +
      'set to auto and Z check blocks follow it; a Bed mesh block with its own area meshes ' +
      'whatever the mode.' + (zm.kiln ? ' Change it in the console: KILN_Z_MODE ' +
      'MODE=mesh, auto or stock.' : '')}));
    return box;
  }

  // --- other panels ----------------------------------------------------
  function renderSwap() {
    var panel = $('panel'), b = S.work.swap.blocks[0];
    panel.appendChild(el('p', {class: 'muted', text: 'Every T0-T3 in the file runs ' +
      'this IFS colour change (once "Use my colour change" is on in Settings). ' +
      'The steps are Kiln\'s, as one block for now; the purge is yours to set.'}));
    if (S.state.tools_blocked && (S.state.use.swap || S.state.tool_clash))
      panel.appendChild(el('div', {class: 'banner warn', text: S.state.tools_blocked}));
    var steps = ['Lift and go to the purge box', 'Cut the filament', 'Unload the old slot',
      'Load the new slot', 'Purge rounds at the box (push + flush, wipes)',
      'Back to the print'];
    var flow = el('ol', {class: 'flow mini'});
    steps.forEach(function (s, i) {
      flow.appendChild(el('li', {class: 'blk' + (i === 4 ? ' open' : '')}, [
        el('div', {class: 'bhead'}, [el('span', {class: 'bnum', text: String(i + 1)}),
          el('div', {class: 'btitle'}, [el('strong', {text: s}),
            i === 4 ? el('div', {class: 'bdesc', text: describe(b)}) : null])])]));
    });
    panel.appendChild(flow);
    S.open = 0;
    panel.appendChild(blockForm('swap', 0));
    var pr = S.checks.swap && S.checks.swap.print;
    if (pr && pr.changes.length) {
      var t = el('table', {class: 'changes'}, [el('tr', {}, [
        el('th', {text: 'Layer'}), el('th', {text: 'Change'}), el('th', {text: 'Time'}),
        el('th', {text: 'Filament'})])]);
      var i = fileInfo();
      pr.changes.slice(0, 200).forEach(function (c) {
        t.appendChild(el('tr', {}, [el('td', {text: String(c.layer)}),
          el('td', {}, [swatch(i.colors[c.from]), ' T' + c.from + ' → ',
            swatch(i.colors[c.to]), ' T' + c.to]),
          el('td', {text: fmtTime(c.time)}),
          el('td', {text: fmtMM(c.filament) + ' (' + c.note + ')'})]));
      });
      panel.appendChild(t);
    } else if (S.fdata) {
      panel.appendChild(el('p', {class: 'muted', text: 'This file has no colour changes.'}));
    }
  }

  function renderPrint() {
    var panel = $('panel');
    var pr = S.checks.start && S.checks.start.print;
    if (!S.fdata) {
      panel.appendChild(el('p', {class: 'muted', text: 'Pick a file to see its whole print: ' +
        'start, colour changes and end on one line, with the IFS lane across it.'}));
      return;
    }
    if (!pr) { panel.appendChild(el('p', {class: 'muted', text: 'Estimating...'})); return; }
    var i = fileInfo(), model = i.model_time || 0;
    var startT = pr.start.time, endT = pr.end.time;
    var chT = pr.changes.reduce(function (a, c) { return a + c.time; }, 0);
    var total = startT + model + chT + endT || 1;
    function pct(x) { return (100 * x / total).toFixed(3) + '%'; }
    var bar = el('div', {class: 'timeline'});
    bar.appendChild(el('div', {class: 'seg start', style: 'width:' + pct(startT),
      title: 'Start ' + fmtTime(startT)}, [el('span', {text: 'Start'})]));
    var mid = el('div', {class: 'seg model', style: 'width:' + pct(model + chT),
      title: 'Model ' + fmtTime(model)}, [el('span', {text: 'Model'})]);
    var layers = i.layers || 1;
    pr.changes.forEach(function (c) {
      mid.appendChild(el('i', {class: 'mark', style: 'left:' +
        (100 * c.layer / layers).toFixed(2) + '%',
        title: 'Layer ' + c.layer + ': T' + c.from + ' → T' + c.to + ', ' + fmtTime(c.time)}));
    });
    bar.appendChild(mid);
    bar.appendChild(el('div', {class: 'seg end', style: 'width:' + pct(endT),
      title: 'End ' + fmtTime(endT)}));
    panel.appendChild(bar);
    // The IFS lane across the print: the tool (colour) printing at each layer
    var lane = el('div', {class: 'lanebar'});
    lane.appendChild(el('div', {class: 'seg', style: 'width:' + pct(startT) +
      ';background:' + (i.colors[i.start_tool] || '#555')}));
    var cur = i.start_tool, last = 0, segs = el('div', {class: 'seg model',
      style: 'width:' + pct(model + chT)});
    pr.changes.concat([{layer: layers, from: null, to: null}]).forEach(function (c) {
      var w = Math.max(0, c.layer - last) / layers * 100;
      if (w > 0) segs.appendChild(el('div', {class: 'lseg', style: 'width:' +
        w.toFixed(3) + '%;background:' + (i.colors[cur] || '#555'),
        title: 'T' + cur + ' (slot ' + (S.fdata.lane.map[String(cur)] || '?') + ')'}));
      last = c.layer; cur = c.to;
    });
    lane.appendChild(segs);
    panel.appendChild(lane);
    panel.appendChild(el('div', {class: 'legend muted small', text:
      'Top: time. Bottom: the colour in the nozzle (the IFS lane), by layer.'}));
    var o = pr.overhead;
    var tbl = el('table', {class: 'changes'}, [
      el('tr', {}, [el('th', {text: ''}), el('th', {text: 'Time'}), el('th', {text: 'Filament'})]),
      el('tr', {}, [el('td', {text: 'Start'}), el('td', {text: fmtTime(startT)}),
        el('td', {text: fmtMM(pr.start.filament) + ' (' + grams(pr.start.grams) + ')'})]),
      el('tr', {}, [el('td', {text: pr.changes.length + ' colour change(s)'}),
        el('td', {text: fmtTime(chT)}),
        el('td', {text: fmtMM(pr.changes.reduce(function (a, c) { return a + c.filament; }, 0)) +
          ' (' + grams(pr.changes.reduce(function (a, c) { return a + c.grams; }, 0)) + ')'})]),
      el('tr', {}, [el('td', {text: 'End'}), el('td', {text: fmtTime(endT)}), el('td', {text: '-'})]),
      el('tr', {class: 'sum'}, [el('td', {text: 'Overhead'}), el('td', {text: fmtTime(o.time)}),
        el('td', {text: fmtMM(o.filament) + ' (' + grams(o.grams) + ')'})]),
      el('tr', {}, [el('td', {text: 'Model (slicer)'}), el('td', {text: fmtTime(model)}),
        el('td', {text: i.model_grams ? grams(i.model_grams) : '?'})])
    ]);
    panel.appendChild(tbl);
    panel.appendChild(el('p', {class: 'muted small', text: 'All times and lengths ' +
      'outside the model are estimates: the defaults were measured on one AD5X ' +
      '(python/kiln_sequences_lib/constants.py); a block this printer has run in ' +
      S.state.learned.min_samples + ' or more completed prints uses its learned time. ' +
      'The slicer\'s model time may already count some of its own tool changes.'}));
  }

  function renderCancel() {
    var panel = $('panel'), c = S.checks.start;
    panel.appendChild(el('p', {class: 'muted', text: 'Read-only in this version: ' +
      'what a cancel does at each step of the start, and how pause and resume work.'}));
    panel.appendChild(el('p', {text: 'A cancel (Fluidd, Mainsail, the screen) is ' +
      'noted at once. Where the start then ends is below. ' + S.state.cancel_after}));
    var list = el('ol', {class: 'flow mini'});
    S.work.start.blocks.forEach(function (b, i) {
      list.appendChild(el('li', {class: 'blk'}, [el('div', {class: 'bhead'}, [
        el('span', {class: 'bnum', text: String(i + 1)}),
        el('div', {class: 'btitle'}, [el('strong', {text: catalog()[b.type].title}),
          el('div', {class: 'bdesc', text: c && c.cancel ? c.cancel[i] : '...'})])])]));
    });
    panel.appendChild(list);
    panel.appendChild(el('h3', {text: 'Pause and resume'}));
    S.state.pause.forEach(function (t) { panel.appendChild(el('p', {text: t})); });
  }

  function renderSettings() {
    var panel = $('panel'), st = S.state;
    function sw(checked, label, help, body, disabled) {
      var cb = el('input', {type: 'checkbox', checked: checked,
        disabled: disabled ? true : null});
      cb.onchange = function () {
        api('settings', body(cb.checked)).then(function () { return refresh(true); })
          .then(function () {
            say('Saved. Apply restarts Klipper with it (only when the printer is idle).', 'ok');
          })
          .catch(function (e) { say(e.message, 'error'); refresh(true); });
      };
      return el('label', {class: 'switch'}, [cb, el('span', {}, [el('strong', {text: label}),
        el('br'), el('small', {class: 'muted', text: help})])]);
    }
    if (st.read_only)
      panel.appendChild(el('div', {class: 'banner warn', text: st.read_only_reason}));
    panel.appendChild(el('h3', {text: 'Use your sequences'}));
    panel.appendChild(el('p', {class: 'muted', text: 'Switching the plugin on changes ' +
      'nothing: Kiln\'s own print start, colour change and print end run until you ' +
      'switch one on here. With a switch on, that sequence runs your default and ' +
      'each file\'s own; with no default saved yet, the printer\'s current one is ' +
      'saved as your default first.'}));
    var use = {
      start: ['Use my print start', 'PRINT_START (and zMod\'s START_PRINT, which ' +
        'calls it) runs the start saved here.'],
      swap: ['Use my colour change', 'T0-T3 run the colour change saved here.' +
        (st.tools_blocked && (st.use.swap || st.tool_clash) ? ' ' + st.tools_blocked : '')],
      end: ['Use my print end', 'PRINT_END runs the end saved here.']};
    ['start', 'swap', 'end'].forEach(function (k) {
      panel.appendChild(sw(st.use[k], use[k][0], use[k][1], function (v) {
        var u = {}; u[k] = v; return {use: u};
      }, (st.read_only || (k === 'swap' && st.tool_clash)) && !st.use[k]));
    });
    panel.appendChild(sw(st.advanced, 'Advanced: custom G-code blocks',
      'Offers a block with your own commands. It counts as a move and an extrusion ' +
      'and is not checked beyond the basics.', function (v) { return {advanced: v}; }));
    panel.appendChild(el('h3', {text: 'Learned times'}));
    var L = st.learned;
    panel.appendChild(el('p', {class: 'muted', text: 'Each block\'s time is learned ' +
      'from this printer\'s completed prints that ran these sequences (the median of ' +
      'the last ones, per block and settings) and used from ' + L.min_samples +
      ' prints on; until then the defaults measured on one AD5X. So far: ' + L.prints +
      ' print(s), ' + L.learned + ' of ' + L.keys + ' block kinds learned.'}));
    panel.appendChild(el('div', {class: 'tools-row'}, [
      el('button', {class: 'btn small ghost', text: 'Reset learned times',
        onclick: function () {
          if (!window.confirm('Forget every learned time on this printer?')) return;
          api('learned', {action: 'reset'}).then(function () { return refresh(true); })
            .then(function () { say('Learned times reset: the defaults are used.', 'ok'); })
            .catch(function (e) { say(e.message, 'error'); });
        }})]));
    panel.appendChild(el('h3', {text: 'Purge box'}));
    var pg = st.purge || {};
    panel.appendChild(el('p', {class: 'muted', text: pg.limit ?
      'About ' + Math.round(pg.mm || 0) + ' mm of filament went into the purge box ' +
      'since it was last emptied (an estimate, counted when a print ends); the ' +
      'Purge box full check stops a print over ' + pg.limit + ' mm.' :
      'Not counted: no saved print start has a Purge box full check.'}));
    panel.appendChild(el('div', {class: 'tools-row'}, [
      el('button', {class: 'btn small ghost', text: 'I emptied the purge box (reset)',
        onclick: function () {
          api('purge', {action: 'reset'}).then(function () { return refresh(true); })
            .then(function () { say('Purge box count back to 0.', 'ok'); })
            .catch(function (e) { say(e.message, 'error'); });
        }})]));
    if (!st.api_118)
      panel.appendChild(el('p', {class: 'muted', text: 'This Kiln (plugin API ' +
        (st.api_version || 'unknown') + ') has no motion reset at the print end and no ' +
        'brush passes: both come with Kiln v1.2.2 (plugin API 1.18). The sequences ' +
        'leave them out until then.'}));
    panel.appendChild(el('h3', {text: 'Menu'}));
    panel.appendChild(el('p', {class: 'muted', text: 'Mainsail lists this page in its ' +
      'menu (.theme/navi.json, added while the plugin is on). Fluidd has no custom ' +
      'menu entries: run KILN_SEQUENCES (a macro button) for the link.'}));
    panel.appendChild(el('div', {class: 'tools-row'}, [
      el('button', {class: 'btn small ghost', text: 'Add to Mainsail\'s menu',
        onclick: function () { menu('add'); }}),
      el('button', {class: 'btn small ghost', text: 'Remove from Mainsail\'s menu',
        onclick: function () { menu('remove'); }})]));
    panel.appendChild(el('h3', {text: 'Login'}));
    panel.appendChild(el('p', {class: 'muted', text: 'This page has no login of its ' +
      'own: it uses Moonraker\'s, like Fluidd and Mainsail (on Kiln, the local ' +
      'network is trusted).'}));
    panel.appendChild(el('h3', {text: 'Files'}));
    panel.appendChild(el('p', {class: 'muted', text: 'Saved in the config folder: ' +
      'kiln-sequences/sequences.json (and learned.json); Klipper reads ' +
      'kiln-sequences/sequences.cfg (plugin API ' + (st.api_version || 'unknown') +
      (API_FROM[st.api_source] ? ' from ' + API_FROM[st.api_source] : '') +
      ', editing needs ' + st.edit_api + '; ' +
      'generation ' + st.generation + ', Klipper has ' +
      (st.loaded_generation === null || st.loaded_generation === undefined ? 'none' :
        st.loaded_generation) + ').'}));
    (st.notes || []).forEach(function (n) {
      panel.appendChild(el('div', {class: 'banner warn', text: n}));
    });
  }
  function menu(action) {
    api('menu', {action: action}).then(function (r) {
      say('Mainsail menu: ' + r.mainsail + '. Reload Mainsail to see it.', 'ok');
    }).catch(function (e) { say(e.message, 'error'); });
  }

  // What the shown sequence is, and whether it runs
  function sequenceBanners(kind) {
    var panel = $('panel'), st = S.state, cur = st.current[kind];
    if (st.read_only)
      panel.appendChild(el('div', {class: 'banner warn', text: st.read_only_reason}));
    var src = S.fdata ? S.fdata.source[kind] : st.default_source[kind];
    var text = {
      printer: 'The printer\'s current ' + KIND_NAME[kind] + ', read from its macros' +
        (cur.layout === 'v1.2' || cur.layout === 'v1.1' ? ' (Kiln ' + cur.layout + ')' : '') + '.',
      kiln: 'Kiln\'s default ' + KIND_NAME[kind] + '.',
      default: 'Your default ' + KIND_NAME[kind] + '.',
      file: 'This file\'s own ' + KIND_NAME[kind] + '.'}[src] || '';
    if (!st.use[kind])
      text += ' Kiln\'s own ' + KIND_NAME[kind] + ' runs for your prints: what you ' +
        'save here runs once "Use my ' + USE_LABEL[kind] + '" is on (Settings).';
    panel.appendChild(el('div', {class: 'banner info', text: text}));
    if (cur.note) panel.appendChild(el('div', {class: 'banner warn', text: cur.note}));
    if (!S.file && !st.use[kind] && st.saved[kind] &&
        !same(st.saved[kind], S.work[kind]))
      panel.appendChild(el('div', {class: 'banner info'}, [
        'You have a saved default ' + KIND_NAME[kind] + ' that isn\'t in use. ',
        el('button', {class: 'btn small ghost', text: 'Open it', onclick: function () {
          S.work[kind] = clone(st.saved[kind]); S.open = null; changed(kind);
        }})]));
  }

  function renderPanel() {
    var panel = $('panel');
    panel.innerHTML = '';
    Array.prototype.forEach.call(document.querySelectorAll('#tabs button'), function (b) {
      b.className = b.getAttribute('data-tab') === S.tab ? 'on' : '';
    });
    if (['start', 'swap', 'end'].indexOf(S.tab) >= 0) sequenceBanners(S.tab);
    if (S.tab === 'start' || S.tab === 'end') renderBlocks(S.tab);
    else if (S.tab === 'swap') renderSwap();
    else if (S.tab === 'print') renderPrint();
    else if (S.tab === 'cancel') renderCancel();
    else renderSettings();
  }

  // --- saving ------------------------------------------------------------
  function renderActions() {
    var a = $('actions');
    a.innerHTML = '';
    var kind = S.tab;
    var st = S.state;
    if (['start', 'swap', 'end'].indexOf(kind) >= 0 && !st.read_only) {
      var bad = hasErrors(kind);
      if (S.file)
        a.appendChild(el('button', {class: 'btn', text: 'Save for this file',
          disabled: bad ? true : null, title: bad ? 'Fix the errors first' : null,
          onclick: function () { save('file', kind); }}));
      a.appendChild(el('button', {class: 'btn' + (S.file ? ' ghost' : ''),
        text: 'Save as default', disabled: bad ? true : null,
        title: bad ? 'Fix the errors first' : null,
        onclick: function () { save('default', kind); }}));
      if (edited(kind))
        a.appendChild(el('button', {class: 'btn ghost', text: 'Undo changes',
          onclick: function () {
            S.work[kind] = clone(S.saved[kind]); S.open = null; changed(kind);
          }}));
      if (S.file && S.fdata && S.fdata.source[kind] === 'file')
        a.appendChild(el('button', {class: 'btn ghost', text: 'Use the default for this file',
          onclick: function () { reset('file', kind); }}));
      a.appendChild(el('button', {class: 'btn ghost', text: 'Reset to Kiln\'s default',
        onclick: function () {
          S.work[kind] = clone(st.kiln_defaults[kind]); S.open = null; changed(kind);
          say('Kiln\'s ' + KIND_NAME[kind] + ' loaded: save it as the default ' +
            '(or for this file) to keep it.');
        }}));
    }
    if (['start', 'swap', 'end'].indexOf(kind) >= 0 && st.read_only)
      a.appendChild(el('button', {class: 'btn ghost', text: 'Reset to Kiln\'s default',
        onclick: function () {
          S.work[kind] = clone(st.kiln_defaults[kind]); S.open = null; changed(kind);
        }}));
    if (st.restart_needed && !st.read_only)
      a.appendChild(el('button', {class: 'btn warn', text: 'Apply (restart Klipper)',
        disabled: st.busy ? true : null,
        title: st.busy ? 'Only when the printer is idle' :
          'Klipper restarts to load it; only while the printer is idle', onclick: apply}));
  }

  function save(target, kind) {
    var body = {target: target, kind: kind, sequence: S.work[kind]};
    if (target === 'file') body.filename = S.file;
    api('save', body).then(function () {
      return refresh(true);
    }).then(function () {
      say('Saved ' + (target === 'file' ? 'for ' + S.file : 'as the default') + '. ' +
        (S.state.use[kind] ? 'Apply restarts Klipper to use it (only when the printer is idle).'
          : 'It runs once "Use my ' + USE_LABEL[kind] + '" is on (Settings).'), 'ok');
    }).catch(function (e) { say(e.message, 'error'); });
  }
  function reset(target, kind) {
    var body = {target: target, kind: kind};
    if (target === 'file') body.filename = S.file;
    api('reset', body).then(function () { return refresh(true); })
      .then(function () { say('This file uses the default ' + KIND_NAME[kind] + ' again.', 'ok'); })
      .catch(function (e) { say(e.message, 'error'); });
  }
  function apply() {
    api('apply', {}).then(function () {
      say('Klipper is restarting with the new sequences...', 'ok');
      setTimeout(function () { refresh(true); }, 6000);
    }).catch(function (e) { say(e.message, 'error'); });
  }

  function upload(file) {
    var fd = new FormData();
    fd.append('file', file, file.name);
    fd.append('root', 'gcodes');
    say('Uploading ' + file.name + '...');
    fetch('/server/files/upload', {method: 'POST', body: fd}).then(function (r) {
      if (!r.ok) throw new Error('Upload failed: ' + r.status + ' ' + r.statusText);
      return r.json();
    }).then(function (j) {
      var path = (j.result || j).item ? (j.result || j).item.path : file.name;
      return loadFiles().then(function () { renderFileSelect(); return selectFile(path); });
    }).then(function () { say('Uploaded.', 'ok'); })
      .catch(function (e) { say(e.message, 'error'); });
  }

  function renderAll() {
    renderChips();
    renderFileSelect();
    renderFileInfo();
    renderLane();
    renderPanel();
    renderActions();
  }

  function start() {
    $('file').onchange = function () {
      if (['start', 'swap', 'end'].some(edited) &&
          !window.confirm('Leave your unsaved changes?')) {
        $('file').value = S.file; return;
      }
      S.change = null;
      selectFile($('file').value);
    };
    $('upload').onchange = function () {
      if (this.files && this.files[0]) upload(this.files[0]);
      this.value = '';
    };
    Array.prototype.forEach.call(document.querySelectorAll('#tabs button'), function (b) {
      b.onclick = function () {
        S.tab = b.getAttribute('data-tab');
        S.open = null;
        renderPanel(); renderActions();
      };
    });
    refresh(false).catch(function (e) {
      say('Can\'t reach the printer: ' + e.message, 'error');
    });
  }
  window.KilnSequences = {state: S};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
