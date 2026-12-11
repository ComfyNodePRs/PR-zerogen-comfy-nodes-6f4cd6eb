"""Start and stop the walkthrough's ComfyUI on port 8288. Stops only the PID it started.

    python demo_proc.py start stub|staging [extra ComfyUI args]
    python demo_proc.py stop | status

ComfyUI 0.47.3 from the portable install, run from D:\\comfy-test\\base with its own database,
-B (no .pyc files in the install) and only the demo pack loaded.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

INSTALL = r"D:\ComfyUI_windows_portable"
PY = os.path.join(INSTALL, "python_embeded", "python.exe")
MAIN = os.path.join(INSTALL, "ComfyUI", "main.py")
ROOT = r"D:\comfy-test"
BASE = os.path.join(ROOT, "base")
RUN = os.path.join(ROOT, "run")
PORT = 8288
URL = f"http://127.0.0.1:{PORT}"
PID_FILE = os.path.join(RUN, "demo-comfy.pid")


def is_up(timeout=1.0) -> bool:
    try:
        with urllib.request.urlopen(URL + "/zerogen/info", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def start(backend: str, extra: list[str], wait: float = 240.0) -> int:
    if is_up() or _port_busy():
        raise RuntimeError(f"something already answers on {URL}; stop it first")
    db = os.path.join(BASE, "user", "comfyui_demo.db").replace("\\", "/")
    cmd = [PY, "-B", "-s", MAIN, "--base-directory", BASE, "--port", str(PORT), "--disable-auto-launch",
           "--listen", "127.0.0.1", "--database-url", f"sqlite:///{db}", "--offline",
           "--disable-all-custom-nodes", "--whitelist-custom-nodes", "zerogen_comfy_nodes_demo", *extra]
    env = dict(os.environ)
    env.pop("ZEROGEN_API_KEY", None)  # the demo uses the dialog's credential, never an inherited key
    env["ZEROGEN_DEMO_BACKEND"] = backend
    env["ZEROGEN_DEMO_SITE"] = os.path.join(ROOT, "site")
    env["PYTHONIOENCODING"] = "utf-8"
    log_path = os.path.join(RUN, f"demo-comfy-{backend}-{time.strftime('%H%M%S')}.log")
    logf = open(log_path, "w", encoding="utf-8")
    p = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, env=env, cwd=BASE,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    with open(PID_FILE, "w") as f:
        json.dump({"pid": p.pid, "backend": backend, "log": log_path, "started": time.time()}, f)
    t0 = time.time()
    while time.time() - t0 < wait:
        if p.poll() is not None:
            raise RuntimeError(f"ComfyUI exited with {p.returncode}; see {log_path}")
        if is_up():
            return p.pid
        time.sleep(1)
    raise RuntimeError(f"ComfyUI didn't answer within {wait}s; see {log_path}")


def _port_busy() -> bool:
    try:
        urllib.request.urlopen(URL + "/", timeout=1)
        return True
    except Exception:
        return False


def stop() -> None:
    if not os.path.isfile(PID_FILE):
        print("no pid file")
        return
    with open(PID_FILE) as f:
        info = json.load(f)
    subprocess.run(["taskkill", "/PID", str(info["pid"]), "/T", "/F"], capture_output=True)
    for _ in range(30):
        if not is_up(0.5):
            break
        time.sleep(0.5)
    os.remove(PID_FILE)
    print("stopped", info["pid"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        pid = start(sys.argv[2] if len(sys.argv) > 2 else "stub", sys.argv[3:])
        with open(PID_FILE) as f:
            print(pid, json.load(f)["log"])
    elif cmd == "stop":
        stop()
    else:
        print("up" if is_up() else "down")
