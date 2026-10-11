// スマホで決裁を最後まで（docs/m6_operations.md §8）：ログイン → 承認待ち → 申請書 → 承認 → 一覧へ戻る。
// 動いている開発環境に対して走らせる：npm run e2e（E2E_BASE・E2E_PASSWORD で変えられる）
// 承認待ちの申請がある決裁者を探して、その人で操作する（デモのデータを 1 件承認する）。
import { chromium, devices } from "playwright";

const base = process.env.E2E_BASE ?? "http://localhost:5173";
const password = process.env.E2E_PASSWORD ?? "kobai-demo";
const approvers = ["okada", "ishida", "matsuura", "hori"];

function fail(msg) {
  console.error(`✗ ${msg}`);
  process.exit(1);
}

let who = null;
for (const login of approvers) {
  const r = await fetch(`${base}/api/auth/login`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ login, password }) });
  if (!r.ok) fail(`${login} でログインできません（E2E_PASSWORD を確かめてください）`);
  const { token } = await r.json();
  const list = await (await fetch(`${base}/api/approvals`, { headers: { Authorization: `Bearer ${token}` } })).json();
  if (list.length) {
    who = { login, caseNo: list[0].case_no };
    break;
  }
}
if (!who) fail("承認待ちの申請がありません。申請書を 1 件提出してから走らせてください");

const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices["iPhone 12 Mini"] });
const page = await ctx.newPage();
try {
  await page.goto(`${base}/login`);
  await page.getByLabel("ログイン ID").fill(who.login);
  await page.getByLabel("パスワード").fill(password);
  await page.getByRole("button", { name: "ログイン", exact: true }).click();

  await page.getByRole("heading", { name: "あなたの承認待ち" }).waitFor();
  await page.getByRole("link", { name: new RegExp(who.caseNo) }).first().click();

  await page.waitForURL(`**/cases/${who.caseNo}/application`);
  const approve = page.getByRole("button", { name: "承認する" });
  await approve.waitFor();
  const box = await approve.boundingBox();
  if (!box || box.height < 40) fail(`「承認する」が押しにくい大きさです（高さ ${box?.height}px）`);
  await approve.click();

  await page.getByText(/承認しました/).first().waitFor({ timeout: 10_000 });
  await page.getByRole("link", { name: "承認待ちの一覧へ" }).click();
  await page.getByRole("heading", { name: "あなたの承認待ち" }).waitFor();
  console.log(`✓ ${who.login} がスマホで ${who.caseNo} を承認し、一覧に戻りました`);
} catch (e) {
  await page.screenshot({ path: "e2e/failure.png" });
  fail(`${e.message}（画面：e2e/failure.png）`);
} finally {
  await browser.close();
}
