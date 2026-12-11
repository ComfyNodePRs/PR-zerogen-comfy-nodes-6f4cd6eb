// Captures the walkthrough's screenshots against whichever backend ComfyUI runs (stub or staging).
//   node flow.mjs <tag> <videoModel> [only=step,step]
// tag is "stub" or "real"; it ends every file name, so each shot says where its data came from.
import { launch, shot, sleep, URL } from "./zgcap.mjs";
import { buildAnimateGraph, fitView, focusNode, EMPTY } from "./graph.mjs";

const [tag = "stub", videoModel = "kling/o3-standard/image-to-video", onlyArg = ""] = process.argv.slice(2);
const only = onlyArg.replace(/^only=/, "").split(",").filter(Boolean);
const want = (s) => !only.length || only.includes(s);
const PROMPT = process.env.ZG_PROMPT || "Slow push-in across the valley at dusk; mist drifts between the hills, the sun sinks";
const SETTINGS = process.env.ZG_SETTINGS || "{}";
const name = (n) => `${n}-${tag}`;
// Test credentials can't create folders or labels, and the staging sandbox has neither, so the real
// run finds the plate by name and favorites instead of labeling (see the report).
const FIND = process.env.ZG_FIND_JSON ? JSON.parse(process.env.ZG_FIND_JSON) : tag === "real" ? { folder: "", label: "", name_contains: "SH010_plate" } : {};
const ORG = process.env.ZG_ORG_JSON ? JSON.parse(process.env.ZG_ORG_JSON) : tag === "real" ? { add_label: "", favorite: "favorite" } : {};
const CAP = Number(process.env.ZG_CAP || 10);
const EXTRA = { cap: CAP, ...(process.env.ZG_DURATION ? { duration: Number(process.env.ZG_DURATION) } : {}),
  ...(process.env.ZG_RESOLUTION ? { resolution: process.env.ZG_RESOLUTION } : {}) };

const { browser, page } = await launch();

async function fresh() {
  await page.goto(URL, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => window.app?.graph && window.zerogenDemo && window.zerogenDemo.ZG.meLoaded, null, { timeout: 120000 });
  // ComfyUI loads its default workflow a moment after start-up; clear only after it has.
  await sleep(2500);
  for (let i = 0; i < 10; i++) {
    const n = await page.evaluate(() => { app.graph.clear(); app.graph.setDirtyCanvas(true, true); return app.graph._nodes.length; });
    await sleep(700);
    if (n === 0 && (await page.evaluate(() => app.graph._nodes.length)) === 0) break;
  }
}

async function ensureSignedIn() {
  const me = await page.evaluate(() => window.zerogenDemo.refreshMe(true));
  if (me.signed_in) return me;
  if (tag !== "stub") throw new Error("not signed in to staging: " + JSON.stringify(me));
  await page.getByRole("button", { name: "ZeroGen account" }).click();
  await page.getByText("Sign in with ZeroGen", { exact: true }).click();
  await page.getByText("Organization", { exact: true }).waitFor({ timeout: 30000 });
  await page.getByText("Done", { exact: true }).click();
  return page.evaluate(() => window.zerogenDemo.ZG.me);
}

const setW = (id, w, v) => page.evaluate(([id, w, v]) => { const n = app.graph.getNodeById(id); const x = n.widgets.find((y) => y.name === w); x.value = v; x.callback?.(v); }, [id, w, v]);
const waitQuote = async (id) => page.waitForFunction((id) => { const n = app.graph.getNodeById(id); return n?.zgQuoteEl && !/Quoting|appears here/.test(n.zgQuoteEl.textContent); }, id, { timeout: 30000 }).catch(() => {});
const idle = async () => {
  await sleep(1500);
  let empty = 0;
  for (let i = 0; i < 900 && empty < 2; i++) {
    const q = await (await fetch(URL + "/api/queue")).json();
    empty = !q.queue_running.length && !q.queue_pending.length ? empty + 1 : 0;
    await sleep(700);
  }
};
const resultText = (id) => page.evaluate((id) => app.graph.getNodeById(id)?.zgResultEl?.innerText || "", id);

await fresh();
const me = await ensureSignedIn();
console.log("signed in:", me.organization?.name, me.mode, me.credential);

// 01d: the account dialog, signed in
if (want("account")) {
  await page.getByRole("button", { name: "ZeroGen account" }).click();
  await page.getByText("Organization", { exact: true }).waitFor();
  await sleep(600);
  await shot(page, name("01c-account-signed-in"));
  await page.getByText("Done", { exact: true }).click();
}

// 02: the node library's ZeroGen category
if (want("library")) {
  await page.locator("button", { hasText: "Nodes" }).first().click();
  await sleep(1000);
  await page.getByRole("treeitem", { name: "ZeroGen", exact: true }).click();
  await sleep(500);
  await page.getByRole("treeitem", { name: "ZeroGen", exact: true }).scrollIntoViewIfNeeded();
  await page.mouse.move(200, 600);
  await page.mouse.wheel(0, 600);
  await sleep(600);
  await page.getByRole("treeitem", { name: /^ZeroGen Video/ }).hover();
  await sleep(1500);
  await shot(page, name("02-node-library"));
  await page.locator("button", { hasText: "Nodes" }).first().click();
  await sleep(500);
}

// The workflow
const ids = await buildAnimateGraph(page, { videoModel, prompt: PROMPT, settings: SETTINGS, ...EXTRA, find: FIND, organize: ORG });
await fitView(page);
await waitQuote(ids.video);
await sleep(1500);

if (want("quote")) {
  await shot(page, name("06a-workflow-before-run"));
  await focusNode(page, ids.video);
  await shot(page, name("04a-quote-normal"));
  const q = await page.evaluate((id) => app.graph.getNodeById(id).zgQuote, ids.video);
  const below = Math.max(0.01, Math.floor((q?.quoted_micro_usd || 300000) / 1e6 * 0.5 * 100) / 100);
  await setW(ids.video, "max_cost_usd", below);
  await sleep(1200);
  await shot(page, name("04b-quote-over-cap"));
  await setW(ids.video, "max_cost_usd", CAP);
  await fitView(page);
}

if (want("picker")) {
  await page.evaluate((id) => window.zerogenDemo.openModelPicker(app.graph.getNodeById(id), "video"), ids.video);
  await page.locator(".zg-item").first().waitFor({ timeout: 30000 });
  await sleep(700);
  await shot(page, name("05a-model-picker"));
  await page.locator(".zg-dialog input").fill(process.env.ZG_PICKER_QUERY || "seedance");
  await sleep(700);
  await shot(page, name("05b-model-picker-search"));
  await page.locator(".zg-x").click();
  await setW(ids.video, "model_id", videoModel);
  await waitQuote(ids.video);
}

if (want("cancel")) {
  await fresh();
  const cids = await buildAnimateGraph(page, { videoModel, prompt: PROMPT, settings: process.env.ZG_CANCEL_SETTINGS || SETTINGS, ...EXTRA, find: FIND, organize: ORG });
  await fitView(page);
  await waitQuote(cids.video);
  await page.evaluate(() => app.queuePrompt(0, 1));
  await sleep(Number(process.env.ZG_CANCEL_AFTER_MS || 8000));
  // ComfyUI's own Cancel button, beside Run
  const cancel = page.getByRole("button", { name: /^(Cancel|Interrupt)/i }).first();
  const clicked = (await cancel.count()) && await cancel.click({ timeout: 4000 }).then(() => true, () => false);
  if (!clicked) await page.evaluate(() => fetch("/api/interrupt", { method: "POST" }));
  await sleep(3500);
  await focusNode(page, cids.video);
  await shot(page, name("08-cancel"));
  console.log("cancel result:", await resultText(cids.video));
  await idle();
}

if (want("run")) {
  if (want("cancel")) {
    await fresh();
    Object.assign(ids, await buildAnimateGraph(page, { videoModel, prompt: PROMPT, settings: SETTINGS, ...EXTRA, find: FIND, organize: ORG }));
    await waitQuote(ids.video);
  }
  await fitView(page);
  await page.getByRole("button", { name: "Run", exact: true }).click().catch(() => page.evaluate(() => app.queuePrompt(0, 1)));
  await page.waitForFunction((id) => /running|queued|creating/.test(document.body.innerText) || app.graph.getNodeById(id)?.zgResultEl?.style.display === "", ids.video, { timeout: 60000 }).catch(() => {});
  await sleep(Number(process.env.ZG_INPROGRESS_MS || 6000));
  await shot(page, name("06b-run-in-progress"));
  await focusNode(page, ids.video);
  await shot(page, name("06c-run-in-progress-node"));
  await idle();
  await sleep(2500);
  await fitView(page);
  await sleep(800);
  await shot(page, name("07b-workflow-after-run"));
  await focusNode(page, ids.video);
  await sleep(800);
  await shot(page, name("07a-run-finished"));
  for (const [k, id] of Object.entries({ "03a-find-assets": ids.find, "03b-load-asset": ids.load, "03d-save-to-library": ids.save, "03e-organize": ids.org })) {
    await focusNode(page, id);
    await shot(page, name(k));
  }
  await focusNode(page, ids.save);
  await shot(page, name("10-save-to-library-result"));
  console.log("video result:", await resultText(ids.video));
  console.log("save result:", await resultText(ids.save));
  console.log("organize result:", await resultText(ids.org));
}

if (want("collect")) {
  await fresh();
  const c = await page.evaluate(({ videoModel, prompt, settings, find: fo }) => {
    const o = { find: fo };
    const add = (t, x, y, w) => { const n = LiteGraph.createNode(t); n.pos = [x, y]; app.graph.add(n); if (w) n.setSize([w, n.size[1]]); return n; };
    const find = add("ZeroGen_FindAssets", 0, 0, 330);
    const v = add("ZeroGen_RunVideo", 370, 0, 410);
    const col = add("ZeroGen_Collect", 820, 0, 390);
    find.connect(0, v, v.inputs.findIndex((i) => i.name === "start_frame"));
    for (const [k, x] of Object.entries(o.find || {})) { const y = find.widgets.find((z) => z.name === k); y.value = x; }
    const set = (n, w, x) => { const y = n.widgets.find((z) => z.name === w); y.value = x; };
    set(v, "mode", "submit and continue"); set(v, "model_id", videoModel); set(v, "prompt", prompt); set(v, "settings", settings);
    set(v, "variation", Math.floor(Math.random() * 900) + 100);
    for (const n of [find, v, col]) n.setSize([n.size[0], n.computeSize()[1]]);
    return { find: find.id, v: v.id, col: col.id };
  }, { videoModel, prompt: "Clouds roll over the ridge; gentle parallax", settings: process.env.ZG_COLLECT_SETTINGS || SETTINGS, find: FIND });
  await fitView(page);
  await waitQuote(c.v);
  const queueOnly = async (id) => {
    await page.evaluate((id) => { app.canvas.deselectAll(); app.canvas.selectNode(app.graph.getNodeById(id)); }, id);
    await page.evaluate(() => app.extensionManager.command.execute("Comfy.QueueSelectedOutputNodes"));
  };
  await queueOnly(c.v);
  await idle();
  await sleep(1500);
  await page.evaluate(() => app.canvas.deselectAll());
  await shot(page, name("09a-submitted"));
  await queueOnly(c.col);
  await idle();
  await sleep(1500);
  await page.evaluate(() => app.canvas.deselectAll());
  await shot(page, name("09b-collect-still-running"));
  console.log("collect 1:", await resultText(c.col));
  // wait for the run to end, then collect on a later queue
  const runId = await page.evaluate((id) => app.graph.getNodeById(id).zgLastRun || null, c.v);
  for (let i = 0; i < 60; i++) {
    await sleep(5000);
    await queueOnly(c.col);
    await idle();
    await sleep(800);
    const t = await resultText(c.col);
    if (/Collected/.test(t)) break;
  }
  await sleep(1500);
  await page.evaluate(() => app.canvas.deselectAll());
  await shot(page, name("09c-collected"));
  await focusNode(page, c.col);
  await shot(page, name("03f-collect"));
  console.log("collect 2:", await resultText(c.col));
}

if (want("image")) {
  await fresh();
  const im = await page.evaluate(() => {
    const n = LiteGraph.createNode("ZeroGen_RunImage"); n.pos = [0, 0]; app.graph.add(n); n.setSize([400, n.size[1]]);
    const set = (w, x) => { const y = n.widgets.find((z) => z.name === w); y.value = x; };
    set("prompt", "Key art: a lighthouse on a basalt cliff at blue hour, film grain");
    n.setSize([n.size[0], n.computeSize()[1]]);
    return n.id;
  });
  await waitQuote(im);
  if (process.env.ZG_RUN_IMAGE === "1") {
    await page.evaluate(() => app.queuePrompt(0, 1));
    await idle();
    await sleep(2000);
  }
  await focusNode(page, im);
  await shot(page, name("03c-image"));
  console.log("image result:", await resultText(im));
}

await browser.close();
