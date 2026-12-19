// Full-HD screenshots of every page for presentations (run against the demo server of make_wall_video.sh).
// Usage: DEMO_BASE=http://127.0.0.1:8032 node demo/screenshots.mjs <out dir>
// Needs: playwright-core (npm i in demo/), system Chrome.
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";

const BASE = process.env.DEMO_BASE || "http://127.0.0.1:8032";
const OUT = process.argv[2] || "screenshots";
const SIZE = { width: 1920, height: 1080 };
const SETTLE_MS = 2500;
// Admin shows the demo's local folders; the screenshot shows the Marelli laptops' folders instead
const LAPTOPS = ["INGUR01LMCVBX", "INGUR01LM8Z3R", "INGUR01LM3RDR", "INGUR01LM8Z3V",
  "INGUR01LM3RDN", "INGUR01LM8Z3W", "INGUR01LM3RDL", "INGUR01LM3RDK"];

fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage({ viewport: SIZE });
let n = 0;

async function shot(name) {
  await page.waitForTimeout(SETTLE_MS);
  n += 1;
  const file = path.join(OUT, `${String(n).padStart(2, "0")}-${name}.png`);
  await page.screenshot({ path: file });
  console.log(file);
}

async function open(hash) {
  await page.goto(`${BASE}/${hash}`);
  await page.reload();                  // a hash change alone keeps the previous page's filters
  await page.waitForLoadState("networkidle").catch(() => {});
}

/** The demo's local folders read as the Marelli laptops' folders (Admin rows, offline messages). */
async function marelliPaths() {
  await page.evaluate(pcs => {
    const real = (n) => `\\\\${pcs[Number(n) - 1]}\\D$\\Gear Box Test Bench\\Target`;
    document.querySelectorAll(".bench-row input").forEach((input) => {
      input.value = input.value.replace(/^\/tmp\/demo_wall\/Bench(\d)\/Target$/, (_, n) => real(n));
    });
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      node.textContent = node.textContent.replace(/\/tmp\/demo_wall\/Bench(\d)\/Target/g, (_, n) => real(n));
    }
  }, LAPTOPS);
}

async function scrollTo(selector) {
  await page.locator(selector).first().evaluate(el => el.scrollIntoView({ block: "start" }));
  await page.evaluate(() => window.scrollBy(0, -90));      // keep the section title under the sticky nav
}

// 1. wall
await open("#/");
await page.waitForTimeout(1500);
await marelliPaths();
await shot("wall-all-benches");

// 2-4. bench page: header + latest test, month graph, NOK by step
await open("#/bench/3");
await shot("bench-page-running-test");
await open("#/bench/1");
await shot("bench-page-latest-test");
await scrollTo(".period-picker");
await shot("bench-month-graph-and-nok-by-step");
await page.locator(".period-picker button", { hasText: "14 days" }).click();
await scrollTo(".period-picker");
await shot("bench-graph-14-days");

// 5-6. a NOK test: why, then the step curves
await open("#/runs");
await page.locator(".chip-filter", { hasText: /^NOK$/ }).click();
await page.waitForTimeout(1200);
await page.locator("tbody tr a").first().click();
await shot("test-detail-why-nok");
await scrollTo((await page.locator(".card.step.nok").count()) ? ".card.step.nok" : ".card.step");
await shot("test-detail-step-curves");

// 7-8. register
await open("#/runs");
await shot("test-register");
await page.locator(".chip-filter", { hasText: /^NOK$/ }).click();
await page.locator('select[aria-label="Filter by failed step"]').selectOption("4 Clutch sequence");
await page.locator(".chip-filter", { hasText: "This month" }).click();
await shot("test-register-filters");

// 9. admin
await open("#/admin");
await page.waitForTimeout(1500);
await marelliPaths();
await shot("admin-benches");

await browser.close();
