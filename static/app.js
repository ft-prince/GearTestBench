/* Gearbox bench test dashboard: vanilla JS single-page app (no libraries). */
"use strict";

const REFRESH_DEBOUNCE_MS = 300;
const POLL_INTERVAL_MS = 30000;
const SEARCH_DEBOUNCE_MS = 250;
const HIGHLIGHT_MS = 4000;
const RECENT_LIMIT = 10;
const REGISTER_PAGE = 50;     // register rows per page
const PERIODS = [[0, "This month"], [14, "14 days"], [30, "30 days"], [90, "3 months"], [180, "6 months"], [365, "12 months"]];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const FULL_DATE_MAX_BARS = 14;   // more bars than this: show only the day number under each bar
const FILES_TOTAL_DEFAULT = 7;
const TREND_TICKS = 4;
const TOAST_MS = 6000;
const SVG_NS = "http://www.w3.org/2000/svg";

const STATUS = {
  OK: { cls: "ok", icon: "check", label: "OK" },
  NOK: { cls: "nok", icon: "cross", label: "NOK" },
  INCOMPLETE: { cls: "pending", icon: "clock", label: "INCOMPLETE" },
};
const FILTERS = [["", "All"], ["OK", "OK"], ["NOK", "NOK"], ["INCOMPLETE", "Incomplete"]];

const state = {
  view: null,            // { name, render(), refresh() }
  lastResults: new Map(), // run_id -> last seen result (for highlight)
  highlight: new Set(),
  register: { q: "", result: "", bench: "", from: "", to: "", step: "", page: 0 },
  trendDays: 0,           // chart period on the bench pages (0 = this month)
  benches: [],            // [{ id, name }] from /api/benches, for the register filter
  role: "operator",       // operator | supervisor | admin (from /api/session)
  supervisorLogin: false, // server has a supervisor/admin password
};

/* Without sign-in: the wall and each bench's big verdict. Everything else needs a supervisor (enforced by the server). */
function isSupervisor() {
  return state.role === "supervisor" || state.role === "admin";
}

/* ---------- DOM helpers ---------- */

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

function svg(tag, attrs = {}, children = []) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  children.forEach((child) => node.append(child));
  return node;
}

/* One authored icon set: 24px grid, 2.4 stroke, round caps. Replaces emoji/Unicode glyphs. */
const ICONS = {
  check: ["M5 12.5l4.5 4.5L19 7.5"],
  cross: ["M7 7l10 10", "M17 7L7 17"],
  clock: ["M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17z", "M12 7.5V12l3 2"],
  alert: ["M12 3.8L21 19.5H3z", "M12 10v4.2", "M12 17.2v.1"],
  right: ["M5 12h14", "M13 6l6 6-6 6"],
  left: ["M19 12H5", "M11 6l-6 6 6 6"],
  up: ["M12 19V5", "M6 11l6-6 6 6"],
  folder: ["M3.5 6.5h6l2 2h9v10h-17z"],
  gear: ["M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6z",
         "M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"],
};

/** @param {keyof typeof ICONS} name @returns {SVGSVGElement} decorative icon that inherits the text colour */
function icon(name) {
  return svg("svg", { class: `icon icon-${name}`, viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" },
    ICONS[name].map((d) => svg("path", { d })));
}

/** Replace a message element's content with an icon and text (kind: "ok" | "nok"). */
function setMessage(node, kind, text) {
  node.replaceChildren(icon(kind === "ok" ? "check" : "cross"), " ", text);
}

function statusOf(result) {
  return STATUS[result] || STATUS.INCOMPLETE;
}

function stamp(result, size = "") {
  const s = statusOf(result);
  return el("span", { class: `stamp ${s.cls} ${size}`.trim() }, [
    icon(s.icon), ` ${s.label}`,
  ]);
}

function runLink(runId) {
  return el("a", { href: `#/run/${encodeURIComponent(runId)}`, text: runId.split("-")[0] });
}

function qrCell(run) {
  return run.qr ? el("span", { class: "qr-code", text: run.qr }) : el("span", { class: "muted", text: "No QR" });
}

function setView(...nodes) {
  document.getElementById("view").replaceChildren(...nodes);
}

function card(title, body, extraClass = "") {
  return el("section", { class: `card ${extraClass}`.trim() }, [title ? el("h2", { text: title }) : null, body]);
}

/* ---------- API + errors ---------- */

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { headers: { Accept: "application/json" }, ...options });
  } catch (err) {
    throw new Error("Cannot reach the bench server. Check that it is running and the network is up.");
  }
  let body = null;
  try {
    body = await response.json();
  } catch (err) {
    body = null;
  }
  if (!response.ok) {
    const error = new Error((body && body.error) || `Server error (${response.status}).`);
    error.status = response.status;
    error.field = body && body.field;
    throw error;
  }
  if (body === null) throw new Error("The server sent an unreadable response.");
  return body;
}

function sendJson(path, method, payload) {
  return api(path, {
    method, headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
}

let toastTimer = null;
function toast(message, kind = "ok") {
  const box = document.getElementById("toast");
  box.className = `toast ${kind}`;
  setMessage(box, kind, message);
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, TOAST_MS);
}

function showBanner(message) {
  const banner = document.getElementById("banner");
  banner.replaceChildren(icon("alert"), " ", message);
  banner.hidden = false;
}

function clearBanner() {
  document.getElementById("banner").hidden = true;
}

/* task may resolve to a warning string (e.g. summary.error) that stays visible */
async function guarded(task) {
  try {
    const warning = await task();
    if (warning) showBanner(warning);
    else clearBanner();
  } catch (err) {
    console.error(err);
    showBanner(err.message);
  }
}

/* ---------- highlight runs that just finished ---------- */

function noteResult(runId, result) {
  const previous = state.lastResults.get(runId);
  state.lastResults.set(runId, result);
  if (previous && previous !== result && result !== "INCOMPLETE") {
    state.highlight.add(runId);
    setTimeout(() => state.highlight.delete(runId), HIGHLIGHT_MS);
  }
}

function flashClass(runId) {
  return state.highlight.has(runId) ? " flash" : "";
}

/* ---------- dashboard ---------- */

function kpiTile(label, value, extraClass = "") {
  return el("div", { class: `kpi ${extraClass}`.trim() }, [
    el("div", { class: "kpi-value", text: value }),
    el("div", { class: "kpi-label", text: label }),
  ]);
}

function renderKpis(today) {
  const yieldText = today.yield_pct === null || today.yield_pct === undefined ? "—" : `${today.yield_pct}%`;
  return el("div", { class: "kpis" }, [
    kpiTile("Today's tests", today.total),
    kpiTile("OK", today.ok, "kpi-ok"),
    kpiTile("NOK", today.nok, "kpi-nok"),
    kpiTile("Yield", yieldText),
  ]);
}

function stepResult(step) {
  if (step.ok === null || step.ok === undefined) return "INCOMPLETE";
  return step.ok ? "OK" : "NOK";
}

function stepChip(step) {
  const result = stepResult(step);
  const s = statusOf(result);
  const word = result === "INCOMPLETE" ? "waiting for file" : s.label;
  return el("li", { class: `chip ${s.cls}`, title: `Step ${step.no} ${step.name}: ${word}` }, [
    el("span", { class: "chip-icon" }, icon(s.icon)),
    el("span", { class: "chip-no", text: step.no }),
    el("span", { class: "chip-name", text: step.name }),
    el("span", { class: "sr-only", text: word }),
  ]);
}

function renderHero(latest) {
  if (!latest) return card("Current / latest test", el("p", { class: "muted", text: "No tests recorded yet." }));
  const href = `#/run/${encodeURIComponent(latest.run_id)}`;
  const qr = latest.qr
    ? el("span", { class: "qr-code", text: latest.qr })
    : el("a", { href, class: "add-qr", text: "No QR · add" });
  return el("section", { class: `card hero ${statusOf(latest.result).cls}${flashClass(latest.run_id)}` }, [
    el("h2", { text: latest.result === "INCOMPLETE" ? "Current test" : "Latest test" }),
    el("div", { class: "hero-body" }, [
      el("a", { href, class: "hero-stamp", "aria-label": `Open run ${latest.run_id}` }, stamp(latest.result, "huge")),
      el("dl", { class: "hero-meta" }, [
        el("dt", { text: "Run" }), el("dd", {}, runLink(latest.run_id)),
        el("dt", { text: "Recorded" }), el("dd", { text: latest.recorded || "—" }),
        el("dt", { text: "QR code" }), el("dd", {}, qr),
        el("dt", { text: "Files" }), el("dd", { text: `${latest.files_present}/${latest.files_total}` }),
      ]),
    ]),
    (latest.steps || []).length
      ? el("ol", { class: "tracker", "aria-label": "Step progress" }, latest.steps.map(stepChip)) : null,
  ]);
}

/* Axis maximum that splits into TREND_TICKS whole-number steps. */
function niceMax(value) {
  return Math.max(1, Math.ceil(value / TREND_TICKS)) * TREND_TICKS;
}

function shortDate(iso) {
  const [, month, day] = iso.split("-");
  return `${day}/${month}`;
}

function periodLabel(days) {
  return (PERIODS.find(([d]) => d === days) || PERIODS[1])[1];
}

function periodTitle(days) {
  return days === 0
    ? new Date().toLocaleDateString("en-GB", { month: "long", year: "numeric" })
    : `Last ${periodLabel(days)}`;
}

function bucketLabel(iso, unit) {
  if (unit !== "month") return shortDate(iso);
  const [year, month] = iso.split("-");
  return `${MONTHS[Number(month) - 1]} ${year.slice(2)}`;
}

function periodPicker(onPick) {
  return el("div", { class: "filter-chips period-picker", role: "group", "aria-label": "Chart period" },
    PERIODS.map(([days, label]) => el("button", {
      type: "button", class: "chip-filter", "aria-pressed": String(state.trendDays === days), text: label,
      onclick: () => { state.trendDays = days; onPick(); },
    })));
}

function renderTrend(daily, unit = "day", days = 14) {
  const W = 640, H = 240, LEFT = 36, RIGHT = 8, TOP = 22, BOTTOM = 32;
  const plotW = W - LEFT - RIGHT, plotH = H - TOP - BOTTOM;
  const max = niceMax(Math.max(1, ...daily.map((d) => d.ok + d.nok)));
  const y = (v) => TOP + plotH - (v / max) * plotH;
  const slot = plotW / Math.max(1, daily.length);
  const barW = Math.min(28, slot * 0.6);
  const totals = daily.reduce((a, d) => [a[0] + d.ok, a[1] + d.nok], [0, 0]);
  const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "trend", role: "img",
    "aria-label": `${periodTitle(days)}: ${totals[0]} OK, ${totals[1]} NOK` });
  chart.append(svg("title", { text: `OK vs NOK tests per ${unit}` }));
  const dayOnly = unit === "day" && daily.length > FULL_DATE_MAX_BARS;
  for (let i = 0; i <= TREND_TICKS; i += 1) {
    const value = (max / TREND_TICKS) * i;
    chart.append(svg("line", { x1: LEFT, x2: W - RIGHT, y1: y(value), y2: y(value), class: "grid" }));
    chart.append(svg("text", { x: LEFT - 6, y: y(value) + 4, class: "lbl", "text-anchor": "end", text: Math.round(value) }));
  }
  daily.forEach((day, i) => {
    const x = LEFT + slot * i + (slot - barW) / 2;
    const name = unit === "week" ? `Week of ${day.date}` : unit === "month" ? bucketLabel(day.date, unit) : day.date;
    const group = svg("g", {}, [svg("title", { text: `${name}: ${day.ok} OK, ${day.nok} NOK` })]);
    if (day.ok + day.nok === 0) group.append(svg("rect", { x, y: TOP + plotH - 2, width: barW, height: 2, class: "bar-zero" }));
    group.append(svg("rect", { x, y: y(day.ok), width: barW, height: plotH + TOP - y(day.ok), class: "bar-ok" }));
    group.append(svg("rect", { x, y: y(day.ok + day.nok), width: barW, height: y(day.ok) - y(day.ok + day.nok), class: "bar-nok" }));
    if (day.ok + day.nok > 0) {
      group.append(svg("text", { x: x + barW / 2, y: y(day.ok + day.nok) - 5, class: "lbl bar-val", "text-anchor": "middle", text: day.ok + day.nok }));
    }
    chart.append(group);
    const label = dayOnly ? String(Number(day.date.slice(8))) : bucketLabel(day.date, unit);
    chart.append(svg("text", { x: x + barW / 2, y: H - 12, class: "lbl", "text-anchor": "middle", text: label }));
  });
  const legend = el("div", { class: "legend" }, [
    el("span", { class: "key key-ok", text: "OK" }), el("span", { class: "key key-nok", text: "NOK" }),
  ]);
  const per = unit === "day" ? "" : ` · per ${unit}`;
  return card(`${periodTitle(days)}${per}`, el("div", {}, [chart, legend]));
}

function renderPareto(rows, days = 14) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  const items = rows.map((r) => el("li", { class: "pareto-row" }, [
    el("span", { class: "pareto-label", text: r.step }),
    el("span", { class: "pareto-track", "aria-hidden": "true" }, el("span", {
      class: "pareto-bar", style: `width:${(r.count / max) * 100}%`,
    })),
    el("span", { class: "pareto-count", text: r.count }),
  ]));
  return card(`NOK by step · ${periodTitle(days)}`, el("ol", { class: "pareto" }, items));
}

function filesCell(run) {
  const total = run.files_total || FILES_TOTAL_DEFAULT;
  const cls = run.files_present < total ? "files short" : "files";
  return el("span", { class: cls, text: `${run.files_present}/${total}` });
}

function reasonCell(run) {
  const reasons = run.reasons || [];
  if (reasons.length === 0) return el("span", { class: "muted", text: "—" });
  if (reasons.length === 1) return el("span", { class: "reason", title: reasons[0], text: reasons[0] });
  return el("details", { class: "reason-more" }, [
    el("summary", { title: reasons.join("\n") }, [
      el("span", { class: "reason", text: reasons[0] }), el("span", { class: "more", text: ` +${reasons.length - 1} more` }),
    ]),
    el("ul", {}, reasons.slice(1).map((r) => el("li", { text: r }))),
  ]);
}

function runsTable(runs, withReason) {
  const head = ["Status", "Bench", "QR code", "Run", "Recorded", "Files"].concat(withReason ? ["Reason"] : []);
  const rows = runs.map((run) => el("tr", { class: flashClass(run.run_id).trim() || null }, [
    el("td", {}, stamp(run.result)),
    el("td", { text: run.bench_name || "—" }),
    el("td", {}, qrCell(run)),
    el("td", {}, runLink(run.run_id)),
    el("td", { text: run.recorded || "—" }),
    el("td", {}, filesCell(run)),
    withReason ? el("td", { class: "reason-cell" }, reasonCell(run)) : null,
  ]));
  if (rows.length === 0) {
    rows.push(el("tr", {}, el("td", { colspan: head.length, class: "empty", text: "No tests match." })));
  }
  return el("div", { class: "table-wrap" }, el("table", { class: "runs" }, [
    el("thead", {}, el("tr", {}, head.map((h) => el("th", { scope: "col", text: h })))),
    el("tbody", {}, rows),
  ]));
}

function updateScanMeta(summary) {
  const parts = [];
  if (summary.log_dir) parts.push(`Watching ${summary.log_dir}`);
  if (summary.last_scan) parts.push(`last scan ${summary.last_scan.replace("T", " ")}`);
  document.getElementById("scan-meta").textContent = parts.join(" · ");
}

function benchQuery(benchId) {
  return benchId ? `bench=${encodeURIComponent(benchId)}` : "";
}

function benchTitle(summary, benchId) {
  const name = summary.bench ? summary.bench.name : `Bench ${benchId}`;
  return el("div", { class: "bench-title" }, [
    el("a", { class: "back", href: "#/" }, [icon("left"), " All benches"]),
    el("h1", { class: "page-title", text: name }),
    summary.bench ? connPill(summary.bench.online) : null,
    summary.bench ? runPill(summary.bench.online, summary.latest) : null,
    summary.bench && summary.bench.importing ? importNote(summary.bench.importing) : null,
  ]);
}

function importNote({ done, total }) {
  const pct = total ? Math.floor((100 * done) / total) : 0;
  return el("span", { class: "import-note", role: "status" },
    `Importing older tests: ${done.toLocaleString()} of ${total.toLocaleString()} kit folders (${pct}%) · charts fill in as it goes`);
}

function benchMissing() {
  setView(el("a", { class: "back", href: "#/" }, [icon("left"), " All benches"]),
    card("Bench not found", el("p", { text: "This bench was removed. Choose one from the wall." })));
  return null;
}

/* The bench laptop's screen: one big verdict for the kit on the bench, readable from a distance. */
const VERDICT = {
  OK: ["OK", "Test passed"], NOK: ["NOK", "Test failed. Call the supervisor for details."],
  INCOMPLETE: ["Testing…", "Test running"],
};

function operatorView(benchId) {
  async function refresh() {
    let summary;
    try {
      summary = await api(`/api/summary?${benchQuery(benchId)}`);
    } catch (err) {
      if (err.status === 404) return benchMissing();
      throw err;
    }
    const run = summary.latest;
    if (!run) {
      setView(benchTitle(summary, benchId), el("section", { class: "card operator-screen pending" },
        el("p", { class: "operator-wait", text: "Waiting for the first test…" })));
      return summary.error || null;
    }
    noteResult(run.run_id, run.result);
    const s = statusOf(run.result);
    const [word, note] = VERDICT[run.result] || VERDICT.INCOMPLETE;
    setView(benchTitle(summary, benchId), el("section", {
      class: `card operator-screen ${s.cls}${flashClass(run.run_id)}`, role: "status", "aria-live": "polite",
    }, [
      el("div", { class: "operator-verdict" }, [icon(s.icon), el("span", { text: word })]),
      el("p", { class: "operator-wait", text: note }),
      el("dl", { class: "operator-meta" }, [
        el("dt", { text: "Kit serial" }), el("dd", { class: "qr-code", text: run.qr || "—" }),
        el("dt", { text: "Test started" }), el("dd", { text: run.recorded || "—" }),
      ]),
    ]));
    return summary.error || null;
  }
  return { name: "bench", refresh };
}

function supervisorOnly(name, title) {
  async function refresh() {
    setView(el("h1", { class: "page-title", text: title }),
      card("Supervisor sign-in needed", el("p", {}, [
        "Test details are for supervisors. ", el("a", { href: "#/login", text: "Sign in" }),
      ])));
  }
  return { name, refresh };
}

function dashboardView(benchId) {
  if (!isSupervisor()) return operatorView(benchId);
  async function refresh() {
    let summary, list;
    try {
      [summary, list] = await Promise.all([
        api(`/api/summary?days=${state.trendDays}&${benchQuery(benchId)}`),
        api(`/api/runs?limit=${RECENT_LIMIT}&${benchQuery(benchId)}`)]);
    } catch (err) {
      if (err.status === 404) return benchMissing();
      throw err;
    }
    if (summary.latest) noteResult(summary.latest.run_id, summary.latest.result);
    list.runs.forEach((r) => noteResult(r.run_id, r.result));
    updateScanMeta(summary);
    state.register = { ...state.register, bench: summary.bench.id, page: 0 };   // "Open test register" lands on this bench
    setView(
      benchTitle(summary, benchId),
      renderKpis(summary.today),
      renderHero(summary.latest),
      periodPicker(() => guarded(refresh)),
      el("div", { class: "grid-2" }, [renderTrend(summary.daily || [], summary.unit, summary.days),
        renderPareto(summary.nok_by_step || [], summary.days)]),
      card("Recent tests", el("div", {}, [
        runsTable(list.runs, false),
        el("p", { class: "card-foot" }, el("a", { href: "#/runs" }, ["Open test register ", icon("right")])),
      ])),
    );
    return summary.error || null;
  }
  return { name: "bench", refresh };
}

/* ---------- wall: every bench at a glance (60" shop-floor screen) ---------- */

function connPill(online) {
  return el("span", { class: `conn ${online ? "on" : "off"}` }, [
    el("span", { class: "dot", "aria-hidden": "true" }), online ? "Connected" : "Offline",
  ]);
}

function lastTestTime(recorded) {          // "18-12-2026 14:28:37" -> "14:28" today, else "18-12 14:28"
  const today = new Date().toLocaleDateString("en-GB").replaceAll("/", "-");
  const time = recorded.slice(11, 16);
  return recorded.startsWith(today) ? time : `${recorded.slice(0, 5)} ${time}`;
}

/* Running = a test is in progress on that bench (its logs are still arriving); Waiting = idle, ready for the next kit. */
function runPill(online, latest) {
  if (!online) return null;
  const running = latest && latest.result === "INCOMPLETE";
  const text = running
    ? `Running · step ${Math.min(latest.files_present + 1, latest.files_total)} of ${latest.files_total}`
    : `Waiting${latest ? ` · last test ${lastTestTime(latest.recorded)}` : ""}`;
  return el("span", { class: `run-pill ${running ? "running" : "stopped"}` }, [
    el("span", { class: "dot", "aria-hidden": "true" }), text,
  ]);
}

function tileCounts(today) {
  if (!today) return null;
  return el("p", { class: "tile-counts" }, [
    el("span", { class: "tile-count ok", text: `${today.ok} Pass` }),
    el("span", { class: "tile-count nok", text: `${today.nok} Fail` }),
    el("span", { text: "today" }),
  ]);
}

function benchTile(bench) {
  const run = bench.latest;
  if (run) noteResult(run.run_id, run.result);
  const s = run ? statusOf(run.result) : null;
  const word = !run ? "Waiting" : { OK: "Pass", NOK: "Fail" }[run.result] || "Running";   // Marelli's words
  const cls = !bench.online ? "offline" : run ? s.cls : "idle";
  return el("li", {}, el("a", {
    class: `bench-tile ${cls}${run ? flashClass(run.run_id) : ""}`, href: `#/bench/${encodeURIComponent(bench.id)}`,
    "aria-label": `${bench.name}: ${bench.online ? "connected" : "offline"}, ${run ? `latest test ${word}` : "no tests yet"}`,
  }, [
    el("div", { class: "tile-head" }, [el("span", { class: "tile-name", text: bench.name }), connPill(bench.online)]),
    runPill(bench.online, run),
    el("div", { class: "tile-verdict" }, [s ? icon(s.icon) : null, el("span", { text: word })]),
    el("dl", { class: "tile-meta" }, [
      el("dt", { text: "Kit" }), el("dd", { class: "qr-code", text: (run && run.qr) || "—" }),
      el("dt", { text: "Time" }), el("dd", { text: (run && run.recorded) || "—" }),
    ]),
    bench.online ? null : el("p", { class: "tile-error", text: bench.error || "Not reached recently. Is the laptop on?" }),
    tileCounts(bench.today),
  ]));
}

function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => toast("Full screen is blocked by this browser", "nok"));
}

const RECHECK_WAIT_MS = 4000;   // laptops answer within a few seconds; an unreachable share times out later

async function recheck(event) {
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = "Checking…";
  try {
    await api("/api/benches/recheck", { method: "POST" });
    await new Promise((done) => setTimeout(done, RECHECK_WAIT_MS));
    if (state.view) await state.view.refresh();
  } catch (err) {
    toast(err.message || "Check failed", "nok");
  } finally {
    button.disabled = false;
    button.textContent = "Check connections";
  }
}

function wallView() {
  async function refresh() {
    const { benches } = await api("/api/benches");
    state.benches = benches.map(({ id, name }) => ({ id, name }));
    const online = benches.filter((b) => b.online).length;
    setView(
      el("div", { class: "wall-head" }, [
        el("h1", { class: "page-title", text: "Benches" }),
        el("p", { class: "muted", text: `${online} of ${benches.length} connected` }),
        el("button", { type: "button", class: "btn btn-secondary wall-recheck", text: "Check connections", onclick: recheck }),
        el("button", { type: "button", class: "btn btn-secondary", text: "Full screen", onclick: toggleFullscreen }),
      ]),
      el("ul", { class: "wall" }, benches.map(benchTile)),
    );
    return null;   // an offline bench shows on its own tile, not as a page banner
  }
  return { name: "wall", refresh };
}

/* ---------- register ---------- */

function isoDay(date) {
  return date.toLocaleDateString("en-CA");   // YYYY-MM-DD in local time, what <input type=date> uses
}

function dateRanges() {
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  const weekAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
  const monthStart = new Date(today.getFullYear(), today.getMonth(), 1);
  return [
    ["Any date", "", ""],
    ["Today", isoDay(today), isoDay(today)],
    ["Yesterday", isoDay(yesterday), isoDay(yesterday)],
    ["Last 7 days", isoDay(weekAgo), isoDay(today)],
    ["This month", isoDay(monthStart), isoDay(today)],
  ];
}

function registerView() {
  if (!isSupervisor()) return supervisorOnly("runs", "Test register");
  const reg = state.register;
  const results = el("div", { class: "register-results", "aria-live": "polite" });
  const exportLink = el("a", { class: "btn btn-secondary", text: "Export to Excel (CSV)" });
  const search = el("input", {
    type: "search", class: "search", value: reg.q, "aria-label": "Search tests",
    placeholder: "Search QR code, run id, OK / NOK", autocomplete: "off",
  });
  const chips = el("div", { class: "filter-chips", role: "group", "aria-label": "Filter by result" });
  const benchPick = el("select", { class: "bench-pick", "aria-label": "Filter by bench" });
  const fromPick = el("input", { type: "date", class: "date-pick", value: reg.from, "aria-label": "From date" });
  const toPick = el("input", { type: "date", class: "date-pick", value: reg.to, "aria-label": "To date" });
  const stepPick = el("select", { class: "bench-pick", "aria-label": "Filter by failed step" },
    el("option", { value: "", text: "Any step" }));
  const ranges = el("div", { class: "filter-chips", role: "group", "aria-label": "Date range" });
  const apply = (changes) => { Object.assign(reg, changes, { page: 0 }); syncControls(); guarded(refresh); };
  fromPick.addEventListener("change", () => apply({ from: fromPick.value }));
  toPick.addEventListener("change", () => apply({ to: toPick.value }));
  stepPick.addEventListener("change", () => apply({ step: stepPick.value, result: stepPick.value ? "NOK" : reg.result }));
  benchPick.addEventListener("change", () => { reg.bench = benchPick.value; reg.page = 0; syncControls(); guarded(refresh); });
  let timer = null;

  function syncBenches() {
    if (reg.bench && state.benches.length && !state.benches.some((b) => b.id === reg.bench)) reg.bench = "";
    benchPick.replaceChildren(...[{ id: "", name: "All benches" }].concat(state.benches)
      .map((b) => el("option", { value: b.id, text: b.name })));
    benchPick.value = reg.bench;
  }

  function filterParams() {
    return { q: reg.q, result: reg.result, bench: reg.bench, from: reg.from, to: reg.to, step: reg.step };
  }

  function syncControls() {
    const params = new URLSearchParams(filterParams());
    exportLink.href = `/export.csv?${params}`;
    fromPick.value = reg.from;
    toPick.value = reg.to;
    stepPick.value = reg.step;
    ranges.replaceChildren(...dateRanges().map(([label, from, to]) => el("button", {
      type: "button", class: "chip-filter", "aria-pressed": String(reg.from === from && reg.to === to), text: label,
      onclick: () => apply({ from, to }),
    })));
    chips.replaceChildren(...FILTERS.map(([value, label]) => el("button", {
      type: "button", class: "chip-filter", "aria-pressed": String(reg.result === value), text: label,
      onclick: () => { reg.result = value; reg.page = 0; syncControls(); guarded(refresh); },
    })));
  }

  async function refresh() {
    if (!state.benches.length) {
      state.benches = (await api("/api/benches")).benches.map(({ id, name }) => ({ id, name }));
      syncBenches();
    }
    const params = new URLSearchParams({ ...filterParams(), limit: REGISTER_PAGE, offset: reg.page * REGISTER_PAGE });
    const list = await api(`/api/runs?${params}`);
    if (stepPick.options.length === 1) {
      stepPick.append(...list.steps.map((name) => el("option", { value: name, text: `Failed: ${name}` })));
      stepPick.value = reg.step;
    }
    const pages = Math.max(1, Math.ceil(list.total / REGISTER_PAGE));
    if (reg.page >= pages) {            // filter shrank the list: jump to its last page
      reg.page = pages - 1;
      return refresh();
    }
    list.runs.forEach((r) => noteResult(r.run_id, r.result));
    results.replaceChildren(pager(list, pages), runsTable(list.runs, true), pager(list, pages));
  }

  function pager(list, pages) {
    const from = list.total ? list.offset + 1 : 0;
    const to = list.offset + list.runs.length;
    const go = (page) => { reg.page = Math.min(Math.max(0, page), pages - 1); guarded(refresh); };
    const nav = (label, page, disabled) => el("button", {
      type: "button", class: "btn btn-secondary btn-small", text: label, disabled: disabled || null, onclick: () => go(page),
    });
    return el("div", { class: "pager" }, [
      el("span", { class: "muted count", text: `${from.toLocaleString()}–${to.toLocaleString()} of ${list.total.toLocaleString()} tests` }),
      el("span", { class: "pager-nav" }, [
        nav("« First", 0, reg.page === 0), nav("‹ Prev", reg.page - 1, reg.page === 0),
        el("span", { class: "muted", text: `Page ${reg.page + 1} of ${pages.toLocaleString()}` }),
        nav("Next ›", reg.page + 1, reg.page >= pages - 1), nav("Last »", pages - 1, reg.page >= pages - 1),
      ]),
    ]);
  }

  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => { reg.q = search.value.trim(); reg.page = 0; syncControls(); guarded(refresh); }, SEARCH_DEBOUNCE_MS);
  });
  syncBenches();
  syncControls();
  setView(
    el("h1", { class: "page-title", text: "Test register" }),
    el("section", { class: "card" }, [
      el("div", { class: "toolbar" }, [search, benchPick, chips, exportLink]),
      el("div", { class: "toolbar" }, [
        el("label", { class: "date-field" }, ["From ", fromPick]), el("label", { class: "date-field" }, ["To ", toPick]),
        ranges, stepPick,
      ]),
      results,
    ]),
  );
  return { name: "runs", refresh };
}

/* ---------- run detail ---------- */

function headerMeta(header) {
  const keys = ["Date", "Time", "PC name", "User", "EcuType"];
  if (!header || Object.keys(header).length === 0) {
    return el("p", { class: "muted", text: "Log files are no longer on disk; showing the stored result." });
  }
  return el("dl", { class: "meta-grid" }, keys.flatMap((k) => [
    el("dt", { text: k }), el("dd", { text: header[k] || "—" }),
  ]));
}

function qrForm(run, onSaved) {
  const input = el("input", {
    id: "qr-input", name: "qr", value: run.qr || "", maxlength: "100", autocomplete: "off",
    placeholder: "Scan or type gearbox QR / serial",
  });
  const button = el("button", { type: "submit", class: "btn btn-primary", text: "Save" });
  const message = el("span", { class: "form-msg", role: "status", "aria-live": "polite" });
  input.addEventListener("input", () => { input.dataset.dirty = "1"; message.textContent = ""; });

  async function save(event) {
    event.preventDefault();
    button.disabled = true;
    message.className = "form-msg";
    message.textContent = "Saving…";
    try {
      const saved = await sendJson(`/api/runs/${encodeURIComponent(run.run_id)}/qr`, "POST", { qr: input.value.trim() });
      delete input.dataset.dirty;
      input.value = saved.qr || "";
      message.className = "form-msg ok";
      setMessage(message, "ok", "Saved");
      onSaved(saved);
    } catch (err) {
      message.className = "form-msg nok";
      setMessage(message, "nok", err.message);
    } finally {
      button.disabled = false;
    }
  }

  const form = el("form", { class: "qr-form", onsubmit: save }, [
    el("label", { for: "qr-input", text: "QR code / gearbox serial" }),
    el("div", { class: "qr-row" }, [input, button, message]),
  ]);
  form.update = (latest) => {
    if (document.activeElement !== input && !input.dataset.dirty) input.value = latest.qr || "";
  };
  return form;
}

function whyNok(run) {
  if (run.result !== "NOK" || !(run.reasons || []).length) return null;
  return el("section", { class: "card why" }, [
    el("h2", {}, [icon("alert"), " Why NOK"]),
    el("ul", {}, run.reasons.map((r) => el("li", { text: r }))),
  ]);
}

function stepCard(step) {
  const result = stepResult(step);
  const statusEl = result === "INCOMPLETE"
    ? el("span", { class: "stamp pending" }, [icon("clock"), " Waiting for file"])
    : stamp(result);
  const fileName = el("code", { class: "file", text: step.file });
  let file = fileName;
  if (!step.present) {
    file = result === "INCOMPLETE"
      ? el("span", {}, [el("span", { class: "badge-waiting", text: "NOT YET RECEIVED" }), " ", fileName])
      : el("span", {}, [el("span", { class: "badge-missing", text: "MISSING" }), " ", fileName]);
  }
  const charts = el("div", { class: "charts" });
  if ((step.charts_svg || []).length) {
    charts.innerHTML = step.charts_svg.join(""); // trusted server-generated SVG (contract)
  }
  return el("section", { class: `card step ${statusOf(result).cls}` }, [
    el("header", { class: "step-head" }, [
      el("h3", {}, [el("span", { class: "step-no", text: step.no }), step.name]), statusEl,
    ]),
    el("p", { class: "step-meta" }, [file, step.sheet ? el("span", { text: ` · sheet ${step.sheet}` }) : null]),
    el("ul", { class: "checks" }, (step.checks || []).map((c) => el("li", { class: c.ok ? "ok" : "nok" }, [
      el("span", { class: "check-icon", role: "img", "aria-label": c.ok ? "pass" : "fail" }, icon(c.ok ? "check" : "cross")), c.text,
    ]))),
    step.charts_svg && step.charts_svg.length ? charts : null,
  ]);
}

function overrideNote(run) {
  if (!run.override) return null;
  const o = run.override;
  const text = o.by
    ? `Result set to ${o.result} by supervisor ${o.by} (${(o.at || "").replace("T", " ")}), judged ${run.judged}: ${o.reason}`
    : `Result set to ${o.result} by a supervisor`;
  return el("div", { class: "override-note", text });
}

function overrideForm(run, onSaved) {
  const result = el("select", { id: "ov-result" }, [
    el("option", { value: "OK", text: "OK" }), el("option", { value: "NOK", text: "NOK" }),
  ]);
  result.value = run.override ? run.override.result : (run.result === "OK" ? "NOK" : "OK");
  const by = el("input", { id: "ov-by", maxlength: "100", autocomplete: "name", value: run.override ? run.override.by : "" });
  const reason = el("textarea", { id: "ov-reason", maxlength: "500", rows: "3" });
  reason.value = run.override ? run.override.reason : "";
  const message = el("span", { class: "form-msg", role: "status", "aria-live": "polite" });
  const save = el("button", { type: "submit", class: "btn btn-primary", text: "Save override" });
  const clear = run.override
    ? el("button", { type: "button", class: "btn btn-secondary", text: "Remove override", onclick: () => send({ result: "" }) })
    : null;

  async function send(payload) {
    save.disabled = true;
    try {
      const saved = await sendJson(`/api/runs/${encodeURIComponent(run.run_id)}/override`, "POST", payload);
      message.className = "form-msg ok";
      setMessage(message, "ok", "Saved");
      onSaved(saved);
    } catch (err) {
      message.className = "form-msg nok";
      setMessage(message, "nok", err.message);
    } finally {
      save.disabled = false;
    }
  }
  function submit(event) {
    event.preventDefault();
    send({ result: result.value, by: by.value.trim(), reason: reason.value.trim() });
  }
  return el("form", { class: "override-form", onsubmit: submit }, [
    el("p", { class: "muted", text: `Judged result: ${run.judged || run.result}. The judged result stays on record next to the override.` }),
    el("label", { for: "ov-result", text: "Final result" }), result,
    el("label", { for: "ov-by", text: "Supervisor name" }), by,
    el("label", { for: "ov-reason", text: "Reason" }), reason,
    el("div", { class: "override-actions" }, [save, clear, message]),
  ]);
}

function detailView(runId) {
  if (!isSupervisor()) return supervisorOnly("run", "Test details");
  const parts = {
    banner: el("div"), meta: el("div"), why: el("div"), steps: el("div", { class: "steps" }), form: null,
    override: el("div"), ovKey: "",
  };
  let stepsKey = "";

  function renderRun(run) {
    noteResult(run.run_id, run.result);
    const s = statusOf(run.result);
    parts.banner.replaceChildren(el("div", { class: `verdict ${s.cls}${flashClass(run.run_id)}` }, [
      stamp(run.result, "huge"),
      el("div", {}, [
        el("div", { class: "verdict-run", text: `${run.bench_name || ""} · Run ${run.run_id.split("-")[0]}` }),
        el("div", { class: "muted", text: `Recorded ${run.recorded || "—"} · files ${run.files_present}/${run.files_total}` }),
        el("div", { class: "muted", text: `Checked ${(run.checked_at || "—").replace("T", " ")}` }),
        overrideNote(run),
      ]),
      el("a", { class: "btn btn-secondary", href: `/run/${encodeURIComponent(run.run_id)}/report.html`, text: "Download report" }),
    ]));
    parts.meta.replaceChildren(card("Test header", headerMeta(run.header)));
    const ovKey = JSON.stringify([run.override, run.judged]);
    if (ovKey !== parts.ovKey && (run.judged === "OK" || run.judged === "NOK")) {
      parts.ovKey = ovKey;
      parts.override.replaceChildren(card("Supervisor override", overrideForm(run, () => guarded(refresh))));
    }
    parts.why.replaceChildren(...[whyNok(run)].filter(Boolean));
    const key = JSON.stringify(run.steps);
    if (key !== stepsKey) {
      stepsKey = key;
      parts.steps.replaceChildren(
        el("p", { class: "chart-note" }, "Charts: red dashed lines = limits, red dots = out-of-limit readings, red bands = gear not reached."),
        ...(run.steps || []).map(stepCard),
      );
    }
  }

  async function refresh() {
    let run;
    try {
      run = await api(`/api/runs/${encodeURIComponent(runId)}`);
    } catch (err) {
      if (err.status !== 404) throw err;
      setView(el("a", { class: "back", href: "#/runs" }, [icon("left"), " Back to register"]),
        card("Run not found", el("p", { text: `No test with id ${runId}.` })));
      return;
    }
    if (!parts.form) {
      parts.form = qrForm(run, renderRun);
      const back = el("a", { class: "back", href: `#/bench/${encodeURIComponent(run.bench || "")}` }, [icon("left"), " Back to bench"]);
      setView(back, parts.banner, el("div", { class: "grid-2" }, [parts.meta, card("Gearbox identity", parts.form)]),
        parts.override, parts.why, parts.steps);
      parts.form.querySelector("input").focus();
    }
    parts.form.update(run);
    renderRun(run);
  }
  return { name: "run", refresh };
}

/* ---------- PDI: scan a kit, see whether it may go ahead ---------- */

const PDI_BLOCKED = {
  NOK: "Bench test failed. Do not start PDI.",
  INCOMPLETE: "Bench test is still running. Wait for the result.",
  none: "No bench test found for this serial. Check the scan.",
};

function pdiResult(check) {
  const s = check.allowed ? STATUS.OK : check.result === "INCOMPLETE" ? STATUS.INCOMPLETE : STATUS.NOK;
  return el("section", { class: `card operator-screen pdi ${s.cls}` }, [
    el("div", { class: "operator-verdict" }, [icon(s.icon), el("span", { text: check.allowed ? "ALLOWED" : "NOT ALLOWED" })]),
    el("p", { class: "operator-wait", text: check.allowed ? "Bench test OK. PDI can start." : PDI_BLOCKED[check.result || "none"] }),
    el("dl", { class: "operator-meta" }, [["Kit serial", check.kit], ["Tested on", check.bench_name], ["Test started", check.recorded]]
      .filter(([, value]) => value).flatMap(([label, value]) => [el("dt", { text: label }), el("dd", { text: value })])),
  ]);
}

function pdiView() {
  let kit = "";          // the kit on screen; live updates check it again
  const input = el("input", { id: "pdi-kit", maxlength: "100", autocomplete: "off", spellcheck: "false" });
  const result = el("div", { role: "status", "aria-live": "assertive" });
  const show = (...nodes) => result.replaceChildren(...nodes);
  input.addEventListener("input", () => { kit = ""; show(); });   // never leave the previous kit's verdict next to a new scan

  async function refresh() {
    if (!kit) return;
    const asked = kit;
    try {
      const check = await api(`/api/pdi?kit=${encodeURIComponent(asked)}`);
      if (asked === kit) show(pdiResult(check));
    } catch (err) {
      if (asked === kit) show();      // no answer from the server = no verdict
      throw err;
    }
  }
  function submit(event) {
    event.preventDefault();
    kit = input.value.trim();
    input.value = "";                 // ready for the next scan
    input.focus();
    show();
    guarded(refresh);
  }
  setView(el("h1", { class: "page-title", text: "PDI check" }),
    card("Scan the kit serial number", el("form", { class: "pdi-form", onsubmit: submit }, [
      el("label", { for: "pdi-kit", text: "Kit serial number" }),
      el("div", { class: "qr-row" }, [input, el("button", { type: "submit", class: "btn btn-primary", text: "Check" })]),
    ])), result);
  input.focus();
  return { name: "pdi", refresh };
}

/* ---------- supervisor sign-in ---------- */

async function loadSession() {
  try {
    const s = await api("/api/session");
    state.role = s.role;
    state.supervisorLogin = s.supervisor_login;
  } catch (err) {
    state.role = "operator";
  }
  document.querySelector('.nav a[data-route="runs"]').hidden = !isSupervisor();
  document.getElementById("scan-meta").hidden = !isSupervisor();
  document.getElementById("nav-login").textContent = isSupervisor() ? "Sign out" : "Supervisor sign-in";
}

function loginView() {
  async function refresh() {
    if (isSupervisor()) {
      await sendJson("/api/logout", "POST", {});
      await loadSession();
      toast("Signed out");
      location.hash = "#/";
      return;
    }
    if (!state.supervisorLogin) {
      setView(el("h1", { class: "page-title", text: "Supervisor sign-in" }),
        card("Not set up", el("p", { class: "notice", text: "Start the server with SUPERVISOR_PASSWORD to enable supervisor sign-in." })));
      return;
    }
    const input = el("input", { type: "password", id: "sup-pw", autocomplete: "current-password", required: true });
    const button = el("button", { type: "submit", class: "btn btn-primary", text: "Sign in" });
    const message = el("p", { class: "form-msg nok", role: "alert" });
    async function submit(event) {
      event.preventDefault();
      button.disabled = true;
      message.textContent = "";
      try {
        await sendJson("/api/login", "POST", { password: input.value });
        await loadSession();
        toast("Signed in: test details are visible");
        history.length > 1 ? history.back() : (location.hash = "#/");
      } catch (err) {
        setMessage(message, "nok", err.message);
        input.select();
      } finally {
        button.disabled = false;
      }
    }
    setView(el("h1", { class: "page-title", text: "Supervisor sign-in" }),
      card("Sign in", el("form", { class: "login", onsubmit: submit }, [
        el("label", { for: "sup-pw", text: "Supervisor password" }), el("div", { class: "qr-row" }, [input, button]), message,
      ]), "login-card"));
    input.focus();
  }
  return { name: "login", refresh };
}

/* ---------- routing + live updates ---------- */

function route() {
  const hash = location.hash.replace(/^#/, "") || "/";
  const match = hash.match(/^\/run\/(.+)$/);
  if (match) return detailView(decodeURIComponent(match[1]));
  const bench = hash.match(/^\/bench\/([^/?]+)/);
  if (bench) return dashboardView(decodeURIComponent(bench[1]));
  if (hash.startsWith("/runs")) return registerView();
  if (hash.startsWith("/admin")) return adminView();
  if (hash.startsWith("/login")) return loginView();
  if (hash.startsWith("/pdi")) return pdiView();
  return wallView();
}

function navigate() {
  state.view = route();
  document.querySelectorAll(".nav a[data-route]").forEach((a) => {
    const active = a.dataset.route === state.view.name || (state.view.name === "run" && a.dataset.route === "runs")
      || (state.view.name === "bench" && a.dataset.route === "wall");
    if (active) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  guarded(state.view.refresh);
}

let refreshTimer = null;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => guarded(state.view.refresh), REFRESH_DEBOUNCE_MS);
}

function setLive(isLive, text) {
  const pill = document.getElementById("live");
  pill.classList.toggle("on", isLive);
  pill.querySelector(".live-text").textContent = text;
}

function connectEvents() {
  if (!("EventSource" in window)) {
    setLive(false, "Polling");
    return;
  }
  const source = new EventSource("/api/events");
  source.onopen = () => setLive(true, "Live");
  source.onerror = () => setLive(false, "Reconnecting…");
  source.addEventListener("update", (event) => {
    try {
      const data = JSON.parse(event.data);
      noteResult(data.run_id, data.result);
    } catch (err) {
      console.warn("Ignoring malformed update event", err);
    }
    scheduleRefresh();
  });
}

window.addEventListener("hashchange", navigate);
document.addEventListener("DOMContentLoaded", async () => {
  await loadSession();
  navigate();
  connectEvents();
  setInterval(scheduleRefresh, POLL_INTERVAL_MS);
});
