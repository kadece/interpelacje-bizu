"use strict";
// Lista pism klubu: rocznik (hero), rodzaj (zakładki), filtry-pigułki, wyszukiwarka,
// kafelki i statystyki liczone na tych samych filtrach. Stan trzymany w adresie URL.

var MULTI = ["radny", "status", "obszar", "temat"];
var state = { rok: "", typ: "", radny: [], status: [], obszar: [], temat: [], q: "" };
var docs = [];

var STATUS_LABEL = { "udzielono": "udzielono", "brak": "brak odpowiedzi" };
var TYP_LABEL = { "": "Wszystkie", "interpelacja": "Interpelacje", "zapytanie": "Zapytania", "wniosek": "Wnioski" };
var MONTHS = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];

var collator = new Intl.Collator("pl", { numeric: true, sensitivity: "base" });

function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

// polska typografia: twarda spacja po jednoliterowych wyrazach i skrótach (sieroty)
// oraz między dwoma ostatnimi wyrazami (wdowy) - to samo robi pipeline/typografia.py
function typo(value, widow) {
  var s = String(value == null ? "" : value)
    .replace(/(^|[\s(„"])([aiouwzAIOUWZ]) (?=\S)/g, "$1$2 ")
    .replace(/(^|[\s(„"])([aiouwzAIOUWZ]) (?=\S)/g, "$1$2 ")
    .replace(/(^|\s)(nr|Nr|ul\.|al\.|Al\.|pl\.|os\.|ok\.|np\.|św\.|im\.|pkt) (?=\S)/g, "$1$2 ");
  if (widow && s.split(/\s+/).length >= 4) s = s.replace(/(\S) (\S{1,14})\s*$/, "$1 $2");
  return s;
}

function plain(text) {
  return String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ł/g, "l");
}

function statusOf(doc) { return doc.status === "udzielono" ? "udzielono" : "brak"; }

function values(doc, key) {
  if (key === "rok") return [(doc.data || "").slice(0, 4)];
  if (key === "typ") return [doc.typ || ""];
  if (key === "status") return [statusOf(doc)];
  if (key === "radny") return doc.radni || [];
  if (key === "obszar") return doc.obszary || [];
  if (key === "temat") return (doc.tematy || []).filter(function (t) { return t !== "inne"; });
  if (key === "miejsca") return doc.miejsca || [];
  return [];
}

// czy pismo przechodzi przez filtry; `skip` pomija jeden filtr (do liczników przy pigułkach)
function passes(doc, skip) {
  if (skip !== "rok" && state.rok && values(doc, "rok")[0] !== state.rok) return false;
  if (skip !== "typ" && state.typ && doc.typ !== state.typ) return false;
  for (var i = 0; i < MULTI.length; i++) {
    var key = MULTI[i];
    if (key === skip || !state[key].length) continue;
    var own = values(doc, key);
    if (!own.some(function (v) { return state[key].indexOf(v) >= 0; })) return false;
  }
  if (state.q && doc._hay.indexOf(state.q) < 0) return false;
  return true;
}

function countBy(list, key) {
  var counts = {};
  list.forEach(function (doc) {
    values(doc, key).forEach(function (v) { if (v) counts[v] = (counts[v] || 0) + 1; });
  });
  return counts;
}

// ------------------------------------------------------------------ pigułki

function buildChips() {
  MULTI.forEach(function (key) {
    var row = document.querySelector('.filter-row[data-filter="' + key + '"]');
    var all = Object.keys(countBy(docs, key));
    if (key === "status") all = ["udzielono", "brak"];
    else all.sort(collator.compare);
    if (!all.length) { row.hidden = true; return; }
    row.insertAdjacentHTML("beforeend", all.map(function (v) {
      return '<button type="button" class="chip" data-key="' + key + '" data-value="' + esc(v) + '" aria-pressed="false">' +
        esc(STATUS_LABEL[v] || v) + ' <span class="c"></span></button>';
    }).join(""));
  });
  document.querySelector(".filters").addEventListener("click", function (event) {
    var chip = event.target.closest(".chip");
    if (chip) toggle(chip.getAttribute("data-key"), chip.getAttribute("data-value"));
  });
}

function toggle(key, value) {
  var list = state[key];
  var index = list.indexOf(value);
  if (index >= 0) list.splice(index, 1); else list.push(value);
  render();
}

function buildTabs() {
  var tabs = document.getElementById("tabs");
  var present = Object.keys(countBy(docs, "typ"));
  var order = ["", "interpelacja", "zapytanie", "wniosek"].filter(function (t) { return !t || present.indexOf(t) >= 0; });
  tabs.innerHTML = order.map(function (t) {
    return '<button type="button" class="tab" role="tab" data-typ="' + t + '">' + TYP_LABEL[t] + ' <span class="c"></span></button>';
  }).join("");
  tabs.addEventListener("click", function (event) {
    var tab = event.target.closest(".tab");
    if (!tab) return;
    state.typ = tab.getAttribute("data-typ");
    render();
  });
  document.getElementById("years").addEventListener("click", function (event) {
    var yr = event.target.closest(".yr");
    if (!yr) return;
    state.rok = yr.getAttribute("data-year");
    render();
  });
}

// -------------------------------------------------------------- statystyki

var tip;

function showTip(event, html) {
  var panel = tip.parentNode.getBoundingClientRect();
  tip.innerHTML = html;
  tip.hidden = false;
  var x = event.clientX - panel.left + 12;
  var maxX = panel.width - tip.offsetWidth - 8;
  tip.style.left = Math.max(8, Math.min(x, maxX)) + "px";
  tip.style.top = (event.clientY - panel.top - tip.offsetHeight - 12) + "px";
}

function hideTip() { tip.hidden = true; }

function barChart(id, key, list, limit) {
  var counts = countBy(list, key);
  var entries = Object.keys(counts).map(function (k) { return [k, counts[k]]; });
  entries.sort(function (a, b) { return b[1] - a[1] || collator.compare(a[0], b[0]); });
  if (limit) entries = entries.slice(0, limit);
  var box = document.getElementById(id);
  if (!entries.length) { box.innerHTML = '<p class="none">Brak danych dla wybranych filtrów.</p>'; return; }
  var max = entries[0][1];
  var total = list.length || 1;
  var filterable = MULTI.indexOf(key) >= 0;
  box.innerHTML = entries.map(function (entry) {
    var label = STATUS_LABEL[entry[0]] || entry[0];
    var pressed = filterable && state[key].indexOf(entry[0]) >= 0;
    var share = Math.round(100 * entry[1] / total);
    var name = esc(label) + ": " + entry[1] + " pism (" + share + "%)";
    return '<button type="button" class="bar-row" data-key="' + key + '" data-value="' + esc(entry[0]) + '"' +
      (filterable ? ' aria-pressed="' + pressed + '"' : "") + ' aria-label="' + name + '"' +
      ' data-tip="' + esc("<b>" + esc(label) + "</b><br>" + entry[1] + " pism · " + share + "% wybranych") + '">' +
      '<span class="name">' + esc(label) + '</span>' +
      '<span class="track"><span class="fill" style="width:' + (100 * entry[1] / max).toFixed(1) + '%"></span></span>' +
      '<span class="val">' + entry[1] + "</span></button>";
  }).join("");
}

function timeChart(list) {
  var box = document.getElementById("chart-time");
  var axis = document.getElementById("chart-time-axis");
  var months = docs.map(function (d) { return (d.data || "").slice(0, 7); }).filter(Boolean).sort();
  if (!months.length) { box.innerHTML = ""; axis.innerHTML = ""; return; }
  // pełny zakres kadencji w danych (także puste miesiące), żeby przerwy były widoczne
  var first = months[0].split("-").map(Number), last = months[months.length - 1].split("-").map(Number);
  var keys = [];
  for (var y = first[0], m = first[1]; y < last[0] || (y === last[0] && m <= last[1]); m++) {
    if (m > 12) { m = 1; y++; }
    keys.push(y + "-" + (m < 10 ? "0" : "") + m);
  }
  var counts = {};
  list.forEach(function (d) { var k = (d.data || "").slice(0, 7); if (k) counts[k] = (counts[k] || 0) + 1; });
  var max = Math.max.apply(null, keys.map(function (k) { return counts[k] || 0; }).concat([1]));
  box.innerHTML = keys.map(function (k) {
    var n = counts[k] || 0;
    var parts = k.split("-");
    var label = MONTHS[Number(parts[1]) - 1] + " " + parts[0];
    return '<div class="col' + (n ? "" : " is-zero") + '" tabindex="0" aria-label="' + label + ": " + n + ' pism"' +
      ' data-tip="' + esc("<b>" + label + "</b><br>" + n + " pism") + '">' +
      '<span style="height:' + (n ? Math.max(2, 100 * n / max) : 1) + '%"></span></div>';
  }).join("");
  var fmt = function (k) { var p = k.split("-"); return MONTHS[Number(p[1]) - 1] + " " + p[0]; };
  axis.innerHTML = "<span>" + fmt(keys[0]) + "</span><span>najwięcej w miesiącu: " + max + "</span><span>" +
    fmt(keys[keys.length - 1]) + "</span>";
}

function renderStats(list) {
  timeChart(list);
  barChart("chart-obszar", "obszar", list);
  barChart("chart-temat", "temat", list, 10);
  barChart("chart-radny", "radny", list);
  barChart("chart-miejsca", "miejsca", list, 10);
}

function setupStats() {
  tip = document.getElementById("tip");
  var body = document.getElementById("stats-body");
  body.addEventListener("click", function (event) {
    var row = event.target.closest(".bar-row");
    if (row && MULTI.indexOf(row.getAttribute("data-key")) >= 0) {
      toggle(row.getAttribute("data-key"), row.getAttribute("data-value"));
    } else if (row && row.getAttribute("data-key") === "miejsca") {
      // miejsca nie mają własnego filtra - wpisujemy nazwę do wyszukiwarki
      var search = document.getElementById("search");
      search.value = row.getAttribute("data-value");
      state.q = plain(search.value);
      render();
    }
  });
  body.addEventListener("mousemove", function (event) {
    var target = event.target.closest("[data-tip]");
    if (target) showTip(event, target.getAttribute("data-tip")); else hideTip();
  });
  body.addEventListener("mouseleave", hideTip);
  body.addEventListener("focusin", function (event) {
    var target = event.target.closest("[data-tip]");
    if (!target) return;
    var rect = target.getBoundingClientRect();
    showTip({ clientX: rect.left + rect.width / 2, clientY: rect.top }, target.getAttribute("data-tip"));
  });
  body.addEventListener("focusout", hideTip);
  var toggleBtn = document.getElementById("stats-toggle");
  var panel = toggleBtn.closest(".stats-panel");
  var collapsed = false;
  try { collapsed = localStorage.getItem("bizu-stats-collapsed") === "1"; } catch (e) { /* brak pamięci */ }
  function apply() {
    panel.classList.toggle("is-collapsed", collapsed);
    toggleBtn.textContent = collapsed ? "rozwiń" : "zwiń";
    toggleBtn.setAttribute("aria-expanded", String(!collapsed));
  }
  toggleBtn.addEventListener("click", function () {
    collapsed = !collapsed;
    try { localStorage.setItem("bizu-stats-collapsed", collapsed ? "1" : "0"); } catch (e) { /* brak pamięci */ }
    apply();
  });
  apply();
}

// ------------------------------------------------------------------ render

function renderTable(list) {
  var tbody = document.getElementById("list");
  tbody.innerHTML = list.map(function (doc) {
    var tags = (doc.obszary || []).concat(values(doc, "temat"))
      .map(function (v) { return '<span class="tag">' + esc(v) + "</span>"; }).join("");
    var answered = statusOf(doc) === "udzielono";
    return '<tr data-href="' + esc(doc.pismo_url) + '">' +
      '<td class="date">' + esc(doc.data || "") + "</td>" +
      '<td class="nr"><a href="' + esc(doc.pismo_url) + '">nr ' + esc(doc.numer) + '</a><span class="typ">' + esc(doc.typ || "") + "</span></td>" +
      '<td class="wide">' + esc(typo(doc.temat, true)) +
      (doc.podsumowanie ? '<div class="summary-line">' + esc(typo(doc.podsumowanie, true)) + "</div>" : "") +
      (tags ? '<div class="tags">' + tags + "</div>" : "") + "</td>" +
      '<td class="mid">' + esc(doc.radny || "") + "</td>" +
      '<td class="st"><span class="badge ' + (answered ? "ok" : "no") + '">' + (answered ? "udzielono" : "brak") + "</span></td></tr>";
  }).join("");
  document.getElementById("empty").hidden = list.length > 0;
}

function render() {
  var list = docs.filter(function (d) { return passes(d); });

  // rocznik, zakładki i pigułki: liczniki przy pozostałych filtrach
  Array.prototype.forEach.call(document.querySelectorAll(".yr"), function (yr) {
    var year = yr.getAttribute("data-year");
    yr.setAttribute("aria-selected", String(year === state.rok));
    var n = docs.filter(function (d) { return passes(d, "rok") && (!year || values(d, "rok")[0] === year); }).length;
    yr.querySelector(".c").textContent = n;
  });
  var byTyp = countBy(docs.filter(function (d) { return passes(d, "typ"); }), "typ");
  var typTotal = docs.filter(function (d) { return passes(d, "typ"); }).length;
  Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (tab) {
    var t = tab.getAttribute("data-typ");
    var n = t ? (byTyp[t] || 0) : typTotal;
    tab.setAttribute("aria-selected", String(t === state.typ));
    tab.classList.toggle("is-empty", !n);
    tab.querySelector(".c").textContent = n;
  });
  MULTI.forEach(function (key) {
    var counts = countBy(docs.filter(function (d) { return passes(d, key); }), key);
    Array.prototype.forEach.call(document.querySelectorAll('.chip[data-key="' + key + '"]'), function (chip) {
      var v = chip.getAttribute("data-value");
      chip.setAttribute("aria-pressed", String(state[key].indexOf(v) >= 0));
      chip.classList.toggle("is-empty", !counts[v]);
      chip.querySelector(".c").textContent = counts[v] || 0;
    });
  });

  var answered = list.filter(function (d) { return statusOf(d) === "udzielono"; }).length;
  document.querySelector('[data-kpi="total"]').textContent = list.length;
  document.querySelector('[data-kpi="answered"]').textContent = answered;
  document.querySelector('[data-kpi="pending"]').textContent = list.length - answered;
  document.querySelector('[data-kpi="share"]').textContent = (list.length ? Math.round(100 * answered / list.length) : 0) + "%";

  var active = state.rok || state.typ || state.q || MULTI.some(function (k) { return state[k].length; });
  document.getElementById("clear").hidden = !active;
  document.getElementById("list-title").textContent = (TYP_LABEL[state.typ] || "Wszystkie") + (state.typ ? "" : " pisma") +
    (state.rok ? " · " + state.rok : "");
  document.getElementById("count").textContent = list.length + " z " + docs.length;

  renderStats(list);
  renderTable(list);

  var params = new URLSearchParams();
  if (state.rok) params.set("rok", state.rok);
  if (state.typ) params.set("typ", state.typ);
  MULTI.forEach(function (key) { state[key].forEach(function (v) { params.append(key, v); }); });
  var search = document.getElementById("search").value.trim();
  if (search) params.set("q", search);
  var suffix = params.toString();
  window.history.replaceState(null, "", suffix ? "?" + suffix : window.location.pathname);
}

function init() {
  fetch("data/index.json").then(function (response) { return response.json(); }).then(function (data) {
    docs = data;
    docs.forEach(function (d) {
      d._hay = plain([d.temat, d.radny, d.podsumowanie, d.typ, "nr " + d.numer, d.numer,
        (d.obszary || []).join(" "), (d.tematy || []).join(" "), (d.miejsca || []).join(" ")].join(" "));
    });
    buildTabs();
    buildChips();
    setupStats();

    var params = new URLSearchParams(window.location.search);
    state.rok = params.get("rok") || "";
    state.typ = params.get("typ") || "";
    MULTI.forEach(function (key) { state[key] = params.getAll(key).filter(Boolean); });
    var search = document.getElementById("search");
    search.value = params.get("q") || "";
    state.q = plain(search.value.trim());
    search.addEventListener("input", function () { state.q = plain(search.value.trim()); render(); });

    document.getElementById("clear").addEventListener("click", function () {
      state.rok = ""; state.typ = ""; state.q = "";
      MULTI.forEach(function (key) { state[key] = []; });
      search.value = "";
      render();
    });
    document.getElementById("list").addEventListener("click", function (event) {
      if (event.target.closest("a")) return;
      var row = event.target.closest("tr[data-href]");
      if (row) window.location.href = row.getAttribute("data-href");
    });
    render();
  });
}

init();
