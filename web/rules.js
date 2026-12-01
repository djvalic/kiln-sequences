// kiln-sequences: the safety rules in the browser, the same as
// python/kiln_sequences_lib/safety.py (rule ids and logic; the server checks
// again before it saves). tests/test_rules_js.py runs both on the same cases.
//
// This file may be distributed under the terms of the GNU GPLv3 license.
(function (root) {
  'use strict';
  var AMBIENT = 25.0;
  var DEFAULT_CONTEXTS = [[170, 0], [220, 60], [300, 110]];
  var PATH_TEXT = {
    true: ' (when the first colour changes)',
    false: ' (when the first colour is already in the nozzle)'
  };
  var MATERIAL_MIN = {PLA: 180, PETG: 210, ABS: 220, ASA: 220, TPU: 200,
    PA: 240, PC: 250, PVA: 180, HIPS: 220, PET: 210};
  var FAMILIES = ['PETG', 'PLA', 'ABS', 'ASA', 'TPU', 'PET', 'PA', 'PC',
    'PVA', 'HIPS'];

  function family(t) {
    if (!t) return '';
    var words = String(t).toUpperCase().replace(/[+\-_]/g, ' ').split(/\s+/)
      .filter(Boolean);
    var i, j;
    for (i = 0; i < words.length; i++)
      for (j = 0; j < FAMILIES.length; j++)
        if (words[i] === FAMILIES[j]) return FAMILIES[j];
    for (i = 0; i < words.length; i++)
      for (j = 0; j < FAMILIES.length; j++)
        if (words[i].indexOf(FAMILIES[j]) === 0) return FAMILIES[j];
    return '';
  }

  function minExtrude(t, printerMin) {
    return Math.max(printerMin, MATERIAL_MIN[family(t)] || 0);
  }

  // safety.py extrude_mins: [lowest extrusion temperature, why] for what
  // is in the nozzle before (loaded) and after (first) the first-colour
  // change; the file's material is the floor, a slot's can raise it
  function extrudeMins(material, printerMin, slots) {
    var base = minExtrude(material, printerMin);
    var why = material && base > printerMin ?
      ' (' + material + '\'s lowest extrusion temperature)' : '';
    var out = {};
    ['loaded', 'first'].forEach(function (k) {
      var e = slots ? slots[k] : null, v = base, w = why;
      if (e) {
        var m = MATERIAL_MIN[family(e.type)] || 0;
        if (m > v) {
          v = m;
          w = ' (' + e.type + '\'s lowest extrusion temperature, slot ' + e.slot + ')';
        }
      }
      out[k] = [v, w];
    });
    if (!(slots && slots.first)) out.first = out.loaded;
    return out;
  }
  function maxMin(a, b) { return b[0] > a[0] ? b : a; }

  function issue(level, rule, message, block) {
    return {level: level, rule: rule, message: message,
      block: block === undefined ? null : block};
  }

  function temp(v, heater, ctx, s) {
    if (v === 'print') return heater === 'nozzle' ? ctx[0] : ctx[1];
    if (v === 'standby') return Math.min(s.standby_temp, ctx[0]);
    if (v === 'brush') return Math.min(s.brush_temp, ctx[0]);
    if (v === 'off') return 0;
    return Number(v);
  }

  function isNum(v) { return typeof v === 'number'; }

  function checkStart(seq, catalog, fileInfo, limits, defaults, slots) {
    var s = Object.assign({}, defaults || {}, seq.settings || {});
    var issues = [];
    var material = '', contexts, paths;
    var tool = fileInfo ? fileInfo.start_tool : null;
    var hasTool = tool !== null && tool !== undefined && tool >= 0;
    if (fileInfo) {
      var types = fileInfo.types || [];
      if (hasTool && tool < types.length) material = types[tool];
      contexts = [[Number(fileInfo.nozzle || 220), Number(fileInfo.bed || 0)]];
      paths = hasTool ? [true, false] : [false];
    } else {
      contexts = DEFAULT_CONTEXTS;
      paths = [true, false];
    }
    var mins = extrudeMins(material, limits.nozzle_min_extrude,
      fileInfo ? slots : null);
    seq.blocks.forEach(function (b, i) {
      var p = b.params, nm = name(i, b, catalog);
      if (b.type === 'heat') {
        if (p.heater === 'bed') {
          ['target', 'wait_temp'].forEach(function (k) {
            if (p[k] === 'standby' || p[k] === 'brush')
              issues.push(issue('error', 'limits', nm + ': the bed has no ' +
                p[k] + ' temperature (that is the nozzle\'s)', i));
          });
          if (isNum(p.target) && p.target > limits.bed_max)
            issues.push(issue('error', 'limits', nm + ': ' + p.target +
              ' C is above the bed\'s ' + limits.bed_max + ' C', i));
        } else if (isNum(p.target) && p.target > limits.nozzle_max) {
          issues.push(issue('error', 'limits', nm + ': ' + p.target +
            ' C is above the nozzle\'s ' + limits.nozzle_max + ' C', i));
        }
        if (p.wait === 'settle' && p.wait_temp !== 'target' &&
            p.wait_temp !== p.target)
          issues.push(issue('error', 'settle', nm + ': "settle" waits for ' +
            'the temperature the block sets; set Wait for to target', i));
      }
      if (b.type === 'custom')
        issues.push(issue('warning', 'custom', nm + ': not checked; make ' +
          'sure it suits where it is in the sequence', i));
      if (b.type === 'swap' && fileInfo && !hasTool)
        issues.push(issue('warning', 'no_tool', nm + ': the file names no ' +
          'first tool (TOOL=), so nothing is changed', i));
    });
    contexts.forEach(function (ctx) {
      paths.forEach(function (change) {
        issues = issues.concat(walk(seq, catalog, ctx, change, s, mins, paths));
      });
    });
    var seen = {}, out = [];
    issues.forEach(function (it) {
      var k = it.rule + '|' + it.block + '|' + it.message;
      if (!seen[k]) { seen[k] = 1; out.push(it); }
    });
    return mergePaths(out);
  }

  function mergePaths(issues) {
    var by = {}, order = [];
    issues.forEach(function (it) {
      var base = it.message.split(PATH_TEXT[true]).join('')
        .split(PATH_TEXT[false]).join('');
      var k = it.rule + '|' + it.block + '|' + base;
      if (!by[k]) { by[k] = []; order.push([k, base]); }
      by[k].push(it);
    });
    var out = order.map(function (kb) {
      var items = by[kb[0]];
      if (items.length > 1) {
        var it = Object.assign({}, items[0]);
        it.message = kb[1];
        return it;
      }
      return items[0];
    });
    out.sort(function (a, b) {
      var ka = [a.block === null ? 1 : 0, a.block || 0, a.level !== 'error' ? 1 : 0];
      var kb = [b.block === null ? 1 : 0, b.block || 0, b.level !== 'error' ? 1 : 0];
      for (var i = 0; i < 3; i++) if (ka[i] !== kb[i]) return ka[i] - kb[i];
      return 0;
    });
    return out;
  }

  function name(i, b, catalog) {
    return 'Block ' + (i + 1) + ' (' + catalog[b.type].title + ')';
  }

  function walk(seq, catalog, ctx, change, s, mins, paths) {
    var nozzlePrint = ctx[0], bedPrint = ctx[1];
    var st = {homed: false, nozLo: AMBIENT, nozHi: null, bedLo: AMBIENT,
      bedTarget: 0, probed: false};
    var out = [];
    var suffix = paths.length > 1 ? PATH_TEXT[change] : '';
    var cur = change ? mins.loaded : mins.first;
    var standby = Math.min(s.standby_temp, nozzlePrint);
    function err(rule, i, b, msg, level) {
      out.push(issue(level || 'error', rule, name(i, b, catalog) + ': ' + msg +
        suffix, i));
    }
    function probeCheck(i, b) {
      if (st.nozHi === null || st.nozHi > standby + 1)
        err('probe_cold', i, b, 'probes with the nozzle possibly above ' +
          'standby (' + Math.round(standby) + ' C): it would ooze onto the ' +
          'bed. Put a Heat block for the nozzle at standby that waits ' +
          '(settle or cool) before it');
    }
    seq.blocks.forEach(function (b, i) {
      if (b.when === 'change' && !change) return;
      if (b.when === 'no_change' && change) return;
      var cat = catalog[b.type], p = b.params, t = b.type;
      if (t === 'home') { st.homed = true; return; }
      if (cat.moves && !st.homed)
        err('home_first', i, b, 'moves before the printer is homed; put a ' +
          'Home block before it');
      if (t === 'heat') {
        var heater = p.heater;
        if ((p.target === 'standby' || p.target === 'brush') && heater === 'bed')
          return;
        var tgt = temp(p.target, heater, ctx, s);
        if (heater === 'nozzle') {
          st.nozLo = Math.min(st.nozLo, tgt);
          if (st.nozHi !== null) st.nozHi = Math.max(st.nozHi, tgt);
        } else {
          st.bedTarget = tgt;
          st.bedLo = Math.min(st.bedLo, tgt);
        }
        if (p.wait === 'none') return;
        var wt = p.wait_temp === 'target' ? tgt : temp(p.wait_temp, heater, ctx, s);
        if (p.wait === 'reach') {
          if (wt - 1 > tgt)
            err('wait_never', i, b, 'waits for ' + Math.round(wt) + ' C but ' +
              'the heater is set to ' + Math.round(tgt) + ' C: it never gets there');
          if (heater === 'nozzle') st.nozLo = Math.max(st.nozLo, wt - 1);
          else st.bedLo = Math.max(st.bedLo, wt - 1);
        } else if (p.wait === 'cool') {
          if (wt < tgt)
            err('wait_never', i, b, 'waits to cool to ' + Math.round(wt) +
              ' C but the heater holds ' + Math.round(tgt) + ' C: it never gets there');
          if (heater === 'nozzle')
            st.nozHi = st.nozHi === null ? wt : Math.min(st.nozHi, wt);
        } else {
          if (heater === 'nozzle') { st.nozLo = tgt - 1; st.nozHi = tgt + 1; }
          else st.bedLo = tgt - 1;
        }
        return;
      }
      if (t === 'soak') {
        if (bedPrint > 0 && (st.bedTarget !== bedPrint || st.bedLo < bedPrint - 1))
          err('bed_soak', i, b, 'the bed isn\'t at its print temperature ' +
            'yet; put a Heat block for the bed that waits (reach) before the soak');
        if (p.mode === 'probe') probeCheck(i, b);
        return;
      }
      if (cat.extrudes) {
        var need = t === 'swap' ? maxMin(cur, mins.first) : cur;
        if (st.nozLo < need[0] - 1)
          err('hot_extrude', i, b, 'the nozzle may be below ' + Math.round(need[0]) +
            ' C here' + need[1] + '; put a Heat block for the nozzle that waits before it');
      }
      if (cat.probes) { probeCheck(i, b); st.probed = true; }
      if (t === 'prime_line' && !st.probed)
        err('probe_first', i, b, 'comes before any Z check or bed mesh; ' +
          'the nozzle height isn\'t known yet');
      if (t === 'swap') {
        if (st.nozHi !== null) st.nozHi = Math.max(st.nozHi, nozzlePrint);
        cur = mins.first;
      }
    });
    if (!st.probed)
      out.push(issue('error', 'probe_first', 'The print starts without a Z ' +
        'check or bed mesh in the sequence' + suffix));
    if (nozzlePrint < cur[0] - 1)
      out.push(issue('error', 'hot_extrude', 'The print temperature (' +
        Math.round(nozzlePrint) + ' C) is below ' + Math.round(cur[0]) + ' C' + cur[1] +
        ': the first layer would push it through too cold. Map the tool to a ' +
        'slot with the file\'s material (IFS lane) or print hotter' + suffix));
    else if (st.nozLo < Math.max(cur[0], nozzlePrint) - 1)
      out.push(issue('error', 'hot_extrude', 'The print would start before ' +
        'the nozzle is at its print temperature: end with a Heat block for ' +
        'the nozzle that waits' + suffix));
    if (bedPrint > 0 && st.bedLo < bedPrint - 1)
      out.push(issue('warning', 'bed_cold_start', 'The print would start ' +
        'before the bed is at its temperature' + suffix));
    if (!st.homed)
      out.push(issue('error', 'home_first', 'The sequence never homes the ' +
        'printer' + suffix));
    return out;
  }

  function checkEnd(seq, catalog) {
    var issues = [], off = {nozzle: false, bed: false};
    seq.blocks.forEach(function (b, i) {
      if (b.type === 'heaters_off') {
        var w = b.params.which;
        if (w === 'both' || w === 'nozzle') off.nozzle = true;
        if (w === 'both' || w === 'bed') off.bed = true;
      }
      if (b.type === 'custom')
        issues.push(issue('warning', 'custom', name(i, b, catalog) + ': not checked', i));
    });
    ['nozzle', 'bed'].forEach(function (h) {
      if (!off[h])
        issues.push(issue('warning', 'heaters_on', 'The ' + h + ' heater ' +
          'stays on after the print (the idle timeout switches it off later)'));
    });
    return issues;
  }

  // slots: the file's start materials (safety.py / ifslane.start_materials)
  function check(seq, catalog, fileInfo, limits, defaults, slots) {
    if (seq.kind === 'start')
      return checkStart(seq, catalog, fileInfo, limits, defaults, slots || null);
    if (seq.kind === 'end') return checkEnd(seq, catalog);
    return [];
  }

  var api = {check: check, family: family, minExtrude: minExtrude,
    extrudeMins: extrudeMins};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.KilnRules = api;
})(this);
