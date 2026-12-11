// The recording run's request again, with the plate passed by reference (no upload): the journal
// reuses the run, so nothing new runs or is charged, and the node shows the settled charge.
import { launch, shot, sleep, URL, addCursor } from "./zgcap.mjs";
import { fitView, focusNode } from "./graph.mjs";
const [tag, variation] = process.argv.slice(2);
const { browser, page } = await launch();
await sleep(2500);
for (let i = 0; i < 10; i++) { await page.evaluate(() => app.graph.clear()); await sleep(600); if (!(await page.evaluate(() => app.graph._nodes.length))) break; }
await addCursor(page);
const ids = await page.evaluate(({ prompt, variation }) => {
  const add = (t, x, y, w) => { const n = LiteGraph.createNode(t); n.pos = [x, y]; app.graph.add(n); n.setSize([w, n.size[1]]); return n; };
  const set = (n, k, v) => { const w = n.widgets.find((z) => z.name === k); w.value = v; w.callback?.(v); };
  const find = add("ZeroGen_FindAssets", 0, 0, 340), v = add("ZeroGen_RunVideo", 390, 0, 430);
  set(find, "label", "");
  find.connect(0, v, v.inputs.findIndex((i) => i.name === "start_frame"));
  for (const [k, x] of Object.entries({ model_id: "bytedance/seedance-2.0-mini/image-to-video", prompt, duration: 4, resolution: "480p", settings: "{}", max_cost_usd: 1, variation })) set(v, k, x);
  for (const n of [find, v]) n.setSize([n.size[0], n.computeSize()[1]]);
  return { find: find.id, video: v.id };
}, { prompt: process.env.ZG_PROMPT, variation: Number(variation) });
await fitView(page, { scale: 1.0, x: 120, y: 120 });
await sleep(2500);
await page.evaluate(() => app.queuePrompt(0, 1));
await sleep(1500);
let empty = 0;
for (let i = 0; i < 300 && empty < 2; i++) { const q = await (await fetch(URL + "/api/queue")).json(); empty = !q.queue_running.length && !q.queue_pending.length ? empty + 1 : 0; await sleep(700); }
await sleep(2000);
await page.mouse.move(1300, 900);
await shot(page, `07d-workflow-journal-reuse-${tag}`);
await focusNode(page, ids.video);
await shot(page, `07c-run-charged-journal-reuse-${tag}`);
for (const [k, id] of Object.entries(ids)) console.log(k, (await page.evaluate((id) => app.graph.getNodeById(id).zgResultEl?.innerText || "", id)).replace(/\n/g, " | "));
await browser.close();
