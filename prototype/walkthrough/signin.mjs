// Shot 1: the real Sign in with ZeroGen through the pack's dialog, against staging.
import fs from "node:fs";
import { launch, shot, sleep } from "./zgcap.mjs";
const SUFFIX = process.argv[2] ? `-${process.argv[2]}` : "";
const OUT = "D:/comfy-test/walkthrough/scratch/device.json";
fs.rmSync(OUT, { force: true });
const { browser, page } = await launch();
await page.evaluate(async () => { await app.loadGraphData({ last_node_id: 0, last_link_id: 0, nodes: [], links: [], groups: [], config: {}, extra: {}, version: 0.4 }); });
await page.keyboard.press("Escape");
await sleep(800);
page.on("response", async (r) => {
  if (r.url().includes("/zerogen/signin/start") && r.ok()) {
    const b = await r.json();
    fs.writeFileSync(OUT, JSON.stringify({ user_code: b.user_code, verification_uri: b.verification_uri, verification_uri_complete: b.verification_uri_complete, expires_at: b.expires_at }));
  }
});
await page.getByRole("button", { name: "ZeroGen account" }).click();
await page.getByText("Sign in with ZeroGen", { exact: true }).waitFor();
await sleep(500);
await shot(page, "01a-account-signed-out" + SUFFIX);
await page.getByText("Sign in with ZeroGen", { exact: true }).click();
await page.locator("[data-zg-secret]").waitFor({ timeout: 60000 }).catch(async () => { await shot(page, "zz-signin-start-failed"); });
await sleep(800);
await shot(page, "01b-signin-device-code" + SUFFIX);
console.log("device code shown; waiting for approval");
const t0 = Date.now();
while (Date.now() - t0 < 16 * 60 * 1000) {
  if (await page.getByText("Organization", { exact: true }).count()) break;
  if (await page.getByText(/Sign-in ended|Couldn't start/).count()) break;
  await sleep(2000);
}
await sleep(1000);
await shot(page, "01c-account-signed-in" + SUFFIX);
console.log("final text:", (await page.locator(".zg-body").innerText()).replace(/\s+/g, " ").slice(0, 600));
await browser.close();
