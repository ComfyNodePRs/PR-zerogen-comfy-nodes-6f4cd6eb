// Records the walkthrough video: from opening the workflow to the result, as Playwright frames,
// encoded to H.264 MP4 (yuv420p) with ffmpeg-static.
//   node record.mjs <tag> <videoModel> <pickerQuery>
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { launch, sleep, URL, MEDIA, recorder } from "./zgcap.mjs";
import { buildAnimateGraph, EMPTY } from "./graph.mjs";

const [tag = "stub", videoModel = "kling/o3-standard/image-to-video", pickerQuery = "kling"] = process.argv.slice(2);
const FFMPEG = "D:/zerogen-platform/.claude/worktrees/public-api-design-32dfac/apps/web/node_modules/ffmpeg-static/ffmpeg.exe";
const FRAMES = `D:/comfy-test/walkthrough/scratch/frames-${tag}`;
const OUT = path.join(MEDIA, `walkthrough-${tag}.mp4`);
const FPS = 8;
const WF_NAME = "Animate an approved plate";
const PROMPT = process.env.ZG_PROMPT || "Slow push-in across the valley at dusk; mist drifts between the hills, the sun sinks";
const REAL = tag === "real";
const LIVE = tag === "live";
const CAP = Number(process.env.ZG_CAP || 10);
const EXTRA = { ...(process.env.ZG_DURATION ? { duration: Number(process.env.ZG_DURATION) } : {}),
  ...(process.env.ZG_RESOLUTION ? { resolution: process.env.ZG_RESOLUTION } : {}) };
// Test credentials can't create folders or labels and the staging sandbox has none, so the real
// recording finds the plate by name and favorites the result instead of labeling it.
const FIND = REAL ? { folder: "", label: "", name_contains: "SH010_plate" } : LIVE ? { folder: "{shot}/plates", label: "", name_contains: "" } : {};
const ORG = REAL || LIVE ? { add_label: "", favorite: "favorite" } : {};
const CAPTIONS = LIVE ? {
  find: "<b>Find Assets</b> picks the newest plate in <b>{shot}/plates</b>; a core node resizes it; <b>ZeroGen Video</b> animates it. Live on staging: real models, real charges",
  end: "<b>Save to Library</b> files the result at <b>{shot}/anim</b>; <b>Organize</b> favorites it for the team (this organization has no labels yet)",
  done: "Done: the real result, the <b>held</b> then <b>charged</b> amount, and <b>Open in ZeroGen</b>",
} : REAL ? {
  find: "<b>Find Assets</b> picks the newest SH010 plate in the Library; a core node resizes it; <b>ZeroGen Video</b> animates it. Test mode: the sandbox has no folders or labels, so it searches by name",
  end: "<b>Save to Library</b> uploads the result (test credentials can't create <b>SH010/anim</b>, so it lands unfiled); <b>Organize</b> favorites it for the team",
  done: "Done: the <b>preview</b> (test mode returns placeholder media), the cost (<b>Test: no charge</b>), and <b>Open in ZeroGen</b> (disabled: test runs have no page)",
} : {
  find: "<b>Find Assets</b> picks the newest <b>approved</b> plate in <b>{shot}/plates</b>; a core node resizes it; <b>ZeroGen Video</b> animates it",
  end: "<b>Save to Library</b> files the result at <b>{shot}/anim</b>; <b>Organize</b> labels it <b>needs-review</b> for the team",
  done: "Done: the <b>preview</b>, what was <b>charged</b>, and <b>Open in ZeroGen</b>",
};

fs.rmSync(FRAMES, { recursive: true, force: true });
const { browser, page } = await launch();

// Save the workflow as a user workflow file, the way an artist would have it.
await page.evaluate((e) => app.loadGraphData(e), EMPTY);
await buildAnimateGraph(page, { videoModel: process.env.ZG_START_MODEL || "kling/o3-pro/image-to-video", prompt: PROMPT, settings: process.env.ZG_SETTINGS || "{}", cap: CAP, ...EXTRA, find: FIND, organize: ORG });
const wf = await page.evaluate(() => app.graph.serialize());
await page.evaluate(async ({ wf, name }) => {
  await fetch(`/api/userdata/${encodeURIComponent(`workflows/${name}.json`)}?overwrite=true`, { method: "POST", body: JSON.stringify(wf) });
}, { wf, name: WF_NAME });
await page.goto(URL, { waitUntil: "domcontentloaded" });
await page.waitForFunction(() => window.app?.graph && window.zerogenDemo?.ZG.meLoaded, null, { timeout: 120000 });
await page.evaluate((e) => app.loadGraphData(e), EMPTY);

// A visible cursor and a caption bar for the recording.
await page.addStyleTag({ content: `
#zg-cursor{position:fixed;left:0;top:0;width:22px;height:22px;z-index:100000;pointer-events:none;transform:translate(-100px,-100px)}
#zg-cursor svg{filter:drop-shadow(0 1px 2px rgba(0,0,0,.6))}
#zg-caption{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:99999;background:rgba(18,18,22,.92);color:#f2f2f5;border:1px solid #4b4380;border-radius:12px;padding:12px 20px;font:500 18px/1.35 Inter,system-ui,sans-serif;max-width:1100px;text-align:center;pointer-events:none;transition:opacity .3s}
#zg-caption b{color:#b9a8ff}` });
await page.evaluate(() => {
  const c = document.createElement("div");
  c.id = "zg-cursor";
  c.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2 L3 18 L7.5 14 L10.5 20.5 L13 19.3 L10.2 13 L16.5 13 Z" fill="#fff" stroke="#111" stroke-width="1.3"/></svg>';
  document.body.append(c);
  document.addEventListener("mousemove", (e) => { c.style.transform = `translate(${e.clientX - 3}px,${e.clientY - 2}px)`; }, true);
  const cap = document.createElement("div");
  cap.id = "zg-caption";
  cap.style.opacity = "0";
  document.body.append(cap);
});
const caption = (html) => page.evaluate((html) => { const c = document.getElementById("zg-caption"); c.innerHTML = html; c.style.opacity = html ? "1" : "0"; }, html);
const move = (x, y, steps = 18) => page.mouse.move(x, y, { steps });
const click = async (x, y) => { await move(x, y); await sleep(150); await page.mouse.click(x, y); };
const view = (scale, ox, oy, ms = 900) => page.evaluate(async ({ scale, ox, oy, ms }) => {
  const ds = app.canvas.ds;
  const s0 = ds.scale, o0 = [...ds.offset];
  const t1 = [ox / scale, oy / scale];
  const t0 = performance.now();
  await new Promise((done) => {
    const step = (t) => {
      const k = Math.min(1, (t - t0) / ms), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      ds.scale = s0 + (scale - s0) * e;
      ds.offset = [o0[0] + (t1[0] - o0[0]) * e, o0[1] + (t1[1] - o0[1]) * e];
      app.graph.setDirtyCanvas(true, true);
      k < 1 ? requestAnimationFrame(step) : done();
    };
    requestAnimationFrame(step);
  });
}, { scale, ox, oy, ms });
// Screen position of a node's widget, for clicking it.
const widgetPos = (type, widget) => page.evaluate(({ type, widget }) => {
  const n = app.graph._nodes.find((x) => x.type === type);
  const w = n.widgets.find((x) => x.name === widget);
  const ds = app.canvas.ds, el = app.canvas.canvas.getBoundingClientRect();
  return { x: (n.pos[0] + n.size[0] / 2 + ds.offset[0]) * ds.scale + el.left, y: (n.pos[1] + (w.last_y ?? w.y ?? 0) + 10 + ds.offset[1]) * ds.scale + el.top };
}, { type, widget });
const focusOn = (type, { scale = 1.3, dy = 0 } = {}) => page.evaluate(({ type, scale }) => {
  const n = app.graph._nodes.find((x) => x.type === type);
  const el = app.canvas.canvas.getBoundingClientRect();
  return { scale, ox: el.width / 2 - (n.pos[0] + n.size[0] / 2) * scale, oy: 120 - (n.pos[1] - 30) * scale };
}, { type, scale }).then((v) => view(v.scale, v.ox, v.oy + dy, 1000));
const idle = async () => {
  await sleep(1500);
  let empty = 0;
  for (let i = 0; i < 900 && empty < 2; i++) {
    const q = await (await fetch(URL + "/api/queue")).json();
    empty = !q.queue_running.length && !q.queue_pending.length ? empty + 1 : 0;
    await sleep(500);
  }
};

await move(800, 500, 1);
const rec = recorder(page, FRAMES, FPS);
const t0 = Date.now();

// 1. Open the workflow
await caption("ComfyUI with <b>ZeroGen Nodes</b>: animate an approved plate from the shared Library");
await sleep(2200);
await click(27, 290); // Workflows sidebar
await sleep(900);
await page.getByText(WF_NAME, { exact: false }).first().hover();
const wfItem = await page.getByText(WF_NAME, { exact: false }).first().boundingBox();
await click(wfItem.x + 40, wfItem.y + wfItem.height / 2);
await sleep(1200);
await click(27, 290); // close the sidebar
await view(0.86, 80, 118, 800);
await caption(CAPTIONS.find);
await move(240, 360);
await sleep(1600);
await move(560, 560);
await sleep(1400);
await move(1000, 300);
await sleep(1600);

// 2. Pick a model
await caption("<b>Pick model</b>: the pack's search picker over the organization's catalog (models.list, limit 50)");
await focusOn("ZeroGen_RunVideo", { scale: 1.25 });
const pick = await widgetPos("ZeroGen_RunVideo", "🔍 Pick model…").catch(() => null);
const pb = pick || await widgetPos("ZeroGen_RunVideo", "model_id");
await click(pb.x, pick ? pb.y : pb.y + 30);
await page.locator(".zg-item").first().waitFor({ timeout: 30000 });
await sleep(900);
await page.locator(".zg-dialog input").click();
await page.keyboard.type(pickerQuery, { delay: 90 });
await sleep(900);
const item = page.locator(".zg-item", { hasText: videoModel }).first();
const ib = await item.boundingBox();
await click(ib.x + 120, ib.y + ib.height / 2);
await sleep(600);

// 3. The quote line
await caption("The <b>quote line</b> prices the request without the cap, debounced; it turns <b>red</b> when the quote is over <b>max_cost_usd</b>");
await page.waitForFunction(() => { const n = app.graph._nodes.find((x) => x.type === "ZeroGen_RunVideo"); return n.zgQuote && !/Quoting/.test(n.zgQuoteEl.textContent); }, null, { timeout: 30000 }).catch(() => {});
await focusOn("ZeroGen_RunVideo", { scale: 1.55, dy: -260 });
const qb = await page.evaluate(() => { const n = app.graph._nodes.find((x) => x.type === "ZeroGen_RunVideo"); return n.zgQuoteEl.getBoundingClientRect().toJSON(); });
await move(qb.x + qb.width * 0.4, qb.y + qb.height / 2);
await sleep(1800);
const cap = await widgetPos("ZeroGen_RunVideo", "max_cost_usd");
await move(cap.x, cap.y);
const quoted = await page.evaluate(() => app.graph._nodes.find((x) => x.type === "ZeroGen_RunVideo").zgQuote?.quoted_micro_usd || 500000);
await page.evaluate((v) => { const n = app.graph._nodes.find((x) => x.type === "ZeroGen_RunVideo"); const w = n.widgets.find((x) => x.name === "max_cost_usd"); w.value = v; n.setDirtyCanvas(true, true); }, Math.max(0.01, Math.floor(quoted / 1e6 * 50) / 100));
await sleep(2600);
await page.evaluate((CAPV) => { const n = app.graph._nodes.find((x) => x.type === "ZeroGen_RunVideo"); n.widgets.find((x) => x.name === "max_cost_usd").value = CAPV; n.setDirtyCanvas(true, true); }, CAP);
await sleep(1600);

// 4. Run
await caption("<b>Run</b>: progress on the node while ZeroGen works; Cancel would stop the run in ZeroGen too");
const run = await page.getByRole("button", { name: "Run", exact: true }).boundingBox();
await click(run.x + run.width / 2, run.y + run.height / 2);
await sleep(700);
await focusOn("ZeroGen_RunVideo", { scale: 1.2 });
await move(1300, 760);
await idle();
await sleep(1500);

// 5. The result
await caption(CAPTIONS.done);
await focusOn("ZeroGen_RunVideo", { scale: 1.05 });
const vid = await page.evaluate(() => { const v = [...document.querySelectorAll("video")].find((x) => x.getBoundingClientRect().width > 100); if (v) { v.muted = true; v.play(); return v.getBoundingClientRect().toJSON(); } return null; });
if (vid) await move(vid.x + vid.width / 2, vid.y + vid.height / 2);
await sleep(4200);
await caption(CAPTIONS.end);
await view(0.95, -520, 118, 1100);
await move(1240, 330);
await sleep(3000);
await move(1240, 620);
await sleep(3000);
await caption("");
await sleep(800);
const n = await rec.stop();
const secs = (Date.now() - t0) / 1000;
// Stills of the recording run's results, taken after the recording stops.
if (process.env.ZG_STILLS) {
  const { focusNode } = await import("./graph.mjs");
  for (const [file, type] of [["03d-save-to-library", "ZeroGen_SaveToLibrary"], ["10-save-to-library-result", "ZeroGen_SaveToLibrary"], ["03e-organize", "ZeroGen_Organize"], ["07a-run-finished", "ZeroGen_RunVideo"]]) {
    const id = await page.evaluate((t) => app.graph._nodes.find((x) => x.type === t).id, type);
    await focusNode(page, id);
    await page.screenshot({ path: path.join(MEDIA, `${file}-${tag}.png`) });
  }
  await view(0.86, 80, 118, 300);
  await sleep(600);
  await page.screenshot({ path: path.join(MEDIA, `07b-workflow-after-run-${tag}.png`) });
  for (const t of ["ZeroGen_RunVideo", "ZeroGen_SaveToLibrary", "ZeroGen_Organize"]) {
    console.log(t, await page.evaluate((t) => app.graph._nodes.find((x) => x.type === t).zgResultEl?.innerText, t));
  }
}
await browser.close();
console.log(`frames ${n} over ${secs.toFixed(1)} s`);
// Frames were taken at about FPS; use the measured rate so the video keeps real time.
const rate = (n / secs).toFixed(3);
execFileSync(FFMPEG, ["-y", "-loglevel", "error", "-framerate", rate, "-i", path.join(FRAMES, "f%05d.jpg"),
  "-vf", "scale=1600:1000:flags=lanczos,fps=24", "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT]);
const size = fs.statSync(OUT).size;
console.log("video", OUT, (size / 1e6).toFixed(2), "MB");
