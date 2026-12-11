// Round two: every modal as a sequence (open, use, close or result), ZeroGen Image run for real,
// and short clips of the two pickers.
//   node modals.mjs <tag> <sections, comma-separated>
// sections: library, model, image, account, signedout, errors, signout (stub), clips
import fs from "node:fs";
import path from "node:path";
import { launch, shot, sleep, URL, MEDIA, recorder, addCursor, caption, encode } from "./zgcap.mjs";
import { fitView } from "./graph.mjs";

const [tag = "real", sectionsArg = "library"] = process.argv.slice(2);
const sections = sectionsArg.split(",");
const name = (n) => `${n}-${tag}`;
const PLATE = process.env.ZG_PLATE || "SH010_plate";
const TOKEN = "D:/comfy-test/base/user/__zerogen/default/signin.json";
const ASIDE = TOKEN + ".walkthrough-aside";

const { browser, page } = await launch();
await addCursor(page);

// ------------------------------------------------------------------ helpers
const idle = async () => {
  await sleep(1500);
  let empty = 0;
  for (let i = 0; i < 900 && empty < 2; i++) {
    const q = await (await fetch(URL + "/api/queue")).json();
    empty = !q.queue_running.length && !q.queue_pending.length ? empty + 1 : 0;
    await sleep(600);
  }
};
async function fresh() {
  await page.goto(URL, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => window.app?.graph && window.zerogenDemo?.ZG.meLoaded, null, { timeout: 120000 });
  await sleep(2500);
  for (let i = 0; i < 10; i++) {
    await page.evaluate(() => { app.graph.clear(); app.graph.setDirtyCanvas(true, true); });
    await sleep(600);
    if ((await page.evaluate(() => app.graph._nodes.length)) === 0) break;
  }
  await addCursor(page);
  await page.mouse.move(1300, 800);
}
const add = (type, x, y, w, widgets = {}) => page.evaluate(({ type, x, y, w, widgets }) => {
  const n = LiteGraph.createNode(type); n.pos = [x, y]; app.graph.add(n);
  for (const [k, v] of Object.entries(widgets)) { const wd = n.widgets.find((z) => z.name === k); wd.value = v; wd.callback?.(v); }
  n.setSize([w || n.size[0], n.computeSize()[1]]);
  return n.id;
}, { type, x, y, w, widgets });
const link = (a, ao, b, bi) => page.evaluate(({ a, ao, b, bi }) => {
  const A = app.graph.getNodeById(a), Bn = app.graph.getNodeById(b);
  A.connect(typeof ao === "number" ? ao : A.outputs.findIndex((x) => x.name === ao), Bn, typeof bi === "number" ? bi : Bn.inputs.findIndex((x) => x.name === bi));
}, { a, ao, b, bi });
const widgetPos = (id, widget) => page.evaluate(({ id, widget }) => {
  const n = app.graph.getNodeById(id);
  const w = n.widgets.find((x) => x.name === widget);
  const ds = app.canvas.ds, el = app.canvas.canvas.getBoundingClientRect();
  return { x: (n.pos[0] + n.size[0] / 2 + ds.offset[0]) * ds.scale + el.left, y: (n.pos[1] + (w.last_y ?? w.y ?? 0) + 10 + ds.offset[1]) * ds.scale + el.top };
}, { id, widget });
const move = (x, y, steps = 16) => page.mouse.move(x, y, { steps });
const click = async (x, y) => { await move(x, y); await sleep(200); await page.mouse.click(x, y); };
const clickEl = async (loc) => { const b = await loc.boundingBox(); await click(b.x + b.width / 2, b.y + b.height / 2); };
const hoverEl = async (loc, dx = 0.5) => { const b = await loc.boundingBox(); await move(b.x + b.width * dx, b.y + b.height / 2); };
const typeSlow = (text) => page.keyboard.type(text, { delay: 85 });
const view = (scale, x, y) => fitView(page, { scale, x, y });
const runButton = () => page.getByRole("button", { name: "Run", exact: true });
const resultText = (id) => page.evaluate((id) => app.graph.getNodeById(id)?.zgResultEl?.innerText || "", id);

// ------------------------------------------------------------------ Library picker
async function libraryPicker({ snap = true, captions = false, reuse = false } = {}) {
  const cap = (t) => captions && caption(page, t);
  const nap = (ms) => sleep(captions ? Math.round(ms * 0.55) : ms);
  const plate = captions ? (process.env.ZG_CLIP_PLATE || PLATE) : PLATE;
  if (!reuse) await fresh();
  const load = await add("ZeroGen_LoadAsset", 0, 0, 420);
  const prev = await add("PreviewImage", 470, 0, 380);
  await link(load, "image", prev, "images");
  await view(1.25, 110, 150);
  await nap(600);
  await cap("<b>ZeroGen Load Asset</b>: open the Library picker from the node");
  const b = await widgetPos(load, "🔍 Pick from Library…");
  await move(b.x, b.y);
  await nap(900);
  if (snap) await shot(page, name("11a-library-picker-button"));
  await page.mouse.click(b.x, b.y);
  await nap(150);
  if (snap) await shot(page, name("11b-library-picker-opening"));
  await page.locator(".zg-tile").first().waitFor({ timeout: 30000 });
  await page.waitForFunction(() => [...document.querySelectorAll(".zg-tile img")].every((i) => i.complete), null, { timeout: 30000 }).catch(() => {});
  await cap("Browse the shared Library with previews, newest first (test mode: the API sandbox)");
  await nap(1200);
  await move(700, 520);
  await nap(800);
  if (snap) await shot(page, name("11c-library-picker-browse"));
  await cap("Search by name, and filter by type or favorites");
  await clickEl(page.locator(".zg-dialog input.zg-input").first());
  await typeSlow(PLATE.replace("_", " ").split(" ")[0]);
  await page.waitForFunction(() => !document.querySelector(".zg-grid .zg-spin"), null, { timeout: 30000 });
  await nap(1200);
  if (snap) await shot(page, name("11d-library-picker-search"));
  await page.locator(".zg-dialog input.zg-input").first().fill("");
  await clickEl(page.locator(".zg-dialog select"));
  await page.locator(".zg-dialog select").selectOption("video");
  await page.locator(".zg-dialog .zg-muted").last().click().catch(() => {}); // dismiss the native list
  await page.waitForFunction(() => !document.querySelector(".zg-grid .zg-spin"), null, { timeout: 30000 });
  await nap(1500);
  if (snap) await shot(page, name("11e-library-picker-filter-videos"));
  if (!(await page.locator(".zg-overlay").count())) throw new Error("Escape on the select closed the dialog");
  await page.locator(".zg-dialog select").selectOption("");
  if (!captions) {
    await clickEl(page.locator(".zg-dialog input[type=checkbox]"));
    await page.waitForFunction(() => !document.querySelector(".zg-grid .zg-spin"), null, { timeout: 30000 });
    await nap(1500);
    if (snap) await shot(page, name("11f-library-picker-filter-favorites"));
    await clickEl(page.locator(".zg-dialog input[type=checkbox]"));
  }
  await page.locator(".zg-dialog input.zg-input").first().fill(plate);
  await page.waitForFunction(() => !document.querySelector(".zg-grid .zg-spin") && document.querySelector(".zg-tile"), null, { timeout: 30000 });
  await nap(1200);
  await cap("Pick an asset: the node keeps its ID, never its bytes");
  const tile = page.locator(".zg-tile").first();
  await hoverEl(tile);
  await nap(900);
  if (snap) await shot(page, name("11g-library-picker-select"));
  await clickEl(tile);
  await page.waitForFunction(() => !document.querySelector(".zg-overlay"), null, { timeout: 10000 });
  await nap(1500);
  await move(1250, 760);
  await nap(500);
  if (snap) await shot(page, name("11h-library-picker-node-updated"));
  await cap("Run: Load Asset checks access with ZeroGen, downloads once into its cache, and decodes to IMAGE");
  await clickEl(runButton());
  await idle();
  await nap(1500);
  await move(1250, 860);
  if (snap) await shot(page, name("11i-library-picker-loaded"));
  console.log("load result:", await resultText(load));
  await cap("");
}

// ------------------------------------------------------------------ model picker (on ZeroGen Image)
async function modelPicker({ snap = true, captions = false, reuse = false } = {}) {
  const cap = (t) => captions && caption(page, t);
  if (!reuse) await fresh();
  const img = await add("ZeroGen_RunImage", 0, 0, 470, {
    model_id: "openai/gpt-image-2/generate",
    prompt: "Key art: a lighthouse on a basalt cliff at blue hour, film grain",
    settings: process.env.ZG_IMAGE_SETTINGS || "{}",
    variation: Math.floor(Math.random() * 900) + 100,
  });
  await view(1.3, 420, 120);
  await page.waitForFunction((id) => { const n = app.graph.getNodeById(id); return n.zgQuote && !/Quoting/.test(n.zgQuoteEl.textContent); }, img, { timeout: 30000 }).catch(() => {});
  await sleep(800);
  await cap("<b>ZeroGen Image</b>: the model is a plain ID with the pack's search picker");
  const b = await widgetPos(img, "🔍 Pick model…");
  await move(b.x, b.y);
  await sleep(900);
  if (snap) await shot(page, name("12a-model-picker-button"));
  await page.mouse.click(b.x, b.y);
  await sleep(120);
  if (snap) await shot(page, name("12b-model-picker-opening"));
  await page.locator(".zg-item").first().waitFor({ timeout: 30000 });
  await sleep(900);
  await move(800, 600);
  if (snap) await shot(page, name("12c-model-picker-browse"));
  await cap("Search the organization's catalog, and filter by operation");
  await typeSlow("seedream");
  await sleep(900);
  if (snap) await shot(page, name("12d-model-picker-search"));
  await clickEl(page.locator(".zg-dialog select"));
  await page.locator(".zg-dialog select").selectOption("generate");
  await page.locator(".zg-dialog .zg-muted").last().click().catch(() => {});
  await sleep(900);
  if (snap) await shot(page, name("12e-model-picker-filter-operation"));
  const row = page.locator(".zg-item", { hasText: process.env.ZG_IMAGE_MODEL || "bytedance/seedream-5-flash/generate" }).first();
  await hoverEl(row, 0.3);
  await sleep(900);
  if (snap) await shot(page, name("12f-model-picker-select"));
  await cap("The node takes the model ID and quotes the new request");
  await clickEl(row);
  await sleep(500);
  await move(1250, 780);
  if (snap) await shot(page, name("12g-model-picker-node-quoting"));
  await page.waitForFunction((id) => { const n = app.graph.getNodeById(id); return n.zgQuote && !/Quoting/.test(n.zgQuoteEl.textContent); }, img, { timeout: 30000 }).catch(() => {});
  await sleep(1200);
  if (snap) await shot(page, name("12h-model-picker-node-quoted"));
  await cap("");
  return img;
}

// ------------------------------------------------------------------ ZeroGen Image, run for real
async function imageRun() {
  const img = await modelPicker({ snap: false });
  await shot(page, name("16a-image-ready"));
  await clickEl(runButton());
  await sleep(Number(process.env.ZG_IMAGE_INPROGRESS_MS || 3500));
  await move(1250, 860);
  await shot(page, name("16b-image-running"));
  await idle();
  await sleep(2000);
  await view(0.95, 420, 110);
  await sleep(800);
  await shot(page, name("16c-image-finished"));
  console.log("image result:", await resultText(img));
}

// ------------------------------------------------------------------ the account dialog
async function account() {
  await fresh();
  const btn = page.getByRole("button", { name: "ZeroGen account" });
  await hoverEl(btn);
  await sleep(1200);
  await shot(page, name("13a-account-button"));
  await clickEl(btn);
  await sleep(60);
  await shot(page, name("13b-account-opening"));
  await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  await sleep(700);
  await shot(page, name("13c-account-signed-in"));
  await hoverEl(page.getByText("Done", { exact: true }));
  await sleep(500);
  await page.keyboard.press("Escape");
  await sleep(700);
  await shot(page, name("13d-account-closed"));
}

// Signed out without revoking anything: the stored sign-in is set aside, then put back.
async function signedOut() {
  if (fs.existsSync(ASIDE)) throw new Error("a sign-in is already set aside; restore it first");
  fs.renameSync(TOKEN, ASIDE);
  try {
    await fresh();
    const btn = page.getByRole("button", { name: "ZeroGen account" });
    await clickEl(btn);
    await page.getByText("Sign in with ZeroGen", { exact: true }).waitFor({ timeout: 30000 });
    await sleep(700);
    await shot(page, name("13e-account-signed-out"));
    await clickEl(page.getByText("Use an API key instead", { exact: true }));
    await sleep(600);
    await shot(page, name("13f-account-api-key-entry"));
    await clickEl(page.locator(".zg-dialog input[type=password]"));
    await typeSlow("not-a-zerogen-key");
    await sleep(400);
    await shot(page, name("13g-account-api-key-typed"));
    await clickEl(page.getByText("Save key", { exact: true }));
    await page.waitForFunction(() => /doesn't look like|invalid|refused|Unauthorized/i.test(document.querySelector(".zg-dialog")?.innerText || ""), null, { timeout: 30000 }).catch(() => {});
    await sleep(600);
    await shot(page, name("13h-account-api-key-error"));
    if (tag === "real" && process.env.ZG_START_SIGNIN !== "0") {
      await clickEl(page.getByText("Sign in with ZeroGen", { exact: true }));
      await page.locator("[data-zg-secret]").waitFor({ timeout: 60000 });
      await sleep(800);
      await shot(page, name("13i-account-device-code"));
      await clickEl(page.getByText("Cancel", { exact: true }));
      await page.getByText("Sign in with ZeroGen", { exact: true }).waitFor({ timeout: 30000 });
      await sleep(600);
      await shot(page, name("13j-account-sign-in-cancelled"));
    }
    await page.keyboard.press("Escape");
    // What the pickers say with no credential
    const v = await add("ZeroGen_RunVideo", 0, 0, 430);
    const l = await add("ZeroGen_LoadAsset", 480, 0, 400);
    await view(1.0, 300, 140);
    await sleep(2500);
    await shot(page, name("15a-signed-out-quote-line"));
    const pb = await widgetPos(v, "🔍 Pick model…");
    await click(pb.x, pb.y);
    await page.locator(".zg-dialog .zg-card").waitFor({ timeout: 30000 });
    await sleep(600);
    await shot(page, name("15b-model-picker-not-signed-in"));
    await page.keyboard.press("Escape");
    const lb = await widgetPos(l, "🔍 Pick from Library…");
    await click(lb.x, lb.y);
    await page.locator(".zg-dialog .zg-card").waitFor({ timeout: 30000 });
    await sleep(600);
    await shot(page, name("15c-library-picker-not-signed-in"));
    await page.keyboard.press("Escape");
  } finally {
    if (fs.existsSync(ASIDE)) fs.renameSync(ASIDE, TOKEN);
  }
  await fresh();
  await clickEl(page.getByRole("button", { name: "ZeroGen account" }));
  await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  await sleep(700);
  await shot(page, name("13k-account-signed-in-again"));
  await page.keyboard.press("Escape");
}

// ------------------------------------------------------------------ ComfyUI's own error dialog for refusals
async function errors() {
  const plate = process.env.ZG_PLATE_ID;
  await fresh();
  const load = await add("ZeroGen_LoadAsset", 0, 0, 400, { asset_id: plate });
  const vid = await add("ZeroGen_RunVideo", 450, 0, 430, { model_id: process.env.ZG_VIDEO_MODEL || "bytedance/seedance-2.0-mini/image-to-video",
    prompt: "Slow push-in across the valley at dusk", max_cost_usd: 0.1, variation: Math.floor(Math.random() * 900) + 100 });
  await link(load, "image", vid, "start_frame");
  await view(0.95, 120, 130);
  await page.waitForFunction((id) => { const n = app.graph.getNodeById(id); return n.zgQuote && !/Quoting/.test(n.zgQuoteEl.textContent); }, vid, { timeout: 30000 }).catch(() => {});
  await sleep(1000);
  await shot(page, name("15d-cap-refusal-before"));
  await clickEl(runButton());
  await idle();
  await sleep(2000);
  await shot(page, name("15e-cap-refusal-error"));
  await page.keyboard.press("Escape");
  await sleep(500);
  await shot(page, name("15f-cap-refusal-node"));
  // Organize with a label the organization doesn't have
  await fresh();
  const load2 = await add("ZeroGen_LoadAsset", 0, 0, 400, { asset_id: plate });
  const org = await add("ZeroGen_Organize", 450, 0, 400, { add_label: "needs-review" });
  await link(load2, "asset", org, "assets");
  await view(1.0, 160, 140);
  await sleep(800);
  await clickEl(runButton());
  await idle();
  await sleep(2000);
  await shot(page, name("15g-organize-missing-label-error"));
  const toast = page.getByText("Job failed", { exact: true }).first();
  if (await toast.count()) {
    await clickEl(toast);
    await sleep(1500);
    await shot(page, name("15h-comfy-job-failed-details"));
  }
  await page.keyboard.press("Escape");
}

// ------------------------------------------------------------------ sign-out and key entry (stub)
async function signOutStub() {
  await fresh();
  const btn = page.getByRole("button", { name: "ZeroGen account" });
  await clickEl(btn);
  const signIn = page.getByText("Sign in with ZeroGen", { exact: true });
  await page.waitForFunction(() => /Organization|Sign in with ZeroGen/.test(document.querySelector(".zg-dialog")?.innerText || ""), null, { timeout: 30000 });
  if (await signIn.isVisible().catch(() => false)) {
    await clickEl(signIn);
    await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  }
  await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  const out = page.getByText(/^(Sign out|Forget key)$/);
  await hoverEl(out);
  await sleep(800);
  await shot(page, name("14a-account-sign-out-button"));
  await clickEl(out);
  await page.getByText("Sign in with ZeroGen", { exact: true }).waitFor({ timeout: 30000 });
  await sleep(600);
  await shot(page, name("14b-account-signed-out"));
  await clickEl(page.getByText("Use an API key instead", { exact: true }));
  await clickEl(page.locator(".zg-dialog input[type=password]"));
  await typeSlow("zg_test_STUB-not-a-real-key");
  await sleep(300);
  await shot(page, name("14c-account-api-key-typed"));
  await clickEl(page.getByText("Save key", { exact: true }));
  await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  await sleep(600);
  await shot(page, name("14d-account-signed-in-with-key"));
  await clickEl(page.getByText(/^(Sign out|Forget key)$/));
  await page.getByText("Sign in with ZeroGen", { exact: true }).waitFor({ timeout: 30000 });
  await sleep(500);
  await shot(page, name("14e-account-key-forgotten"));
}

// ------------------------------------------------------------------ clips
async function clip(fn, out, tail = 1200) {
  const frames = `D:/comfy-test/walkthrough/scratch/frames-${path.basename(out, ".mp4")}`;
  fs.rmSync(frames, { recursive: true, force: true });
  await fresh();
  const rec = recorder(page, frames, 8);
  const t0 = Date.now();
  await fn({ snap: false, captions: true, reuse: true });
  await sleep(tail);
  const n = await rec.stop();
  const secs = (Date.now() - t0) / 1000;
  const size = await encode(frames, path.join(MEDIA, out), n, secs);
  fs.rmSync(frames, { recursive: true, force: true });
  console.log(`clip ${out}: ${secs.toFixed(1)} s, ${(size / 1e6).toFixed(2)} MB`);
}

try {
  if (sections.includes("library")) await libraryPicker();
  if (sections.includes("model")) await modelPicker();
  if (sections.includes("image")) await imageRun();
  if (sections.includes("account")) await account();
  if (sections.includes("signedout")) await signedOut();
  if (sections.includes("errors")) await errors();
  if (sections.includes("signout")) await signOutStub();
  if (sections.includes("clips")) {
    await clip(libraryPicker, `library-picker-${tag}.mp4`);
    await clip(modelPicker, `model-picker-${tag}.mp4`, 4000);
  }
} finally {
  if (fs.existsSync(ASIDE)) fs.renameSync(ASIDE, TOKEN);
  await browser.close();
}
