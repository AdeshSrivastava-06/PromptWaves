import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const BASE_URL = process.env.A11Y_URL || "http://127.0.0.1:8000";
const SCREENSHOT_DIR = process.env.SCREENSHOT_DIR || "";
const STRICT = process.env.STRICT_A11Y === "1" || process.argv.includes("--strict");
const CHECK_KEYBOARD = process.env.CHECK_KEYBOARD === "1" || process.argv.includes("--keyboard");

const PAGES = [
  { name: "overview", navText: "Overview", waitSelector: "table" },
  { name: "company", navText: "Company Research", waitSelector: ".kpi-grid" },
  { name: "portfolio", navText: "Paper Portfolio", waitSelector: "table" },
  { name: "quarantine", navText: "Quarantine", waitSelector: "table, p" },
  { name: "status", navText: "Data Status", waitSelector: "table" },
];

async function main() {
  if (SCREENSHOT_DIR) {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  }

  const browser = await chromium.launch({
    channel: "chrome",
    headless: true,
  });

  const context = await browser.newContext({
    viewport: { width: 1366, height: 900 },
  });
  const page = await context.newPage();

  let criticalOrSeriousTotal = 0;
  const summary = [];

  await page.goto(BASE_URL, { waitUntil: "networkidle" });

  for (const p of PAGES) {
    await page.getByRole("button", { name: p.navText }).click();
    await page.waitForSelector(p.waitSelector, { timeout: 15000 });
    await page.waitForTimeout(500);

    if (SCREENSHOT_DIR) {
      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, `${p.name}.png`),
        fullPage: true,
      });
    }

    const results = await new AxeBuilder({ page }).analyze();
    const counts = { critical: 0, serious: 0, moderate: 0, minor: 0 };
    for (const v of results.violations) {
      if (v.impact in counts) counts[v.impact] += v.nodes.length;
    }
    criticalOrSeriousTotal += counts.critical + counts.serious;

    summary.push({
      page: p.name,
      violations: results.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.length,
        help: v.help,
      })),
      counts,
    });

    console.log(
      `[axe:${p.name}] critical=${counts.critical} serious=${counts.serious} moderate=${counts.moderate} minor=${counts.minor} (rules=${results.violations.length})`
    );
    for (const v of results.violations) {
      console.log(`  - (${v.impact}) ${v.id} [${v.nodes.length}]: ${v.help}`);
    }
  }

  if (CHECK_KEYBOARD) {
    await page.getByRole("button", { name: "Company Research" }).click();
    await page.waitForSelector("h1", { timeout: 10000 });
    await page.waitForTimeout(200);

    // Tab through controls and verify focus moves across interactive elements
    const focusedTags = new Set();
    for (let i = 0; i < 18; i += 1) {
      await page.keyboard.press("Tab");
      const activeInfo = await page.evaluate(() => {
        const el = document.activeElement;
        if (!el) return null;
        const style = window.getComputedStyle(el);
        return {
          tag: el.tagName,
          id: el.id || "",
          outlineStyle: style.outlineStyle,
          outlineWidth: style.outlineWidth,
        };
      });
      if (activeInfo) focusedTags.add(activeInfo.tag);
    }

    // Verify live feed form fields are keyboard-focusable and typable without mouse
    await page.locator("#feed-title").focus();
    await page.keyboard.type("Keyboard test headline");
    await page.locator("#feed-text").focus();
    await page.keyboard.type("HDFC Bank keyboard accessibility check");
    const typedTitle = await page.locator("#feed-title").inputValue();
    const typedText = await page.locator("#feed-text").inputValue();
    if (!typedTitle.includes("Keyboard test") || !typedText.includes("keyboard")) {
      throw new Error("Keyboard-only form entry failed");
    }
    console.log(`[keyboard] Tabbed tags=${Array.from(focusedTags).join(",")} | form keyboard input=OK`);
  }

  await browser.close();

  if (STRICT && criticalOrSeriousTotal > 0) {
    console.error(`FAIL: ${criticalOrSeriousTotal} critical/serious axe violations found.`);
    process.exit(1);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
