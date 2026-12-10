import lighthouse from "lighthouse";
import { chromium } from "playwright";

const URL = process.env.A11Y_URL || "http://127.0.0.1:8000";

async function main() {
  const port = 9222;
  const browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    args: [`--remote-debugging-port=${port}`],
  });

  try {
    const result = await lighthouse(URL, {
      port,
      output: "json",
      onlyCategories: ["accessibility"],
      logLevel: "error",
    });

    const cat = result.lhr.categories.accessibility;
    const score = Math.round((cat.score || 0) * 100);
    console.log(`[lighthouse] Accessibility Score: ${score}/100`);

    for (const ref of cat.auditRefs) {
      const audit = result.lhr.audits[ref.id];
      if (audit && audit.score !== null && audit.score < 1) {
        console.log(`  - FAIL (${audit.id}): ${audit.title} [items=${audit.details?.items?.length || 0}]`);
      }
    }

    if (process.env.STRICT_LIGHTHOUSE === "1" && score < 95) {
      console.error(`FAIL: Lighthouse accessibility score ${score} < 95`);
      process.exit(1);
    }
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
