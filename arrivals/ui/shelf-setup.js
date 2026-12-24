/* Shelving setup wizard: pure helpers (no DOM). Grid maths, a mirror of shelf/layout.py validate(), and plain-language
   sentences for the preview. The server is the judge (POST /shelves/layout validates again); this only lets the page
   say what is wrong before asking. Used by shelf-setup.html and tested with: node --test arrivals/tests/js */
(function (root) {
  "use strict";
  var LIMITS = { units: [1, 10], dim: [1, 8], capacity: [20, 120], newCount: [0, 120] };
  var DEFAULT_CAPACITY = 60, DEFAULT_NEW = 50;
  var NAME_OK = /^[A-Za-z0-9]{0,3}[A-Za-z]$/;
  var LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

  function unitName(i) { return LETTERS.charAt(i % 26); }
  function isInt(v, lo, hi) { return typeof v === "number" && isFinite(v) && Math.floor(v) === v && v >= lo && v <= hi; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }

  function defaultUnit(taken) {
    var name = "A";
    for (var i = 0; i < 26; i++) { if ((taken || []).indexOf(unitName(i)) < 0) { name = unitName(i); break; } }
    return { name: name, cols: 3, rows: 2, order: "columns" };
  }
  /* n units: keeps the first ones as they are, adds default ones (names not yet taken), or drops from the end */
  function resizeUnits(units, n) {
    n = Math.max(LIMITS.units[0], Math.min(LIMITS.units[1], Math.floor(n) || 1));
    var out = units.slice(0, n);
    while (out.length < n) out.push(defaultUnit(out.map(function (u) { return u.name; })));
    return out;
  }

  /* Cubes of one unit in reading order as [column, row] pairs. "columns": top to bottom, then the next column to the right.
     "rows": left to right, then the next row down. Same as shelf/layout.py positions(). */
  function unitPositions(u) {
    var out = [], c, r;
    if (u.order === "rows") { for (r = 1; r <= u.rows; r++) for (c = 1; c <= u.cols; c++) out.push([c, r]); }
    else { for (c = 1; c <= u.cols; c++) for (r = 1; r <= u.rows; r++) out.push([c, r]); }
    return out;
  }
  function code(u, c, r) { return u.name + c + "." + r; }
  function cubeCodes(units) {
    var out = [];
    units.forEach(function (u) { unitPositions(u).forEach(function (p) { out.push(code(u, p[0], p[1])); }); });
    return out;
  }
  /* The cells of one unit in display order (row by row, left to right) with the number each crate gets in reading order. */
  function gridCells(u) {
    var num = {};
    unitPositions(u).forEach(function (p, i) { num[p[0] + "." + p[1]] = i + 1; });
    var out = [], r, c;
    for (r = 1; r <= u.rows; r++) for (c = 1; c <= u.cols; c++) out.push({ col: c, row: r, n: num[c + "." + r], code: code(u, c, r) });
    return out;
  }
  function totalCrates(units) { return units.reduce(function (a, u) { return a + (u.cols > 0 && u.rows > 0 ? u.cols * u.rows : 0); }, 0); }
  function shelfCapacity(st) {
    return Math.max(0, totalCrates(st.units) - (st.newArrivals && st.newArrivals.on ? 1 : 0)) * st.capacity;
  }

  var OWNER_UNITS = JSON.stringify([{ name: "A", cols: 5, rows: 2, order: "columns" }, { name: "B", cols: 4, rows: 4, order: "columns" }, { name: "C", cols: 1, rows: 4, order: "columns" }]);
  function shape(st) { return JSON.stringify([st.units, st.newArrivals && st.newArrivals.on ? st.newArrivals.cube : null]); }

  /* page state <-> layout JSON. `keep` carries what the wizard has no questions for (multi, preset). */
  function fromLayout(l) {
    var na = l.new_arrivals;
    var st = {
      units: (l.units || []).map(function (u) { return { name: u.name, cols: u.cols, rows: u.rows, order: u.order || "columns" }; }),
      capacity: l.capacity == null ? DEFAULT_CAPACITY : l.capacity,
      newArrivals: na ? { on: true, cube: na.cube, count: na.count == null ? DEFAULT_NEW : na.count } : { on: false, cube: "", count: DEFAULT_NEW },
      keep: { multi: l.multi, preset: l.preset }
    };
    st.keep.shape = shape(st);          // the preset is only true while the units and the new-arrivals crate are untouched
    return st;
  }
  function toLayout(st) {
    var l = { version: 1, capacity: st.capacity, units: st.units.map(function (u) { return { name: u.name, cols: u.cols, rows: u.rows, order: u.order }; }) };
    if (st.newArrivals && st.newArrivals.on) l.new_arrivals = { cube: st.newArrivals.cube, count: st.newArrivals.count };
    var k = st.keep || {};
    if (k.multi) l.multi = k.multi;
    if (k.preset && k.shape === shape(st)) l.preset = k.preset;
    return l;
  }

  /* Mirror of layout.py validate(): [{field, message}], empty when fine. Fields: units, capacity, unit-<i>-name|cols|rows|order, newCube, newCount. */
  function validate(st) {
    var errs = [], seen = {}, unitsOk = true;
    function bad(field, message) { errs.push({ field: field, message: message }); }
    if (!isInt(st.capacity, LIMITS.capacity[0], LIMITS.capacity[1])) bad("capacity", "Records per crate must be a whole number from 20 to 120.");
    if (!Array.isArray(st.units) || st.units.length < 1 || st.units.length > 10) { bad("units", "A shelf set-up has 1 to 10 shelves."); return errs; }
    st.units.forEach(function (u, i) {
      var label = "Shelf " + (u.name || i + 1);
      if (typeof u.name !== "string" || !NAME_OK.test(u.name)) { bad("unit-" + i + "-name", "Shelf " + (i + 1) + ": the name must be 1 to 4 letters or digits, ending in a letter."); unitsOk = false; }
      else if (seen[u.name]) { bad("unit-" + i + "-name", "The shelf name " + u.name + " is used twice."); unitsOk = false; }
      else seen[u.name] = 1;
      if (!isInt(u.cols, 1, 8)) { bad("unit-" + i + "-cols", label + ": columns must be a whole number from 1 to 8."); unitsOk = false; }
      if (!isInt(u.rows, 1, 8)) { bad("unit-" + i + "-rows", label + ": rows must be a whole number from 1 to 8."); unitsOk = false; }
      if (u.order !== "columns" && u.order !== "rows") { bad("unit-" + i + "-order", label + ": the reading order must be columns or rows."); unitsOk = false; }
    });
    var na = st.newArrivals;
    if (na && na.on) {
      if (unitsOk) {
        var codes = cubeCodes(st.units);
        if (codes.length < 2) bad("newCube", "A crate for records to file needs at least two crates in total.");
        else if (codes.indexOf(na.cube) < 0) bad("newCube", "The crate for records to file must be one of your crates, e.g. " + codes[0] + ".");
      }
      if (!isInt(na.count, LIMITS.newCount[0], LIMITS.newCount[1])) bad("newCount", "The number of records to file must be a whole number from 0 to 120.");
    }
    return errs;
  }

  /* "Keep my current shelves (owner layout)" is the first choice when the saved layout is the owner preset, or when there is
     a shelf plan but no layout yet. layout = the saved layout JSON or null. */
  function offerOwner(layout, hadPlan) {
    if (layout) return layout.preset === "owner";
    return !!hadPlan;
  }
  /* what the wizard POSTs: preview = validate and count only (save:false), create = save the layout */
  function layoutRequest(st, save) { return { layout: toLayout(st), save: !!save }; }

  function fill(count, capacity) {
    var pct = capacity > 0 ? Math.min(100, Math.round(count / capacity * 100)) : 0;
    return { pct: pct, over: capacity > 0 && count > capacity, empty: count === 0 };
  }

  /* The server's preview report as sentences: {summary, moves (or null), warnings[], notes[]}.
     Warnings need a decision (too full, nowhere to go); notes are information. */
  function describePreview(rep, opts) {
    opts = opts || {};
    var n = rep.releases || 0, k = (rep.cubes || []).length, warnings = [], notes = [], moves = null;
    var summary = n ? plural(n, "release") + " in " + plural(k, "crate") + "." : "No releases yet: the crates will stay empty until records arrive.";
    var over = rep.over_capacity || [];
    if (over.length) warnings.push((over.length === 1 ? "Crate " : "Crates ") + over.join(", ") + (over.length === 1 ? " holds" : " hold") + " more than " + (opts.capacity || "the") + " records" +
      (opts.capacity ? "" : " it is meant for") + ". Add a crate, or raise the number of records per crate.");
    var un = rep.unplaced || [];
    if (un.length) warnings.push(plural(un.length, "release") + " would have no crate. Add crates so everything has a place.");
    var stale = Object.keys(rep.stale_pins || {}).length;
    if (stale) warnings.push(plural(stale, "release") + " you moved by hand " + (stale === 1 ? "is" : "are") + " gone from the collection or point" + (stale === 1 ? "s" : "") + " at a crate that no longer exists; the move will be ignored.");
    if (rep.empty_cubes) notes.push(plural(rep.empty_cubes, "crate") + " will stay empty.");
    if (opts.hadPlan) {
      var parts = [];
      if (rep.moved_from_current) parts.push(plural(rep.moved_from_current, "release") + " would move to a different crate");
      if (rep.new_in_plan) parts.push(plural(rep.new_in_plan, "new release") + " would be added");
      if (rep.gone_from_plan) parts.push(plural(rep.gone_from_plan, "release") + " in your current plan " + (rep.gone_from_plan === 1 ? "is" : "are") + " no longer in the collection and would be dropped");
      moves = parts.length ? parts.join("; ") + "." : "Nothing would move: this layout gives the same plan as today.";
    }
    return { summary: summary, moves: moves, warnings: warnings, notes: notes };
  }

  var api = { LIMITS: LIMITS, DEFAULT_CAPACITY: DEFAULT_CAPACITY, DEFAULT_NEW: DEFAULT_NEW, unitName: unitName, defaultUnit: defaultUnit, resizeUnits: resizeUnits,
    cubeCodes: cubeCodes, gridCells: gridCells, totalCrates: totalCrates, shelfCapacity: shelfCapacity, fromLayout: fromLayout, toLayout: toLayout,
    validate: validate, offerOwner: offerOwner, layoutRequest: layoutRequest, fill: fill, describePreview: describePreview, plural: plural };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ShelfSetup = api;
})(typeof window !== "undefined" ? window : this);
