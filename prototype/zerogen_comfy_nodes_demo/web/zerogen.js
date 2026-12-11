// ZeroGen Nodes (demo build): the account dialog, the model and asset search pickers, the quote
// line, TEST badges and run results. It calls only the pack's routes through api.fetchApi, which
// adds the comfy-user header; the API key or sign-in never reaches the browser.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const RUN_NODES = { ZeroGen_RunImage: "image", ZeroGen_RunVideo: "video" };
const QUOTE_DEBOUNCE_MS = 1200;
const ZG = { me: null, meLoaded: false, listeners: new Set() };

// ------------------------------------------------------------------ helpers
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
};
const usd = (micro) => (micro == null ? "?" : micro >= 10000 || micro === 0 ? `$${(micro / 1e6).toFixed(2)}` : `$${(micro / 1e6).toFixed(4)}`);
async function getJSON(path, opts) {
  const r = await api.fetchApi(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body?.error?.message || r.statusText), { code: body?.error?.code });
  return body;
}
const postJSON = (path, data) => getJSON(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const isZeroGen = (node) => (node?.comfyClass || node?.type || "").startsWith("ZeroGen_");

async function refreshMe(fresh = false) {
  try {
    ZG.me = await getJSON(`/zerogen/me${fresh ? "?fresh=1" : ""}`);
  } catch (e) {
    ZG.me = { signed_in: false, error: e.message };
  }
  ZG.meLoaded = true;
  ZG.listeners.forEach((f) => f(ZG.me));
  app.graph?.setDirtyCanvas(true, true);
  return ZG.me;
}

// ------------------------------------------------------------------ styles
const CSS = `
.zg-overlay{position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:10000;display:flex;align-items:center;justify-content:center;font-family:Inter,system-ui,sans-serif}
.zg-dialog{width:520px;max-width:92vw;max-height:86vh;overflow:auto;background:#1f1f22;color:#e6e6e6;border:1px solid #3a3a40;border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,.5)}
.zg-dialog.wide{width:760px}
.zg-head{display:flex;align-items:center;gap:10px;padding:16px 20px;border-bottom:1px solid #313137}
.zg-mark{width:22px;height:22px;border-radius:6px;background:linear-gradient(135deg,#8b6cff,#3fd0c9);display:inline-block}
.zg-head h2{font-size:16px;margin:0;font-weight:600;flex:1}
.zg-x{background:none;border:0;color:#aaa;font-size:20px;cursor:pointer}
.zg-body{padding:18px 20px;display:flex;flex-direction:column;gap:14px;font-size:13.5px;line-height:1.45}
.zg-muted{color:#9a9aa3;font-size:12.5px}
.zg-btn{background:#2c2c33;border:1px solid #44444c;color:#eee;border-radius:8px;padding:8px 14px;font-size:13.5px;cursor:pointer}
.zg-btn:hover{background:#36363e}
.zg-btn.primary{background:#7c5cff;border-color:#7c5cff;color:white;font-weight:600}
.zg-btn.primary:hover{background:#8d72ff}
.zg-btn.danger{color:#ff8f8f}
.zg-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.zg-card{background:#26262b;border:1px solid #34343a;border-radius:10px;padding:14px 16px}
.zg-code{font:600 30px/1.2 ui-monospace,Consolas,monospace;letter-spacing:4px;text-align:center;padding:14px;background:#141416;border:1px dashed #4a4a52;border-radius:10px;color:#fff}
.zg-input{background:#141416;border:1px solid #44444c;color:#eee;border-radius:8px;padding:8px 10px;font-size:13.5px;flex:1;min-width:0}
.zg-pill{display:inline-block;border-radius:999px;padding:2px 9px;font-size:11.5px;font-weight:700;letter-spacing:.4px}
.zg-pill.test{background:#e0a526;color:#1b1400}.zg-pill.live{background:#2f9e6f;color:#04150d}
.zg-chip{display:inline-block;background:#303037;border:1px solid #3e3e46;border-radius:6px;padding:1px 7px;font-size:11.5px;color:#c8c8d0;margin:2px 4px 0 0}
.zg-kv{display:grid;grid-template-columns:120px 1fr;gap:6px 12px;align-items:center}
.zg-kv>span:nth-child(odd){color:#9a9aa3}
.zg-spin{width:14px;height:14px;border:2px solid #555;border-top-color:#9b86ff;border-radius:50%;animation:zgspin 1s linear infinite;display:inline-block}
@keyframes zgspin{to{transform:rotate(360deg)}}
.zg-list{display:flex;flex-direction:column;gap:2px;max-height:52vh;overflow:auto}
.zg-item{display:grid;grid-template-columns:1fr auto;gap:2px 12px;padding:8px 10px;border-radius:8px;cursor:pointer;border:1px solid transparent}
.zg-item:hover,.zg-item.sel{background:#2d2b3a;border-color:#4b4380}
.zg-item b{font-weight:600}.zg-item code{color:#a9a9b3;font-size:12px}
.zg-tag{font-size:11px;color:#e0a526}
.zg-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;max-height:56vh;overflow:auto}
.zg-tile{background:#26262b;border:1px solid #34343a;border-radius:8px;overflow:hidden;cursor:pointer}
.zg-tile:hover,.zg-tile.sel{border-color:#7c5cff}
.zg-tile.sel{box-shadow:0 0 0 2px #7c5cff inset}
.zg-thumb{position:relative;padding:0!important}
.zg-type{position:absolute;right:6px;top:6px;background:rgba(0,0,0,.65);color:#ddd;border-radius:4px;padding:1px 6px;font-size:10.5px}
.zg-noprev{width:100%;aspect-ratio:16/9;display:flex!important;align-items:center;justify-content:center;background:#111;color:#666;font-size:12px}
.zg-tile img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;background:#111}
.zg-tile div{padding:6px 8px;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.zg-line{font:12px/1.35 Inter,system-ui,sans-serif;color:#cfcfd6;padding:4px 8px;border-radius:6px;background:#1b1b1f;border:1px solid #2f2f36;display:flex;gap:8px;align-items:center;justify-content:space-between;box-sizing:border-box;width:100%;overflow:hidden}
.zg-line.over{background:#3a1416;border-color:#a83a3f;color:#ffb3b6}
.zg-line .zg-q{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.zg-line a,.zg-linkbtn{color:#b9a8ff;text-decoration:none;font-weight:600;white-space:nowrap;cursor:pointer;background:none;border:0;padding:0;font-size:12px}
.zg-linkbtn[disabled]{color:#6e6e78;cursor:not-allowed}
.zg-result{flex-direction:column;align-items:stretch;gap:3px}
.zg-result .zg-r1{display:flex;justify-content:space-between;gap:8px}
`;

// ------------------------------------------------------------------ dialogs
function modal(title, { wide = false } = {}) {
  const body = h("div", { class: "zg-body" });
  const dlg = { body };
  const onKey = (e) => { if (e.key === "Escape" && e.target?.tagName !== "SELECT") { e.stopPropagation(); e.preventDefault(); dlg.close(); } };
  const overlay = h("div", { class: "zg-overlay", onmousedown: (e) => e.target === overlay && dlg.close() },
    h("div", { class: `zg-dialog${wide ? " wide" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "zg-head" }, h("span", { class: "zg-mark" }), h("h2", {}, title),
        h("button", { class: "zg-x", "aria-label": "Close", onclick: () => dlg.close() }, "×")),
      body));
  dlg.overlay = overlay;
  dlg.close = () => { overlay.remove(); document.removeEventListener("keydown", onKey, true); };
  document.addEventListener("keydown", onKey, true);
  document.body.append(overlay);
  return dlg;
}

let accountDialog = null;
async function openAccount() {
  if (accountDialog) accountDialog.close();
  const dlg = modal("ZeroGen account");
  accountDialog = dlg;
  const origClose = dlg.close;
  let poll = null;
  dlg.close = () => { clearInterval(poll); accountDialog = null; origClose(); };
  const render = (...nodes) => { dlg.body.replaceChildren(...nodes.flat().filter((n) => n !== null && n !== undefined && n !== false)); };
  render(h("div", { class: "zg-row" }, h("span", { class: "zg-spin" }), "Checking your ZeroGen account…"));
  const me = await refreshMe(true);
  if (me.signed_in) return renderSignedIn(me);
  return renderSignedOut(me);

  function renderSignedOut(me) {
    const keyInput = h("input", { class: "zg-input", type: "password", placeholder: "zg_test_… or zg_live_…", autocomplete: "off", spellcheck: "false" });
    const keyMsg = h("div", { class: "zg-muted" });
    const keyBox = h("div", { class: "zg-card", style: "display:none" },
      h("div", { style: "margin-bottom:8px" }, "Paste an API key. Use the web app's ", h("b", {}, "ComfyUI"), " key preset for the right scopes."),
      h("div", { class: "zg-row" }, keyInput, h("button", { class: "zg-btn", onclick: async () => {
        keyMsg.textContent = "Checking the key with ZeroGen…";
        try { const m = await postJSON("/zerogen/key", { api_key: keyInput.value }); keyInput.value = ""; renderSignedIn(m); }
        catch (e) { keyMsg.textContent = e.message; keyInput.value = ""; }
      } }, "Save key")),
      keyMsg,
      h("div", { class: "zg-muted", style: "margin-top:6px" }, "The key is kept on this ComfyUI server in user/__zerogen, which ComfyUI never serves. It's never shown again, and never saved in workflows or images."));
    render(
      h("div", {}, "Sign in to run ZeroGen models from your graphs and to load and save Library assets. Runs are billed to your ZeroGen organization, never in Comfy credits."),
      me.error ? h("div", { class: "zg-card", style: "color:#ffb3b6" }, me.error) : null,
      h("div", { class: "zg-row" },
        h("button", { class: "zg-btn primary", onclick: startSignIn }, "Sign in with ZeroGen"),
        h("button", { class: "zg-btn", onclick: () => { keyBox.style.display = keyBox.style.display === "none" ? "" : "none"; keyInput.focus(); } }, "Use an API key instead")),
      keyBox,
      h("div", { class: "zg-muted" }, `API: ${me.api}`));
  }

  async function startSignIn() {
    render(h("div", { class: "zg-row" }, h("span", { class: "zg-spin" }), "Starting Sign in with ZeroGen…"));
    let s;
    try { s = await postJSON("/zerogen/signin/start", {}); }
    catch (e) { return render(h("div", { class: "zg-card", style: "color:#ffb3b6" }, `Couldn't start signing in: ${e.code ? e.code + ": " : ""}${e.message}`), h("button", { class: "zg-btn", onclick: () => renderSignedOut(ZG.me) }, "Back")); }
    const left = h("span", {});
    const tick = () => { const sec = Math.max(0, Math.round(s.expires_at - Date.now() / 1000)); left.textContent = `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`; };
    tick();
    render(
      h("div", {}, "On any device, open ", h("a", { href: s.verification_uri, target: "_blank", rel: "noopener", style: "color:#b9a8ff" }, s.verification_uri), " and confirm this code:"),
      h("div", { class: "zg-code zg-secret", "data-zg-secret": "device-code" }, s.user_code),
      h("div", { class: "zg-row" },
        h("button", { class: "zg-btn primary", onclick: () => window.open(s.verification_uri_complete, "_blank", "noopener") }, "Open sign-in page"),
        h("span", { class: "zg-row zg-muted" }, h("span", { class: "zg-spin" }), "Waiting for you to approve… code expires in ", left)),
      h("div", { class: "zg-muted" }, "ComfyUI may run on another machine, such as a render box, so this sign-in needs no browser on it. The sign-in is kept for this ComfyUI user only."),
      h("div", {}, h("button", { class: "zg-btn", onclick: async () => { clearInterval(poll); await postJSON("/zerogen/signin/cancel", { id: s.id }); renderSignedOut(ZG.me); } }, "Cancel")));
    poll = setInterval(async () => {
      tick();
      let st;
      try { st = await getJSON(`/zerogen/signin/status?id=${s.id}`); } catch { return; }
      if (st.state === "signed_in") { clearInterval(poll); const m = await refreshMe(true); m.signed_in ? renderSignedIn(m) : renderSignedOut(m); }
      else if (st.state === "error") { clearInterval(poll); render(h("div", { class: "zg-card", style: "color:#ffb3b6" }, `Sign-in ended: ${st.error.code}: ${st.error.message}`), h("button", { class: "zg-btn", onclick: () => renderSignedOut(ZG.me) }, "Back")); }
    }, 1000);
  }

  function renderSignedIn(me) {
    const test = me.mode === "test";
    const how = me.credential === "signin" ? `Signed in with ZeroGen${me.app ? ` · ${me.app.name}` : ""}`
      : me.credential === "env" ? `API key from ZEROGEN_API_KEY${me.key_name ? ` · “${me.key_name}”` : ""}`
      : `API key${me.key_name ? ` · “${me.key_name}”` : ""} (stored on this server)`;
    const orgPicker = me.organizations?.length > 1
      ? h("select", { class: "zg-input", style: "flex:none;width:100%", onchange: async (e) => renderSignedIn(await postJSON("/zerogen/organization", { id: e.target.value })) },
        me.organizations.map((o) => h("option", { value: o.id, selected: o.id === me.organization.id }, o.name)))
      : h("b", {}, me.organization.name);
    render(
      h("div", { class: "zg-card zg-kv" },
        h("span", {}, "Organization"), orgPicker,
        h("span", {}, "Mode"), h("span", {}, h("span", { class: `zg-pill ${test ? "test" : "live"}` }, test ? "TEST" : "LIVE"), " ",
          h("span", { class: "zg-muted" }, test ? "Placeholder media, nothing charged, API sandbox only" : "Real models; runs are charged to this organization")),
        h("span", {}, "Credential"), h("span", {}, how),
        h("span", {}, "Scopes"), h("span", {}, (me.scopes || []).map((s) => h("span", { class: "zg-chip" }, s))),
        h("span", {}, "API"), h("span", { class: "zg-muted" }, me.api)),
      test ? h("div", { class: "zg-muted" }, "In test mode every ZeroGen node shows TEST, and the Library shows only your API sandbox.") : null,
      h("div", { class: "zg-row" },
        h("button", { class: "zg-btn", onclick: dlg.close }, "Done"),
        h("button", { class: "zg-btn danger", onclick: async () => { await postJSON("/zerogen/signout", {}); renderSignedOut(await refreshMe(true)); } }, me.credential === "signin" ? "Sign out" : "Forget key")));
  }
}

// ------------------------------------------------------------------ pickers
async function openModelPicker(node, capability) {
  const dlg = modal(`Pick a ZeroGen ${capability} model`, { wide: true });
  const widget = node.widgets.find((w) => w.name === "model_id");
  const search = h("input", { class: "zg-input", placeholder: "Search models by name, maker or operation", "aria-label": "Search models" });
  const op = h("select", { class: "zg-input", style: "flex:none;width:230px", "aria-label": "Operation" }, h("option", { value: "" }, "All operations"));
  const list = h("div", { class: "zg-list" }, h("div", { class: "zg-row zg-muted" }, h("span", { class: "zg-spin" }), "Reading the catalog…"));
  const note = h("div", { class: "zg-muted" });
  dlg.body.append(h("div", { class: "zg-row" }, search, op), list, note);
  search.focus();
  let models = [];
  try {
    const r = await getJSON(`/zerogen/models?capability=${capability}`);
    models = r.models;
  } catch (e) { list.replaceChildren(h("div", { class: "zg-card", style: "color:#ffb3b6" }, e.message)); note.textContent = "The picker reads the catalog through the pack's route, with this ComfyUI user's credential."; return; }
  const counts = {};
  for (const m of models) counts[m.operation] = (counts[m.operation] || 0) + 1;
  for (const o of Object.keys(counts).sort()) op.append(h("option", { value: o }, `${o} (${counts[o]})`));
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const rows = models.filter((m) => (!op.value || m.operation === op.value) && (!q || `${m.id} ${m.name} ${m.operation}`.toLowerCase().includes(q)));
    list.replaceChildren(...rows.map((m) => h("div", { class: `zg-item${m.id === widget.value ? " sel" : ""}`, title: m.id, onclick: () => {
      widget.value = m.id; widget.callback?.(m.id); node.zgModelName = m.name; node.setDirtyCanvas(true, true); dlg.close(); scheduleQuote(node);
    } }, h("b", {}, m.name), h("span", { class: "zg-tag" }, m.status === "deprecated" ? `deprecated · sunset ${String(m.sunset_at).slice(0, 10)}` : ""),
      h("code", {}, m.id), h("span", { class: "zg-muted" }, m.operation))));
    if (!rows.length) list.replaceChildren(h("div", { class: "zg-muted" }, "No model matches."));
    note.textContent = `${rows.length} of ${models.length} ${capability} models this organization can run · models.list(limit=50), cached for 10 minutes`;
  };
  search.addEventListener("input", draw);
  op.addEventListener("change", draw);
  draw();
}

async function openAssetPicker(node) {
  const dlg = modal("Pick a Library asset", { wide: true });
  const widget = node.widgets.find((w) => w.name === "asset_id");
  const search = h("input", { class: "zg-input", placeholder: "Search asset names (two characters or more)", "aria-label": "Search assets" });
  const type = h("select", { class: "zg-input", style: "flex:none;width:140px", "aria-label": "Type" },
    h("option", { value: "" }, "Any type"), h("option", { value: "image" }, "Images"), h("option", { value: "video" }, "Videos"), h("option", { value: "audio" }, "Audio"));
  const fav = h("input", { type: "checkbox", "aria-label": "Favorites only" });
  const grid = h("div", { class: "zg-grid" });
  const note = h("div", { class: "zg-muted" });
  dlg.body.append(h("div", { class: "zg-row" }, search, type, h("label", { class: "zg-row zg-muted", style: "gap:6px;cursor:pointer" }, fav, "★ Favorites only")), grid, note);
  search.focus();
  let timer = null, seq = 0;
  const load = async () => {
    const mine = ++seq;
    grid.replaceChildren(h("div", { class: "zg-row zg-muted" }, h("span", { class: "zg-spin" }), "Searching the Library…"));
    try {
      const qs = new URLSearchParams({ q: search.value, type: type.value, favorite: fav.checked ? "1" : "" });
      const r = await getJSON(`/zerogen/assets?${qs}`);
      if (mine !== seq) return;
      grid.replaceChildren(...r.assets.map((a) => {
        const img = h("img", { src: api.apiURL(`/zerogen/preview/${a.id}`), loading: "lazy", alt: "" });
        img.onerror = () => img.replaceWith(h("div", { class: "zg-noprev" }, a.type));
        const dims = a.width ? `${a.width}×${a.height}` : a.type;
        return h("div", { class: `zg-tile${a.id === widget.value ? " sel" : ""}`, title: a.id, onclick: () => pick(a) },
          h("div", { class: "zg-thumb" }, img, h("span", { class: "zg-type" }, a.type)),
          h("div", {}, a.favorite ? "★ " : "", a.name), h("div", { class: "zg-muted" }, a.labels.join(", ") || dims));
      }));
      if (!r.assets.length) grid.replaceChildren(h("div", { class: "zg-muted" }, "Nothing found."));
      note.textContent = `${r.assets.length} asset${r.assets.length === 1 ? "" : "s"}, newest first · assets.search` + (ZG.me?.mode === "test" ? " · test mode: your API sandbox only" : "");
    } catch (e) { grid.replaceChildren(h("div", { class: "zg-card", style: "color:#ffb3b6" }, e.message)); note.textContent = ""; }
  };
  const pick = (a) => {
    widget.value = a.id; widget.callback?.(a.id);
    renderResult(node, { headline: `Picked: ${a.name}`, thumb: api.apiURL(`/zerogen/preview/${a.id}`),
      lines: [[a.type, a.width ? `${a.width}×${a.height}` : null, a.labels.join(", ") || null, a.favorite ? "★ favorite" : null].filter(Boolean).join(" · "),
        "Loads when the graph runs; ZeroGen checks access again then."] });
    dlg.close();
  };
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 350); });
  type.addEventListener("change", load);
  fav.addEventListener("change", load);
  load();
}

// ------------------------------------------------------------------ the quote line
function widgetValue(node, name) {
  const w = node.widgets?.find((x) => x.name === name);
  return w ? w.value : undefined;
}
function inputLinked(node, name) {
  const i = node.inputs?.find((x) => x.name === name);
  return !!(i && i.link != null);
}
function quoteRequest(node) {
  const cap = RUN_NODES[node.comfyClass];
  const req = {
    capability: cap, model_id: widgetValue(node, "model_id"), prompt: widgetValue(node, "prompt") ?? "",
    aspect_ratio: widgetValue(node, "aspect_ratio"), settings: widgetValue(node, "settings") ?? "", inputs: {},
  };
  if (cap === "video") {
    req.duration = widgetValue(node, "duration");
    req.resolution = widgetValue(node, "resolution");
    if (inputLinked(node, "start_frame")) req.inputs["start-frame"] = node.zgLastInputs?.["start-frame"] || "local";
  } else if (inputLinked(node, "reference")) req.inputs["reference"] = node.zgLastInputs?.reference || "local";
  return req;
}
function scheduleQuote(node) {
  clearTimeout(node.zgQuoteTimer);
  // Don't leave the previous request's price showing while the debounce runs.
  if (node.zgQuoteEl && ZG.me?.signed_in) setQuote(node, { text: "Quoting…", over: false, pending: true });
  node.zgQuoteTimer = setTimeout(() => runQuote(node), QUOTE_DEBOUNCE_MS);
}
async function runQuote(node) {
  const line = node.zgQuoteEl;
  if (!line || !ZG.me?.signed_in) { if (line) setQuote(node, { text: "Sign in to ZeroGen to see a quote", over: false }); return; }
  const req = quoteRequest(node);
  const sig = JSON.stringify(req);
  node.zgQuoteSig = sig;
  setQuote(node, { text: "Quoting…", over: false, pending: true });
  try {
    const q = await postJSON("/zerogen/quote", req);
    if (node.zgQuoteSig !== sig) return;
    node.zgQuote = q;
    renderQuote(node);
  } catch (e) {
    if (node.zgQuoteSig !== sig) return;
    node.zgQuote = null;
    setQuote(node, { text: `No quote: ${e.message}`, over: false, error: true });
  }
}
function renderQuote(node) {
  const q = node.zgQuote;
  if (!q) return;
  const cap = Number(widgetValue(node, "max_cost_usd") || 0) * 1e6;
  const over = cap > 0 && q.quoted_micro_usd > cap;
  const from = q.estimated ? "from " : "";
  const price = `${from}${usd(q.quoted_micro_usd)}`;
  let text;
  if (over) text = `Quote ${price} is over the cap ${usd(cap)}: queuing would refuse it`;
  else if (q.mode === "test") text = `Test: no charge · quote ${price} · cap ${usd(cap)}`;
  else if (q.mode === "byok") text = `Your provider key · quote ${price}`;
  else text = `Quote ${price} · cap ${usd(cap)}`;
  setQuote(node, { text, over, title: q.estimated ? "Priced with a stand-in for the wired local frame, which uploads when the node runs" : "" });
}
function setQuote(node, { text, over, title = "", pending = false, error = false }) {
  const el = node.zgQuoteEl;
  if (!el) return;
  el.classList.toggle("over", !!over);
  el.title = title;
  el.replaceChildren(h("span", { class: "zg-q", style: error ? "color:#ffb3b6" : "" }, pending ? h("span", { class: "zg-spin", style: "width:9px;height:9px;margin-right:6px;vertical-align:-1px" }) : null, text));
}
function quoteSignature(node) {
  try { return JSON.stringify([quoteRequest(node), widgetValue(node, "max_cost_usd"), ZG.me?.signed_in]); } catch { return ""; }
}

// ------------------------------------------------------------------ results on the node
function renderResult(node, info) {
  const el = node.zgResultEl;
  if (!el || !info) return;
  el.style.display = "";
  const rows = [];
  const link = info.web_url
    ? h("a", { href: info.web_url, target: "_blank", rel: "noopener" }, "Open in ZeroGen ↗")
    : info.show_open ? h("button", { class: "zg-linkbtn", disabled: true, title: "Test runs and sandbox assets have no page in ZeroGen (webUrl is null for test credentials)" }, "Open in ZeroGen ↗") : null;
  rows.push(h("div", { class: "zg-r1" }, h("span", { class: "zg-q" }, info.headline || ""), link));
  for (const line of info.lines || []) rows.push(h("div", { class: "zg-muted", style: "font-size:11.5px;white-space:normal;line-height:1.3" }, line));
  if (info.thumb) {
    const img = h("img", { src: info.thumb, alt: "", style: "width:96px;height:54px;object-fit:cover;border-radius:4px;flex:none;background:#111" });
    el.replaceChildren(h("div", { style: "display:flex;gap:8px;align-items:center" }, img, h("div", { style: "display:flex;flex-direction:column;gap:3px;min-width:0;flex:1" }, ...rows)));
  } else el.replaceChildren(...rows);
  const width = node.size[0];
  const chars = Math.max(20, Math.floor((width - 30) / 6.2));
  const wrapped = (info.lines || []).reduce((n, l) => n + Math.ceil(String(l).length / chars), 0);
  node.zgResultHeight = Math.max(info.thumb ? 66 : 0, 36 + 15 * wrapped);
  requestAnimationFrame(() => { node.setSize([node.size[0], node.computeSize()[1]]); node.setDirtyCanvas(true, true); });
}

function addLineWidget(node, name, cls, minH) {
  const el = h("div", { class: `zg-line ${cls}` });
  const height = typeof minH === "function" ? minH : () => minH;
  const w = node.addDOMWidget(name, "zerogen_line", el, { serialize: false, getValue: () => "", setValue: () => {}, getMinHeight: height, getMaxHeight: height, hideOnZoom: false, margin: 4 });
  w.serialize = false;
  return el;
}

function insertAfter(node, afterName, widget) {
  const i = node.widgets.indexOf(widget);
  const j = node.widgets.findIndex((w) => w.name === afterName);
  if (i < 0 || j < 0) return;
  node.widgets.splice(i, 1);
  node.widgets.splice(j + 1, 0, widget);
}

// ------------------------------------------------------------------ the extension
app.registerExtension({
  name: "zerogen.comfy-nodes.demo",
  actionBarButtons: [{ icon: "pi pi-bolt", label: "ZeroGen", tooltip: "ZeroGen account", onClick: () => openAccount() }],
  commands: [{ id: "zerogen.account", label: "ZeroGen: Account", icon: "pi pi-bolt", function: () => openAccount() }],
  menuCommands: [{ path: ["Extensions", "ZeroGen"], commands: ["zerogen.account"] }],
  async setup() {
    document.head.append(h("style", { id: "zerogen-css" }, CSS));
    window.zerogenDemo = { openAccount, refreshMe, ZG, openModelPicker, openAssetPicker };
    await refreshMe();
    // Messages a node sends when it ends without outputs, such as after Cancel or a submit.
    api.addEventListener("zerogen.node", (e) => {
      const n = app.graph?.getNodeById(e.detail.node);
      if (n) renderResult(n, e.detail.info);
    });
    // Requote every run node when the account changes (a quote needs a credential).
    ZG.listeners.add(() => app.graph?._nodes?.forEach((n) => RUN_NODES[n.comfyClass] && scheduleQuote(n)));
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (!nodeData.name?.startsWith("ZeroGen_")) return;
    const cap = RUN_NODES[nodeData.name];

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = onNodeCreated?.apply(this, arguments);
      const node = this;
      if (cap) {
        const b = node.addWidget("button", "🔍 Pick model…", "pick", () => openModelPicker(node, cap));
        b.serialize = false;
        insertAfter(node, "model_id", b);
        node.zgQuoteEl = addLineWidget(node, "zerogen_quote", "zg-quote", 32);
        setQuote(node, { text: "Quote appears here", over: false });
        // Requote when anything the request depends on changes, debounced. A signature check
        // catches typed text, wiring and loads, which don't all fire widget callbacks.
        node.zgSigTimer = setInterval(() => {
          if (!node.graph) return clearInterval(node.zgSigTimer);
          const sig = quoteSignature(node);
          if (sig !== node.zgLastSig) {
            const capOnly = node.zgLastSig && sig && JSON.stringify(JSON.parse(sig)[0]) === JSON.stringify(JSON.parse(node.zgLastSig)[0]);
            node.zgLastSig = sig;
            if (capOnly && node.zgQuote) renderQuote(node); else scheduleQuote(node);
          }
        }, 400);
      }
      if (nodeData.name === "ZeroGen_LoadAsset") {
        const b = node.addWidget("button", "🔍 Pick from Library…", "pick", () => openAssetPicker(node));
        b.serialize = false;
        insertAfter(node, "asset_id", b);
      }
      node.zgResultEl = addLineWidget(node, "zerogen_result", "zg-result", () => (node.zgResultEl?.style.display === "none" ? 0 : node.zgResultHeight || 40));
      node.zgResultEl.style.display = "none";
      requestAnimationFrame(() => node.setSize([Math.max(node.size[0], cap ? 400 : 340), node.computeSize()[1]]));
      return r;
    };

    const onExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      onExecuted?.apply(this, arguments);
      const info = message?.zerogen?.[0];
      if (info) {
        if (info.inputs) this.zgLastInputs = info.inputs;
        renderResult(this, info);
      }
    };

    const onDrawForeground = nodeType.prototype.onDrawForeground;
    nodeType.prototype.onDrawForeground = function (ctx) {
      onDrawForeground?.apply(this, arguments);
      if (this.flags?.collapsed || ZG.me?.mode !== "test" || !ZG.me?.signed_in) return;
      const th = LiteGraph.NODE_TITLE_HEIGHT;
      const w = 42, hh = 18, x = this.size[0] - w - 8, y = -th + (th - hh) / 2;
      ctx.save();
      ctx.fillStyle = "#e0a526";
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(x, y, w, hh, 9) : ctx.rect(x, y, w, hh);
      ctx.fill();
      ctx.fillStyle = "#1b1400";
      ctx.font = "bold 11px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("TEST", x + w / 2, y + hh / 2 + 0.5);
      ctx.restore();
    };
  },
});
