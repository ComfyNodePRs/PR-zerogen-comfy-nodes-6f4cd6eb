// Builds the walkthrough's graph, "Animate an approved plate", in the page, and locates nodes.
import { sleep } from "./zgcap.mjs";

export const EMPTY = { last_node_id: 0, last_link_id: 0, nodes: [], links: [], groups: [], config: {}, extra: {}, version: 0.4 };

// Find Assets -> Load Asset -> Upscale Image (core) -> ZeroGen Video -> Save to Library -> Organize.
export async function buildAnimateGraph(page, { videoModel, prompt, settings = "{}", cap = 10, duration = 5, resolution = "model default", aspect = "model default", mode = "blocking", variation = Math.floor(Math.random() * 900) + 100, find = {}, organize = {} } = {}) {
  return page.evaluate(async (o) => {
    const set = (n, name, v) => { const w = n.widgets.find((x) => x.name === name); if (!w) throw new Error(`no widget ${name} on ${n.type}`); w.value = v; w.callback?.(v); };
    app.graph.clear();
    const add = (type, x, y, w) => { const n = LiteGraph.createNode(type); n.pos = [x, y]; app.graph.add(n); if (w) n.setSize([w, n.size[1]]); return n; };
    const find = add("ZeroGen_FindAssets", 0, 0, 330);
    const load = add("ZeroGen_LoadAsset", 370, 0, 330);
    const scale = add("ImageScale", 370, 560, 330);
    const video = add("ZeroGen_RunVideo", 740, 0, 410);
    const save = add("ZeroGen_SaveToLibrary", 1190, 0, 340);
    const org = add("ZeroGen_Organize", 1190, 610, 340);
    const link = (a, ao, b, bi) => a.connect(typeof ao === "number" ? ao : a.outputs.findIndex((x) => x.name === ao), b, typeof bi === "number" ? bi : b.inputs.findIndex((x) => x.name === bi));
    link(find, "assets", load, "asset");
    link(load, "image", scale, "image");
    link(scale, 0, video, "start_frame");
    link(video, "video", save, "video");
    link(video, "assets", save, "sources");
    link(save, "asset", org, "assets");
    set(scale, "width", 1280); set(scale, "height", 720); set(scale, "crop", "center");
    set(video, "model_id", o.videoModel);
    set(video, "prompt", o.prompt);
    set(video, "duration", o.duration); set(video, "resolution", o.resolution); set(video, "aspect_ratio", o.aspect);
    set(video, "settings", o.settings); set(video, "max_cost_usd", o.cap); set(video, "mode", o.mode); set(video, "variation", o.variation);
    for (const [k, v] of Object.entries(o.find)) set(find, k, v);
    for (const [k, v] of Object.entries(o.organize)) set(org, k, v);
    scale.title = "Upscale Image (local, core node)";
    for (const n of [find, load, scale, video, save, org]) n.setSize([n.size[0], n.computeSize()[1]]);
    app.graph.setDirtyCanvas(true, true);
    return { find: find.id, load: load.id, scale: scale.id, video: video.id, save: save.id, org: org.id };
  }, { videoModel, prompt, settings, cap, duration, resolution, aspect, mode, variation, find, organize });
}

export async function fitView(page, { scale = 0.86, x = 80, y = 118 } = {}) {
  await page.evaluate(({ scale, x, y }) => {
    const ds = app.canvas.ds;
    ds.scale = scale;
    ds.offset = [x / scale, y / scale];
    app.graph.setDirtyCanvas(true, true);
  }, { scale, x, y });
  await sleep(400);
}

// Zooms so one node fills the view, and returns its clip rectangle in page pixels.
export async function focusNode(page, id, { scale = null, pad = 18 } = {}) {
  const r = await page.evaluate(({ id, scale, pad }) => {
    const n = app.graph.getNodeById(id);
    const ds = app.canvas.ds;
    const el = app.canvas.canvas.getBoundingClientRect();
    const th = LiteGraph.NODE_TITLE_HEIGHT;
    scale = scale || Math.min(1.8, (el.width * 0.5) / n.size[0], (el.height * 0.8) / (n.size[1] + th));
    ds.scale = scale;
    const wpx = n.size[0] * scale, hpx = (n.size[1] + th) * scale;
    // centre the node in the canvas element
    ds.offset = [(el.width / 2 - wpx / 2) / scale - n.pos[0], (el.height / 2 - hpx / 2) / scale - (n.pos[1] - th)];
    app.graph.setDirtyCanvas(true, true);
    app.canvas.draw(true, true);
    const x = (n.pos[0] + ds.offset[0]) * scale + el.left, y = (n.pos[1] - th + ds.offset[1]) * scale + el.top;
    return { x: Math.max(0, x - pad), y: Math.max(0, y - pad), width: wpx + pad * 2, height: hpx + pad * 2 };
  }, { id, scale, pad });
  await sleep(600);
  return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
}

export async function nodeIdByType(page, type) {
  return page.evaluate((t) => app.graph._nodes.find((n) => n.type === t)?.id, type);
}

export async function queue(page) {
  await page.evaluate(() => app.queuePrompt(0, 1));
}
