"use strict";

/* ───────── config ───────── */

const TYPE_INFO = {
  Earthquake: { label: "Earthquakes", one: "Earthquake",        color: "#C2272D" },
  Tsunami:    { label: "Tsunamis",    one: "Tsunami",           color: "#1E6FA8" },
  Volcano:    { label: "Eruptions",   one: "Volcanic eruption", color: "#6A2C91" },
  Wildfire:   { label: "Wildfires",   one: "Wildfire",          color: "#C98A0F" },
};
const TYPES = Object.keys(TYPE_INFO);
const BASEMAP = { land: "#EEF0EC", water: "#C9D6DD", border: "#AEB9B4" };
const LIST_LIMIT = 200;
const DAY = 864e5;
const MOBILE = window.matchMedia("(max-width: 760px)");
const REDUCE_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ───────── state ───────── */

const state = {
  events: [],
  byId: new Map(),
  types: new Set(TYPES),
  days: 365,
  query: "",
  sort: "date",
  selectedId: null,
  replayUntil: Infinity,   // during the opening replay, events after this time stay hidden
  now: Date.now(),
  updatedAt: null,
  firstLoad: true,
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};

/* ───────── formatting ───────── */

const fmtDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fmtDateTime = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
});
const fmtShort = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const nf = new Intl.NumberFormat("en-GB");

// NOAA only gives a day, not a time, so never show "3 hours ago" for those.
const hasTime = (e) => e.source !== "NOAA";

function relative(ms) {
  const diff = ms - Date.now();
  const abs = Math.abs(diff);
  if (abs < 3600e3) return rtf.format(Math.round(diff / 60e3), "minute");
  if (abs < DAY) return rtf.format(Math.round(diff / 3600e3), "hour");
  if (abs < 7 * DAY) return rtf.format(Math.round(diff / DAY), "day");
  return null;
}

function whenShort(e) {
  return (hasTime(e) && relative(e.t)) || fmtDate.format(e.t);
}

function coords(lat, lon) {
  const ns = lat >= 0 ? "N" : "S";
  const ew = lon >= 0 ? "E" : "W";
  return `${Math.abs(lat).toFixed(2)}° ${ns}, ${Math.abs(lon).toFixed(2)}° ${ew}`;
}

function plural(n, word) {
  return `${nf.format(n)} ${word}${n === 1 ? "" : "s"}`;
}

/* ───────── filtering ───────── */

const inRange = (e) => e.t >= state.now - state.days * DAY && e.t <= state.replayUntil;
const matchesQuery = (e) => !state.query || e.title.toLowerCase().includes(state.query);

function visibleEvents() {
  return state.events.filter((e) => state.types.has(e.type) && inRange(e) && matchesQuery(e));
}

/* ───────── map ───────── */

let mapReady = false;
const map = new maplibregl.Map({
  container: "map",
  style: "https://basemaps.cartocdn.com/gl/positron-nolabels-gl-style/style.json",
  center: [-40, 22],                 // Atlantic: the Americas, Europe and Africa in one view
  zoom: MOBILE.matches ? 1.2 : 2.1,
  minZoom: 0.8,
  maxZoom: 9,
  attributionControl: { compact: true },
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

function applyPadding() {
  map.setPadding(MOBILE.matches
    ? { top: 0, left: 0, right: 0, bottom: Math.round(window.innerHeight * 0.52) }
    : { top: 0, left: 388, right: 0, bottom: 0 });
}

// Recolour the CARTO basemap into the atlas palette and hide everything that isn't coast or border.
function restyleBasemap() {
  for (const layer of map.getStyle().layers) {
    const id = layer.id;
    try {
      if (layer.type === "background") {
        map.setPaintProperty(id, "background-color", BASEMAP.land);
      } else if (layer.type === "fill" && /water/.test(id)) {
        map.setPaintProperty(id, "fill-color", BASEMAP.water);
      } else if (layer.type === "line" && /boundary|admin/.test(id)) {
        map.setPaintProperty(id, "line-color", BASEMAP.border);
      } else if (/landcover|landuse|park|building|aeroway|road|tunnel|bridge|rail|waterway|highway|shadow/.test(id)) {
        map.setLayoutProperty(id, "visibility", "none");
      }
    } catch (err) {
      /* a layer we don't know about; leave it as it is */
    }
  }
}

const colorExpr = ["match", ["get", "type"], ...TYPES.flatMap((t) => [t, TYPE_INFO[t].color]), "#5F6E74"];
const selected = ["boolean", ["feature-state", "selected"], false];

map.on("style.load", () => {
  map.setProjection({ type: "globe" });
  restyleBasemap();
});

map.on("load", () => {
  applyPadding();
  map.addSource("events", { type: "geojson", data: { type: "FeatureCollection", features: [] } });

  // soft halo under the strongest events
  map.addLayer({
    id: "events-halo",
    type: "circle",
    source: "events",
    filter: [">", ["get", "s"], 0.4],
    paint: {
      "circle-color": colorExpr,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["*", ["get", "s"], 24], 6, ["*", ["get", "s"], 60]],
      "circle-opacity": ["*", 0.22, ["get", "s"]],
      "circle-blur": 0.7,
    },
  });

  map.addLayer({
    id: "events-dots",
    type: "circle",
    source: "events",
    layout: { "circle-sort-key": ["-", 1, ["get", "s"]] },   // small events draw on top of big ones
    paint: {
      "circle-color": colorExpr,
      "circle-radius": ["interpolate", ["linear"], ["zoom"],
        1, ["+", 3.5, ["*", ["get", "s"], 9]],
        6, ["+", 5, ["*", ["get", "s"], 22]]],
      "circle-opacity": 0.88,
      "circle-stroke-color": ["case", selected, "#16242C", "#FCFCFB"],
      "circle-stroke-width": ["case", selected, 2.5, 1],
    },
  });

  const tip = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10, maxWidth: "260px" });

  map.on("mousemove", "events-dots", (ev) => {
    map.getCanvas().style.cursor = "pointer";
    const e = state.byId.get(ev.features[0].properties.id);
    if (!e) return;
    const body = el("div");
    body.append(el("div", "map-tip-title", e.title),
                el("div", "map-tip-meta", `${TYPE_INFO[e.type].one}, ${e.magnitude_label}, ${whenShort(e)}`));
    tip.setLngLat([e.lon, e.lat]).setDOMContent(body).addTo(map);
  });
  map.on("mouseleave", "events-dots", () => {
    map.getCanvas().style.cursor = "";
    tip.remove();
  });
  map.on("click", (ev) => {
    const hit = map.queryRenderedFeatures(ev.point, { layers: ["events-dots"] })[0];
    select(hit ? hit.properties.id : null, { fly: false });
  });

  mapReady = true;
  render();
});

MOBILE.addEventListener("change", () => mapReady && applyPadding());

function updateMap(list) {
  if (!mapReady) return;
  map.getSource("events").setData({
    type: "FeatureCollection",
    features: list.map((e) => ({
      type: "Feature",
      id: e.id,
      geometry: { type: "Point", coordinates: [e.lon, e.lat] },
      properties: { id: e.id, type: e.type, s: e.severity },
    })),
  });
  if (state.selectedId != null) {
    map.setFeatureState({ source: "events", id: state.selectedId }, { selected: true });
  }
}

/* ───────── type toggles + counts ───────── */

function renderCounts() {
  const counts = Object.fromEntries(TYPES.map((t) => [t, 0]));
  for (const e of state.events) if (inRange(e) && matchesQuery(e)) counts[e.type]++;
  for (const btn of document.querySelectorAll(".type-toggle")) {
    btn.querySelector(".type-count").textContent = nf.format(counts[btn.dataset.type]);
  }
}

/* ───────── activity chart (stacked bars, fixed type order) ───────── */

function renderChart(list) {
  const svg = $("#activity-chart");
  const W = svg.clientWidth;
  if (!W) return;                                   // hidden on small screens
  const H = 64, plotH = 48;
  const binDays = state.days <= 30 ? 1 : 7;
  const start = state.now - state.days * DAY;
  const n = Math.ceil(state.days / binDays);
  const bins = Array.from({ length: n }, () => Object.fromEntries(TYPES.map((t) => [t, 0])));

  for (const e of list) {
    const i = Math.min(n - 1, Math.floor((e.t - start) / (binDays * DAY)));
    if (i >= 0) bins[i][e.type]++;
  }
  const totals = bins.map((b) => TYPES.reduce((sum, t) => sum + b[t], 0));
  const max = Math.max(1, ...totals);
  const bw = W / n;
  const gap = bw > 6 ? 2 : 1;

  const NS = "http://www.w3.org/2000/svg";
  const make = (tag, attrs) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };

  svg.replaceChildren();
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  bins.forEach((bin, i) => {
    const g = make("g", { class: "col" });
    let y = plotH;
    for (const t of TYPES) {                         // same stacking order every time
      if (!bin[t]) continue;
      const h = (bin[t] / max) * plotH;
      const drawn = Math.max(1, h - (h > 3 ? 1 : 0)); // 1px surface gap between segments
      g.append(make("rect", {
        x: i * bw + gap / 2, y: y - drawn, width: Math.max(1, bw - gap), height: drawn,
        fill: TYPE_INFO[t].color, rx: bw > 8 ? 2 : 0,
      }));
      y -= h;
    }
    const hit = make("rect", { class: "hit", x: i * bw, y: 0, width: bw, height: plotH });
    hit.addEventListener("mouseenter", () => showChartTip(i, bin, totals[i], start, binDays, bw));
    hit.addEventListener("mouseleave", () => ($("#chart-tip").hidden = true));
    g.append(hit);
    svg.append(g);
  });

  svg.append(make("line", { class: "axis", x1: 0, x2: W, y1: plotH + 0.5, y2: plotH + 0.5 }));
  const ticks = [[0, "start"], [W / 2, "middle"], [W, "end"]];
  ticks.forEach(([x, anchor], k) => {
    const label = make("text", { class: "tick", x, y: H - 2, "text-anchor": anchor });
    label.textContent = fmtShort.format(start + (k / 2) * state.days * DAY);
    svg.append(label);
  });

  const unit = binDays === 1 ? "day" : "week";
  const busiest = totals.indexOf(Math.max(...totals));
  $("#activity-caption").textContent = list.length
    ? `Events per ${unit}. Busiest ${unit}: ${nf.format(totals[busiest])}, starting ${fmtShort.format(start + busiest * binDays * DAY)}.`
    : `Events per ${unit}.`;
}

function showChartTip(i, bin, total, start, binDays, bw) {
  const tip = $("#chart-tip");
  const from = start + i * binDays * DAY;
  tip.replaceChildren(el("strong", null,
    binDays === 1 ? fmtDate.format(from) : `Week of ${fmtShort.format(from)}`));
  if (!total) tip.append(el("div", null, "No events"));
  for (const t of TYPES) {
    if (!bin[t]) continue;
    const row = el("div", "row");
    const sw = el("span", "swatch");
    sw.style.background = TYPE_INFO[t].color;
    row.append(sw, el("span", null, TYPE_INFO[t].label), el("b", null, nf.format(bin[t])));
    tip.append(row);
  }
  const W = $("#activity-chart").clientWidth;
  tip.style.left = `${Math.min(W - 70, Math.max(70, i * bw + bw / 2))}px`;
  tip.hidden = false;
}

/* ───────── event list ───────── */

function renderList(list) {
  const ol = $("#events");
  ol.replaceChildren();

  const sorted = state.sort === "severity"
    ? [...list].sort((a, b) => b.severity - a.severity || b.t - a.t)
    : list;                                          // API already sends newest first

  if (!sorted.length) {
    ol.append(el("li", "empty", state.events.length
      ? "No events match. Turn on more event types, pick a longer time range or clear the search."
      : "No events yet. Select Update data to load the past year from USGS, NOAA and NASA."));
    $("#list-count").textContent = "";
    return;
  }

  const shown = sorted.slice(0, LIST_LIMIT);
  $("#list-count").textContent = sorted.length > LIST_LIMIT
    ? `Showing ${nf.format(LIST_LIMIT)} of ${plural(sorted.length, "event")}. Search or filter to narrow it down.`
    : plural(sorted.length, "event");

  const frag = document.createDocumentFragment();
  for (const e of shown) {
    const li = el("li");
    const b = el("button", "event");
    b.type = "button";
    b.dataset.type = e.type;
    b.dataset.id = e.id;
    if (e.id === state.selectedId) b.setAttribute("aria-current", "true");
    const mark = el("span", "mark");
    const d = Math.round(6 + e.severity * 8);
    mark.style.width = mark.style.height = `${d}px`;
    mark.setAttribute("aria-hidden", "true");
    const when = el("time", "when", whenShort(e));
    when.dateTime = e.date;
    b.append(mark, el("span", "title", e.title), el("span", "strength", e.magnitude_label), when);
    b.setAttribute("aria-label", `${TYPE_INFO[e.type].one}: ${e.title}, ${e.magnitude_label}, ${whenShort(e)}`);
    li.append(b);
    frag.append(li);
  }
  ol.append(frag);
}

$("#events").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".event");
  if (btn) select(Number(btn.dataset.id), { fly: true });
});

/* ───────── selection + detail card ───────── */

function select(id, { fly = true } = {}) {
  if (mapReady && state.selectedId != null) {
    map.setFeatureState({ source: "events", id: state.selectedId }, { selected: false });
  }
  state.selectedId = id;

  for (const b of document.querySelectorAll(".event[aria-current]")) b.removeAttribute("aria-current");

  const card = $("#detail");
  if (id == null) {
    card.hidden = true;
    return;
  }
  const e = state.byId.get(id);
  if (!e) return;

  if (mapReady) map.setFeatureState({ source: "events", id }, { selected: true });
  const row = document.querySelector(`.event[data-id="${id}"]`);
  if (row) {
    row.setAttribute("aria-current", "true");
    row.scrollIntoView({ block: "nearest", behavior: REDUCE_MOTION ? "auto" : "smooth" });
  }

  card.dataset.type = e.type;
  $("#detail-type").textContent = TYPE_INFO[e.type].one;
  $("#detail-title").textContent = e.title;

  const facts = $("#detail-facts");
  facts.replaceChildren();
  const fact = (label, value, cls) => facts.append(el("dt", null, label), el("dd", cls, value));
  fact("Strength", e.magnitude_label, "big");
  fact("When", hasTime(e) ? fmtDateTime.format(e.t) : fmtDate.format(e.t));
  if (e.deaths != null) fact("Deaths", nf.format(e.deaths));
  fact("Location", coords(e.lat, e.lon));
  fact("Source", e.source);

  const link = $("#detail-link");
  link.hidden = !e.url;
  link.href = e.url || "#";
  link.textContent = e.source === "USGS" ? "Open the USGS event page"
                   : e.source === "NOAA" ? "Open the NOAA record"
                   : "Open the incident report";
  card.hidden = false;

  if (fly && mapReady) {
    map.flyTo({ center: [e.lon, e.lat], zoom: Math.max(map.getZoom(), 4), speed: 1.4 });
  }
}

$("#detail-close").addEventListener("click", () => select(null));
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && state.selectedId != null) select(null);
});

/* ───────── render everything ───────── */

function render() {
  const list = visibleEvents();
  if (state.selectedId != null && !list.some((e) => e.id === state.selectedId) && state.replayUntil === Infinity) {
    select(null);
  }
  updateMap(list);
  renderCounts();
  renderChart(list);
  renderList(list);
}

/* ───────── controls ───────── */

for (const btn of document.querySelectorAll(".type-toggle")) {
  btn.querySelector(".type-name").textContent = TYPE_INFO[btn.dataset.type].label;
  btn.addEventListener("click", () => {
    const t = btn.dataset.type;
    state.types.has(t) ? state.types.delete(t) : state.types.add(t);
    btn.setAttribute("aria-pressed", state.types.has(t));
    render();
  });
}

for (const btn of document.querySelectorAll(".range button")) {
  btn.addEventListener("click", () => {
    state.days = Number(btn.dataset.days);
    for (const b of document.querySelectorAll(".range button")) b.setAttribute("aria-checked", b === btn);
    render();
  });
}

let searchTimer;
$("#search").addEventListener("input", (ev) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = ev.target.value.trim().toLowerCase();
    render();
  }, 120);
});

$("#sort").addEventListener("change", (ev) => {
  state.sort = ev.target.value;
  render();
});

window.addEventListener("resize", () => renderChart(visibleEvents()));

/* ───────── data loading + updating ───────── */

async function loadEvents() {
  const res = await fetch("/api/events");
  if (!res.ok) throw new Error(`the server answered ${res.status}`);
  const data = await res.json();
  state.now = Date.now();
  state.events = data.events.map((e) => ({ ...e, t: Date.parse(e.date) }));
  state.byId = new Map(state.events.map((e) => [e.id, e]));
  state.updatedAt = data.updated_at;
  renderUpdatedAt();
}

function renderUpdatedAt() {
  $("#updated-at").textContent = state.updatedAt
    ? `Updated ${relative(Date.parse(state.updatedAt)) || fmtDate.format(Date.parse(state.updatedAt))}`
    : "Not updated yet";
}
setInterval(renderUpdatedAt, 60e3);

let toastTimer;
function toast(message) {
  const t = $("#toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 7000);
}

async function runUpdate() {
  const btn = $("#update-btn");
  btn.disabled = true;
  btn.textContent = "Updating…";
  $("#progress").hidden = false;
  $("#updated-at").textContent = "This takes about 30 seconds";
  try {
    const res = await fetch("/api/refresh", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `the server answered ${res.status}`);
    await loadEvents();

    const failed = Object.keys(data.errors || {});
    let msg = data.added ? `Updated. ${plural(data.added, "new event")}.` : "Updated. No new events since the last update.";
    if (failed.length) msg += ` ${failed.join(" and ")} didn't respond, so that data wasn't updated. Try again in a few minutes.`;
    toast(msg);

    if (state.firstLoad) replay();
    else render();
    state.firstLoad = false;
  } catch (err) {
    toast(`Update failed: ${err.message}. Check your internet connection and try again.`);
    renderUpdatedAt();
  } finally {
    btn.disabled = false;
    btn.textContent = "Update data";
    $("#progress").hidden = true;
  }
}
$("#update-btn").addEventListener("click", runUpdate);

/* The one orchestrated moment: on load, the past year plays forward and the
   events appear on the map in the order they happened. */
function replay() {
  if (REDUCE_MOTION || !state.events.length) {
    state.replayUntil = Infinity;
    render();
    return;
  }
  const label = $("#replay-date");
  const start = state.now - state.days * DAY;
  const duration = 2800;
  const t0 = performance.now();
  let lastDraw = 0;
  label.classList.add("on");

  const frame = (now) => {
    const p = Math.min(1, (now - t0) / duration);
    state.replayUntil = start + (state.now - start) * p;
    label.textContent = fmtDate.format(state.replayUntil);
    if (now - lastDraw > 70 || p === 1) {
      render();
      lastDraw = now;
    }
    if (p < 1) {
      requestAnimationFrame(frame);
    } else {
      state.replayUntil = Infinity;
      render();
      setTimeout(() => label.classList.remove("on"), 900);
    }
  };
  requestAnimationFrame(frame);
}

const mapLoaded = new Promise((resolve) => {
  if (mapReady) resolve();
  else map.once("load", resolve);
  setTimeout(resolve, 8000);   // don't hold the list hostage if the basemap is slow
});

(async function init() {
  try {
    await loadEvents();
  } catch (err) {
    render();
    toast(`Couldn't load events: ${err.message}. Reload the page to try again.`);
    return;
  }
  if (!state.updatedAt) {
    render();
    runUpdate();            // first run: fetch automatically
    return;
  }
  await mapLoaded;
  state.firstLoad = false;
  replay();
})();
