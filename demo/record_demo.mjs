// Records the two demo videos of Gear Test Monitoring (captions only, no voice), in the same style as the
// Renata Visitor Management demos: white title card -> labelled stage with the real app -> "in short" card.
// Usage: node demo/record_demo.mjs live|admin      (run via demo/make_videos.sh, which prepares the server)
// Needs: playwright-core (npm i in demo/), system Chrome, ffmpeg.
import { chromium } from "playwright-core";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const BASE = process.env.DEMO_BASE || "http://127.0.0.1:8030";
const LOG_DIR = process.env.DEMO_LOG_DIR || "/tmp/demo_bench/SOP_Recordings";
const OUT = path.join(ROOT, "demo_videos");
const WORK = "/tmp/gtm_video";
const SIZE = { width: 1920, height: 1080 };
const SAMPLE_RUN = "20260810_160925";
const STEP_FILES = [
  "_GRID SELFLEARNING LOG", "5_1 CYCLE OF THE 400 GS CYCLE", "6_2 CYCLE OF THE 400 GS CYCLE", "Clutch Sequence",
  "Shift Sequence", "8_4 CYCLE OF THE 400 GS CYCLE", "15_PRESSURE DISCHARGE",
];
const MS_PER_WORD = 340;          // caption reading time
const MIN_CAPTION_MS = 2600;
const TYPE_DELAY_MS = 85;
const QR_DEMO = "MAR-GB-26-0418";
const PRODUCT = "Gear Test Monitoring";
const TOTAL_MODULES = 4;
const SAMPLES = path.join(ROOT, "samples_dec2026");     // Marelli's real kits: OK/<serial>/AA, NG/<serial>/AA
const LIVE_OK_KIT = "94G3370EDM1ASY0069587";            // good kit with the longest pressure dips (160 ms)
const NG_KIT = "94G337111M2ASY0069587";
const SUP_PASSWORD = process.env.DEMO_SUP_PASSWORD || "";

fs.mkdirSync(OUT, { recursive: true });
fs.mkdirSync(WORK, { recursive: true });

// ---------- visible cursor + spotlight, injected into every frame (the app runs inside an iframe) ----------
const OVERLAY = `(() => {
  const css = \`#gtm-cur{position:fixed;z-index:2147483647;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;
    background:rgba(241,99,102,.28);border:2px solid #D23C47;pointer-events:none;left:-60px;top:-60px;transition:transform .12s}
    #gtm-cur.down{transform:scale(.65);background:rgba(210,60,71,.55)}
    .gtm-spot{outline:4px solid #FD8253 !important;outline-offset:5px !important;border-radius:10px}\`;
  const add = () => {
    if (document.getElementById("gtm-cur") || !document.body) return;
    const s = document.createElement("style"); s.textContent = css; document.head.appendChild(s);
    const cur = document.createElement("div"); cur.id = "gtm-cur"; document.body.appendChild(cur);
    addEventListener("mousemove", e => { cur.style.left = e.clientX + "px"; cur.style.top = e.clientY + "px"; }, true);
    addEventListener("mousedown", () => cur.classList.add("down"), true);
    addEventListener("mouseup", () => cur.classList.remove("down"), true);
  };
  if (document.readyState === "loading") addEventListener("DOMContentLoaded", add); else add();
})();`;

// ---------- cards and stage ----------
const FONT = `@font-face{font-family:"Open Sans";src:url("${BASE}/static/fonts/OpenSans.ttf");font-weight:300 800}
  body{margin:0;width:1920px;height:1080px;overflow:hidden;background:#fff;font-family:"Open Sans","Segoe UI",system-ui,sans-serif;color:#29292b}`;

function titleCard(no, title, text) {
  return `<!doctype html><meta charset="utf-8"><style>${FONT}
  .c{position:absolute;left:160px;top:330px;width:1560px;animation:up .8s ease-out both}
  img{height:64px;margin-left:20px}
  .m{margin:44px 0 0;font-size:30px;font-weight:700;color:#C04E1E}
  h1{margin:14px 0 0;font-size:72px;line-height:1.1;font-weight:700;letter-spacing:-.01em}
  p{margin:26px 0 0;font-size:33px;line-height:1.45;color:#4D4F51;max-width:1500px}
  small{display:block;margin-top:40px;font-size:23px;color:#6f7072}
  @keyframes up{from{opacity:0;transform:translateY(18px)}}</style>
  <div class="c"><img src="${BASE}/static/renata-logo.png" alt="">
  <div class="m">Module ${no} of ${TOTAL_MODULES}</div><h1>${title}</h1><p>${text}</p>
  <small>Prepared for Marelli · Real-time recording, not edited</small></div>`;
}

function endCard(title, bullets) {
  return `<!doctype html><meta charset="utf-8"><style>${FONT}
  .c{position:absolute;left:160px;top:290px;width:1600px;animation:up .8s ease-out both}
  img{height:60px;margin-left:20px}
  h1{margin:44px 0 30px;font-size:58px;font-weight:700}
  li{font-size:32px;line-height:1.45;margin:0 0 14px;color:#3b3d40}
  @keyframes up{from{opacity:0;transform:translateY(18px)}}</style>
  <div class="c"><img src="${BASE}/static/renata-logo.png" alt=""><h1>${title}: in short</h1>
  <ul>${bullets.map(b => `<li>${b}</li>`).join("")}</ul></div>`;
}

/** Stage: header + labelled app frame (+ optional MMARTE folder panel) + caption bar. */
function stage(no, title, { withFolder }) {
  const appW = withFolder ? 1354 : 1840;
  return `<!doctype html><meta charset="utf-8"><style>${FONT}
  body{background:#f3f4f6}
  header{position:absolute;left:44px;top:24px;display:flex;align-items:center;gap:26px}
  header img{height:50px}
  header b{font-size:29px;font-weight:700}
  .label{position:absolute;top:96px;font-size:25px;font-weight:600;display:flex;align-items:center;gap:12px}
  .label i{width:13px;height:13px;border-radius:50%;background:#D23C47}
  #app{position:absolute;left:40px;top:136px;width:${appW}px;height:846px;border:1px solid #d9dce1;border-radius:10px;
    background:#fff;box-shadow:0 6px 24px rgba(41,41,43,.08)}
  #folder{position:absolute;left:1430px;top:136px;width:450px;height:846px;border:1px solid #d9dce1;border-radius:10px;
    background:#fff;box-shadow:0 6px 24px rgba(41,41,43,.08);overflow:hidden}
  #folder .path{padding:18px 20px;border-bottom:1px solid #e6e8ec;font:600 17px/1.4 Consolas,Menlo,monospace;color:#4D4F51}
  #folder .path small{display:block;font:400 15px "Open Sans",sans-serif;color:#6f7072;margin-bottom:4px}
  #files{list-style:none;margin:0;padding:6px 0}
  #files li{display:flex;gap:12px;align-items:flex-start;padding:10px 20px;font-size:16px;line-height:1.35;color:#3b3d40;
    animation:arrive 2.4s ease-out both}
  #files li svg{flex:none;margin-top:2px}
  #files li time{display:block;font-size:14px;color:#6f7072}
  #files .empty{color:#6f7072;font-style:italic}
  @keyframes arrive{0%{background:#ffe7da;opacity:0;transform:translateX(16px)}25%{opacity:1;transform:none}100%{background:transparent}}
  #cap{position:absolute;left:50%;bottom:22px;transform:translateX(-50%);max-width:1700px;padding:14px 30px;border-radius:8px;
    background:rgba(41,41,43,.94);color:#fff;font-size:31px;line-height:1.35;text-align:center;opacity:0;transition:opacity .3s;z-index:9}
  #cap.on{opacity:1}</style>
  <header><img src="${BASE}/static/renata-logo.png" alt=""><b>${PRODUCT} · Module ${no} · ${title}</b></header>
  <div class="label" id="appLabel" style="left:44px"><i></i><span>Quality dashboard · bench PC</span></div>
  <iframe id="app" src="about:blank"></iframe>
  ${withFolder ? `<div class="label" style="left:1434px"><i></i><span>MMARTE log folder</span></div>
  <div id="folder"><div class="path"><small>Bench PC folder (MMARTE saves here)</small>…\\SOP_Recordings</div>
  <ul id="files"><li class="empty">Waiting for the next test…</li></ul></div>` : ""}
  <div id="cap"></div>`;
}

// ---------- recorder helpers ----------
class Take {
  constructor(page) { this.page = page; }
  get app() { return this.page.frameLocator("#app"); }

  async card(html, ms) { await this.page.setContent(html, { waitUntil: "load" }); await this.page.waitForTimeout(ms); }

  async stage(no, title, opts) {
    // same origin as the app, so its SameSite=Strict sign-in cookie works inside the iframe
    await this.page.goto(`${BASE}/static/app.css`);
    await this.page.setContent(stage(no, title, opts), { waitUntil: "load" });
  }

  async open(hash) {
    await this.page.evaluate(u => { document.getElementById("app").src = u; }, `${BASE}/${hash}`);
    await this.page.waitForTimeout(2200);
  }

  async label(text) { await this.page.evaluate(t => { document.querySelector("#appLabel span").textContent = t; }, text); }

  /** Show a caption long enough to read it; `during` runs while it is on screen. */
  async say(text, { extraMs = 0, during } = {}) {
    await this.page.evaluate(t => { const c = document.getElementById("cap"); c.textContent = t; c.classList.add("on"); }, text);
    await Promise.all([this.page.waitForTimeout(readMs(text) + extraMs), during ? during() : null]);
  }

  async hide() { await this.page.evaluate(() => document.getElementById("cap").classList.remove("on")); await this.page.waitForTimeout(400); }

  async glide(locator) {
    await locator.scrollIntoViewIfNeeded().catch(() => {});
    const box = await locator.boundingBox();
    if (box) await this.page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 28 });
  }

  async click(locator) { await this.glide(locator); await this.page.waitForTimeout(250); await locator.click(); }

  async spot(locator, on = true) { await locator.evaluate((el, on) => el.classList.toggle("gtm-spot", on), on).catch(() => {}); }

  async center(locator) {
    await locator.evaluate(el => el.scrollIntoView({ behavior: "smooth", block: "center" })).catch(() => {});
    await this.page.waitForTimeout(1000);
  }

  /** Write one MMARTE log the way the bench does (temp name, then rename) and show it in the folder panel. */
  async writeLog(runId, prefix, { ok }) {
    const okSrc = path.join(HERE, "ok_variant", `${prefix}_${SAMPLE_RUN}.xls`);
    const src = ok && fs.existsSync(okSrc) ? okSrc : path.join(ROOT, "sample_logs", `${prefix}_${SAMPLE_RUN}.xls`);
    const name = `${prefix}_${runId}.xls`;
    fs.copyFileSync(src, path.join(LOG_DIR, `${name}.part`));
    fs.renameSync(path.join(LOG_DIR, `${name}.part`), path.join(LOG_DIR, name));
    const time = new Date().toLocaleTimeString("en-GB");
    await this.page.evaluate(([name, time]) => {
      const list = document.getElementById("files");
      list.querySelector(".empty")?.remove();
      const li = document.createElement("li");
      li.innerHTML = `<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="2" y="2" width="22" height="22" rx="4" fill="#1d6f42"/><path d="M8.5 8l9 10M17.5 8l-9 10" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/></svg>`;
      const div = document.createElement("div"); div.textContent = name;
      const t = document.createElement("time"); t.textContent = `written ${time}`;
      div.append(t); li.append(div); list.prepend(li);
      while (list.children.length > 9) list.lastElementChild.remove();
    }, [name, time]);
  }

  /** Copy one of Marelli's real kit logs into <LOG_DIR>/<serial>/AA/ under a new run id, like MMARTE does. */
  async writeKitLog(kind, serial, prefix, runId) {
    const srcDir = path.join(SAMPLES, kind, serial, "AA");
    const src = fs.readdirSync(srcDir).find(f => f.startsWith(`${prefix}_`));
    const dir = path.join(LOG_DIR, serial, "AA");
    fs.mkdirSync(dir, { recursive: true });
    const name = `${prefix}_${runId}.xls`;
    fs.copyFileSync(path.join(srcDir, src), path.join(dir, `${name}.part`));
    fs.renameSync(path.join(dir, `${name}.part`), path.join(dir, name));
    const time = new Date().toLocaleTimeString("en-GB");
    await this.page.evaluate(([label, time]) => {
      const list = document.getElementById("files");
      list.querySelector(".empty")?.remove();
      const li = document.createElement("li");
      li.innerHTML = `<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="2" y="2" width="22" height="22" rx="4" fill="#1d6f42"/><path d="M8.5 8l9 10M17.5 8l-9 10" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/></svg>`;
      const div = document.createElement("div"); div.textContent = label;
      const t = document.createElement("time"); t.textContent = `written ${time}`;
      div.append(t); li.append(div); list.prepend(li);
      while (list.children.length > 9) list.lastElementChild.remove();
    }, [`${serial}\\AA\\${name}`, time]);
  }

  async clearFolderPanel() {
    await this.page.evaluate(() => { document.getElementById("files").innerHTML = '<li class="empty">Waiting for the next test…</li>'; });
  }
}

function readMs(text) { return Math.max(MIN_CAPTION_MS, text.split(/\s+/).length * MS_PER_WORD); }

function newRunId() {
  const d = new Date(), p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

/** Replay a whole bench test: one file at a time, captions timed to the files. */
async function runTest(take, { ok, captions, gapMs }) {
  const runId = newRunId();
  for (let i = 0; i < STEP_FILES.length; i++) {
    await take.writeLog(runId, STEP_FILES[i], { ok });
    const caption = captions[i];
    if (caption) await take.say(caption, { extraMs: Math.max(0, gapMs - readMs(caption)) });
    else await take.page.waitForTimeout(gapMs);
  }
  return runId;
}

// ---------- the two modules ----------
const MODULES = {
  async live(t) {
    const p = t.page, app = t.app;
    await t.card(titleCard(1, "Live bench monitoring",
      "Every bench test is picked up the moment MMARTE writes its Excel logs. Each step is checked against Marelli's limits, and the verdict appears on screen with the reason."), 6500);
    await t.stage(1, "Live bench monitoring", { withFolder: true });
    await t.open("#/");
    await t.say("The quality dashboard on the bench PC. It watches the MMARTE log folder all the time.");
    const kpis = app.locator(".kpis");
    await t.glide(kpis); await t.spot(kpis);
    await t.say("Today's tests, OK, NOK and first-pass yield update by themselves. No refresh needed.");
    await t.spot(kpis, false);

    await runTest(t, { ok: true, gapMs: 4200, captions: [
      "A new gearbox test starts. MMARTE writes the first Excel log into the folder.",
      "Each log is checked within seconds of being written. Green means the step is inside the limits.",
      "Steps still running show a clock, so everyone knows where the test is.",
      null, null,
      "Hydraulic pressure, gear and shift positions, clutch and discharge: each step has its own limits.",
      null,
    ] });
    await p.waitForTimeout(6500);
    await t.glide(app.locator(".hero").first());
    await t.say("All seven steps passed: this gearbox is OK. The result is saved in the central database.");
    await t.hide();
    await t.clearFolderPanel();

    await runTest(t, { ok: false, gapMs: 2600, captions: [
      "The next gearbox goes on the bench.", null, null, null, null,
      "In the 8_4 cycle, hydraulic pressure drops below 36 bar.", null,
    ] });
    await p.waitForTimeout(6500);
    await t.say("NOK appears at once, and the failing step is marked in red.", { extraMs: 600 });
    await t.click(app.locator(".hero-stamp, .hero a").first());
    await p.waitForTimeout(2200);
    const why = app.locator(".why").first();
    await t.spot(why);
    await t.say("Opening the test shows exactly why: the step, Excel file, sheet, signal, readings checked and the limit.", { extraMs: 800 });
    await t.spot(why, false);
    const dot = app.locator("svg.chart circle").first();
    await t.center(dot); await t.glide(dot);
    await t.say("Red dashed lines are Marelli's limits. Red dots are the readings outside them.", { extraMs: 600 });
    const qr = app.locator("#qr-input");
    await t.center(qr);
    await t.click(qr);
    await t.say("The operator scans the gearbox QR code. The scanner types it like a keyboard.", {
      during: async () => { await qr.pressSequentially(QR_DEMO, { delay: TYPE_DELAY_MS }); await qr.press("Enter"); },
    });
    await t.say("The QR code is now stored with this test, so the gearbox can always be traced.");
    const report = app.getByText(/Download report/i).first();
    await t.glide(report); await t.spot(report);
    await t.say("Download report gives the full test with all charts, to share or print as PDF.");
    await t.spot(report, false);
    await t.hide();

    await t.click(app.getByRole("link", { name: "Test register", exact: true }));
    await p.waitForTimeout(1500);
    await t.say("The test register lists every test, newest first, with its QR code and the reason for any NOK.");
    const search = app.getByPlaceholder(/Search QR code/i);
    await t.click(search);
    await t.say("Search by QR code to find any gearbox in seconds.", {
      during: async () => { await search.pressSequentially(QR_DEMO, { delay: TYPE_DELAY_MS }); },
    });
    const hit = app.locator(".runs tbody tr").first();
    await t.glide(hit); await t.spot(hit);
    await t.say("One match: this gearbox's test, with its verdict and the reason.", { extraMs: 600 });
    await t.spot(hit, false);
    await t.hide();
    await search.fill("");
    await p.waitForTimeout(900);
    await t.click(app.getByRole("button", { name: /^NOK/ }).first());
    await p.waitForTimeout(1200);
    const missing = app.getByText(/log file missing/i).first();
    if (await missing.count()) { await t.center(missing); await t.glide(missing); }
    await t.say("A missing log file is NOK too, and the missing file is named.", { extraMs: 600 });
    const exp = app.getByText(/Export to Excel/i).first();
    await t.center(exp); await t.glide(exp); await t.spot(exp);
    await t.say("Export to Excel downloads exactly what is on screen, every step with its result and reason.");
    await t.spot(exp, false);
    await t.hide();
    await t.card(endCard("Live bench monitoring", [
      "New tests are picked up automatically: no button, no refresh",
      "Each step is judged as soon as MMARTE writes its Excel log",
      "Every NOK comes with the reason: step, file, sheet, signal and limit",
      "A missing log file makes the test NOK, and names the file",
      "QR scan, search, PDF report and Excel export from the same screen",
    ]), 9000);
  },

  async admin(t) {
    const p = t.page, app = t.app;
    await t.card(titleCard(2, "Admin panel",
      "Choose the folder MMARTE writes to, set Marelli's pass / fail limits and the scanning timing. Only an admin can change them."), 6500);
    await t.stage(2, "Admin panel", { withFolder: false });
    await t.label("Admin · bench PC");
    await t.open("#/admin");
    await t.say("The admin page. On the bench PC it opens directly. From other PCs it asks for the admin password.");
    const status = app.locator(".watch-meta").first();
    await t.glide(status); await t.spot(status);
    await t.say("It shows the folder being watched and its status. This folder has no tests yet.");
    await t.spot(status, false);
    await t.click(app.getByRole("button", { name: /Up/ }).first());
    await p.waitForTimeout(1200);
    await t.say("Browse the PC's drives and folders, or type a path.", { extraMs: 400 });
    await t.click(app.getByRole("button", { name: /SOP_Recordings/ }).first());
    await p.waitForTimeout(1300);
    const found = app.locator(".found").first();
    await t.glide(found); await t.spot(found);
    await t.say("Before switching, it shows what is inside: how many MMARTE log files and tests.");
    await t.spot(found, false);
    await t.click(app.getByRole("button", { name: /Watch this folder/i }));
    await p.waitForTimeout(1200);
    await t.say("Watch this folder. From now on it is scanned again and again, and every new test is picked up automatically.", { extraMs: 800 });
    await t.glide(status); await t.spot(status);
    await t.say("Within seconds the status shows the tests found in the new folder.", { extraMs: 1500 });
    await t.spot(status, false);

    await t.center(app.getByRole("heading", { name: /Pass \/ fail limits/i }));
    await t.say("Every pass / fail limit from Marelli's specification, grouped by step: sensors, pressure, gear errors, clutch and discharge.", { extraMs: 600 });
    const pmin = app.locator("#f-pressure_min");
    await t.center(pmin);
    await t.click(pmin);
    await pmin.fill("");
    await t.say("Wrong values are refused. Here, a pressure minimum above the maximum…", {
      during: async () => { await pmin.pressSequentially("60", { delay: 220 }); },
    });
    await t.click(app.getByRole("button", { name: /Save changes/i }));
    await p.waitForTimeout(1200);
    await t.center(pmin);
    await t.say("…is not saved. The field to fix is marked with the reason.", { extraMs: 600 });
    await t.hide();
    await t.click(app.getByRole("button", { name: /Discard/i }));
    await p.waitForTimeout(800);
    const gears = app.locator("#f-max_gear_errors");
    await t.center(gears);
    await t.click(gears);
    await gears.fill("");
    await t.say("A real change: Quality decides to allow 4 gear errors per cycle instead of 5.", {
      during: async () => { await gears.pressSequentially("4", { delay: 220 }); },
    });
    await t.click(app.getByRole("button", { name: /Save changes/i }));
    await p.waitForTimeout(1500);
    await t.say("Saved. Every test still in the folder is re-checked with the new limits, automatically.", { extraMs: 800 });
    await t.center(app.getByRole("heading", { name: /^Scanning$/ }));
    await t.glide(app.locator("#f-missing_after_minutes"));
    await t.say("Scanning: how often the folder is checked, and how long to wait for a missing log before the test is NOK.", { extraMs: 600 });
    await t.label("Quality dashboard · any PC on the network");
    await t.click(app.getByRole("link", { name: "Dashboard", exact: true }));
    await p.waitForTimeout(1800);
    await t.say("The dashboard follows the admin settings straight away. Operators never need to restart anything.");
    await t.hide();
    await t.card(endCard("Admin panel", [
      "Pick the MMARTE folder with a folder browser; it is then scanned automatically",
      "See how many logs and tests a folder has before switching",
      "Edit every pass / fail limit; wrong values are refused",
      "Saving re-checks the tests in the folder with the new limits",
      "Protected: opens on the bench PC, password from other PCs",
    ]), 9000);
  },
};

MODULES.marelli = async function marelli(t) {
  const p = t.page, app = t.app;
  await t.card(titleCard(3, "Marelli's real kits · operator and supervisor",
    "Tested on the 10 good kits and 1 bad kit Marelli sent in December. The operator sees only green or red. A supervisor signs in to see why, and can override with a reason."), 7500);
  await t.stage(3, "Real kits · operator and supervisor", { withFolder: true });
  await t.label("Operator screen · bench PC");
  await t.open("#/runs");
  const table = app.locator(".runs").first();
  await t.glide(table); await t.spot(table);
  await t.say("Marelli's good kits are already checked: all OK. The serial is read from each kit's MMARTE folder, so nobody types it.", { extraMs: 600 });
  await t.spot(table, false);
  await t.say("Operators see only the result. No reasons, charts or reports on this screen.");
  await t.hide();

  await t.open("#/");
  const runId = newRunId();
  const okCaps = [
    "A new kit goes on the bench. MMARTE writes its first Excel log into the kit's folder.",
    "Each log is checked within seconds of being written.",
    "In this kit, hydraulic pressure dips just under 36 bar several times.",
    null,
    "Every good kit Marelli sent has these short dips. The longest lasts 160 ms.",
    "Dips shorter than 300 ms are allowed. A reading below 35 bar is never allowed.",
    null,
  ];
  for (let i = 0; i < STEP_FILES.length; i++) {
    await t.writeKitLog("OK", LIVE_OK_KIT, STEP_FILES[i], runId);
    const cap = okCaps[i];
    if (cap) await t.say(cap, { extraMs: Math.max(0, 4200 - readMs(cap)) }); else await p.waitForTimeout(4200);
  }
  await p.waitForTimeout(6000);
  const hero = app.locator(".hero").first();
  await t.glide(hero); await t.spot(hero);
  await t.say("All seven steps passed. The operator sees a big green OK, and that is all they need.", { extraMs: 600 });
  await t.spot(hero, false);
  await t.hide();
  await t.clearFolderPanel();

  const ngRun = newRunId();
  await t.writeKitLog("NG", NG_KIT, "15_PRESSURE DISCHARGE", ngRun);
  await t.say("Now Marelli's bad kit: its pressure discharge log arrives.", { extraMs: 3800 });
  await t.glide(hero); await t.spot(hero);
  await t.say("Red NOK, straight away. A failed step can never come good, so the operator doesn't wait for the other files.", { extraMs: 800 });
  await t.spot(hero, false);
  await t.click(app.locator(".hero-stamp").first());
  await p.waitForTimeout(2000);
  const note = app.locator(".operator-note").first();
  await t.glide(note); await t.spot(note);
  await t.say("Opening the test shows the operator only the result and the kit's serial. The details are for the supervisor.");
  await t.spot(note, false);
  await t.hide();

  await t.label("Supervisor signed in · same screen");
  await t.click(app.locator("#nav-login"));
  await p.waitForTimeout(1200);
  const pw = app.locator("#sup-pw");
  await t.click(pw);
  await t.say("The supervisor signs in with their own password.", {
    during: async () => { await pw.pressSequentially(SUP_PASSWORD, { delay: TYPE_DELAY_MS }); await pw.press("Enter"); },
  });
  await app.locator("#nav-login", { hasText: "sign out" }).waitFor({ timeout: 10000 });   // signed in
  await t.open(`#/run/${ngRun}`);
  const why = app.locator(".why").first();
  await why.waitFor({ timeout: 10000 });
  await t.center(why); await t.spot(why);
  await t.say("Now the reason shows: step 7 pressure discharge, its Excel file and sheet. Pressure ends at 2.4 bar, and the limit is below 2.", { extraMs: 800 });
  await t.spot(why, false);
  const chart = app.locator(".card.step.nok svg.chart").first();
  await t.center(chart); await t.glide(chart);
  await t.say("The chart shows the pressure falling during discharge, and where it ended against the limit.", { extraMs: 600 });

  const by = app.locator("#ov-by");
  await t.center(by);
  await t.say("Only a supervisor can change a result. They enter their name and the reason.", {
    during: async () => {
      await app.locator("#ov-result").selectOption("OK");
      await t.click(by);
      await by.pressSequentially("Shift Supervisor", { delay: TYPE_DELAY_MS });
      const reason = app.locator("#ov-reason");
      await t.click(reason);
      await reason.pressSequentially("Re-tested on the bench: discharge 0.4 bar", { delay: 55 });
    },
  });
  await t.click(app.getByRole("button", { name: "Save override" }));
  await p.waitForTimeout(1800);
  const verdict = app.locator(".verdict").first();
  await t.center(verdict); await t.spot(verdict);
  await t.say("The result is now OK. Who changed it, when and why are saved, and the original NOK stays on record.", { extraMs: 800 });
  await t.spot(verdict, false);
  await t.hide();

  await t.open(`#/run/${runId}`);
  const step6 = app.locator(".card.step").nth(5);
  await t.center(step6); await t.spot(step6);
  await t.say("On the good kit, the supervisor sees each dip that was measured: 4 dips, the longest 160 ms against 300 ms allowed.", { extraMs: 1000 });
  await t.spot(step6, false);
  await t.hide();

  await t.click(app.getByRole("link", { name: "Test register", exact: true }));
  await p.waitForTimeout(1500);
  const exp = app.getByText(/Export to Excel/i).first();
  await t.glide(exp); await t.spot(exp);
  await t.say("Signed in, the supervisor also gets the reasons column, the Excel export and the reports.");
  await t.spot(exp, false);
  await t.click(app.locator("#nav-login"));
  await p.waitForTimeout(1800);
  await t.label("Operator screen · bench PC");
  await t.say("Signing out returns the screen to the operator view: green or red only.");
  await t.hide();
  await t.card(endCard("Marelli's real kits", [
    "All 10 of Marelli's good kits pass; the bad kit fails at pressure discharge",
    "Short pressure dips (up to 300 ms) are allowed; nothing below 35 bar",
    "Kit serial read from the MMARTE folder automatically",
    "Operator sees green or red only; NOK shows straight away",
    "Supervisor sign-in for reasons, charts, reports and overrides with a reason",
  ]), 9500);
};

// ---------- module 4: the 8-bench wall, bench page, register, admin (run via demo/make_wall_video.sh) ----------
const WALL_ROOT = process.env.DEMO_WALL_ROOT || "/tmp/demo_wall";
const LIVE_BENCH = 3;
const LIVE_KIT = "94G3370B9M2ASY0069587";      // a good kit: the live test ends OK
const LIVE_FILE_GAP_MS = 2400;

/** One new test on a bench laptop, file by file (copied, so each file is "just written"). */
async function liveKit(t, serial) {
  const runId = newRunId();
  const dir = path.join(WALL_ROOT, `Bench${LIVE_BENCH}`, "Target", serial, "AA");
  fs.mkdirSync(dir, { recursive: true });
  const srcDir = path.join(SAMPLES, "OK", LIVE_KIT, "AA");
  for (const prefix of STEP_FILES) {
    const src = fs.readdirSync(srcDir).find(f => f.startsWith(`${prefix}_`));
    const name = `${prefix}_${runId}.xls`;
    fs.copyFileSync(path.join(srcDir, src), path.join(dir, `${name}.part`));
    fs.renameSync(path.join(dir, `${name}.part`), path.join(dir, name));
    await t.page.waitForTimeout(LIVE_FILE_GAP_MS);
  }
}

MODULES.wall = async function wall(t) {
  const p = t.page, app = t.app;
  await t.card(titleCard(4, "All benches on one screen",
    "Every bench laptop's MMARTE folder is watched from the server PC. The wall shows each bench's latest verdict; one click opens its graphs, the reasons and the full test register."), 7000);
  await t.stage(4, "All benches", { withFolder: false });
  await t.label("Wall · server PC and shop-floor TV");
  await t.open("#/");
  await t.say("The wall: all 8 bench laptops at a glance, made for the 60-inch TV on the shop floor.");
  const tiles = app.locator(".bench-tile");
  await t.glide(tiles.nth(0)); await t.spot(tiles.nth(0));
  await t.say("Each tile shows the latest kit, its verdict, the time and today's OK / NOK count.");
  await t.spot(tiles.nth(0), false);
  const nokTile = app.locator(".bench-tile.nok").first();
  if (await nokTile.count()) { await t.glide(nokTile); await t.spot(nokTile); await t.say("Red means the last gearbox on that bench failed."); await t.spot(nokTile, false); }
  await t.glide(tiles.nth(7)); await t.spot(tiles.nth(7));
  await t.say("A laptop that is switched off shows as Offline. Its history stays; it reconnects by itself.");
  await t.spot(tiles.nth(7), false);

  const live = tiles.nth(LIVE_BENCH - 1);
  await t.glide(live); await t.spot(live);
  await t.say(`A new gearbox starts on Bench ${LIVE_BENCH}. Watch its tile while MMARTE writes the seven logs.`, {
    extraMs: 2000, during: () => liveKit(t, "94G35A0B9M2ASY0069587"),
  });
  await p.waitForTimeout(4000);
  await t.say("Judged within seconds of the last file: no refresh, no one has to look at the Excel logs.");
  await t.spot(live, false);
  await t.hide();

  await t.click(live);
  await t.label(`Bench ${LIVE_BENCH} · click any tile`);
  await p.waitForTimeout(1500);
  await t.glide(app.locator(".kpis"));
  await t.say("Bench page: today's tests, OK, NOK and yield, and the latest test with all seven steps.");
  const trend = app.locator("svg.trend");
  await t.center(trend); await t.spot(trend.locator("xpath=ancestor::section[1]"));
  await t.say("The month graph: green OK, red NOK, with the count on every bar and every date below.");
  await t.spot(trend.locator("xpath=ancestor::section[1]"), false);
  for (const label of ["14 days", "12 months", "This month"]) {
    await t.click(app.locator(".period-picker button", { hasText: label }));
    await p.waitForTimeout(1600);
  }
  const pareto = app.locator(".pareto");
  await t.glide(pareto); await t.spot(pareto.locator("xpath=ancestor::section[1]"));
  await t.say("NOK by step shows where gearboxes fail. Here: step 4, the clutch sequence.");
  await t.spot(pareto.locator("xpath=ancestor::section[1]"), false);
  await t.hide();

  const nokRows = app.locator("tr", { has: app.locator(".nok") }).locator("a");
  const nokRow = (await nokRows.count()) ? nokRows.first() : app.locator("tr a").first();
  await t.center(nokRow);
  await t.click(nokRow);
  await p.waitForTimeout(2500);
  const why = app.locator(".card.why");
  if (await why.count()) { await t.glide(why); await t.spot(why); await t.say("Why NOK: the step, the log file and the reading that went out of limit."); await t.spot(why, false); }
  const chart = app.locator(".card.step .charts").first();
  await t.center(chart);
  await t.say("Each step's curves straight from the log, with the limits drawn in. A supervisor can override with a reason.");
  await t.hide();

  await t.open("#/runs");
  await t.label("Test register · every test, all benches");
  await t.say("The test register: every test of every bench, 50 per page, newest first.");
  await t.click(app.locator(".chip-filter", { hasText: /^NOK$/ }));
  await p.waitForTimeout(1200);
  const step = app.locator('select[aria-label="Filter by failed step"]');
  await t.glide(step);
  await step.selectOption("4 Clutch sequence");
  await t.say("Filter by bench, by result, by the step that failed, and by date.", { during: async () => {
    await p.waitForTimeout(1600);
    await t.click(app.locator(".chip-filter", { hasText: "Last 7 days" }));
  } });
  const next = app.locator(".pager-nav button", { hasText: "Next" }).first();
  if (await next.isEnabled()) { await t.click(next); await p.waitForTimeout(1500); }
  const exportLink = app.locator("a", { hasText: "Export to Excel" });
  await t.glide(exportLink); await t.spot(exportLink);
  await t.say("Export to Excel downloads exactly the filtered list, for the quality report.");
  await t.spot(exportLink, false);
  await t.hide();

  await t.open("#/admin");
  await t.label("Admin · benches and limits");
  await p.waitForTimeout(1500);
  const rows = app.locator(".bench-rows");
  await t.glide(rows); await t.spot(rows);
  await t.say("Admin: one row per bench laptop and its log folder, with live status and the number of kit folders.");
  await t.spot(rows, false);
  await t.say("Only this month's history is imported, so a new laptop is ready in minutes.");
  await t.hide();

  await t.card(endCard("All benches", [
    "8 bench laptops watched from the server PC, each in its own thread",
    "Wall for the TV: latest verdict, kit and today's count per bench",
    "Bench page: month graph with daily counts, NOK by step, reasons and curves",
    "Register with bench / result / failed step / date filters, paging and Excel export",
    "Everything saved in the server's database; offline laptops keep their history",
  ]), 9000);
};

const NAMES = { live: "1-Live-bench-monitoring", admin: "2-Admin-panel", marelli: "3-Marelli-kits-operator-supervisor",
  wall: "4-All-benches-wall-tour" };

async function record(name) {
  // window-size must match the frame, or Chrome's screencast leaves a grey band at the bottom
  const browser = await chromium.launch({ channel: "chrome", args: [`--window-size=${SIZE.width},${SIZE.height}`] });
  const ctx = await browser.newContext({ viewport: SIZE, recordVideo: { dir: WORK, size: SIZE }, acceptDownloads: true });
  await ctx.addInitScript(OVERLAY);
  const page = await ctx.newPage();
  page.on("pageerror", e => console.error(`  page error: ${e.message}`));
  const started = Date.now();
  await MODULES[name](new Take(page));
  const video = page.video();
  await ctx.close();
  await browser.close();
  const seconds = (Date.now() - started) / 1000;
  const out = path.join(OUT, `${NAMES[name]}.mp4`);
  // edit: trim the blank first frames, fade in/out, H.264 without audio
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", "0.4", "-i", await video.path(),
    "-vf", `fade=t=in:st=0:d=0.6,fade=t=out:st=${Math.max(0, seconds - 1.6).toFixed(2)}:d=0.8`,
    "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
    "-movflags", "+faststart", out]);
  console.log(`✔ ${out} (${seconds.toFixed(0)} s)`);
}

const which = process.argv.slice(2);
if (!which.length || which.some(w => !MODULES[w])) {
  console.error("usage: node demo/record_demo.mjs live|admin|marelli|wall [...]");
  process.exit(2);
}
for (const name of which) await record(name);
