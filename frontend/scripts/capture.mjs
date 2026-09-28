// 画面のスクリーンショットを撮る（デザインの確認用）。
//   node scripts/capture.mjs [出力先ディレクトリ]
import { chromium } from "playwright";

const BASE = process.env.BASE ?? "http://localhost:5173";
const OUT = process.argv[2] ?? "../.impeccable/review";
const ONLY = process.env.ONLY?.split(",");
const PAGES = [
  ["login", "/login", null],
  ["home", "/", "mizuno"],
  ["home-collapsed", "/", "mizuno", { "kobai.sidebar.collapsed": "1" }],
  ["cases", "/cases", "mizuno"],
  ["case-0512", "/cases/REQ-2026-0512", "mizuno"],
  ["case-0518", "/cases/REQ-2026-0518", "kitamura"],
  ["case-0525", "/cases/REQ-2026-0525", "kitamura"],
  ["case-0536", "/cases/REQ-2026-0536", "mizuno"],
  ["case-0521", "/cases/REQ-2026-0521", "mizuno"],
  ["review-pdf", "/cases/REQ-2026-0512/quotes/Q-0512-02", "mizuno"],
  ["review-xlsx", "/cases/REQ-2026-0512/quotes/Q-0512-01", "mizuno"],
  ["review-mail", "/cases/REQ-2026-0512/quotes/Q-0512-03", "mizuno"],
  ["review-scan", "/cases/REQ-2026-0536/quotes/Q-0536-02", "mizuno"],
  ["review-docx", "/cases/REQ-2026-0518/quotes/Q-0518-03", "kitamura"],
  ["application-0512", "/cases/REQ-2026-0512/application", "mizuno"],
  ["application-0518", "/cases/REQ-2026-0518/application", "kitamura"],
  ["suppliers", "/suppliers", "mizuno"],
  ["supplier-103", "/suppliers/SUP-103", "mizuno"],
];
const VIEWPORTS = [
  ["desktop", { width: 1440, height: 900 }],
  ["mobile", { width: 390, height: 844 }],
];

async function token(login) {
  const r = await fetch(`${BASE}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ login, password: "kobai-demo" }),
  });
  return (await r.json()).token;
}

const browser = await chromium.launch();
for (const theme of (process.env.THEMES ?? "light").split(",")) {
  for (const [vp, size] of VIEWPORTS) {
    for (const [name, path, who, extra] of PAGES.filter(([n]) => !ONLY || ONLY.includes(n))) {
      const ctx = await browser.newContext({ viewport: size, deviceScaleFactor: 2, colorScheme: theme, reducedMotion: "reduce" });
      const page = await ctx.newPage();
      if (who) {
        const t = await token(who);
        await page.addInitScript(([tk, th, ex]) => {
          sessionStorage.setItem("kobai.token", tk);
          localStorage.setItem("kobai.theme", th);
          for (const [k, v] of Object.entries(ex ?? {})) localStorage.setItem(k, v);
        }, [t, theme, extra ?? {}]);
      } else {
        await page.addInitScript((th) => localStorage.setItem("kobai.theme", th), theme);
      }
      await page.goto(BASE + path, { waitUntil: "networkidle" });
      await page.evaluate(() => document.fonts.ready);
      await page.waitForTimeout(600);
      const suffix = theme === "light" ? "" : `-${theme}`;
      await page.screenshot({ path: `${OUT}/${vp}-${name}${suffix}.png`, fullPage: true });
      await ctx.close();
    }
  }
}
await browser.close();
console.log("captured");
