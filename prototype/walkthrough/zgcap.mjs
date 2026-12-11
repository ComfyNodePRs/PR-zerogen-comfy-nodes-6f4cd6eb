// Capture helpers: Playwright (playwright-core from the platform worktree) driving a headless
// Chromium against the walkthrough ComfyUI on 127.0.0.1:8288. PNGs at 1600x1000.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire("D:/zerogen-platform/.claude/worktrees/public-api-design-32dfac/apps/web/package.json");
const { chromium } = require("playwright-core");

export const URL = "http://127.0.0.1:8288";
export const MEDIA = "D:/comfy-test/walkthrough/media";
export const VIEW = { width: 1600, height: 1000 };
const CHROMIUM = `${process.env.LOCALAPPDATA}/ms-playwright/chromium-1223/chrome-win64/chrome.exe`;

// Anything secret in the page is blurred before a screenshot: the device code (data-zg-secret).
export const MASK_CSS = `[data-zg-secret]{color:transparent!important;text-shadow:none!important;position:relative;user-select:none}[data-zg-secret]::after{content:"••••-••••   masked";position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#77777f;font-size:22px;letter-spacing:3px}`;

export async function settings(values) {
  for (const [k, v] of Object.entries(values)) {
    await fetch(`${URL}/api/settings/${encodeURIComponent(k)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(v) });
  }
}

export const CLEAN_SETTINGS = {
  "Comfy.TutorialCompleted": true,
  "Comfy.InstalledVersion": "1.59.15",
  "Comfy.RightSidePanel.IsOpen": false,
  "Comfy.Queue.History.Expanded": false,
  "Comfy.Minimap.Visible": false,
  "Comfy.VueNodes.Enabled": false,
  "Comfy.LinkRenderMode": 2,
  "Comfy.Graph.CanvasInfo": false,
  "Comfy.Notification.ShowVersionUpdates": false,
  "Comfy.Workflow.ShowMissingModelsWarning": false,
  "Comfy.Workflow.ShowMissingNodesWarning": true,
  "Comfy.NodeBadge.NodeSourceBadgeMode": "None",
  "Comfy.NodeBadge.NodeIdBadgeMode": "None",
  "Comfy.NodeBadge.NodeLifeCycleBadgeMode": "None",
};

export async function launch({ headless = true } = {}) {
  await settings(CLEAN_SETTINGS);
  let browser;
  for (let i = 0; i < 4 && !browser; i++) {
    try { browser = await chromium.launch({ executablePath: CHROMIUM, headless, args: ["--force-color-profile=srgb", "--hide-scrollbars"], timeout: 60000 }); }
    catch (e) { console.error("launch failed, retrying:", String(e.message).slice(0, 200)); await sleep(2000); }
  }
  if (!browser) throw new Error("Chromium didn't launch");
  const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: 1 });
  const page = await context.newPage();
  page.on("console", (m) => { if (m.type() === "error") console.error("[page]", m.text().slice(0, 300)); });
  page.on("pageerror", (e) => console.error("[pageerror]", String(e).slice(0, 300)));
  await page.goto(URL, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => window.app?.graph && window.zerogenDemo, null, { timeout: 120000 });
  await page.waitForTimeout(1500);
  await page.addStyleTag({ content: MASK_CSS }).catch((e) => console.error("mask style deferred:", String(e.message).slice(0, 200)));
  return { browser, context, page };
}

export async function shot(page, name, opts = {}) {
  await page.addStyleTag({ content: MASK_CSS }).catch(() => {});
  const file = path.join(MEDIA, `${name}.png`);
  await page.screenshot({ path: file, ...opts });
  console.log("shot", file);
  return file;
}

// Records frames while fn runs; returns the frame directory.
export function recorder(page, dir, fps = 8) {
  fs.mkdirSync(dir, { recursive: true });
  let n = 0, stop = false, busy = false;
  const t = setInterval(async () => {
    if (stop || busy) return;
    busy = true;
    try { await page.screenshot({ path: path.join(dir, `f${String(n).padStart(5, "0")}.jpg`), type: "jpeg", quality: 88 }); n++; } catch {}
    busy = false;
  }, 1000 / fps);
  return { stop: async () => { stop = true; clearInterval(t); await new Promise((r) => setTimeout(r, 300)); return n; }, count: () => n };
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// A visible cursor (headless Chromium draws none) and an optional caption bar.
export async function addCursor(page) {
  await page.addStyleTag({ content: `
#zg-cursor{position:fixed;left:0;top:0;width:22px;height:22px;z-index:100000;pointer-events:none;transform:translate(-100px,-100px)}
#zg-cursor svg{filter:drop-shadow(0 1px 2px rgba(0,0,0,.6))}
#zg-caption{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:99999;background:rgba(18,18,22,.92);color:#f2f2f5;border:1px solid #4b4380;border-radius:12px;padding:12px 20px;font:500 18px/1.35 Inter,system-ui,sans-serif;max-width:1100px;text-align:center;pointer-events:none;transition:opacity .3s}
#zg-caption b{color:#b9a8ff}` });
  await page.evaluate(() => {
    if (document.getElementById("zg-cursor")) return;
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
}

export const caption = (page, html) => page.evaluate((html) => { const c = document.getElementById("zg-caption"); if (!c) return; c.innerHTML = html; c.style.opacity = html ? "1" : "0"; }, html);

export async function encode(frames, out, n, secs) {
  const { execFileSync } = await import("node:child_process");
  const FFMPEG = "D:/zerogen-platform/.claude/worktrees/public-api-design-32dfac/apps/web/node_modules/ffmpeg-static/ffmpeg.exe";
  const rate = (n / secs).toFixed(3);
  execFileSync(FFMPEG, ["-y", "-loglevel", "error", "-framerate", rate, "-i", path.join(frames, "f%05d.jpg"),
    "-vf", "scale=1600:1000:flags=lanczos,fps=24", "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]);
  return fs.statSync(out).size;
}
