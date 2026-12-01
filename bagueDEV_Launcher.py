#!/usr/bin/env python3
"""
bagueDEV_Launcher — bagueDev Community Launcher for macOS ARM (Apple Silicon)
Startet llama-server (Metal) mit Web-UI + Chat
Nutzung: python3 bagueDEV_Launcher.py
Entwickelt bei bagueDev
  GitHub: https://github.com/bagueDev
  YouTube: https://youtube.com/@bagueDev
"""

import base64
import http.server
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from pathlib import Path

# ── Konfiguration aus config.json ────────────────────────────
LAUNCHER_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(LAUNCHER_DIR, "config.json")

def _load_config():
    # macOS-ARM-Defaults: llama.cpp in ~/llama.cpp
    home = os.path.expanduser("~")
    defaults = {
        "llama_server": os.path.join(home, "llama.cpp", "build", "bin", "llama-server"),
        "llama_cpp_dir": os.path.join(home, "llama.cpp"),
        "models_dir": os.path.join(home, "AI_Models"),
        # 0.0.0.0: llama-server (WebUI :8080) auch im LAN erreichbar, z. B. vom iPad
        "server_host": "0.0.0.0",
        "launcher_port": 9999,
        "server_port": 8080,
    }
    try:
        with open(CONFIG_PATH) as f:
            cfg = json.load(f)
            defaults.update(cfg)
    except FileNotFoundError:
        defaults["_create_config"] = True
    except Exception as e:
        print(f"⚠️  config.json fehlerhaft, nutze Standardpfade: {e}")
    return defaults

_cfg = _load_config()
LLAMA_CPP_DIR = os.path.expanduser(_cfg["llama_cpp_dir"])
VERSION = "2.1.1-arm"
LLAMA_SERVER = os.path.expanduser(_cfg["llama_server"])


def _find_builds():
    """llama.cpp-Builds: der aus config.json plus ~/llama.cpp-new, falls vorhanden.
    In config.json lässt sich die Liste mit "llama_builds": {"Name": "/pfad/llama-server"} ersetzen."""
    if isinstance(_cfg.get("llama_builds"), dict) and _cfg["llama_builds"]:
        items = [(k, os.path.expanduser(v)) for k, v in _cfg["llama_builds"].items()]
    else:
        items = [("Stabil", LLAMA_SERVER)]
        extra = os.path.expanduser("~/llama.cpp-new/build/bin/llama-server")
        if os.path.isfile(extra) and os.path.realpath(extra) != os.path.realpath(LLAMA_SERVER):
            items.append(("Neu (llama.cpp-new)", extra))
        # Release-Archive von GitHub (llama-bXXXXX-bin-macos-arm64) liegen oft nebeneinander:
        # weitere llama-b*-Ordner neben dem konfigurierten Build mit anbieten
        cur = os.path.dirname(os.path.realpath(LLAMA_SERVER))
        parent = os.path.dirname(cur)
        if re.match(r"llama-b\d+$", os.path.basename(cur)) and os.path.isdir(parent):
            for name in sorted(os.listdir(parent), reverse=True):
                cand = os.path.join(parent, name, "llama-server")
                if (re.match(r"llama-b\d+$", name) and os.path.join(parent, name) != cur
                        and os.path.isfile(cand)):
                    items.append((name, cand))
    builds = []
    for name, server in items:
        if not os.path.isfile(server):
            continue
        version = ""
        try:
            out = subprocess.run([server, "--version"], capture_output=True, text=True, timeout=15)
            m = re.search(r"\(build (\d+)", out.stdout + out.stderr)
            version = "b" + m.group(1) if m else ""
        except Exception:
            pass
        # Arbeitsordner: selbst gebaut (…/build/bin/llama-server) -> llama.cpp-Wurzel,
        # Release-Archiv (llama-bXXXXX/llama-server) -> der Ordner selbst
        bindir = os.path.dirname(server)
        if bindir.endswith(os.path.join("build", "bin")):
            root = os.path.dirname(os.path.dirname(bindir))
        else:
            root = bindir
        builds.append({"name": name, "server": server, "version": version, "root": root})
    return builds


BUILDS = _find_builds()


def _tilde(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def _write_initial_config():
    """Erster Start ohne config.json: Datei mit den gefundenen Builds anlegen, damit
    alle Pfade an einer sichtbaren Stelle stehen und dort angepasst werden können."""
    cfg = {
        "llama_builds": {b["name"]: _tilde(b["server"]) for b in BUILDS} or {"Stabil": _tilde(LLAMA_SERVER)},
        "models_dir": [_tilde(os.path.expanduser(d)) for d in
                       (_cfg["models_dir"] if isinstance(_cfg["models_dir"], list) else [_cfg["models_dir"]])],
        "server_host": _cfg["server_host"],
        "launcher_port": _cfg["launcher_port"],
        "server_port": _cfg["server_port"],
    }
    try:
        with open(CONFIG_PATH, "x") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"ℹ️  config.json angelegt: {CONFIG_PATH}")
        print("   Dort stehen llama.cpp-Builds, Modellordner und Ports – Änderungen gelten nach Neustart.")
    except OSError as e:
        print(f"⚠️  config.json konnte nicht angelegt werden: {e}")


if _cfg.get("_create_config"):
    _write_initial_config()


def _build_for(name):
    for b in BUILDS:
        if b["name"] == name:
            return b
    return BUILDS[0] if BUILDS else {"name": "", "server": LLAMA_SERVER, "version": "", "root": LLAMA_CPP_DIR}
_raw_models = _cfg["models_dir"]
DEFAULT_MODELS = [os.path.expanduser(d) for d in (_raw_models if isinstance(_raw_models, list) else [_raw_models])]
SERVER_HOST = _cfg["server_host"]
LAUNCHER_PORT = _cfg["launcher_port"]
SERVER_PORT = _cfg["server_port"]
ALLOWED_ORIGINS = {
    "http://localhost:%d" % LAUNCHER_PORT,
    "http://127.0.0.1:%d" % LAUNCHER_PORT,
}
# ──────────────────────────────────────────────────────────────

def _is_origin_allowed(handler):
    origin = handler.headers.get("Origin", "")
    if not origin:
        ref = handler.headers.get("Referer", "")
        if not ref:
            return True
        origin = ref.split("/", 3)[:3]
        origin = "/".join(origin) if len(origin) == 3 else ""
        if not origin:
            return True
    return origin in ALLOWED_ORIGINS

def _cors_headers(handler):
    origin = handler.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS:
        handler.send_header("Access-Control-Allow-Origin", origin)
        handler.send_header("Vary", "Origin")

server_process = None
_current_model = ""
proc_lock = threading.Lock()
# Server-Log: ein Reader-Thread leert stderr laufend (sonst blockiert llama-server,
# sobald der Pipe-Puffer voll ist); /api/status liefert die neuen Zeilen aus.
log_buffer = deque(maxlen=500)
log_pending = deque(maxlen=200)


def _note(msg):
    """Hinweis des Launchers: in die Live-Anzeige und ins gespeicherte Log (/api/logs)."""
    log_buffer.append(msg)
    log_pending.append(msg)


def _drain_stderr(proc):
    try:
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode(errors="replace").rstrip()
            if line:
                log_buffer.append(line)
                log_pending.append(line)
    except Exception:
        pass


def _stop_process(proc, timeout=5):
    """Beendet einen Prozess sauber, nach Timeout hart (keine Zombies)."""
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def foreign_llama_server(port):
    """llama-server auf dem Port, der nicht von diesem Launcher gestartet wurde (z. B. verwaist, weil
    der Launcher hart beendet wurde): {'pid': …, 'model': 'datei.gguf'} oder None."""
    try:
        pids = subprocess.run(["lsof", "-tnP", f"-iTCP:{port}", "-sTCP:LISTEN"],
                              capture_output=True, text=True, timeout=3).stdout.split()
    except Exception:
        return None
    for pid in pids:
        try:
            cmd = subprocess.run(["ps", "-o", "command=", "-p", pid],
                                 capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            continue
        args = cmd.split()
        if not args or os.path.basename(args[0]) != "llama-server":
            continue
        model = ""
        m = re.search(r"(?:^|\s)(?:-m|--model)\s+(.+?\.gguf)(?=\s+-|$)", cmd)
        if m:
            model = os.path.basename(m.group(1))
        elif "--models-dir" in args:
            model = "Router-Modus"
        return {"pid": int(pid), "model": model}
    return None


def stop_foreign(pid, timeout=5):
    """Fremden llama-server beenden (nur nach Prüfung durch foreign_llama_server)."""
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(timeout * 10):
            time.sleep(0.1)
            os.kill(pid, 0)
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        return False
    return True


# ── Apple Silicon: Metal-GPU und Sensoren ────────────────────
def _ioreg_accelerators():
    """IOAccelerator-Einträge (Klasse, Modell + PerformanceStatistics) aus ioreg – ohne sudo."""
    try:
        out = subprocess.run(["ioreg", "-r", "-d", "1", "-c", "IOAccelerator"],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return []
    entries = []
    for block in out.split("+-o ")[1:]:
        cls = re.search(r'"IOClass" = "([^"]+)"', block)
        model = re.search(r'"model" = "([^"]+)"', block)
        stats = {}
        m = re.search(r'"PerformanceStatistics" = \{(.*?)\}', block, re.S)
        if m:
            for k, v in re.findall(r'"([^"]+)"=(-?\d+)', m.group(1)):
                stats[k] = int(v)
        entries.append({"class": cls.group(1) if cls else "", "model": model.group(1) if model else "",
                        "stats": stats})
    return entries


def _apple_gpu():
    """AGX-Beschleuniger (Apple-GPU), None wenn keiner gefunden."""
    for e in _ioreg_accelerators():
        if e["class"].startswith("AGX"):
            return e
    return None


_dev_cache = {"t": 0.0, "val": None}


def metal_device(max_age=60):
    """Metal-Gerät laut llama-server --list-devices, z. B. {'name': 'MTL0', 'desc': 'Apple M4',
    'total_mb': 12124}. total_mb = recommendedMaxWorkingSetSize: so viel Unified Memory darf die
    GPU belegen (Standard ca. 2/3 bis 3/4 des RAMs, mit sysctl iogpu.wired_limit_mb änderbar)."""
    now = time.monotonic()
    if _dev_cache["val"] is not None and now - _dev_cache["t"] <= max_age:
        return _dev_cache["val"]
    val = None
    server = BUILDS[0]["server"] if BUILDS else LLAMA_SERVER
    try:
        out = subprocess.run([server, "--list-devices"], capture_output=True,
                             text=True, timeout=20).stdout
        for line in out.splitlines():
            m = re.match(r"\s*(MTL\d+):\s*(.*?)\s*\((\d+) MiB", line)
            if m:
                val = {"name": m.group(1), "desc": m.group(2), "total_mb": int(m.group(3))}
                break
    except Exception:
        pass
    _dev_cache.update(t=now, val=val)
    return val


_pm_cache = {"t": 0.0, "val": None}
_pm_lock = threading.Lock()


def _pm_watts(pattern, text):
    m = re.search(pattern, text)
    if not m:
        return None
    v = float(m.group(1))
    return round(v / 1000, 2) if m.group(2) == "mW" else round(v, 2)


def powermetrics(max_age=3):
    """Leistung, GPU-Takt und Thermal-Status über 'sudo -n powermetrics' (einmalig ./setup_sensors.sh).
    -n: nie nach dem Passwort fragen – ohne sudoers-Eintrag gibt es einfach keine Werte (None).
    Gecacht, damit mehrere offene Chat-Tabs nicht mehrere Messungen gleichzeitig starten."""
    with _pm_lock:
        now = time.monotonic()
        if now - _pm_cache["t"] < max_age:
            return _pm_cache["val"]
        val = None
        try:
            r = subprocess.run(["sudo", "-n", "/usr/bin/powermetrics", "--samplers",
                                "cpu_power,gpu_power,thermal", "-n", "1", "-i", "500"],
                               capture_output=True, text=True, timeout=8)
            pm = r.stdout
            if r.returncode == 0 and "CPU Power" in pm:
                freq = re.search(r"GPU HW active frequency:\s+([\d.]+)", pm)
                idle = re.search(r"GPU idle residency:\s+([\d.]+)%", pm)
                therm = re.search(r"Current pressure level:\s+(\S+)", pm)
                val = {
                    "cpu_w": _pm_watts(r"CPU Power:\s+([\d.]+)\s+(mW|W)", pm),
                    "gpu_w": _pm_watts(r"GPU Power:\s+([\d.]+)\s+(mW|W)", pm),
                    "ane_w": _pm_watts(r"ANE Power:\s+([\d.]+)\s+(mW|W)", pm),
                    "pkg_w": _pm_watts(r"Combined Power[^:]*:\s+([\d.]+)\s+(mW|W)", pm),
                    "gpu_mhz": int(float(freq.group(1))) if freq else None,
                    "gpu_busy": round(100 - float(idle.group(1)), 1) if idle else None,
                    "thermal": therm.group(1) if therm else None,
                }
        except Exception:
            pass
        _pm_cache.update(t=time.monotonic(), val=val)
        return val


def mac_sensors():
    """Sensoren für den Chat: CPU-/GPU-Last, RAM (ohne sudo) und – mit sudoers-Eintrag für
    powermetrics – Leistung von CPU/GPU/ANE, GPU-Takt und Thermal-Status."""
    data = {"ok": True, "gpu": None, "cpu_load": None, "power": None}
    try:
        load1 = os.getloadavg()[0]
        data["cpu_load"] = round(load1 / CPU_LOGICAL * 100)
    except OSError:
        pass
    data.update(ram_usage())
    acc = _apple_gpu()
    if acc:
        s = acc["stats"]
        data["gpu"] = {
            "backend": "metal",
            "name": acc["model"] or acc["class"],
            "util": s.get("Device Utilization %"),
            # Unified Memory: von der GPU gerade belegter Systemspeicher
            "mem_used": round(s["In use system memory"] / 1048576) if "In use system memory" in s else None,
        }
    data["power"] = powermetrics()
    return data


_GGUF_FIXED = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
               10: "<Q", 11: "<q", 12: "<d"}
_gguf_cache = {}


def gguf_metadata(path):
    """Alle einfachen Werte aus dem GGUF-Kopf (Zahlen, Strings bis 64 KB); Arrays wie die
    Tokenizer-Listen werden übersprungen. Gelesen wird nur der Kopf, nicht die Gewichte.
    Ergebnis gecacht nach Pfad, Änderungszeit und Größe; {} bei Fehlern."""
    import struct
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime, st.st_size)
    if key in _gguf_cache:
        return _gguf_cache[key]

    def rd(f, fmt):
        size = struct.calcsize(fmt)
        data = f.read(size)
        if len(data) != size:
            raise ValueError("GGUF-Kopf unvollständig")
        return struct.unpack(fmt, data)[0]

    def value(f, vtype):
        if vtype in _GGUF_FIXED:
            return rd(f, _GGUF_FIXED[vtype])
        if vtype == 8:
            n = rd(f, "<Q")
            if n > 1 << 16:
                f.seek(n, 1)
                return None
            return f.read(n).decode("utf-8", errors="replace")
        if vtype == 9:
            etype, count = rd(f, "<I"), rd(f, "<Q")
            if etype in _GGUF_FIXED:
                f.seek(struct.calcsize(_GGUF_FIXED[etype]) * count, 1)
            elif etype == 8:
                for _ in range(count):
                    f.seek(rd(f, "<Q"), 1)
            else:
                for _ in range(count):
                    value(f, etype)
            return None
        raise ValueError(f"Unbekannter GGUF-Typ {vtype}")

    meta = {}
    try:
        with open(path, "rb", buffering=1 << 20) as f:
            if f.read(4) != b"GGUF" or rd(f, "<I") < 2:
                return {}
            rd(f, "<Q")                                     # Anzahl Tensoren
            for _ in range(min(rd(f, "<Q"), 4096)):
                n = rd(f, "<Q")
                if n > 1 << 16:
                    raise ValueError("Schlüssel zu lang")
                name = f.read(n).decode("utf-8", errors="replace")
                v = value(f, rd(f, "<I"))
                if v is not None:
                    meta[name] = v
    except (OSError, ValueError, struct.error):
        return {}
    _gguf_cache[key] = meta
    return meta


def gguf_architecture(path):
    """general.architecture aus dem GGUF-Kopf (z. B. 'gemma4'), None bei Fehlern.
    Nötig, weil Finetunes wie 'NVIDIA-Nemotron-…-E4B' intern Gemma sind."""
    arch = gguf_metadata(path).get("general.architecture") if path else None
    return arch.lower() if isinstance(arch, str) else None


# Empfohlene Sampling-Werte des Modellherstellers. llama-server übernimmt sie selbst, solange
# keine eigenen Werte übergeben werden (Preset "Default") – der Launcher zeigt sie nur an.
GGUF_SAMPLING = {
    "general.sampling.temp": "temp",
    "general.sampling.top_p": "top_p",
    "general.sampling.top_k": "top_k",
    "general.sampling.min_p": "min_p",
    "general.sampling.penalty_repeat": "repeat_penalty",
}


def template_for_arch(arch):
    """Passende Fix-Vorlage aus der Architektur im GGUF: '' = Vorlage aus dem GGUF (--jinja)."""
    arch = arch or ""
    if arch.startswith("gemma4"):
        return "gemma"
    if arch.startswith("qwen3"):          # qwen3, qwen3moe, qwen35, qwen3vl …
        return "qwen"
    if arch in ("gpt-oss", "gptoss"):
        return "gptoss"
    return ""


def model_info(path):
    """Kurzinfo für den Launcher: Architektur, vorgeschlagene Vorlage, Sampling-Empfehlung, MoE."""
    meta = gguf_metadata(path)
    arch = (meta.get("general.architecture") or "").lower()
    sampling = {}
    for key, name in GGUF_SAMPLING.items():
        v = meta.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            sampling[name] = int(v) if name == "top_k" else round(float(v), 3)
    experts = meta.get(f"{arch}.expert_count") if arch else None
    return {
        "ok": bool(meta),
        "arch": arch or None,
        "name": meta.get("general.name"),
        "template": template_for_arch(arch),
        "sampling": sampling,
        "layers": meta.get(f"{arch}.block_count") if arch else None,
        "ctx_train": meta.get(f"{arch}.context_length") if arch else None,
        "experts": experts if isinstance(experts, int) and experts > 0 else None,
        "experts_used": meta.get(f"{arch}.expert_used_count") if arch else None,
    }


# ── Speicher-Prognose vor dem Laden (llama-fit-params) ────────
# Idee aus JARVIS-Edition (fit_check.py): llama.cpp rechnet mit seiner eigenen Logik einen
# Trockenlauf ohne die Gewichte zu laden und berücksichtigt Kontext, KV-Cache-Typ, Flash Attention,
# Batch-Größen, -ngl und --n-cpu-moe. Dauer: unter 1 s (kleine Modelle) bis einige Sekunden (MoE-Vorschlag).
FIT_TIMEOUT = 90
FIT_MARGIN_MB = 1024        # Reserve wie llama.cpp (--fit-target)
FIT_RAM_WARN = 0.85
FIT_SYSTEM_RESERVE_MB = 3072  # Unified Memory: so viel braucht macOS selbst mindestens
_fit_lock = threading.Lock()
_FIT_DEVICE_RE = re.compile(
    r"\|\s+-\s+(?P<name>.+?)\s+\|\s*(?P<total>-?\d+)\s*=\s*(?P<free>-?\d+)\s*\+\s*\(\s*(?P<self>-?\d+)\s*="
    r"\s*(?P<model>-?\d+)\s*\+\s*(?P<context>-?\d+)\s*\+\s*(?P<compute>-?\d+)\s*\)")
_FIT_HOST_RE = re.compile(
    r"\|\s+-\s+Host\s+\|\s*(?P<self>-?\d+)\s*=\s*(?P<model>-?\d+)\s*\+\s*(?P<context>-?\d+)\s*\+"
    r"\s*(?P<compute>-?\d+)")


def fit_params_binary(build):
    """llama-fit-params aus demselben Build wie llama-server (Prognosen unterscheiden sich je Build)."""
    cand = os.path.join(os.path.dirname(os.path.realpath(build["server"])), "llama-fit-params")
    return cand if os.path.isfile(cand) and os.access(cand, os.X_OK) else None


def _fit_breakdown(text):
    """Erste "memory breakdown"-Tabelle aus der Ausgabe = Prognose für genau diese Einstellungen."""
    devices, host, started = [], None, False
    for line in text.splitlines():
        if "memory breakdown" in line:
            if started:
                break
            started = True
            continue
        if not started:
            continue
        m = _FIT_HOST_RE.search(line)
        if m:
            host = {k: int(v) for k, v in m.groupdict().items()}
            break
        m = _FIT_DEVICE_RE.search(line)
        if m:
            d = m.groupdict()
            devices.append({"name": d.pop("name"), **{k: int(v) for k, v in d.items()}})
    if not devices and host is None:
        return None
    return {"devices": devices, "host": host or {"self": 0, "model": 0, "context": 0, "compute": 0}}


def _fit_suggestion(stdout, stderr):
    """Vorschlag aus einem Lauf ohne -ngl: GPU-Layer und (MoE) Zahl der Layer mit Experten im RAM."""
    m = re.search(r"-ngl\s+(\d+)", stdout or "")
    if not m:
        return None
    sug = {"ngl": int(m.group(1)), "n_cpu_moe": None, "vram_mb": None}
    moe_layers = set(re.findall(r"blk\\\.(\d+)\\\.", stdout or ""))
    if moe_layers:
        sug["n_cpu_moe"] = len(moe_layers)
    last = re.findall(r"(\d+) layers(?: \(\s*(\d+) overflowing\))?,\s+(-?\d+) MiB used", stderr or "")
    if last:
        sug["vram_mb"] = int(last[-1][2])
    return sug


def fit_check(p):
    """Passt das Modell mit diesen Einstellungen in VRAM und RAM? status: ok / warn / fail.
    p: build, model, ctx, cache_k, cache_v, flash_attn, batch, ubatch, ngl, n_cpu_moe, draft."""
    binary = fit_params_binary(p["build"])
    if not binary:
        return {"available": False,
                "reason": "llama-fit-params fehlt in diesem Build (liegt im Release-Archiv neben llama-server)"}
    mtl = metal_device()
    dev = mtl["name"] if mtl else None
    base = [binary, "-m", p["model"], "-c", str(p["ctx"]), "-ctk", p["cache_k"], "-ctv", p["cache_v"],
            "-fa", p["flash_attn"], "-b", str(p["batch"]), "-ub", str(p["ubatch"])]
    base += ["-dev", dev] if dev else ["-dev", "none"]
    args = base + ["-ngl", str(p["ngl"] if dev else 0)]
    if p["n_cpu_moe"]:
        args += ["--n-cpu-moe", str(p["n_cpu_moe"])]
    draft_mb = 0
    if p.get("draft") and os.path.isfile(p["draft"]):
        draft_mb = os.path.getsize(p["draft"]) // 1048576

    with _fit_lock:
        try:
            r = subprocess.run(args + ["-v"], capture_output=True, text=True, timeout=FIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            return {"available": True, "status": "unknown", "error": "Prognose dauerte zu lange"}
        except OSError as e:
            return {"available": False, "reason": f"llama-fit-params nicht startbar: {e}"}
        bd = _fit_breakdown(r.stderr)
        if bd is None:
            tail = (r.stderr or "").strip().splitlines()[-1:] or [""]
            return {"available": True, "status": "unknown", "error": "Keine Prognose: " + tail[0][-200:]}

        status, vram = "ok", None
        devs = bd["devices"]
        if devs:
            need = sum(d["self"] for d in devs) + draft_mb
            # Metal: "gesamt" = recommendedMaxWorkingSetSize (GPU-Anteil am Unified Memory). Frei meldet
            # der Trockenlauf praktisch immer "gesamt"; der laufende llama-server wird beim Start
            # ohnehin beendet – gerechnet wird also mit "gesamt".
            total = sum(d["total"] for d in devs)
            free = total
            vram = {"need_mb": need, "free_mb": free, "total_mb": total, "draft_mb": draft_mb,
                    "model_mb": sum(d["model"] for d in devs), "context_mb": sum(d["context"] for d in devs),
                    "compute_mb": sum(d["compute"] for d in devs)}
        notes = []
        if devs:
            if need > free:
                status = "fail"
                notes.append("Mehr als die GPU per Metal nutzen darf")
            elif free - need < FIT_MARGIN_MB:
                status = "warn"
                notes.append("Weniger als 1 GB Reserve bis zum Metal-Limit")
        ram_info = ram_usage()
        ram = None
        if ram_info.get("ram_free") is not None:
            # Unified Memory: GPU- und CPU-Anteil kommen aus demselben RAM -> beides zählt.
            # "Verfügbar" = gerade freier RAM + Speicher des laufenden llama-server (wird beim Start
            # beendet). Reicht das nicht, komprimiert macOS andere Apps bzw. lagert sie aus – das geht,
            # kann aber bremsen -> nur "knapp". "Passt nicht" erst, wenn der physische RAM nicht reicht.
            llama_mb = ram_info.get("ram_llama") or 0
            free_ram = ram_info["ram_free"] + llama_mb
            need_ram = bd["host"]["self"] + (vram["need_mb"] if vram else draft_mb)
            total_ram = ram_info.get("ram_total")
            ram = {"need_mb": need_ram, "free_mb": free_ram, "model_mb": bd["host"]["model"],
                   "total_mb": total_ram, "llama_mb": llama_mb}
            if total_ram and need_ram > total_ram - FIT_SYSTEM_RESERVE_MB:
                status = "fail"
                notes.append("Mehr als der Arbeitsspeicher abzüglich macOS-Reserve")
            elif need_ram > free_ram:
                if status == "ok":
                    status = "warn"
                notes.append("macOS muss andere Apps komprimieren oder auslagern – andere Apps schließen hilft")
            elif need_ram > free_ram * FIT_RAM_WARN and status == "ok":
                status = "warn"
                notes.append("Wenig freier Arbeitsspeicher übrig")
        res = {"available": True, "status": status, "gpu": bool(devs), "vram": vram, "ram": ram,
               "notes": notes, "suggestion": None}
        if vram and vram["need_mb"] + FIT_MARGIN_MB > vram["free_mb"]:
            # Nur wenn das Metal-Limit der GPU das Problem ist: Layer in den CPU-Teil zu schieben spart
            # bei Unified Memory keinen Gesamtspeicher, hilft also nicht gegen knappen RAM.
            # llama.cpp selbst verteilen lassen: ohne -ngl, Reserve inkl. Draft-Modell
            try:
                r2 = subprocess.run(base + ["--fit-target", str(FIT_MARGIN_MB + draft_mb), "-v"],
                                    capture_output=True, text=True, timeout=FIT_TIMEOUT)
                sug = _fit_suggestion(r2.stdout, r2.stderr)
                if sug and sug["vram_mb"] is not None:
                    # Gesamtbedarf bleibt bei Unified Memory gleich -> muss auch in den RAM passen
                    ram_ok = not (ram and ram["total_mb"]
                                  and ram["need_mb"] > ram["total_mb"] - FIT_SYSTEM_RESERVE_MB)
                    sug["fits"] = sug["vram_mb"] + draft_mb <= vram["free_mb"] and ram_ok
                res["suggestion"] = sug
            except (subprocess.TimeoutExpired, OSError):
                pass
        return res


def _sysctl_int(name):
    try:
        return int(subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=3).stdout)
    except Exception:
        return None


CPU_PHYSICAL = _sysctl_int("hw.physicalcpu") or os.cpu_count() or 4
CPU_LOGICAL = _sysctl_int("hw.logicalcpu") or os.cpu_count() or 4
# Performance-Kerne (M4: 4 P + 6 E). llama.cpp nimmt auf Apple Silicon standardmäßig nur die
# P-Kerne: E-Kerne sind deutlich langsamer und bremsen die synchron rechnenden Threads aus.
CPU_PERF = _sysctl_int("hw.perflevel0.physicalcpu") or CPU_PHYSICAL
CPU_EFF = _sysctl_int("hw.perflevel1.physicalcpu") or 0


def ram_usage():
    """System-RAM (belegt/gesamt in MiB) und RAM von llama-server, macOS über vm_stat/ps."""
    total = _sysctl_int("hw.memsize")
    res = {"ram_total": round(total / 1048576) if total else None, "ram_used": None,
           "ram_free": None, "ram_llama": None}
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3).stdout
        page = int(re.search(r"page size of (\d+)", out).group(1))
        pages = {k.strip(): int(v.strip().rstrip(".")) for k, v in re.findall(r"^([^:]+):\s+(\d+\.?)$", out, re.M)}
        # wie Aktivitätsanzeige: App-Speicher + gesperrt + komprimiert
        used = (pages.get("Anonymous pages", 0) - pages.get("Pages purgeable", 0)
                + pages.get("Pages wired down", 0) + pages.get("Pages occupied by compressor", 0))
        res["ram_used"] = round(used * page / 1048576)
        # verfügbar: frei + inaktiv + spekulativ + entfernbar (macOS gibt das bei Bedarf sofort her)
        avail = (pages.get("Pages free", 0) + pages.get("Pages inactive", 0)
                 + pages.get("Pages speculative", 0) + pages.get("Pages purgeable", 0))
        res["ram_free"] = round(avail * page / 1048576)
    except Exception:
        pass
    proc = server_process
    if proc is not None and proc.poll() is None:
        try:
            rss_kb = int(subprocess.run(["ps", "-o", "rss=", "-p", str(proc.pid)],
                                        capture_output=True, text=True, timeout=3).stdout)
            res["ram_llama"] = round(rss_kb / 1024)
        except Exception:
            pass
    return res



# Verzeichnisliste: Basis aus config.json (models_dir als String oder Liste),
# UI-Zugaben (/api/dirs/add) gelten nur für die laufende Sitzung
models_dirs = []
for _d in DEFAULT_MODELS:
    if Path(_d).exists():
        models_dirs.append(_d)
    else:
        print(f"⚠️  Modellverzeichnis nicht gefunden (übersprungen): {_d}")
if not models_dirs:
    models_dirs = [os.path.join(LAUNCHER_DIR, "models")]

# ── macOS-Sprachausgabe (say) – offline, ohne Zusatzinstallation ──
# Effekt-/Spaßstimmen von macOS ausblenden, nur normale Sprecher anbieten
_MAC_NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Wobble",
                "Fred", "Good News", "Jester", "Organ", "Superstar", "Trinoids", "Whisper",
                "Zarvox", "Junior", "Ralph", "Kathy", "Hysterical", "Deranged", "Pipe Organ"}
_mac_voices_cache = None


def mac_voices():
    """[{'id': 'mac:Anna (Enhanced)', 'name': 'Anna (Enhanced)', 'lang': 'DE'}, …] für de/en-Stimmen."""
    global _mac_voices_cache
    if _mac_voices_cache is not None:
        return _mac_voices_cache
    voices = []
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
        for line in out.splitlines():
            m = re.match(r"^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#", line)
            if not m:
                continue
            name, loc = m.group(1).strip(), m.group(2)
            if loc[:2] not in ("de", "en") or name.split(" (")[0] in _MAC_NOVELTY:
                continue
            if any(v["name"] == name for v in voices):     # macOS listet manche Stimmen doppelt
                continue
            voices.append({"id": "mac:" + name, "name": name, "lang": loc[:2].upper()})
    except Exception:
        pass
    # deutsche Stimmen zuerst, "Enhanced"/"Premium" vor den einfachen
    voices.sort(key=lambda v: (v["lang"] != "DE", "Enhanced" not in v["name"] and "Premium" not in v["name"],
                               v["name"].lower()))
    _mac_voices_cache = voices
    return voices


def mac_tts(text, voice_id):
    """Text -> WAV-Bytes über macOS 'say'. Fehler als ValueError mit deutscher Meldung."""
    import tempfile
    text = (text or "").strip()
    if not text:
        raise ValueError("Kein Text zum Vorlesen.")
    if len(text) > 2000:
        raise ValueError("Text zu lang (max. 2000 Zeichen pro Aufruf).")
    names = {v["id"]: v["name"] for v in mac_voices()}
    if voice_id not in names:
        raise ValueError("Unbekannte Stimme.")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "tts.wav")
        # Text über stdin, Stimme aus der geprüften Liste -> keine Shell, keine Argument-Injektion
        r = subprocess.run(["say", "-v", names[voice_id], "-o", out, "--file-format=WAVE",
                            "--data-format=LEI16@22050", "-f", "-"],
                           input=text.encode("utf-8"), capture_output=True, timeout=120)
        if r.returncode != 0 or not os.path.isfile(out):
            raise ValueError("macOS-Sprachausgabe fehlgeschlagen.")
        with open(out, "rb") as f:
            return f.read()


HTML_LAUNCHER = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<title>bagueDev Community Launcher for macOS ARM</title>
<link rel="icon" type="image/png" href="data:image/png;base64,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">

<style>
  :root {
    --bg:#0a0a0f;--surface:#111118;--border:#1e1e2e;
    --accent:#ff6b35;--accent2:#e040fb;--text:#e8e8f0;
    --muted:#555570;--green:#00e5a0;
    --mono: monospace;--sans: sans-serif;
  }
  *{margin:0;padding:0;box-sizing:border-box;}
  body{background:var(--bg);color:var(--text);font-family:var(--mono);
       min-height:100vh;display:flex;flex-direction:column;align-items:center;
       padding:40px 20px;}
  h1{font-family:var(--sans);font-size:1.6rem;font-weight:800;
     color:var(--accent);margin-bottom:4px;letter-spacing:-0.02em;}
  h1 span{color:var(--text);}
  .sub{font-size:0.7rem;color:var(--muted);margin-bottom:32px;letter-spacing:0.08em;text-transform:uppercase;}
  .card{background:var(--surface);border:1px solid var(--border);border-radius:10px;
        padding:24px;width:100%;max-width:640px;margin-bottom:16px;}
  .section-title{font-size:0.65rem;text-transform:uppercase;letter-spacing:0.12em;
                 color:var(--muted);margin-bottom:12px;}

  /* Verzeichnis-Manager */
  .dir-list{display:flex;flex-direction:column;gap:6px;margin-bottom:10px;}
  .dir-item{display:flex;align-items:center;gap:8px;padding:7px 10px;
            border-radius:5px;border:1px solid var(--border);background:var(--bg);}
  .dir-path{font-size:0.72rem;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted);}
  .dir-remove{background:transparent;border:none;color:var(--muted);cursor:pointer;
              font-size:0.9rem;padding:0 4px;height:auto;min-width:0;
              transition:color .15s;}
  .dir-remove:hover{color:var(--accent);}
  .dir-add-row{display:flex;gap:6px;}
  .dir-input{flex:1;background:var(--bg);border:1px solid var(--border);border-radius:4px;
             color:var(--text);font-family:var(--mono);font-size:0.75rem;
             padding:7px 10px;outline:none;transition:border-color .2s;}
  .dir-input:focus{border-color:var(--accent);}
  .dir-input::placeholder{color:var(--muted);}
  .btn-add{background:var(--accent);color:#000;border:none;border-radius:4px;
           padding:7px 14px;font-family:var(--sans);font-weight:700;font-size:0.75rem;
           cursor:pointer;white-space:nowrap;height:auto;letter-spacing:.03em;}
  .btn-add:hover{opacity:.85;}
  .btn-browse{background:transparent;color:var(--text);border:1px solid var(--border);border-radius:4px;
              padding:7px 12px;font-family:var(--sans);font-weight:600;font-size:0.75rem;
              cursor:pointer;white-space:nowrap;height:auto;}
  .btn-browse:hover{border-color:var(--accent);color:var(--accent);}
  .browse-overlay{display:none;position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.65);
                  align-items:center;justify-content:center;padding:16px;}
  .browse-overlay.open{display:flex;}
  .browse-modal{background:var(--surface);border:1px solid var(--border);border-radius:8px;
                width:min(560px,100%);max-height:80vh;display:flex;flex-direction:column;overflow:hidden;}
  .browse-head{padding:12px 14px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:8px;}
  .browse-title{font-size:0.8rem;font-weight:700;flex:1;}
  .browse-close{background:transparent;border:none;color:var(--muted);cursor:pointer;font-size:1rem;padding:0 4px;height:auto;min-width:0;}
  .browse-close:hover{color:var(--accent);}
  .browse-roots{display:flex;gap:6px;flex-wrap:wrap;padding:8px 14px 0;}
  .browse-root{background:var(--bg);border:1px solid var(--border);border-radius:4px;color:var(--muted);
               font-size:0.68rem;padding:3px 8px;cursor:pointer;height:auto;}
  .browse-root:hover{border-color:var(--accent);color:var(--accent);}
  .browse-path{padding:8px 14px 2px;font-family:var(--mono);font-size:0.72rem;color:var(--text);word-break:break-all;}
  .browse-info{padding:0 14px 8px;font-size:0.65rem;color:var(--muted);}
  .browse-list{overflow-y:auto;border-top:1px solid var(--border);flex:1;min-height:120px;}
  .browse-item{display:flex;align-items:center;gap:8px;width:100%;text-align:left;background:transparent;
               border:none;border-bottom:1px solid var(--border);color:var(--text);font-size:0.75rem;
               padding:8px 14px;cursor:pointer;height:auto;border-radius:0;}
  .browse-item:hover{background:var(--bg);}
  .browse-item .cnt{margin-left:auto;font-size:0.65rem;color:var(--green);}
  .browse-item.file{color:var(--accent2);}
  .browse-item.file .cnt{color:var(--muted);}
  .browse-empty{padding:14px;font-size:0.72rem;color:var(--muted);}
  .browse-foot{padding:10px 14px;border-top:1px solid var(--border);display:flex;justify-content:flex-end;gap:8px;}

  .egpu-panel{display:flex;align-items:center;gap:10px;padding:10px 14px;background:var(--bg);
              border:1px solid var(--border);border-radius:7px;}
  .egpu-label{font-size:0.75rem;flex:1;color:var(--muted);}
  .egpu-label.running{color:var(--green);}
  .egpu-label.warn{color:var(--accent);}
  .fit-box{font-size:0.72rem;line-height:1.55;padding:10px 12px;border:1px solid var(--border);
           border-radius:6px;background:var(--bg);color:var(--text);}
  .fit-box .muted{color:var(--muted);}
  .fit-status{font-weight:700;margin-bottom:4px;}
  .fit-status.ok{color:var(--green);} .fit-status.warn{color:#f2b33d;} .fit-status.fail{color:#ff5c5c;}
  .fit-bar{height:6px;border-radius:3px;background:var(--border);overflow:hidden;margin:4px 0 2px;}
  .fit-bar div{height:100%;border-radius:3px;background:var(--green);}
  .fit-bar.warn div{background:#f2b33d;} .fit-bar.fail div{background:#ff5c5c;}
  .fit-sug{margin-top:6px;padding-top:6px;border-top:1px solid var(--border);}
  .fit-sug button{margin-left:8px;padding:3px 10px;font-size:0.7rem;border-radius:5px;cursor:pointer;
                  background:var(--accent);color:#000;border:none;font-family:var(--mono);}
  .gguf-hint{font-size:0.65rem;color:var(--muted);margin-top:4px;}
  .egpu-gpu{font-size:0.65rem;color:var(--muted);margin-top:8px;}
  .egpu-gpu.ok{color:var(--green);}
  .egpu-warn{font-size:0.68rem;color:var(--accent);margin-top:8px;display:none;}
  .model-list{display:flex;flex-direction:column;gap:6px;max-height:260px;overflow-y:auto;
              scrollbar-width:thin;scrollbar-color:var(--border) transparent;}
  .model-item{display:flex;align-items:center;gap:10px;padding:10px 12px;
              border-radius:6px;border:1px solid var(--border);cursor:pointer;
              transition:border-color .15s,background .15s;}
  .model-item:hover{background:var(--border);}
  .model-item.selected{border-color:var(--accent);background:rgba(255,107,53,.08);}
  .model-name{font-size:0.8rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .model-dir{font-size:0.6rem;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .model-size{font-size:0.65rem;color:var(--muted);flex-shrink:0;}

  .options{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;margin-top:12px;}
  .options>*{min-width:0;}
  .opt-group{display:flex;flex-direction:column;gap:4px;}
  .opt-label{font-size:0.65rem;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;}
  .opt-input{background:var(--bg);border:1px solid var(--border);border-radius:4px;
             color:var(--text);font-family:var(--mono);font-size:0.8rem;
             padding:7px 10px;outline:none;transition:border-color .2s;width:100%;}
  .opt-input:focus{border-color:var(--accent);}
  .btn-row{display:flex;gap:8px;margin-top:16px;}
  button{border:none;border-radius:7px;padding:10px 20px;font-family:var(--sans);
         font-weight:700;font-size:0.8rem;cursor:pointer;
         transition:opacity .2s,transform .1s;letter-spacing:.03em;}
  button:active{transform:scale(.97);}
  button:disabled{opacity:.3;cursor:not-allowed;}
  .btn-start{background:var(--green);color:#000;flex:1;}
  .btn-stop{background:var(--accent);color:#000;}
  .btn-chat{background:var(--accent2);color:#000;}
  .btn-llama{background:#60a5fa;color:#000;}
  .btn-reload{background:transparent;color:var(--muted);border:1px solid var(--border);
              font-family:var(--mono);font-weight:400;font-size:0.75rem;}
  .status-bar{display:flex;align-items:center;gap:10px;padding:12px 16px;
              background:var(--bg);border:1px solid var(--border);border-radius:7px;
              margin-top:4px;}
  .dot{width:8px;height:8px;border-radius:50%;background:var(--muted);flex-shrink:0;transition:background .3s;}
  .dot.running{background:var(--green);box-shadow:0 0 8px var(--green);}
  .dot.error{background:var(--accent);box-shadow:0 0 8px var(--accent);}
  .status-txt{font-size:0.75rem;color:var(--muted);flex:1;}
  .status-txt.running{color:var(--green);}
  .status-txt.error{color:var(--accent);}
  .log{background:var(--bg);border:1px solid var(--border);border-radius:6px;
       padding:12px;font-size:0.7rem;line-height:1.7;color:var(--muted);
       max-height:160px;overflow-y:auto;white-space:pre-wrap;word-break:break-all;
       scrollbar-width:thin;scrollbar-color:var(--border) transparent;margin-top:8px;}
  .cmd-preview{font-size:0.68rem;color:var(--muted);background:var(--bg);
               border:1px solid var(--border);border-radius:6px;padding:10px 12px;
               margin-top:10px;white-space:pre-wrap;word-break:break-all;line-height:1.6;}
  .cmd-preview span{color:var(--accent2);}
  .no-models{text-align:center;padding:20px;color:var(--muted);font-size:0.8rem;}
  .dev-notes-bar{display:flex;align-items:center;justify-content:center;gap:8px;padding:16px 0 4px;font-size:0.7rem;color:var(--muted);}
  .dev-notes-bar a{display:inline-flex;align-items:center;gap:5px;color:var(--muted);text-decoration:none;transition:color .15s;}
  .dev-notes-bar a:hover{color:var(--accent2);}
  .dev-sep{color:var(--border);}
  .btn-about{background:transparent;color:var(--muted);border:1px solid var(--border);border-radius:6px;padding:4px 10px;font-family:var(--mono);font-size:.72rem;cursor:pointer;transition:color .2s,border-color .2s;flex-shrink:0;height:30px;}
  .btn-about:hover{color:var(--text);border-color:var(--muted);}
  .overlay{display:none;position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.6);backdrop-filter:blur(2px);align-items:center;justify-content:center;}
  .overlay.show{display:flex;}
  .modal{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:28px 32px;max-width:420px;width:90%;max-height:80vh;overflow-y:auto;position:relative;animation:fadeUp .2s ease;}
  .modal-close{position:absolute;top:12px;right:16px;background:none;border:none;color:var(--muted);font-size:1.2rem;cursor:pointer;padding:4px;line-height:1;}
  .modal-close:hover{color:var(--text);}
  .modal-title{font-family:var(--sans);font-weight:800;font-size:1.1rem;color:var(--accent);margin-bottom:4px;}
  .modal-sub{font-size:.65rem;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;margin-bottom:16px;}
  .modal-section{font-size:.6rem;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-top:16px;margin-bottom:8px;}
  .modal-links{display:flex;gap:16px;margin-bottom:12px;}
  .modal-links a{color:var(--muted);text-decoration:none;font-size:.75rem;display:inline-flex;align-items:center;gap:5px;transition:color .15s;}
  .modal-links a:hover{color:var(--accent2);}
  .modal-grid{display:grid;grid-template-columns:auto 1fr;gap:4px 16px;font-size:.72rem;line-height:1.8;}
  .modal-grid .cat{color:var(--muted);white-space:nowrap;}
  .modal-grid .val{color:var(--text);}

  /* Aufklappbare Abschnitte */
  details.sec{padding:0;margin-bottom:10px;}
  details.sec>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;
                      padding:15px 22px;user-select:none;border-radius:10px;}
  details.sec>summary::-webkit-details-marker{display:none;}
  details.sec>summary::before{content:'▸';color:var(--muted);font-size:.75rem;transition:transform .15s;}
  details.sec[open]>summary::before{transform:rotate(90deg);}
  details.sec>summary:hover{background:rgba(255,255,255,.02);}
  details.sec>summary:hover .section-title{color:var(--text);}
  details.sec>summary .section-title{margin:0;flex-shrink:0;}
  .sec-sum{flex:1;min-width:0;text-align:right;font-size:.7rem;color:var(--text);opacity:.7;
           overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  details.sec[open] .sec-sum{opacity:.4;}
  .sec-body{padding:2px 22px 20px;}
  .sec-body>.options{margin-top:0;}

  /* Aktionsleiste unten */
  .action-bar{position:sticky;bottom:12px;z-index:50;width:100%;max-width:640px;margin-top:6px;
              background:var(--surface);border:1px solid var(--border);border-radius:10px;
              padding:12px 16px;box-shadow:0 10px 30px rgba(0,0,0,.7);}
  .action-top{display:flex;align-items:center;gap:10px;min-width:0;}
  .action-top .status-txt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;}
  .action-bar .btn-row{margin-top:10px;}
  .fit-pill{font-size:.68rem;padding:3px 10px;border-radius:999px;border:1px solid var(--border);
            background:var(--bg);color:var(--muted);cursor:pointer;white-space:nowrap;flex-shrink:0;}
  .fit-pill.ok{color:var(--green);border-color:rgba(0,229,160,.35);}
  .fit-pill.warn{color:#f2b33d;border-color:rgba(242,179,61,.4);}
  .fit-pill.fail{color:#ff5c5c;border-color:rgba(255,92,92,.4);}
</style>
</head>
<body>
<div style="display:flex;align-items:flex-start;gap:16px;width:100%;max-width:640px;">
  <div style="flex:1;">
    <h1>bagueDev Community Launcher</h1>
    <div class="sub">llama.cpp · Metal · Apple Silicon · macOS ARM Edition</div>
  </div>
  <button class="btn-about" onclick="showAbout()" title="About">ℹ</button>
</div>

<!-- GPU (Metal) -->
<details class="card sec" data-key="gpu">
  <summary><span class="section-title">GPU · Apple Silicon</span><span class="sec-sum" id="sumGpu">Prüfe …</span></summary>
  <div class="sec-body">
  <div class="egpu-panel">
    <div class="dot" id="egpuDot"></div>
    <div class="egpu-label" id="egpuLabel">Prüfe...</div>
  </div>
  <div class="egpu-gpu" id="egpuGpu">GPU wird gesucht...</div>
  <div class="egpu-warn" id="egpuWarn">⚠ Keine Leistungswerte (Watt, Thermal) – einmalig <code>./setup_sensors.sh</code>
    ausführen, damit <code>powermetrics</code> ohne Passwort läuft.</div>
  </div>
</details>

<!-- MODELL-VERZEICHNISSE -->
<details class="card sec" data-key="dirs">
  <summary><span class="section-title">Modell-Verzeichnisse</span><span class="sec-sum" id="sumDirs"></span></summary>
  <div class="sec-body">
  <div class="dir-list" id="dirList"></div>
  <div class="dir-add-row">
    <input class="dir-input" id="dirInput" placeholder="/Pfad/zu/gguf/Ordner" />
    <button class="btn-browse" onclick="openBrowse(document.getElementById('dirInput').value.trim())">&#128193; Durchsuchen</button>
    <button class="btn-add" onclick="addDir()">+ Hinzufügen</button>
  </div>
  </div>
</details>

<!-- ORDNER-BROWSER (Overlay) -->
<div class="browse-overlay" id="browseOverlay" onclick="if(event.target===this)closeBrowse()">
  <div class="browse-modal">
    <div class="browse-head">
      <div class="browse-title" id="browseTitle">Ordner auswählen</div>
      <button class="browse-close" onclick="closeBrowse()" title="Schließen">&#10005;</button>
    </div>
    <div class="browse-roots" id="browseRoots"></div>
    <div class="browse-path" id="browsePath"></div>
    <div class="browse-info" id="browseInfo"></div>
    <div class="browse-list" id="browseList"></div>
    <div class="browse-foot">
      <button class="btn-browse" onclick="closeBrowse()">Abbrechen</button>
      <button class="btn-add" id="browseSelectDir" onclick="selectBrowse()">Diesen Ordner übernehmen</button>
    </div>
  </div>
</div>

<!-- MODELL -->
<details class="card sec" data-key="model" open>
  <summary><span class="section-title">Modell</span><span class="sec-sum" id="sumModel">kein Modell gewählt</span></summary>
  <div class="sec-body">
  <div class="model-list" id="modelList">
    <div class="no-models">Lade Modelle...</div>
  </div>
  </div>
</details>

<details class="card sec" data-key="basis" open>
  <summary><span class="section-title">Basis</span><span class="sec-sum" id="sumBasis"></span></summary>
  <div class="sec-body">
  <div class="options">
    <div class="opt-group">
      <div class="opt-label">Kontext</div>
      <input class="opt-input" id="ctxSize" value="4096" type="number" step="512">
    </div>
    <div class="opt-group">
      <div class="opt-label">llama.cpp Build</div>
      <select class="opt-input" id="buildSel" style="cursor:pointer;"></select>
    </div>
    <div class="opt-group">
      <div class="opt-label">GPU Layers</div>
      <input class="opt-input" id="ngl" value="99" type="number">
    </div>
    <div class="opt-group">
      <div class="opt-label">Cache K</div>
      <select class="opt-input" id="cacheTypeK" style="cursor:pointer;">
        <option value="q4_0">q4_0</option>
        <option value="q5_0">q5_0</option>
        <option value="q8_0">q8_0</option>
        <option value="f16">f16</option>
      </select>
    </div>
    <div class="opt-group">
      <div class="opt-label">Cache V</div>
      <select class="opt-input" id="cacheTypeV" style="cursor:pointer;">
        <option value="q4_0" selected>q4_0</option>
        <option value="q5_0">q5_0</option>
        <option value="q8_0">q8_0</option>
        <option value="f16">f16</option>
      </select>
    </div>
    <div class="opt-group">
      <div class="opt-label" title="Standard auto: Auf Metal ist Flash Attention schnell und spart Speicher. Bei aus setzt der Launcher einen quantisierten Cache V auf f16.">Flash Attn</div>
      <select class="opt-input" id="flashAttn" style="cursor:pointer;">
        <option value="auto" selected>auto</option>
        <option value="on">an</option>
        <option value="off">aus</option>
      </select>
    </div>
    <div class="opt-group">
      <div class="opt-label">Max Tokens</div>
      <input class="opt-input" id="maxTokens" value="2048" type="number" step="512">
    </div>
    <div class="opt-group">
      <div class="opt-label">Reasoning</div>
      <select class="opt-input" id="reasoning" style="cursor:pointer;">
        <option value="deepseek" selected>deepseek</option>
        <option value="auto">auto</option>
        <option value="deepseek-legacy">deepseek-legacy</option>
        <option value="none">none</option>
      </select>
    </div>
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;grid-column:1/-1;flex-wrap:wrap;">
      <input type="radio" name="chatTemplate" id="ctDefault" value="" checked style="width:16px;height:16px;cursor:pointer;">
      <span style="font-size:0.7rem;color:var(--muted);">Default</span>
      <input type="radio" name="chatTemplate" id="ctQwen" value="qwen" style="width:16px;height:16px;cursor:pointer;margin-left:4px;">
      <span style="font-size:0.7rem;color:var(--muted);">Qwen CLI FIX</span>
      <input type="radio" name="chatTemplate" id="ctGemma" value="gemma" style="width:16px;height:16px;cursor:pointer;margin-left:4px;">
      <span style="font-size:0.7rem;color:var(--muted);">Gemma CLI FIX</span>
      <input type="radio" name="chatTemplate" id="ctGptoss" value="gptoss" style="width:16px;height:16px;cursor:pointer;margin-left:4px;">
      <span style="font-size:0.7rem;color:var(--muted);">GPT-OSS FIX</span>
      <div class="gguf-hint" id="ctHint" style="flex-basis:100%;margin-top:0;"></div>
    </div>
  </div>
  </div>
</details>

<details class="card sec" data-key="adv">
  <summary><span class="section-title">Erweitert</span><span class="sec-sum" id="sumAdv"></span></summary>
  <div class="sec-body">
  <div class="options">
    <div class="opt-group">
      <div class="opt-label">Port</div>
      <input class="opt-input" id="port" value="8080" type="number">
    </div>
    <div class="opt-group">
      <div class="opt-label" title="Textgenerierung auf der CPU – Standard: Performance-Kerne (E-Kerne bremsen). Bei vollem Metal-Offload kaum relevant.">Threads</div>
      <input class="opt-input" id="threads" value="__THREADS__" type="number">
    </div>
    <div class="opt-group">
      <div class="opt-label" title="Prompt-Verarbeitung auf der CPU – Standard: Performance-Kerne">Threads Batch</div>
      <input class="opt-input" id="threadsBatch" value="__THREADS_BATCH__" type="number">
    </div>
    <div class="opt-group">
      <div class="opt-label">Batch</div>
      <input class="opt-input" id="batchSize" value="512" type="number" step="32">
    </div>
    <div class="opt-group">
      <div class="opt-label" title="Standard 512: schnelle Prompt-Verarbeitung auf Metal. Kleiner nur, wenn der Speicher knapp wird.">U-Batch</div>
      <input class="opt-input" id="ubatchSize" value="512" type="number" step="8">
    </div>
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;">
      <input type="checkbox" id="mcpProxy" style="width:16px;height:16px;cursor:pointer;">
      <span style="font-size:0.7rem;color:var(--muted);">MCP Proxy</span>
    </div>
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;">
      <input type="checkbox" id="useJinja" checked style="width:16px;height:16px;cursor:pointer;">
      <span style="font-size:0.7rem;color:var(--muted);">Jinja</span>
    </div>
  </div>
  </div>
</details>

<details class="card sec" data-key="spec">
  <summary><span class="section-title">Speculative · MoE · Router</span><span class="sec-sum" id="sumSpec"></span></summary>
  <div class="sec-body">
  <div class="options">
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;flex-wrap:wrap;">
      <div class="opt-label" style="margin:0;">Speculative Decoding</div>
      <select class="opt-input" id="specType" style="width:210px;padding:4px 6px;">
        <option value="none">Aus (kein Spec)</option>
        <option value="draft-mtp">MTP (draft-mtp)</option>
        <option value="draft-simple">Draft-Modell (draft-simple)</option>
        <option value="ngram-simple">N-Gram (ngram-simple)</option>
        <option value="ngram-mod">N-Gram-Mod (ngram-mod)</option>
      </select>
      <input class="opt-input" id="specDraftNMax" value="4" type="number" min="1" max="16" style="width:50px;padding:4px 6px;" title="Anzahl Draft-Tokens">
    </div>
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;flex-wrap:wrap;">
      <input type="checkbox" id="cpuMoe" style="width:16px;height:16px;cursor:pointer;">
      <span style="font-size:0.7rem;color:var(--muted);" title="Experten-Gewichte von N Layern auf der CPU rechnen. Bei Unified Memory nur nötig, wenn das Metal-Limit der GPU überschritten wird – sonst langsamer.">CPU-MoE</span>
      <input class="opt-input" id="nCpuMoe" value="15" type="number" min="0" max="128" style="width:50px;padding:4px 6px;">
    </div>
    <div class="opt-group" style="flex-direction:row;align-items:center;gap:8px;padding-top:14px;grid-column:1/-1;flex-wrap:wrap;">
      <input type="checkbox" id="routerMode" style="width:16px;height:16px;cursor:pointer;">
      <span style="font-size:0.7rem;color:var(--muted);">Router-Modus</span>
      <input class="opt-input" id="modelsMax" value="1" type="number" min="0" max="10" style="width:50px;padding:4px 6px;" title="Max. gleichzeitig geladene Modelle (0=unbegrenzt)">
      <span style="font-size:0.7rem;color:var(--muted);">Models Max</span>
    </div>
    <div class="opt-group" style="grid-column:1/-1;" id="routerPresetGroup">
      <div class="opt-label">Models-Preset (INI, optional)</div>
      <input class="opt-input" id="modelsPreset" placeholder="/pfad/zur/modelfile.ini – leer = auto-generiert">
    </div>
    <div class="opt-group" style="grid-column:1/-1;">
      <div class="opt-label">Draft Model (optional)</div>
      <select class="opt-input" id="modelDraftSelect" style="width:100%;padding:4px 6px;margin-bottom:4px;">
        <option value="">— kein MTP-Head —</option>
      </select>
      <div style="display:flex;gap:6px;">
        <input class="opt-input" id="modelDraft" placeholder="oder eigener Pfad..." style="flex:1;">
        <button class="btn-browse" type="button" onclick="openDraftBrowse()">&#128193; Durchsuchen</button>
        <button class="btn-browse" type="button" onclick="setDraft('')" title="Draft-Modell entfernen">&#10005;</button>
      </div>
      <div style="font-size:0.65rem;color:var(--muted);margin-top:4px;">MTP-Head (mtp-*.gguf) für draft-mtp · kleines LLM für draft · leer für ngram</div>
    </div>
  </div>
  </div>
</details>

<details class="card sec" data-key="sampling">
  <summary><span class="section-title">Sampling</span><span class="sec-sum" id="sumSampling"></span></summary>
  <div class="sec-body">
  <div class="options">
    <div class="opt-group" style="grid-column:1/-1;margin-top:8px;">
      <select class="opt-input" id="samplingPreset" style="cursor:pointer;">
        <option value="default" id="samplingDefaultOpt">Default (llama.cpp-Standard)</option>
        <option value="chat">Chat/Agent</option>
        <option value="creative">Creative</option>
        <option value="code">Code/Precise</option>
        <option value="custom">Custom</option>
      </select>
      <div class="gguf-hint" id="samplingHint"></div>
    </div>
    <div id="samplingCustom" style="display:none;grid-column:1/-1;">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px;">
        <div class="opt-group">
          <div class="opt-label">Temperature</div>
          <input class="opt-input" id="samplingTemp" value="0.80" type="number" step="0.05" min="0" max="2">
        </div>
        <div class="opt-group">
          <div class="opt-label">Repeat Penalty</div>
          <input class="opt-input" id="samplingRepeat" value="1.00" type="number" step="0.05" min="0" max="2">
        </div>
        <div class="opt-group">
          <div class="opt-label">Top-K</div>
          <input class="opt-input" id="samplingTopK" value="40" type="number" step="1" min="0" max="200">
        </div>
        <div class="opt-group">
          <div class="opt-label">Top-P</div>
          <input class="opt-input" id="samplingTopP" value="0.95" type="number" step="0.05" min="0" max="1">
        </div>
      </div>
      <div class="opt-group" style="margin-top:8px;">
        <div class="opt-label">Extra Flags</div>
        <input class="opt-input" id="samplingExtra" placeholder="--mirostat 0 --seed -1 --presence-penalty 0.1 …">
      </div>
    </div>
  
  </div>
  </div>
</details>

<details class="card sec" data-key="fit" id="secFit" open>
  <summary><span class="section-title" title="Trockenlauf mit llama-fit-params aus dem gewählten Build: rechnet mit llama.cpp selbst, ohne das Modell zu laden">Speicher-Prognose</span><span class="sec-sum" id="sumFit">–</span></summary>
  <div class="sec-body">
  <div class="fit-box" id="fitBox"><span class="muted">Modell wählen …</span></div>
  </div>
</details>

<details class="card sec" data-key="cmd">
  <summary><span class="section-title">Befehl</span><span class="sec-sum">llama-server-Aufruf ansehen</span></summary>
  <div class="sec-body">
  <div class="cmd-preview" id="cmdPreview" style="margin-top:0;">← Modell wählen</div>
  </div>
</details>

<details class="card sec" data-key="log" id="secLog">
  <summary><span class="section-title">Log</span><span class="sec-sum" id="sumLog">Bereit.</span></summary>
  <div class="sec-body">
  <div class="log" id="log" style="margin-top:0;max-height:260px;">Bereit.</div>
  </div>
</details>

<!-- AKTIONSLEISTE (bleibt unten sichtbar) -->
<div class="action-bar">
  <div class="action-top">
    <div class="dot" id="dot"></div>
    <div class="status-txt" id="statusTxt">Server gestoppt</div>
    <span class="fit-pill" id="fitPill" onclick="showFit()" title="Speicher-Prognose anzeigen">Prognose –</span>
  </div>
  <div class="btn-row">
    <button class="btn-start" id="btnStart" onclick="startServer()" disabled>▶ Starten</button>
    <button class="btn-stop"  id="btnStop"  onclick="stopServer()"  disabled>■ Stoppen</button>
    <button class="btn-chat"  id="btnChat"  onclick="openChat()"    disabled>Chat →</button>
    <button class="btn-llama"  id="btnLlama" onclick="openLlama()"  disabled>🦙 Llama</button>
    <button class="btn-reload" onclick="loadModels()" title="Modelle neu laden">⟳</button>
  </div>
</div>

<div class="dev-notes-bar">
  <a href="https://github.com/bagueDev" target="_blank" rel="noopener">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z"/></svg>
    bagueDev
  </a>
  <span class="dev-sep">·</span>
  <a href="https://youtube.com/@bagueDev" target="_blank" rel="noopener">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 00-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 00.502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 002.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 002.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
    @bagueDev
  </a>
</div>

<script>
let selectedModel = null;
let models_dirs = [];
let pollInterval = null;
let modelCount = 0;

// ── Aufklappbare Abschnitte: Zustand merken, Zusammenfassung im Kopf ──
document.querySelectorAll('details.sec[data-key]').forEach(d => {
  const saved = localStorage.getItem('sec:' + d.dataset.key);
  if (saved !== null) d.open = saved === '1';
  d.addEventListener('toggle', () => localStorage.setItem('sec:' + d.dataset.key, d.open ? '1' : '0'));
});
function setSum(id, text) { const el = document.getElementById(id); if (el) { el.textContent = text; el.title = text; } }
function updateSummaries() {
  const v = id => document.getElementById(id).value;
  const c = id => document.getElementById(id).checked;
  const opt = id => { const o = document.getElementById(id).selectedOptions[0]; return o ? o.textContent : ''; };
  const ctx = parseInt(v('ctxSize')) || 0;
  const ctxTxt = ctx >= 1024 ? Math.round(ctx / 1024) + 'k' : String(ctx);
  setSum('sumModel', c('routerMode') ? 'Router-Modus (alle Modelle)'
    : selectedModel ? selectedModel.name + ' · ' + selectedModel.size
    : (modelCount ? modelCount + ' Modelle – keins gewählt' : 'kein Modell gewählt'));
  const ct = document.querySelector('input[name="chatTemplate"]:checked');
  setSum('sumBasis', ctxTxt + ' Kontext · Cache ' + v('cacheTypeK') + '/' + v('cacheTypeV') +
    ' · FA ' + v('flashAttn') + (ct && ct.value ? ' · ' + CT_LABELS[ct.value] : '') +
    (opt('buildSel') ? ' · ' + opt('buildSel') : ''));
  setSum('sumAdv', v('threads') + '/' + v('threadsBatch') + ' Threads · Batch ' + v('batchSize') + '/' +
    v('ubatchSize') + ' · Port ' + v('port') + (c('mcpProxy') ? ' · MCP' : ''));
  const spec = [];
  if (v('specType') !== 'none') spec.push(v('specType') + ' (' + v('specDraftNMax') + ')');
  if (c('cpuMoe')) spec.push('CPU-MoE ' + v('nCpuMoe'));
  if (c('routerMode')) spec.push('Router');
  setSum('sumSpec', spec.length ? spec.join(' · ') : 'aus');
  setSum('sumSampling', opt('samplingPreset'));
}
document.addEventListener('input', updateSummaries);
document.addEventListener('change', updateSummaries);
function setFitPill(status, text) {
  const p = document.getElementById('fitPill');
  p.className = 'fit-pill' + (status ? ' ' + status : '');
  p.textContent = text;
  setSum('sumFit', text);
}
function showFit() {
  const d = document.getElementById('secFit');
  d.open = true;
  d.scrollIntoView({behavior: 'smooth', block: 'center'});
}

// ── Verzeichnis-Manager ──────────────────────────────────────
function renderDirs(dirs) {
  setSum('sumDirs', dirs.length + (dirs.length === 1 ? ' Ordner' : ' Ordner') + (modelCount ? ' · ' + modelCount + ' Modelle' : ''));
  const list = document.getElementById('dirList');
  list.innerHTML = '';
  dirs.forEach(d => {
    const el = document.createElement('div');
    el.className = 'dir-item';
    const pathEl = document.createElement('div');
    pathEl.className = 'dir-path';
    pathEl.textContent = d;
    const rm = document.createElement('button');
    rm.className = 'dir-remove';
    rm.title = 'Entfernen';
    rm.innerHTML = '&#10005;';
    rm.addEventListener('click', () => removeDir(d));
    el.appendChild(pathEl);
    el.appendChild(rm);
    list.appendChild(el);
  });
}

async function loadDirs() {
  const r = await fetch('/api/dirs');
  const dirs = await r.json();
  models_dirs = dirs;
  renderDirs(dirs);
}

async function addDir() {
  const input = document.getElementById('dirInput');
  const path = input.value.trim();
  if (!path) return;
  const r = await fetch('/api/dirs/add', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({path})
  });
  const d = await r.json();
  if (d.ok) {
    input.value = '';
    renderDirs(d.dirs);
    loadModels();
    loadMtpModels();
  } else {
    addLog('Fehler: ' + d.error);
  }
}

async function removeDir(path) {
  const r = await fetch('/api/dirs/remove', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({path})
  });
  const d = await r.json();
  renderDirs(d.dirs);
  loadModels();
  loadMtpModels();
}

// ── Ordner-Browser (Overlay) ─────────────────────────────────
let browsePath = '';

let browseMode = 'dir';  // 'dir' = Modellordner wählen, 'draft' = Draft-/MTP-Datei wählen

function openBrowse(startPath, mode) {
  browseMode = mode || 'dir';
  document.getElementById('browseTitle').textContent =
    browseMode === 'draft' ? 'Draft-Modell / MTP-Kopf wählen (.gguf anklicken)' : 'Ordner auswählen';
  document.getElementById('browseSelectDir').style.display = browseMode === 'draft' ? 'none' : '';
  document.getElementById('browseOverlay').classList.add('open');
  loadBrowse(startPath || '');
}

function openDraftBrowse() {
  const cur = document.getElementById('modelDraft').value.trim();
  const start = cur ? cur.replace(/\/[^\/]*$/, '') : (selectedModel ? selectedModel.dir : '');
  openBrowse(start, 'draft');
}

let draftAuto = false;  // true, wenn der Draft automatisch zum Modell gesetzt wurde
function setDraft(path, auto) {
  draftAuto = !!auto;
  document.getElementById('modelDraft').value = path;
  const sel = document.getElementById('modelDraftSelect');
  if (path && ![...sel.options].some(o => o.value === path)) {
    const opt = document.createElement('option');
    opt.value = path;
    opt.textContent = path.split('/').pop();
    sel.appendChild(opt);
  }
  sel.value = path;
  const spec = document.getElementById('specType');
  if (!path) { if (spec.value === 'draft-mtp' || spec.value === 'draft-simple') spec.value = 'none'; }
  else if (path.split('/').pop().toLowerCase().startsWith('mtp-')) spec.value = 'draft-mtp';
  else if (spec.value === 'none' || spec.value === 'draft-mtp') spec.value = 'draft-simple';
  updatePreview();
}

function closeBrowse() {
  document.getElementById('browseOverlay').classList.remove('open');
}

function selectBrowse() {
  if (!browsePath) return;
  document.getElementById('dirInput').value = browsePath;
  closeBrowse();
  addDir();
}

function _browseBtn(cls, label, path, count) {
  const b = document.createElement('button');
  b.className = cls;
  b.textContent = label;
  if (count) {
    const c = document.createElement('span');
    c.className = 'cnt';
    c.textContent = count + ' GGUF';
    b.appendChild(c);
  }
  b.addEventListener('click', () => loadBrowse(path));
  return b;
}

async function loadBrowse(path) {
  const list = document.getElementById('browseList');
  list.innerHTML = '<div class="browse-empty">Lade...</div>';
  try {
    const r = await fetch('/api/browse?path=' + encodeURIComponent(path) + (browseMode === 'draft' ? '&files=1' : ''));
    const d = await r.json();
    if (!d.ok) { list.innerHTML = ''; const e = document.createElement('div'); e.className = 'browse-empty'; e.textContent = d.error || 'Fehler'; list.appendChild(e); return; }
    browsePath = d.path;
    document.getElementById('browsePath').textContent = d.path;
    document.getElementById('browseInfo').textContent = d.gguf_here + ' GGUF-Datei(en) in diesem Ordner'
      + (browseMode === 'draft' ? ' – Datei anklicken zum Übernehmen' : '');
    const roots = document.getElementById('browseRoots');
    roots.innerHTML = '';
    d.roots.forEach(rp => roots.appendChild(_browseBtn('browse-root', rp, rp, 0)));
    list.innerHTML = '';
    if (d.parent) list.appendChild(_browseBtn('browse-item', '\u2B06  .. (nach oben)', d.parent, 0));
    d.dirs.forEach(x => list.appendChild(_browseBtn('browse-item', '\uD83D\uDCC1  ' + x.name, d.path.replace(/\/$/, '') + '/' + x.name, x.gguf)));
    if (browseMode === 'draft') {
      (d.files || []).forEach(f => {
        const full = d.path.replace(/\/$/, '') + '/' + f.name;
        const b = document.createElement('button');
        b.className = 'browse-item file';
        b.textContent = '\uD83E\uDDE0  ' + f.name;
        const c = document.createElement('span'); c.className = 'cnt'; c.textContent = f.size; b.appendChild(c);
        b.addEventListener('click', () => { setDraft(full); closeBrowse(); });
        list.appendChild(b);
      });
    }
    if (!d.dirs.length && !(browseMode === 'draft' && (d.files || []).length)) { const e = document.createElement('div'); e.className = 'browse-empty'; e.textContent = 'Keine Unterordner'; list.appendChild(e); }
  } catch (err) {
    list.innerHTML = '';
    const e = document.createElement('div'); e.className = 'browse-empty'; e.textContent = 'Verbindungsfehler: ' + err; list.appendChild(e);
  }
}

document.addEventListener('keydown', e => { if (e.key === 'Escape') closeBrowse(); });

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('dirInput').addEventListener('keydown', e => {
    if (e.key === 'Enter') addDir();
  });
  updateSamplingFields();
  loadMtpModels();
});

// ── Modelle ──────────────────────────────────────────────────
async function loadModels() {
  const list = document.getElementById('modelList');
  list.innerHTML = '<div class="no-models">Lade...</div>';
  try {
    const r = await fetch('/api/models');
    const models = await r.json();
    modelCount = models.length;
    setSum('sumDirs', models_dirs.length + ' Ordner · ' + modelCount + ' Modelle');
    updateSummaries();
    if (!models.length) {
      list.innerHTML = '<div class="no-models">Keine .gguf Dateien gefunden</div>';
      return;
    }
    list.innerHTML = '';
    models.forEach(m => {
      const el = document.createElement('div');
      el.className = 'model-item';
      el.innerHTML =
        '<div style="flex:1;min-width:0">' +
          '<div class="model-name">' + m.name + '</div>' +
          '<div class="model-dir">' + m.dir + '</div>' +
        '</div>' +
        '<div class="model-size">' + m.size + '</div>';
      el.onclick = () => selectModel(m, el);
      list.appendChild(el);
    });
  } catch(e) {
    list.innerHTML = '<div class="no-models">Fehler beim Laden</div>';
  }
}

function selectModel(m, el) {
  document.querySelectorAll('.model-item').forEach(i => i.classList.remove('selected'));
  el.classList.add('selected');
  selectedModel = m;
  document.getElementById('btnStart').disabled = false;
  // Passenden MTP-Kopf im Modellordner suchen (mtp-<Basisname>.gguf, Basisname = Anfang des Modellnamens)
  fetch('/api/mtp-for-model', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({path: m.path})
  }).then(r => r.json()).then(d => {
    if (d.path) setDraft(d.path, true);
    else if (draftAuto) setDraft('');   // automatisch gesetzten Draft des vorigen Modells entfernen
    scheduleFitCheck(0);
  }).catch(() => {});
  loadModelInfo(m);
  updatePreview();
  scheduleFitCheck(300);
}

// ── Werte aus dem GGUF: Vorlage + Sampling-Empfehlung ─────────
const CT_LABELS = {'': 'Default (Vorlage aus dem GGUF)', qwen: 'Qwen CLI FIX', gemma: 'Gemma CLI FIX', gptoss: 'GPT-OSS FIX'};
async function loadModelInfo(m) {
  const ctHint = document.getElementById('ctHint');
  const sHint = document.getElementById('samplingHint');
  const defOpt = document.getElementById('samplingDefaultOpt');
  ctHint.textContent = ''; sHint.textContent = '';
  defOpt.textContent = 'Default (llama.cpp-Standard)';
  try {
    const r = await fetch('/api/model-info', {method:'POST', headers:{'Content-Type':'application/json'},
                                               body: JSON.stringify({path: m.path})});
    const d = await r.json();
    if (!d.ok || selectedModel !== m) return;
    // passende Fix-Vorlage anhand der Architektur vorauswählen (bleibt von Hand änderbar)
    const radio = document.querySelector('input[name="chatTemplate"][value="' + (d.template || '') + '"]');
    if (radio) radio.checked = true;
    let info = 'GGUF: ' + (d.arch || '?');
    if (d.experts) info += ' · MoE ' + d.experts + ' Experten (' + (d.experts_used || '?') + ' aktiv)';
    if (d.ctx_train) info += ' · trainiert bis ' + Math.round(d.ctx_train / 1024) + 'k Kontext';
    ctHint.textContent = info + ' → Vorlage: ' + CT_LABELS[d.template || ''];
    const s = d.sampling || {};
    const names = {temp: 'temp', top_p: 'top_p', top_k: 'top_k', min_p: 'min_p', repeat_penalty: 'repeat'};
    const parts = Object.keys(names).filter(k => k in s).map(k => names[k] + ' ' + s[k]);
    if (parts.length) {
      defOpt.textContent = 'Default (Empfehlung des Modells aus dem GGUF)';
      sHint.textContent = 'Modell empfiehlt: ' + parts.join(' · ') +
        ' – „Default“ nutzt genau diese Werte, die anderen Presets überschreiben sie.';
    }
    updatePreview();
  } catch {}
}

// ── Speicher-Prognose (llama-fit-params) ──────────────────────
let fitTimer = null, fitSeq = 0, fitSuggestion = null;
function scheduleFitCheck(delay = 700) {
  clearTimeout(fitTimer);
  fitTimer = setTimeout(runFitCheck, delay);
}
function fitEsc(t) { return String(t).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function fitGb(mb) { return (mb / 1024).toFixed(1).replace('.', ',') + ' GB'; }
async function runFitCheck() {
  const box = document.getElementById('fitBox');
  if (document.getElementById('routerMode').checked) {
    box.innerHTML = '<span class="muted">Router-Modus: keine Prognose (mehrere Modelle)</span>';
    setFitPill('', 'Prognose –'); return;
  }
  if (!selectedModel) { box.innerHTML = '<span class="muted">Modell wählen …</span>'; setFitPill('', 'Prognose –'); return; }
  const seq = ++fitSeq;
  box.innerHTML = '<span class="muted">Berechne …</span>';
  setFitPill('', 'Prognose …');
  const v = id => document.getElementById(id).value;
  const body = {
    model: selectedModel.path, build: v('buildSel'), ctx_size: parseInt(v('ctxSize')),
    cache_type_k: v('cacheTypeK'), cache_type_v: v('cacheTypeV'), flash_attn: v('flashAttn'),
    batch_size: parseInt(v('batchSize')), ubatch_size: parseInt(v('ubatchSize')), ngl: parseInt(v('ngl')),
    cpu_moe: document.getElementById('cpuMoe').checked, n_cpu_moe: parseInt(v('nCpuMoe')),
    spec_type: v('specType'), model_draft: v('modelDraft').trim(),
  };
  try {
    const r = await fetch('/api/fit-check', {method:'POST', headers:{'Content-Type':'application/json'},
                                             body: JSON.stringify(body)});
    const d = await r.json();
    if (seq === fitSeq) renderFit(d);
  } catch { if (seq === fitSeq) box.innerHTML = '<span class="muted">Prognose nicht möglich</span>'; }
}
function renderFit(d) {
  const box = document.getElementById('fitBox');
  fitSuggestion = null;
  if (!d.available || d.status === 'unknown') setFitPill('', 'Prognose ?');
  else setFitPill(d.status, {ok: '✓ Passt', warn: '⚠ Knapp', fail: '✕ Passt nicht'}[d.status] +
                  (d.ram ? ' · ' + fitGb(d.ram.need_mb) + ' / ' + fitGb(d.ram.free_mb) : ''));
  if (!d.available) { box.innerHTML = '<span class="muted">' + fitEsc(d.reason || 'nicht verfügbar') + '</span>'; return; }
  if (d.status === 'unknown') { box.innerHTML = '<span class="muted">' + fitEsc(d.error || 'unbekannt') + '</span>'; return; }
  const label = {ok: '✓ Passt', warn: '⚠ Knapp', fail: '✕ Passt nicht'}[d.status];
  let h = '<div class="fit-status ' + d.status + '">' + label +
          (d.notes && d.notes.length ? ' – ' + fitEsc(d.notes.join(' · ')) : '') + '</div>';
  const vr = d.vram;
  if (vr) {
    const pct = Math.min(100, Math.round(vr.need_mb / vr.total_mb * 100));
    const cls = vr.need_mb > vr.free_mb ? 'fail' : (vr.free_mb - vr.need_mb < 1024 ? 'warn' : '');
    h += 'GPU (Metal): ' + fitGb(vr.need_mb) + ' von ' + fitGb(vr.total_mb) + ' nutzbar' +
         '<div class="fit-bar ' + cls + '"><div style="width:' + pct + '%"></div></div>' +
         '<span class="muted">Modell ' + fitGb(vr.model_mb) + ' · Kontext ' + fitGb(vr.context_mb) +
         ' · Rechenpuffer ' + fitGb(vr.compute_mb) + (vr.draft_mb ? ' · Draft ' + fitGb(vr.draft_mb) : '') + '</span><br>';
  } else {
    h += '<span class="muted">CPU-Modus – kein Metal-Gerät, alles im RAM</span><br>';
  }
  if (d.ram) h += 'Unified Memory gesamt: ' + fitGb(d.ram.need_mb) + ' · verfügbar ' + fitGb(d.ram.free_mb) +
                  (d.ram.total_mb ? ' von ' + fitGb(d.ram.total_mb) : '') +
                  (d.ram.llama_mb ? '<br><span class="muted">verfügbar inkl. ' + fitGb(d.ram.llama_mb) +
                   ' vom laufenden llama-server (wird beim Start beendet)</span>' : '');
  const s = d.suggestion;
  if (s) {
    fitSuggestion = s;
    let t = 'Vorschlag von llama.cpp: GPU-Layer ' + s.ngl;
    if (s.n_cpu_moe) t += ', Experten von ' + s.n_cpu_moe + ' Layern in den RAM (CPU-MoE)';
    if (s.vram_mb != null) t += ' → ' + fitGb(s.vram_mb) + ' auf der GPU';
    h += '<div class="fit-sug">' + fitEsc(t) + (s.fits
         ? '<button type="button" onclick="applyFitSuggestion()">Übernehmen</button>'
         : '<br><span class="muted">Auch so wird es knapp – kleineren Kontext oder ein kleineres Modell wählen.</span>') + '</div>';
  }
  box.innerHTML = h;
}
function applyFitSuggestion() {
  const s = fitSuggestion;
  if (!s) return;
  document.getElementById('ngl').value = s.ngl;
  if (s.n_cpu_moe) {
    document.getElementById('cpuMoe').checked = true;
    document.getElementById('nCpuMoe').value = s.n_cpu_moe;
  }
  updatePreview();
  scheduleFitCheck(0);
}

const SAMPLING_PRESETS = {
  chat:     { t:0.70, r:1.10, k:40, p:0.90 },
  creative: { t:0.90, r:1.15, k:60, p:0.95 },
  code:     { t:0.50, r:1.15, k:30, p:0.85 },
};

function updateSamplingFields() {
  const sel = document.getElementById('samplingPreset');
  const cust = document.getElementById('samplingCustom');
  cust.style.display = sel.value === 'custom' ? 'block' : 'none';
}

document.getElementById('samplingPreset').addEventListener('change', () => {
  updateSamplingFields();
  updatePreview();
});

function getSamplingFlags() {
  const preset = document.getElementById('samplingPreset').value;
  if (preset === 'default') return '';
  if (preset === 'custom') {
    const t = document.getElementById('samplingTemp').value;
    const r = document.getElementById('samplingRepeat').value;
    const k = document.getElementById('samplingTopK').value;
    const p = document.getElementById('samplingTopP').value;
    const extra = document.getElementById('samplingExtra').value.trim();
    let f = ' --temp ' + t + ' --repeat-penalty ' + r + ' --top-k ' + k + ' --top-p ' + p;
    if (extra) f += ' ' + extra;
    return f;
  }
  const v = SAMPLING_PRESETS[preset];
  return ' --temp ' + v.t + ' --repeat-penalty ' + v.r + ' --top-k ' + v.k + ' --top-p ' + v.p;
}

function updatePreview() {
  updateSummaries();
  const routerMode = document.getElementById('routerMode').checked;
  if (!routerMode && !selectedModel) return;
  const ctx = document.getElementById('ctxSize').value;
  const ngl = document.getElementById('ngl').value;
  const port = document.getElementById('port').value;
  const threads = document.getElementById('threads').value;
  const cacheTypeK = document.getElementById('cacheTypeK').value;
  const cacheTypeV = document.getElementById('cacheTypeV').value;
  const batch = document.getElementById('batchSize').value;
  const ubatch = document.getElementById('ubatchSize').value;
  const mt = document.getElementById('maxTokens').value;
  const fa = ' --flash-attn ' + document.getElementById('flashAttn').value +
    ' --cors-origins http://localhost:' + (location.port || 80);
  const mcp = document.getElementById('mcpProxy').checked ? ' --webui-mcp-proxy' : '';
  const reasoning = ' --reasoning-format ' + document.getElementById('reasoning').value;
  const ct = document.querySelector('input[name="chatTemplate"]:checked');
  const ctFlag = ct && ct.value === 'qwen' ? ' --chat-template-file qwen_fixed.jinja' : ct && ct.value === 'gemma' ? ' --chat-template-file gemma_fixed.jinja' : ct && ct.value === 'gptoss' ? ' --chat-template-file gptoss_fixed.jinja' : '';
  if (ct && ct.value === 'gptoss') document.getElementById('reasoning').value = 'none';
  const specType = document.getElementById('specType').value;
  const specDraftNMax = document.getElementById('specDraftNMax').value;
  const modelDraft = document.getElementById('modelDraft').value.trim();
  let specFlags = '';
  if (specType !== 'none') {
    specFlags = ' --spec-type ' + specType + ' --spec-draft-n-max ' + specDraftNMax;
    if (modelDraft) specFlags += ' -md ' + modelDraft;
    if (specType === 'ngram-mod') specFlags += ' --spec-ngram-mod-n-match 24 --spec-ngram-mod-n-min 48 --spec-ngram-mod-n-max 64';
  }
  const cpuMoe = document.getElementById('cpuMoe').checked;
  const nCpuMoe = document.getElementById('nCpuMoe').value;
  let moeFlags = '';
  if (cpuMoe) moeFlags = ' --n-cpu-moe ' + nCpuMoe;
  const modelsMax = document.getElementById('modelsMax').value;
  const modelsPreset = document.getElementById('modelsPreset').value.trim();
  const modelsDir = (models_dirs.length ? models_dirs[0] : '');
  let cmdStr;
  if (routerMode) {
    cmdStr = '<span>llama-server</span> --models-dir ' + modelsDir +
      ' --models-max ' + modelsMax +
      (modelsPreset ? ' --models-preset ' + modelsPreset : '') +
      (gpuAvailable ? ' -ngl ' + ngl : ' -ngl 0 --device none') +
      ' --ctx-size ' + ctx + ' --threads ' + threads + ' -tb ' + document.getElementById('threadsBatch').value + ' --port ' + port + ' --host ' + serverHost +
      ' --cache-type-k ' + cacheTypeK + ' --cache-type-v ' + cacheTypeV +
      ' --batch-size ' + batch + ' --ubatch-size ' + ubatch +
      ' --n-predict ' + mt + fa + mcp + moeFlags + getSamplingFlags() + reasoning;
  } else {
    cmdStr = '<span>llama-server</span> -m ' + selectedModel.name +
      (gpuAvailable ? ' -ngl ' + ngl : ' -ngl 0 --device none') +
      ' --ctx-size ' + ctx + ' --threads ' + threads + ' -tb ' + document.getElementById('threadsBatch').value + ' --port ' + port + ' --host ' + serverHost +
      ' --cache-type-k ' + cacheTypeK + ' --cache-type-v ' + cacheTypeV +
      ' --batch-size ' + batch + ' --ubatch-size ' + ubatch +
      ' --n-predict ' + mt + fa + mcp + ctFlag + specFlags + moeFlags + getSamplingFlags() + reasoning;
  }
  document.getElementById('cmdPreview').innerHTML = cmdStr;
}

['ctxSize','ngl','port','threads','threadsBatch','batchSize','ubatchSize','maxTokens','specDraftNMax','nCpuMoe'].forEach(id =>
  document.getElementById(id).addEventListener('input', updatePreview)
);
['cacheTypeK','cacheTypeV'].forEach(id =>
  document.getElementById(id).addEventListener('change', updatePreview)
);
['mcpProxy','flashAttn','useJinja','cpuMoe','reasoning','routerMode'].forEach(id =>
  document.getElementById(id).addEventListener('change', () => {
    document.getElementById('btnStart').disabled = !(selectedModel || document.getElementById('routerMode').checked);
    updatePreview();
  })
);
document.getElementById('specType').addEventListener('change', updatePreview);
document.getElementById('modelsMax').addEventListener('input', updatePreview);
document.getElementById('modelsPreset').addEventListener('input', updatePreview);
document.querySelectorAll('input[name="chatTemplate"]').forEach(el =>
  el.addEventListener('change', updatePreview)
);
['ctxSize','ngl','batchSize','ubatchSize','nCpuMoe'].forEach(id =>
  document.getElementById(id).addEventListener('input', () => scheduleFitCheck(1000)));
['cacheTypeK','cacheTypeV','flashAttn','cpuMoe','buildSel','specType','routerMode','modelDraft','modelDraftSelect'].forEach(id =>
  document.getElementById(id).addEventListener('change', () => scheduleFitCheck()));
function suggestSpecType() {
  const draft = document.getElementById('modelDraft').value.trim().toLowerCase();
  if (!draft) return;
  const sel = document.getElementById('specType');
  if (draft.includes('mtp')) {
    if (sel.value !== 'draft-mtp') {
      // Nur vorschlagen, nicht überschreiben wenn User manuell gewählt hat
      // Aber wenn noch "none", dann setzen
      if (sel.value === 'none') sel.value = 'draft-mtp';
    }
  } else {
    if (sel.value === 'none') sel.value = 'draft-simple';
  }
  updatePreview();
}
function loadMtpModels() {
  const sel = document.getElementById('modelDraftSelect');
  fetch('/api/mtp-models').then(r => r.json()).then(models => {
    sel.innerHTML = '<option value="">— kein MTP-Head —</option>';
    models.forEach(m => {
      const opt = document.createElement('option');
      opt.value = m.path;
      opt.textContent = m.name;
      sel.appendChild(opt);
    });
  }).catch(() => {});
}

document.getElementById('modelDraftSelect').addEventListener('change', () => {
  const sel = document.getElementById('modelDraftSelect');
  if (sel.value) {
    document.getElementById('modelDraft').value = sel.value;
  } else {
    document.getElementById('modelDraft').value = '';
  }
  suggestSpecType();
  updatePreview();
});

document.getElementById('modelDraft').addEventListener('input', () => {
  const sel = document.getElementById('modelDraftSelect');
  // Wenn manuell getippt, Select auf "eigener Pfad" setzen
  const val = document.getElementById('modelDraft').value.trim();
  let found = false;
  for (const opt of sel.options) {
    if (opt.value === val) { sel.value = val; found = true; break; }
  }
  if (!found && val) sel.value = '';
  suggestSpecType();
  updatePreview();
});
['samplingTemp','samplingRepeat','samplingTopK','samplingTopP','samplingExtra'].forEach(id =>
  document.getElementById(id).addEventListener('input', updatePreview)
);

// ── Server ───────────────────────────────────────────────────
async function startServer() {
  const routerMode = document.getElementById('routerMode').checked;
  if (!routerMode && !selectedModel) return;
  document.getElementById('btnStart').disabled = true;
  setStatus('starting', 'Starte Server...');
  addLog('Starte: ' + (routerMode ? 'Router-Modus' : selectedModel.name));
  const body = {
    router_mode: routerMode,
    model: routerMode ? '' : selectedModel.path,
    models_dir: '',
    models_max: routerMode ? parseInt(document.getElementById('modelsMax').value) : 1,
    models_preset: routerMode ? document.getElementById('modelsPreset').value.trim() : '',

    ctx_size: parseInt(document.getElementById('ctxSize').value),
    ngl: parseInt(document.getElementById('ngl').value),
    port: parseInt(document.getElementById('port').value),
    threads: parseInt(document.getElementById('threads').value),
    threads_batch: parseInt(document.getElementById('threadsBatch').value),
    build: document.getElementById('buildSel').value,
    cache_type_k: document.getElementById('cacheTypeK').value,
    cache_type_v: document.getElementById('cacheTypeV').value,
    batch_size: parseInt(document.getElementById('batchSize').value),
    ubatch_size: parseInt(document.getElementById('ubatchSize').value),
    max_tokens: parseInt(document.getElementById('maxTokens').value),
    flash_attn: document.getElementById('flashAttn').value,
    mcp_proxy: document.getElementById('mcpProxy').checked,
    use_jinja: document.getElementById('useJinja').checked,
    chat_template: document.querySelector('input[name="chatTemplate"]:checked')?.value || '',
    reasoning: document.getElementById('reasoning').value,
    spec_type: document.getElementById('specType').value,
    spec_draft_n_max: parseInt(document.getElementById('specDraftNMax').value),
    model_draft: document.getElementById('modelDraft').value.trim(),
    cpu_moe: document.getElementById('cpuMoe').checked,
    n_cpu_moe: parseInt(document.getElementById('nCpuMoe').value),
    sampling_preset: document.getElementById('samplingPreset').value,
    sampling_temp: parseFloat(document.getElementById('samplingTemp').value),
    sampling_repeat: parseFloat(document.getElementById('samplingRepeat').value),
    sampling_top_k: parseInt(document.getElementById('samplingTopK').value),
    sampling_top_p: parseFloat(document.getElementById('samplingTopP').value),
    sampling_extra: document.getElementById('samplingExtra').value.trim(),
  };
  try {
    const r = await fetch('/api/start', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify(body)
    });
    const d = await r.json();
    if (d.ok) {
      localStorage.setItem('ctxSize', body.ctx_size);
      localStorage.setItem('maxTokens', body.max_tokens);
      document.getElementById('btnStop').disabled = false;
      document.getElementById('btnChat').disabled = false;
      document.getElementById('btnLlama').disabled = false;
      pollStatus();
    } else {
      setStatus('error', 'Fehler: ' + d.error);
      document.getElementById('btnStart').disabled = false;
    }
  } catch(e) {
    setStatus('error', 'Fehler: ' + e.message);
    document.getElementById('btnStart').disabled = false;
  }
}

async function stopServer() {
  await fetch('/api/stop', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
  clearInterval(pollInterval);
  setStatus('stopped', 'Server gestoppt');
  addLog('Server gestoppt.');
  document.getElementById('btnStart').disabled = !(selectedModel || document.getElementById('routerMode').checked);
  document.getElementById('btnStop').disabled = true;
  document.getElementById('btnChat').disabled = true;
  document.getElementById('btnLlama').disabled = true;
}

function pollStatus() {
  clearInterval(pollInterval);
  pollInterval = setInterval(async () => {
    try {
      const r = await fetch('/api/status');
      const d = await r.json();
      if (d.log_line) addLog(d.log_line);
      if (d.running) {
        setStatus('running', 'Laeuft · Port ' + d.port + ' · ' + d.model);
      } else {
        setStatus('stopped', 'Server beendet – siehe Log');
        document.getElementById('secLog').open = true;
        clearInterval(pollInterval);
        document.getElementById('btnStart').disabled = !(selectedModel || document.getElementById('routerMode').checked);
        document.getElementById('btnStop').disabled = true;
        document.getElementById('btnChat').disabled = true;
        document.getElementById('btnLlama').disabled = true;
      }
    } catch {}
  }, 1500);
}

let lastServerState = '';
function setStatus(state, text) {
  // Server gestartet/gestoppt -> Speicher hat sich geändert, Prognose neu rechnen
  // (beim Start etwas warten, bis das Modell geladen ist)
  if (state !== lastServerState && (state === 'running' || state === 'stopped') && lastServerState)
    scheduleFitCheck(state === 'running' ? 8000 : 1500);
  lastServerState = state;
  if (state === 'error') document.getElementById('secLog').open = true;
  const dot = document.getElementById('dot');
  const txt = document.getElementById('statusTxt');
  dot.className = 'dot' + (state === 'running' ? ' running' : state === 'error' ? ' error' : '');
  txt.className = 'status-txt' + (state === 'running' ? ' running' : state === 'error' ? ' error' : '');
  txt.textContent = text;
}

function addLog(line) {
  const last = String(line).trim().split('\n').pop();
  if (last) setSum('sumLog', last);
  const log = document.getElementById('log');
  log.textContent += '\n' + line;
  log.scrollTop = log.scrollHeight;
}

// ── GPU (Metal) ──────────────────────────────────────────────
let gpuAvailable = true;
let serverHost = '0.0.0.0';
async function pollEgpu() {
  try {
    const r = await fetch('/api/gpu/status');
    const d = await r.json();
    const was = gpuAvailable;
    gpuAvailable = !!d.metal;
    if (d.server_host) serverHost = d.server_host;
    document.getElementById('egpuDot').className = 'dot' + (gpuAvailable ? ' running' : '');
    const label = document.getElementById('egpuLabel');
    label.className = 'egpu-label' + (gpuAvailable ? ' running' : ' warn');
    label.textContent = gpuAvailable
      ? d.metal.desc + ' · Metal (' + d.metal.name + ')'
      : 'Kein Metal-Gerät in llama-server --list-devices → CPU-Modus';
    const g = document.getElementById('egpuGpu');
    g.className = 'egpu-gpu' + (gpuAvailable ? ' ok' : '');
    const gb = mb => (mb / 1024).toFixed(1) + ' GB';
    g.textContent = (gpuAvailable ? 'GPU darf ' + gb(d.metal.total_mb) + ' nutzen' : '') +
      (d.ram_total_mb ? (gpuAvailable ? ' von ' : 'RAM ') + gb(d.ram_total_mb) + ' Unified Memory' : '') +
      ' · CPU ' + d.cpu_perf + ' P + ' + d.cpu_eff + ' E-Kerne' +
      (d.sensors ? ' · Sensoren aktiv' : '');
    document.getElementById('egpuWarn').style.display = d.sensors ? 'none' : 'block';
    setSum('sumGpu', gpuAvailable
      ? d.metal.desc + ' · ' + gb(d.metal.total_mb) + ' Metal · ' + (d.sensors ? 'Sensoren ✓' : 'Sensoren ⚠')
      : 'kein Metal-Gerät · CPU-Modus');
    if (was !== gpuAvailable) updatePreview();
  } catch {}
}
pollEgpu();
setInterval(pollEgpu, 15000);

async function loadBuilds() {
  try {
    const r = await fetch('/api/builds');
    const builds = await r.json();
    const sel = document.getElementById('buildSel');
    sel.innerHTML = '';
    builds.forEach(b => {
      const o = document.createElement('option');
      o.value = b.name;
      o.textContent = b.name + (b.version ? ' · ' + b.version : '');
      sel.appendChild(o);
    });
    const saved = localStorage.getItem('llamaBuild');
    if (saved && builds.some(b => b.name === saved)) sel.value = saved;
    sel.addEventListener('change', () => localStorage.setItem('llamaBuild', sel.value));
  } catch {}
}
loadBuilds().then(updateSummaries);
fetch('/api/status').then(r => r.json()).then(d => {
  if (!d.running) return;
  setStatus('running', 'Laeuft · Port ' + d.port + ' · ' + d.model);
  document.getElementById('btnStop').disabled = false;
  document.getElementById('btnChat').disabled = false;
  document.getElementById('btnLlama').disabled = false;
  if (d.log_line) addLog(d.log_line);
  pollStatus();
}).catch(() => {});

function openChat() {
  const port = document.getElementById('port').value;
  window.open('/chat?port=' + port, '_blank');
}

function openLlama() {
  const port = document.getElementById('port').value;
  window.open('http://localhost:' + port, '_blank');
}

loadDirs();
loadModels();

function showAbout() { document.getElementById('aboutOverlay').classList.add('show'); }
function hideAbout() { document.getElementById('aboutOverlay').classList.remove('show'); }
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideAbout(); });
</script>

<div class="overlay" id="aboutOverlay" onclick="if(event.target===this)hideAbout()">
  <div class="modal">
    <button class="modal-close" onclick="hideAbout()">✕</button>
    <div class="modal-title">bagueDev Community Launcher for macOS ARM</div>
    <div class="modal-sub">Developed by bagueDev</div>
    <div class="modal-links">
      <a href="https://github.com/bagueDev" target="_blank" rel="noopener">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z"/></svg>
        github.com/bagueDev
      </a>
      <a href="https://youtube.com/@bagueDev" target="_blank" rel="noopener">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 00-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 00.502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 002.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 002.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
        youtube.com/@bagueDev
      </a>
    </div>
    <div class="modal-section">Frameworks</div>
    <div class="modal-grid">
      <span class="cat">Inference</span><span class="val">llama.cpp · Metal</span>
      <span class="cat">GPU</span><span class="val">Apple Silicon (M1–M6) · Unified Memory</span>
      <span class="cat">Server</span><span class="val">Python http.server (nur Standardbibliothek)</span>
      <span class="cat">Sprache</span><span class="val">macOS say (offline)</span>
      <span class="cat">Basis</span><span class="val">bagueDev Community Launcher (V.I.N.CENT)</span>
    </div>
  </div>
</div>
</body>
</html>"""

HTML_CHAT = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>bagueDev Chat</title>
<link rel="icon" type="image/png" href="data:image/png;base64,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">

<style>
  :root {
    --bg: #0a0a0f;--surface: #111118;--border: #1e1e2e;--accent: #ff6b35;
    --accent2: #e040fb;--text: #e8e8f0;--muted: #555570;--green: #00e5a0;
    --mono: monospace;--sans: sans-serif;
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: var(--bg);color: var(--text);font-family: var(--mono);
    height: 100vh;display: grid;
    grid-template-rows: auto 1fr auto;grid-template-columns: 1fr 339px;
    grid-template-areas: "header header" "chat sidebar" "input sidebar";
    overflow: hidden;
  }
  header {
    grid-area: header;padding: 14px 24px;border-bottom: 1px solid var(--border);
    display: flex;align-items: center;gap: 12px;background: var(--surface);
  }
  .back-btn {
    background: transparent;color: var(--muted);border: 1px solid var(--border);
    border-radius: 6px;padding: 6px 12px;font-family: var(--mono);font-size: 0.72rem;
    cursor: pointer;height: 30px;transition: color .2s,border-color .2s;
  }
  .back-btn:hover { color: var(--text); border-color: var(--muted); }
  .logo { font-family: var(--sans);font-weight: 800;font-size: 1.1rem;color: var(--accent);letter-spacing: -0.02em; }
  .logo span { color: var(--text); }
  .status-dot { width: 8px;height: 8px;border-radius: 50%;background: var(--muted);transition: background .3s;flex-shrink: 0; }
  .status-dot.online { background: var(--green);box-shadow: 0 0 8px var(--green); }
  .status-dot.error { background: var(--accent); }
  .status-text { font-size: 0.7rem;color: var(--muted);letter-spacing: .05em;text-transform: uppercase; }
  .model-badge { margin-left: auto;font-size: 0.65rem;color: var(--muted);background: var(--border);padding: 4px 10px;border-radius: 4px;max-width: 300px;overflow: hidden;text-overflow: ellipsis;white-space: nowrap; }
  #chat { grid-area: chat;overflow-y: auto;padding: 20px 24px;display: flex;flex-direction: column;gap: 16px;scrollbar-width: thin;scrollbar-color: var(--border) transparent; }
  .msg { display: flex;gap: 12px;animation: fadeUp 0.2s ease; }
  @keyframes fadeUp { from { opacity: 0;transform: translateY(6px); } to { opacity: 1;transform: translateY(0); } }
  .msg-role { font-size: 0.6rem;text-transform: uppercase;letter-spacing: .1em;padding-top: 3px;flex-shrink: 0;width: 40px; }
  .msg.user .msg-role { color: var(--accent); }
  .msg.assistant .msg-role { color: var(--accent2); }
  .msg.system .msg-role { color: var(--muted); }
  .msg-content { font-size: 0.85rem;line-height: 1.7;color: var(--text);flex: 1;white-space: pre-wrap;word-break: break-word; }
  .msg.user .msg-content { color: #c8c8e0; }
  .cursor { display: inline-block;width: 2px;height: 1em;background: var(--accent2);animation: blink .8s infinite;vertical-align: text-bottom;margin-left: 2px; }
  @keyframes blink { 0%,100% { opacity: 1; } 50% { opacity: 0; } }
  .input-area { grid-area: input;padding: 16px 24px 20px;border-top: 1px solid var(--border);background: var(--surface);display: flex;gap: 10px;align-items: flex-end; }
  textarea { flex: 1;background: var(--bg);border: 1px solid var(--border);border-radius: 8px;color: var(--text);font-family: var(--mono);font-size: 0.85rem;padding: 10px 14px;resize: none;min-height: 44px;max-height: 140px;outline: none;transition: border-color .2s;line-height: 1.5; }
  textarea:focus { border-color: var(--accent); }
  textarea::placeholder { color: var(--muted); }
  button { background: var(--accent);color: #000;border: none;border-radius: 8px;padding: 10px 18px;font-family: var(--sans);font-weight: 700;font-size: 0.8rem;cursor: pointer;transition: opacity .2s,transform .1s;white-space: nowrap;height: 44px;letter-spacing: .03em; }
  button:hover { opacity: .85; }
  button:active { transform: scale(.97); }
  button:disabled { opacity: .3;cursor: not-allowed; }
  #sendBtn.stop { background: #ef4444; color: #fff; }
  .btn-clear { background: transparent;color: var(--muted);border: 1px solid var(--border);font-family: var(--mono);font-weight: 400;font-size: .75rem; }
  aside { grid-area: sidebar;border-left: 1px solid var(--border);background: var(--surface);padding: 20px 16px;overflow-y: auto;display: flex;flex-direction: column;gap: 20px;scrollbar-width: thin;scrollbar-color: var(--border) transparent; }
  .section-title { font-family: var(--sans);font-size: .65rem;text-transform: uppercase;letter-spacing: .12em;color: var(--muted);margin-bottom: 10px; }
  /* Aufklappbare Abschnitte in der Seitenleiste */
  aside { gap: 6px !important; }
  .side-sec { border: 1px solid var(--border);border-radius: 8px;background: var(--bg); }
  .side-sec > summary { list-style: none;cursor: pointer;display: flex;align-items: center;gap: 8px;padding: 10px 12px;user-select: none; }
  .side-sec > summary::-webkit-details-marker { display: none; }
  .side-sec > summary::before { content: '▸';color: var(--muted);font-size: .7rem;transition: transform .15s; }
  .side-sec[open] > summary::before { transform: rotate(90deg); }
  .side-sec > summary .section-title { margin: 0;flex-shrink: 0; }
  .side-sec > summary:hover .section-title { color: var(--text); }
  .side-sum { flex: 1;min-width: 0;text-align: right;font-size: .65rem;color: var(--text);opacity: .7;overflow: hidden;text-overflow: ellipsis;white-space: nowrap; }
  .side-sec[open] .side-sum { opacity: .35; }
  .side-sec > :not(summary) { margin: 0 12px 12px; }
  .stat-grid { display: grid;grid-template-columns: 1fr 1fr;gap: 8px; }
  .stat-card { background: var(--bg);border: 1px solid var(--border);border-radius: 6px;padding: 10px 12px; }
  .stat-label { font-size: .6rem;color: var(--muted);text-transform: uppercase;letter-spacing: .08em;margin-bottom: 4px; }
  .stat-value { font-size: 1.1rem;font-weight: 600;color: var(--text); }
  .stat-value.green { color: var(--green); }
  .stat-value.orange { color: var(--accent); }
  .stat-value.purple { color: var(--accent2); }
  .stat-value.blue { color: #60a5fa; }
  .token-bar-wrap { background: var(--bg);border: 1px solid var(--border);border-radius: 6px;padding: 10px 12px; }
  .token-bar-label { display: flex;justify-content: space-between;font-size: .65rem;color: var(--muted);margin-bottom: 6px; }
  .token-bar { height: 4px;background: var(--border);border-radius: 2px;overflow: hidden; }
  .token-bar-fill { height: 100%;background: linear-gradient(90deg,var(--green),var(--accent2));border-radius: 2px;transition: width .3s;width: 0%; }
  .api-block { background: var(--bg);border: 1px solid var(--border);border-radius: 6px;padding: 10px 12px; }
  .api-url { font-size: .7rem;color: var(--green);word-break: break-all;margin-bottom: 8px; }
  .api-snippet { font-size: .62rem;color: var(--muted);line-height: 1.6;white-space: pre;overflow-x: auto; }
  .dev-links { display: flex;flex-direction: column;gap: 8px; }
  .dev-link { display: flex;align-items: center;gap: 8px;color: var(--muted);text-decoration: none;font-size: .7rem;padding: 6px 8px;border-radius: 6px;background: var(--bg);border: 1px solid var(--border);transition: color .15s,border-color .15s; }
  .dev-link:hover { color: var(--fg);border-color: var(--accent); }
  .dev-icon { width: 16px;height: 16px;flex-shrink: 0; }
  .empty-state { text-align: center;padding: 40px 20px;color: var(--muted);font-size: .8rem;line-height: 1.8; }
  .empty-state .big { font-size: 2rem;margin-bottom: 8px; }
  .sysprompt { width: 100%;height: 80px;background: var(--bg);border: 1px solid var(--border);border-radius: 6px;color: var(--text);font-family: var(--mono);font-size: .72rem;padding: 8px 10px;resize: vertical;outline:none;transition: border-color .2s; }
  .sysprompt:focus { border-color: var(--accent); }
  .sensor-grid { display: grid;grid-template-columns: 1fr 1fr;gap: 6px; }
  .sensor-card { background: var(--bg);border: 1px solid var(--border);border-radius: 6px;padding: 8px 10px; }
  .sensor-label { font-size: .55rem;color: var(--muted);text-transform: uppercase;letter-spacing: .08em;margin-bottom: 2px; }
  .sensor-value { font-size: .85rem;font-weight: 600;color: var(--text); }
  .sensor-value.hot { color: var(--accent); }
  .sensor-value.warm { color: #ffaa00; }
  .sensor-value.cool { color: var(--green); }
  .btn-about{background:transparent;color:var(--muted);border:1px solid var(--border);border-radius:6px;padding:4px 10px;font-family:var(--mono);font-size:.72rem;cursor:pointer;transition:color .2s,border-color .2s;flex-shrink:0;height:30px;}
  .btn-about:hover{color:var(--text);border-color:var(--muted);}
  .overlay{display:none;position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.6);backdrop-filter:blur(2px);align-items:center;justify-content:center;}
  .overlay.show{display:flex;}
  .modal{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:28px 32px;max-width:420px;width:90%;max-height:80vh;overflow-y:auto;position:relative;animation:fadeUp .2s ease;}
  .modal-close{position:absolute;top:12px;right:16px;background:none;border:none;color:var(--muted);font-size:1.2rem;cursor:pointer;padding:4px;line-height:1;}
  .modal-close:hover{color:var(--text);}
  .modal-title{font-family:var(--sans);font-weight:800;font-size:1.1rem;color:var(--accent);margin-bottom:4px;}
  .modal-sub{font-size:.65rem;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;margin-bottom:16px;}
  .modal-section{font-size:.6rem;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-top:16px;margin-bottom:8px;}
  .modal-links{display:flex;gap:16px;margin-bottom:12px;}
  .modal-links a{color:var(--muted);text-decoration:none;font-size:.75rem;display:inline-flex;align-items:center;gap:5px;transition:color .15s;}
  .modal-links a:hover{color:var(--accent2);}
  .modal-grid{display:grid;grid-template-columns:auto 1fr;gap:4px 16px;font-size:.72rem;line-height:1.8;}
  .modal-grid .cat{color:var(--muted);white-space:nowrap;}
  .modal-grid .val{color:var(--text);}
</style>
</head>
<body>

<header>
  <button class="back-btn" onclick="window.location.href='/'">&#8592; Launcher</button>
  <div class="logo">bagueDev<span> Chat</span></div>
  <div class="status-dot" id="statusDot"></div>
  <div class="status-text" id="statusText">verbinde...</div>
  <div class="model-badge" id="modelBadge">&#8212;</div>
  <button class="btn-about" onclick="showAbout()" title="About">ℹ</button>
</header>

<div id="chat">
  <div class="empty-state"><div class="big">&#9889;</div>Verbinde mit llama-server...</div>
</div>

<div class="input-area">
  <textarea id="input" placeholder="Nachricht... (Enter = senden, Shift+Enter = Zeilenumbruch)" rows="1"></textarea>
  <button class="btn-clear" onclick="clearChat()">Leeren</button>
  <button class="btn-clear" onclick="exportChat()">Export MD</button>
  <label class="btn-clear" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;" title="Antwort vorlesen">
    <input type="checkbox" id="ttsSpeak" style="width:14px;height:14px;cursor:pointer;">&#128266;
  </label>
  <select id="ttsVoice" class="btn-clear" style="cursor:pointer;max-width:170px;" title="Stimme (macOS-Systemstimmen, offline)">
    <option value="">Stimmen laden…</option>
  </select>
  <button id="sendBtn" onclick="sendOrStop()" disabled>Senden</button>
</div>
<audio id="ttsAudio" style="display:none;" controls></audio>
<a id="ttsDl" class="btn-clear" style="display:none;" download="tts.wav">WAV</a>

<aside>
  <details class="side-sec" data-key="tokens" open>
    <summary><span class="section-title">Token Monitor</span><span class="side-sum" id="sumTokens"></span></summary>
    <div class="stat-grid">
      <div class="stat-card"><div class="stat-label">Tokens/s</div><div class="stat-value green" id="statTps">&#8212;</div></div>
      <div class="stat-card"><div class="stat-label">Gesamt</div><div class="stat-value orange" id="statTotal">0</div></div>
      <div class="stat-card"><div class="stat-label">Prompt</div><div class="stat-value" id="statPrompt">0</div></div>
      <div class="stat-card"><div class="stat-label">Antwort</div><div class="stat-value purple" id="statCompletion">0</div></div>
      <div class="stat-card"><div class="stat-label">Letzte Antwort</div><div class="stat-value blue" id="statTime">&#8212;</div></div>
      <div class="stat-card"><div class="stat-label">Gesamt Zeit</div><div class="stat-value" id="statTimeTotal">0s</div></div>
    </div>
    <div style="margin-top:8px">
      <div class="token-bar-wrap">
        <div class="token-bar-label"><span>Kontext</span><span id="ctxUsed">0 / 4096</span></div>
        <div class="token-bar"><div class="token-bar-fill" id="ctxBar"></div></div>
      </div>
    </div>
  </details>

  <details class="side-sec" data-key="sensors" open>
    <summary><span class="section-title">Sensoren</span><span class="side-sum" id="sumSensors"></span></summary>
    <div class="sensor-grid" id="sensors">
      <div class="sensor-card"><div class="sensor-label">CPU Last</div><div class="sensor-value" id="senCpu">--</div></div>
      <div class="sensor-card"><div class="sensor-label">GPU Last</div><div class="sensor-value" id="senGpu">--</div></div>
      <div class="sensor-card"><div class="sensor-label">CPU Power</div><div class="sensor-value" id="senCpuP">--</div></div>
      <div class="sensor-card"><div class="sensor-label">GPU Power</div><div class="sensor-value" id="senGpuP">--</div></div>
      <div class="sensor-card"><div class="sensor-label" title="CPU + GPU + Neural Engine">Package</div><div class="sensor-value" id="senPkg">--</div></div>
      <div class="sensor-card"><div class="sensor-label" title="Thermal-Druck laut macOS: Nominal, Fair, Serious, Critical">Thermal</div><div class="sensor-value" id="senTherm">--</div></div>
      <div class="sensor-card"><div class="sensor-label" title="Von der GPU belegter Unified Memory">GPU Speicher</div><div class="sensor-value" id="senGpuMem">--</div></div>
      <div class="sensor-card"><div class="sensor-label">GPU Takt</div><div class="sensor-value" id="senGpuMhz">--</div></div>
      <div class="sensor-card"><div class="sensor-label" title="Noch verfügbarer Arbeitsspeicher">RAM frei</div><div class="sensor-value" id="senRam">--</div></div>
      <div class="sensor-card"><div class="sensor-label" title="Speicher von llama-server inkl. eingeblendeter Modelldatei">RAM Modell</div><div class="sensor-value" id="senRamLlama">--</div></div>
    </div>
  </details>

  <details class="side-sec" data-key="sysprompt">
    <summary><span class="section-title">System Prompt</span><span class="side-sum" id="sumSys"></span></summary>
    <textarea class="sysprompt" id="sysprompt" placeholder="Optional: Rolle / Anweisung..."></textarea>
  </details>

  <details class="side-sec" data-key="continue">
    <summary><span class="section-title">Continue.dev</span><span class="side-sum" id="sumApi"></span></summary>
    <div class="api-block">
      <div class="api-url" id="apiUrl">&#8212;</div>
      <div class="api-snippet" id="apiSnippet">Verbinde zuerst...</div>
    </div>
  </details>

  <details class="side-sec" data-key="devnotes">
    <summary><span class="section-title">Dev Notes</span><span class="side-sum" id="sumDev"></span></summary>
    <div class="dev-links">
      <a class="dev-link" href="https://github.com/bagueDev" target="_blank" rel="noopener">
        <svg class="dev-icon" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z"/></svg>
        <span>github.com/bagueDev</span>
      </a>
      <a class="dev-link" href="https://youtube.com/@bagueDev" target="_blank" rel="noopener">
        <svg class="dev-icon" viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 00-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 00.502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 002.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 002.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
        <span>youtube.com/@bagueDev</span>
      </a>
    </div>
  </details>
</aside>

<script>
  // ── Seitenleiste: Auf/Zu merken, Zusammenfassung im Kopf ──
  document.querySelectorAll('details.side-sec[data-key]').forEach(d => {
    const saved = localStorage.getItem('side:' + d.dataset.key);
    if (saved !== null) d.open = saved === '1';
    d.addEventListener('toggle', () => localStorage.setItem('side:' + d.dataset.key, d.open ? '1' : '0'));
  });
  function sideSummaries() {
    const t = id => (document.getElementById(id) || {}).textContent || '';
    const set = (id, txt) => { const el = document.getElementById(id); if (el && el.textContent !== txt) { el.textContent = txt; el.title = txt; } };
    const tps = t('statTps').trim();
    set('sumTokens', (tps && tps !== '\u2014' ? tps + ' t/s · ' : '') + t('ctxUsed'));
    const sp = (document.getElementById('sysprompt') || {}).value || '';
    set('sumSys', sp.trim() ? sp.trim().replace(/\s+/g, ' ') : 'leer');
    const api = t('apiUrl').trim();
    set('sumApi', api && api !== '\u2014' ? api.replace(/^https?:\/\//, '') : 'nicht verbunden');
    const parts = [];
    if (t('senCpu') !== '--') parts.push('CPU ' + t('senCpu'));
    if (t('senGpu') !== '--') parts.push('GPU ' + t('senGpu'));
    if (t('senPkg') !== '--') parts.push(t('senPkg'));
    set('sumSensors', parts.join(' · ') || '--');
    set('sumDev', 'GitHub · YouTube');
  }
  setInterval(sideSummaries, 1000);
  document.addEventListener('input', sideSummaries);
  // llama-server erlaubt per --cors-origins nur http://localhost:<Launcher-Port> – über 127.0.0.1 geöffnet umleiten
  if (location.hostname === '127.0.0.1') location.replace(location.href.replace('//127.0.0.1', '//localhost'));
  const params = new URLSearchParams(window.location.search);
  const SERVER_PORT = params.get('port') || 8080;
  const SERVER_URL  = 'http://localhost:' + SERVER_PORT;
  let messages = [], totalPromptTokens = 0, totalCompletionTokens = 0;
  let ctxLimit = parseInt(localStorage.getItem('ctxSize')) || 4096, isConnected = false;
  document.getElementById('ctxUsed').textContent = '0 / ' + ctxLimit;
  let totalElapsed = 0;
  let timerInterval = null;

  const chatEl  = document.getElementById('chat');
  const inputEl = document.getElementById('input');
  const sendBtn = document.getElementById('sendBtn');

  inputEl.addEventListener('input', () => {
    inputEl.style.height = 'auto';
    inputEl.style.height = Math.min(inputEl.scrollHeight, 140) + 'px';
  });
  inputEl.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!sendBtn.disabled && !currentAbort) sendMessage(); }
  });

  async function connect() {
    try {
      const r = await fetch(SERVER_URL + '/v1/models', {signal: AbortSignal.timeout(4000)});
      if (!r.ok) throw new Error();
      const data = await r.json();
      const modelName = data.data?.[0]?.id || 'local';
      document.getElementById('statusDot').className = 'status-dot online';
      document.getElementById('statusText').textContent = 'verbunden';
      document.getElementById('modelBadge').textContent = modelName;
      document.getElementById('apiUrl').textContent = SERVER_URL + '/v1';
      document.getElementById('apiSnippet').textContent =
        '- name: bagueDev\n  provider: openai\n  model: ' + modelName + '\n  apiBase: ' + SERVER_URL + '/v1\n  apiKey: none';
      isConnected = true;
      sendBtn.disabled = false;
      addSystemMsg('Verbunden: ' + modelName + ' auf Port ' + SERVER_PORT);
    } catch {
      document.getElementById('statusDot').className = 'status-dot error';
      document.getElementById('statusText').textContent = 'fehler';
      addSystemMsg('Kein Server auf Port ' + SERVER_PORT);
      setTimeout(connect, 4000);
    }
  }

  function addSystemMsg(text) {
    if (chatEl.querySelector('.empty-state')) chatEl.innerHTML = '';
    const el = document.createElement('div'); el.className = 'msg system';
    el.innerHTML = '<div class="msg-role">sys</div><div class="msg-content">' + text + '</div>';
    chatEl.appendChild(el); chatEl.scrollTop = chatEl.scrollHeight;
  }

  function escHtml(t) { return t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

  let currentAbort = null;   // AbortController der laufenden Antwort

  function setSendMode(streaming) {
    sendBtn.textContent = streaming ? '■ Stopp' : 'Senden';
    sendBtn.classList.toggle('stop', streaming);
    sendBtn.title = streaming ? 'Antwort abbrechen' : '';
  }

  function sendOrStop() {
    if (currentAbort) { currentAbort.abort(); stopSpeaking(); return; }
    sendMessage();
  }

  async function sendMessage() {
    const text = inputEl.value.trim();
    if (!text || !isConnected || currentAbort) return;
    inputEl.value = ''; inputEl.style.height = 'auto';
    currentAbort = new AbortController();
    setSendMode(true);
    messages.push({role: 'user', content: text});

    const uel = document.createElement('div'); uel.className = 'msg user';
    uel.innerHTML = '<div class="msg-role">du</div><div class="msg-content">' + escHtml(text) + '</div>';
    chatEl.appendChild(uel);

    const ael = document.createElement('div'); ael.className = 'msg assistant';
    const cur = document.createElement('span'); cur.className = 'cursor';
    const ac  = document.createElement('div');  ac.className  = 'msg-content'; ac.appendChild(cur);
    ael.innerHTML = '<div class="msg-role">ki</div>'; ael.appendChild(ac);
    chatEl.appendChild(ael); chatEl.scrollTop = chatEl.scrollHeight;

  // Einfache Token-Zaehlung (approximativ)
  function countTokens(text) {
    if (!text) return 0;
    const words = text.split(/\s+/).filter(w => w.length > 0).length;
    const chars = text.replace(/\s/g, '').length;
    return Math.max(1, Math.round((words * 1.3 + chars) / 4));
  }

  let response = '', ct = 0, t0 = Date.now();
  const sp = document.getElementById('sysprompt').value.trim();
  
  // Qwen-Format Nachrichten mit <|im_start|> tokens
  // Qwen3 verwendet Standardmessages-Format, nur System wird eingebettet
  const modelBadge = document.getElementById('modelBadge').textContent.toLowerCase();
  const isQwen = modelBadge.includes('qwen');
  const isLlama = modelBadge.includes('llama') || modelBadge.includes('meta');
  
  let apiMsgs;
  if (isQwen) {
    apiMsgs = [];
    const sysContent = sp || 'You are Qwen, created by Alibaba Cloud. You are a helpful assistant.';
    apiMsgs.push({role: 'system', content: '<|im_start|>system\n' + sysContent + '<|im_end|>\n'});
    messages.forEach(m => {
      const role = m.role === 'user' ? 'user' : 'assistant';
      apiMsgs.push({role: role, content: '<|im_start|>' + role + '\n' + m.content + '<|im_end|>\n'});
    });
    // KEINE prefilled assistant message bei Qwen3 mit Thinking
  } else if (isLlama) {
    // Llama 3/4 Format mit special tokens
    apiMsgs = [];
    if (sp) {
      apiMsgs.push({role: 'system', content: sp});
    }
    messages.forEach(m => {
      apiMsgs.push(m);
    });
    apiMsgs.push({role: 'assistant', content: ''});
  } else {
    apiMsgs = [...(sp ? [{role:'system', content:sp}] : []), ...messages];
  }

  // Debug: log what's being sent
  console.log('Model:', modelBadge);
  console.log('Messages:', JSON.stringify(apiMsgs, null, 2));
  
  // Zähle Prompt-Token VOR dem Senden
  const promptText = apiMsgs.map(m => m.content).join('\n');
  totalPromptTokens = countTokens(promptText);
  document.getElementById('statPrompt').textContent = totalPromptTokens;

  // Hole Modelldetails fuer Kontextgroesse
  try {
    const mr = await fetch(SERVER_URL + '/v1/models', {signal: AbortSignal.timeout(4000)});
    if (mr.ok) {
      const mdata = await mr.json();
      const model = mdata.data?.[0];
      if (model?.permission?.[0]?.max_model_len) {
        ctxLimit = model.permission[0].max_model_len;
        document.getElementById('ctxUsed').textContent = '0 / ' + ctxLimit;
      }
    }
  } catch {}

  // Live-Timer
  clearInterval(timerInterval);
  timerInterval = setInterval(() => {
    const s = ((Date.now() - t0) / 1000).toFixed(1);
    document.getElementById('statTime').textContent = s + 's';
  }, 100);

    try {
      const r = await fetch(SERVER_URL + '/v1/chat/completions', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        signal: currentAbort.signal,
        body: JSON.stringify({
          model: 'local', 
          messages: apiMsgs, 
          stream: true, 
          max_tokens: parseInt(document.getElementById('maxTokens')?.value) || 2048
        })
      });
      if (!r.ok) {
        const errText = await r.text();
        throw new Error('Server responded with ' + r.status + ': ' + errText.slice(0, 200));
      }
      const reader = r.body.getReader(), decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const {done, value} = await reader.read(); 
        if (done) break;
        buffer += decoder.decode(value, {stream: true});
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const d = line.slice(6).trim(); if (d === '[DONE]') continue;
          try {
            const j = JSON.parse(d);
            const delta = j.choices?.[0]?.delta?.content || '';
            response += delta; ct++;
            ac.textContent = response; ac.appendChild(cur); 
            if (chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 100) {
              chatEl.scrollTop = chatEl.scrollHeight;
            }
            const el = (Date.now() - t0) / 1000;
            document.getElementById('statTps').textContent = el > 0 ? (ct/el).toFixed(1) : '--';
            document.getElementById('statCompletion').textContent = ct;
            // Context-Bar immer aktualisieren
            const used = totalPromptTokens + ct;
            document.getElementById('ctxUsed').textContent = used + ' / ' + ctxLimit;
            document.getElementById('ctxBar').style.width = Math.min(used/ctxLimit*100, 100) + '%';
            document.getElementById('statTotal').textContent = totalPromptTokens + ct;
            if (j.usage) {
              totalPromptTokens = j.usage.prompt_tokens || totalPromptTokens;
              document.getElementById('statPrompt').textContent = totalPromptTokens;
            }
          } catch (e) {
            console.error('Parse error:', e, 'data:', d);
          }
        }
      }

      // Timer stoppen, Endergebnis
      clearInterval(timerInterval);
      const elapsed = (Date.now() - t0) / 1000;
      totalElapsed += elapsed;
      document.getElementById('statTime').textContent = elapsed.toFixed(1) + 's';
      document.getElementById('statTimeTotal').textContent = totalElapsed.toFixed(1) + 's';

      cur.remove(); messages.push({role: 'assistant', content: response});
      if (document.getElementById('ttsSpeak')?.checked && response.trim()) speakText(response);
      totalCompletionTokens += ct;
      document.getElementById('statTps').textContent = elapsed > 0 ? (ct/elapsed).toFixed(1) : '--';
      document.getElementById('statTotal').textContent = totalPromptTokens + totalCompletionTokens;
      document.getElementById('statPrompt').textContent = totalPromptTokens;
      document.getElementById('statCompletion').textContent = totalCompletionTokens;
    } catch(e) {
      clearInterval(timerInterval);
      cur.remove();
      if (e.name === 'AbortError') {
        // Abgebrochen: bisherigen Text behalten (llama-server stoppt, sobald die Verbindung zu ist)
        const elapsed = (Date.now() - t0) / 1000;
        totalElapsed += elapsed;
        totalCompletionTokens += ct;
        document.getElementById('statTime').textContent = elapsed.toFixed(1) + 's';
        document.getElementById('statTimeTotal').textContent = totalElapsed.toFixed(1) + 's';
        const note = document.createElement('div');
        note.style.cssText = 'font-size:.7rem;color:var(--muted);margin-top:4px;';
        note.textContent = '⏹ abgebrochen';
        ac.appendChild(note);
        if (response.trim()) messages.push({role: 'assistant', content: response});
      } else {
        ac.textContent = 'Fehler: ' + e.message;
      }
    }
    currentAbort = null;
    setSendMode(false);
    sendBtn.disabled = !isConnected; inputEl.focus();
  }

  function ttsClean(s) {
    return s.replace(/```[\s\S]*?```/g, ' ').replace(/`([^`]*)`/g, '$1')
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/<[^>]+>/g, ' ').replace(/<\|[^|]*\|>/g, ' ')
      .replace(/[ \t]+/g, ' ').trim();
  }

  function ttsChunks(s) {
    const out = [];
    let cur = '';
    for (const part of s.split(/(?<=[.!?])\s+/)) {
      if ((cur + ' ' + part).trim().length > 2000) { if (cur) out.push(cur.trim()); cur = part; }
      else cur = (cur + ' ' + part).trim();
    }
    if (cur) out.push(cur.trim());
    return out.length ? out : [s.slice(0, 2000)];
  }

  let ttsRun = 0;   // erhöht sich bei Stopp/neuem Vorlesen, alte Läufe brechen ab
  function stopSpeaking() {
    ttsRun++;
    const audio = document.getElementById('ttsAudio');
    audio.onended = null; audio.pause();
  }

  async function loadVoices() {
    const sel = document.getElementById('ttsVoice');
    try {
      const voices = await (await fetch('/api/tts/voices')).json();
      sel.innerHTML = '';
      if (!voices.length) { sel.innerHTML = '<option value="">keine Stimmen</option>'; return; }
      let group = '';
      let og = null;
      voices.forEach(v => {
        if (v.lang !== group) { group = v.lang; og = document.createElement('optgroup'); og.label = v.lang === 'DE' ? 'Deutsch' : 'Englisch'; sel.appendChild(og); }
        const o = document.createElement('option'); o.value = v.id; o.textContent = v.name; og.appendChild(o);
      });
      const saved = localStorage.getItem('ttsVoice');
      if (saved && voices.some(v => v.id === saved)) sel.value = saved;
      sel.addEventListener('change', () => localStorage.setItem('ttsVoice', sel.value));
    } catch { sel.innerHTML = '<option value="">Stimmen nicht ladbar</option>'; }
  }
  loadVoices();

  async function speakText(text) {
    const audio = document.getElementById('ttsAudio');
    stopSpeaking();
    const run = ttsRun;
    try {
      const clean = ttsClean(text);
      if (!clean) return;
      const voice = document.getElementById('ttsVoice').value;
      const wavs = [];
      for (const chunk of ttsChunks(clean)) {
        const r = await fetch('/api/tts', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({text: chunk, voice})
        });
        const d = await r.json();
        if (run !== ttsRun) return;   // inzwischen gestoppt
        if (!d.ok) { console.error('TTS:', d.error); return; }
        wavs.push(d.audio);
      }
      if (run !== ttsRun) return;
      audio.style.display = 'block';
      let i = 0;
      audio.onended = () => {
        i++;
        if (i < wavs.length && run === ttsRun) { audio.src = wavs[i]; audio.play().catch(e => console.error('TTS play:', e)); }
      };
      audio.src = wavs[0];
      await audio.play().catch(e => console.error('TTS play:', e));
      const dl = document.getElementById('ttsDl');
      if (dl) { dl.href = wavs[0]; dl.style.display = ''; }
    } catch (e) { console.error('TTS:', e); }
  }

  function clearChat() {
    messages = []; totalPromptTokens = 0; totalCompletionTokens = 0; totalElapsed = 0;
    clearInterval(timerInterval);
    chatEl.innerHTML = '<div class="empty-state"><div class="big">&#9889;</div>Chat geleert.</div>';
    document.getElementById('statTps').textContent = '--';
    document.getElementById('statTotal').textContent = '0';
    document.getElementById('statPrompt').textContent = '0';
    document.getElementById('statCompletion').textContent = '0';
    document.getElementById('statTime').textContent = '--';
    document.getElementById('statTimeTotal').textContent = '0s';
    document.getElementById('ctxUsed').textContent = '0 / ' + ctxLimit;
    document.getElementById('ctxBar').style.width = '0%';
  }

  function exportChat() {
    if (!messages.length) { alert('Keine Nachrichten zum Exportieren.'); return; }
    let md = '# bagueDev Chat Export\n\n';
    md += '**Datum:** ' + new Date().toLocaleString('de-DE') + '\n\n';
    md += '## Token Statistik\n\n';
    md += '- **Prompt Tokens:** ' + totalPromptTokens + '\n';
    md += '- **Completion Tokens:** ' + totalCompletionTokens + '\n';
    md += '- **Gesamt:** ' + (totalPromptTokens + totalCompletionTokens) + '\n';
    md += '- **Zeit:** ' + totalElapsed.toFixed(1) + 's\n\n';
    md += '## Chatverlauf\n\n';
    const allMsgs = chatEl.querySelectorAll('.msg');
    allMsgs.forEach(m => {
      const role = m.classList.contains('user') ? 'du' : m.classList.contains('assistant') ? 'KI' : 'sys';
      const content = m.querySelector('.msg-content').textContent;
      md += '### ' + role + '\n\n' + content + '\n\n';
    });
    const blob = new Blob([md], {type: 'text/markdown'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'chat-' + Date.now() + '.md';
    a.click();
  }

  connect();
  setInterval(loadSensors, 4000);
  loadSensors();

  async function loadSensors() {
    try {
      const r = await fetch('/api/sensors', {signal: AbortSignal.timeout(5000)});
      const d = await r.json();
      if (!d.ok) return;
      const set = (id, txt, cls, title) => {
        const el = document.getElementById(id);
        el.textContent = txt;
        el.className = 'sensor-value' + (cls ? ' ' + cls : '');
        el.title = title || '';
      };
      const g = d.gpu, pm = d.power;
      if (g) {
        set('senGpu', g.util != null ? g.util + ' %' : '--',
            g.util != null && g.util > 90 ? 'hot' : g.util != null && g.util < 20 ? 'cool' : '');
        set('senGpuMem', g.mem_used != null ? (g.mem_used / 1024).toFixed(1) + ' GB' : '--');
      } else {
        set('senGpu', 'keine GPU');
        set('senGpuMem', '--');
      }
      const noPm = 'Keine Werte: einmalig ./setup_sensors.sh ausführen (sudo powermetrics ohne Passwort)';
      const w = (v, hot) => v != null ? [v.toFixed(1) + ' W', v > hot ? 'hot' : ''] : ['--', ''];
      if (pm) {
        set('senCpuP', ...w(pm.cpu_w, 15));
        set('senGpuP', ...w(pm.gpu_w, 12));
        set('senPkg', ...w(pm.pkg_w, 25), pm.ane_w ? 'davon Neural Engine ' + pm.ane_w.toFixed(1) + ' W' : '');
        const tv = pm.thermal;
        set('senTherm', tv || '--', tv === 'Critical' || tv === 'Heavy' ? 'hot' : tv === 'Serious' || tv === 'Fair' ? 'warm' : tv === 'Nominal' ? 'cool' : '');
        set('senGpuMhz', pm.gpu_mhz ? pm.gpu_mhz + ' MHz' : '--');
      } else {
        ['senCpuP','senGpuP','senPkg','senTherm','senGpuMhz'].forEach(id => set(id, '--', '', noPm));
      }
      const gb = mb => (mb / 1024).toFixed(1);
      if (d.ram_free != null && d.ram_total) {
        const pct = Math.round(d.ram_free / d.ram_total * 100);
        set('senRam', gb(d.ram_free) + ' / ' + gb(d.ram_total) + ' GB', pct < 10 ? 'hot' : pct > 40 ? 'cool' : '');
      } else set('senRam', '--');
      set('senRamLlama', d.ram_llama != null ? gb(d.ram_llama) + ' GB' : '--');
      set('senCpu', d.cpu_load != null ? d.cpu_load + ' %' : '--',
          d.cpu_load != null && d.cpu_load > 90 ? 'hot' : d.cpu_load != null && d.cpu_load < 30 ? 'cool' : '');
    } catch {}
  }

function showAbout() { document.getElementById('aboutOverlay').classList.add('show'); }
function hideAbout() { document.getElementById('aboutOverlay').classList.remove('show'); }
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideAbout(); });
</script>

<div class="overlay" id="aboutOverlay" onclick="if(event.target===this)hideAbout()">
  <div class="modal">
    <button class="modal-close" onclick="hideAbout()">✕</button>
    <div class="modal-title">bagueDev Chat</div>
    <div class="modal-sub">Developed by bagueDev</div>
    <div class="modal-links">
      <a href="https://github.com/bagueDev" target="_blank" rel="noopener">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z"/></svg>
        github.com/bagueDev
      </a>
      <a href="https://youtube.com/@bagueDev" target="_blank" rel="noopener">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 00-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 00.502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 002.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 002.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
        youtube.com/@bagueDev
      </a>
    </div>
    <div class="modal-section">Frameworks</div>
    <div class="modal-grid">
      <span class="cat">Inference</span><span class="val">llama.cpp · Metal</span>
      <span class="cat">GPU</span><span class="val">Apple Silicon (M1–M6) · Unified Memory</span>
      <span class="cat">Server</span><span class="val">Python http.server (nur Standardbibliothek)</span>
      <span class="cat">Sprache</span><span class="val">macOS say (offline)</span>
      <span class="cat">Basis</span><span class="val">bagueDev Community Launcher (V.I.N.CENT)</span>
    </div>
  </div>
</div>
</body>
</html>"""

# Alte Launcher-Werte auf gültige llama.cpp-Namen abbilden ("draft"/"ngram" kennt llama-server nicht
# und bricht mit "unknown speculative type" ab).
SPEC_ALIASES = {"draft": "draft-simple", "ngram": "ngram-simple"}

def _generate_modelfile_ini(preset_path, models_dir, body):
    """Generiert eine modelfile.ini aus aktuellen Einstellungen für Router-Modus."""
    # Alle models_dirs rekursiv scannen (nicht nur das erste)
    gguf_files = []
    seen_names = set()
    for d in models_dirs:
        p = Path(d)
        if p.exists():
            for f in sorted(p.rglob("*.gguf")):
                if f.name.startswith("mtp-"):
                    continue
                if f.name not in seen_names:
                    seen_names.add(f.name)
                    gguf_files.append(f)
    gguf_files.sort(key=lambda f: f.name)
    
    ctx = body.get("ctx_size", 4096)
    cache_k = body.get("cache_type_k", "q4_0")
    cache_v = body.get("cache_type_v", "q4_0")
    batch = body.get("batch_size", 512)
    ubatch = body.get("ubatch_size", 512)
    mt = body.get("max_tokens", 2048)
    temp = body.get("sampling_temp", 0.80)
    top_p = body.get("sampling_top_p", 0.95)
    top_k = body.get("sampling_top_k", 40)
    repeat = body.get("sampling_repeat", 1.00)
    reasoning = body.get("reasoning", "deepseek")
    ngl = body.get("ngl", 99)
    cpu_moe = body.get("n_cpu_moe", 15) if body.get("cpu_moe", False) else None
    spec_type = SPEC_ALIASES.get(body.get("spec_type", "none"), body.get("spec_type", "none"))
    spec_n_max = body.get("spec_draft_n_max", 4)
    model_draft = body.get("model_draft", "")
    chat_template = body.get("chat_template", "")
    use_jinja = body.get("use_jinja", True)
    
    lines = []
    # Globale Defaults
    lines.append("[*]")
    lines.append(f"ngl = {ngl}")
    lines.append(f"ctx-size = {ctx}")
    lines.append(f"cache-type-k = {cache_k}")
    lines.append(f"cache-type-v = {cache_v}")
    lines.append(f"batch-size = {batch}")
    lines.append(f"ubatch-size = {ubatch}")
    lines.append(f"n-predict = {mt}")
    lines.append(f"temp = {temp}")
    lines.append(f"top-p = {top_p}")
    lines.append(f"top-k = {top_k}")
    lines.append(f"repeat-penalty = {repeat}")
    lines.append(f"reasoning-format = {reasoning}")
    if use_jinja:
        lines.append("jinja = true")
    if cpu_moe is not None:
        lines.append(f"n-cpu-moe = {cpu_moe}")
    if spec_type and spec_type != "none":
        lines.append(f"spec-type = {spec_type}")
        lines.append(f"spec-draft-n-max = {spec_n_max}")
        if model_draft:
            lines.append(f"model-draft = {model_draft}")
        if spec_type == "ngram-mod":
            lines.append("spec-ngram-mod-n-match = 24")
            lines.append("spec-ngram-mod-n-min = 48")
            lines.append("spec-ngram-mod-n-max = 64")
    lines.append("")
    
    # Per-Modell Sektionen
    for gguf in gguf_files:
        name = gguf.stem
        lines.append(f"[{name}]")
        lines.append(f"model = {gguf}")
        if chat_template == "qwen":
            lines.append(f"chat-template-file = {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'qwen_fixed.jinja')}")
        elif chat_template == "gemma":
            lines.append(f"chat-template-file = {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gemma_fixed.jinja')}")
        elif chat_template == "gptoss":
            lines.append(f"chat-template-file = {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gptoss_fixed.jinja')}")
        lines.append("")
    
    with open(preset_path, 'w', encoding='utf-8') as f:
        f.write("\n".join(lines))
    print(f"✅ modelfile.ini generiert: {preset_path} ({len(gguf_files)} Modelle)")

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): pass

    def send_json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        _cors_headers(self)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global models_dirs
        path = self.path.split("?")[0]

        if path == "/":
            body = (HTML_LAUNCHER.replace("__THREADS_BATCH__", str(CPU_PERF))
                    .replace("__THREADS__", str(CPU_PERF)).encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif path == "/chat":
            body = HTML_CHAT.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif path == "/api/browse":
            if not _is_origin_allowed(self):
                self.send_json({"ok": False, "error": "Fremde Origin blockiert"}, 403)
                return
            from urllib.parse import parse_qs, urlparse
            req = parse_qs(urlparse(self.path).query).get("path", [""])[0].strip()
            home = os.path.expanduser("~")
            start = req or (models_dirs[0] if models_dirs else "") or home
            try:
                p = Path(start).expanduser().resolve()
                while not p.is_dir() and p != p.parent:
                    p = p.parent
            except (OSError, RuntimeError):
                self.send_json({"ok": False, "error": "Ungültiger Pfad: " + start})
                return

            def _count_gguf(d):
                try:
                    with os.scandir(d) as it:
                        return sum(1 for e in it if e.name.lower().endswith(".gguf") and e.is_file())
                except OSError:
                    return 0

            dirs = []
            try:
                with os.scandir(p) as it:
                    for e in it:
                        if e.name.startswith("."):
                            continue
                        try:
                            if e.is_dir():
                                dirs.append(e.name)
                        except OSError:
                            continue
            except PermissionError:
                self.send_json({"ok": False, "error": "Keine Berechtigung für: " + str(p)})
                return
            except OSError as e:
                self.send_json({"ok": False, "error": "Ordner nicht lesbar: " + str(e)})
                return
            dirs.sort(key=str.lower)
            dirs = [{"name": n, "gguf": _count_gguf(p / n)} for n in dirs[:500]]
            files = []
            if parse_qs(urlparse(self.path).query).get("files", [""])[0] == "1":
                try:
                    with os.scandir(p) as it:
                        for e in it:
                            if (not e.name.startswith(".") and e.name.lower().endswith(".gguf")
                                    and e.is_file()):
                                mb = e.stat().st_size / 1048576
                                files.append({"name": e.name,
                                              "size": f"{mb/1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"})
                except OSError:
                    pass
                files.sort(key=lambda f: f["name"].lower())
            roots = [r for r in (home, "/Volumes", "/") if os.path.isdir(r)]
            self.send_json({
                "ok": True,
                "path": str(p),
                "parent": str(p.parent) if p.parent != p else None,
                "dirs": dirs,
                "gguf_here": _count_gguf(p),
                "files": files[:500],
                "roots": roots,
            })

        elif path == "/api/models":
            models = []
            seen = set()
            for d in models_dirs:
                p = Path(d)
                if p.exists():
                    for f in sorted(p.glob("*.gguf")):
                        if f.name.startswith("mtp-"):
                            continue
                        if f.name not in seen:
                            seen.add(f.name)
                            size_mb = f.stat().st_size / (1024 * 1024)
                            size_str = f"{size_mb/1024:.1f} GB" if size_mb >= 1024 else f"{size_mb:.0f} MB"
                            models.append({"name": f.name, "path": str(f), "size": size_str, "dir": d})
            self.send_json(models)

        elif path == "/api/mtp-models":
            mtp_models = []
            seen = set()
            for d in models_dirs:
                p = Path(d)
                if p.exists():
                    for f in sorted(p.glob("mtp-*.gguf")):
                        if f.name not in seen:
                            seen.add(f.name)
                            mtp_models.append({"name": f.name, "path": str(f)})
            self.send_json(mtp_models)

        elif path == "/api/dirs":
            self.send_json(models_dirs)

        elif path == "/api/status":
            global server_process
            running = server_process is not None and server_process.poll() is None
            lines = []
            while log_pending and len(lines) < 50:
                lines.append(log_pending.popleft())
            log_line = "\n".join(lines)
            model = ("Router-Modus" if running and globals().get("_router_mode", False)
                     else (_current_model if running else ""))
            foreign = None if running else foreign_llama_server(SERVER_PORT)
            if foreign:
                running, model = True, (foreign["model"] or "llama-server") + " (extern)"
            self.send_json({
                "running": running,
                "port": SERVER_PORT,
                "model": model,
                "external": bool(foreign),
                "log_line": log_line,
            })

        elif path == "/api/sensors":
            self.send_json(mac_sensors())

        elif path == "/api/gpu/status":
            mtl = metal_device()
            ram_total = _sysctl_int("hw.memsize")
            self.send_json({
                "metal": mtl,
                "ram_total_mb": round(ram_total / 1048576) if ram_total else None,
                "cpu_perf": CPU_PERF,
                "cpu_eff": CPU_EFF,
                "sensors": powermetrics() is not None,
                "server_host": SERVER_HOST,
            })

        elif path == "/api/tts/voices":
            self.send_json(mac_voices())

        elif path == "/api/builds":
            self.send_json([{"name": b["name"], "version": b["version"]} for b in BUILDS])

        elif path == "/api/logs":
            self.send_json({"lines": list(log_buffer)})

        elif self.path == "/api/config":
            self.send_json({"models_dirs": models_dirs})

        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        global server_process, SERVER_PORT, models_dirs, _current_model

        if self.path.startswith("/api/"):
            if not _is_origin_allowed(self):
                self.send_json({"ok": False, "error": "Fremde Origin blockiert"}, 403)
                return
            ctype = self.headers.get("Content-Type", "")
            if "application/json" not in ctype and self.path in ("/api/start", "/api/stop", "/api/dirs/add", "/api/dirs/remove"):
                self.send_json({"ok": False, "error": "Content-Type application/json erforderlich"}, 403)
                return

        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length)) if length else {}
        except:
            self.send_json({"ok": False, "error": "Ungültiges JSON"}, 400)
            return

        if self.path == "/api/start":
            build = _build_for(body.get("build", ""))
            server_bin = build["server"]
            with proc_lock:
                _stop_process(server_process)
            SERVER_PORT = body.get("port", 8080)
            foreign = foreign_llama_server(SERVER_PORT)
            if foreign:
                stop_foreign(foreign["pid"])
            cache_type_k = body.get("cache_type_k", "q4_0")
            cache_type_v = body.get("cache_type_v", "q4_0")
            # Gemma (auch Finetunes wie Nemotron-E4B) liefert mit quantisiertem KV-Cache
            # Unsinn oder stürzt ab -> f16 erzwingen. Architektur aus dem GGUF lesen, nicht aus dem Namen.
            model_path = body.get("model", "")
            arch = gguf_architecture(model_path) if model_path else None
            force_f16 = (arch or "").startswith("gemma") or "gemma" in Path(model_path).name.lower()
            if force_f16 and (cache_type_k != "f16" or cache_type_v != "f16"):
                cache_type_k = cache_type_v = "f16"
            # Flash Attention: "auto" | "on" | "off" (alte Clients schicken true/false)
            # Standard "auto": auf Metal ist Flash Attention schnell und spart Speicher für den KV-Cache
            flash_attn = body.get("flash_attn", "auto")
            if flash_attn is True:
                flash_attn = "on"
            elif flash_attn is False:
                flash_attn = "off"
            elif flash_attn not in ("auto", "on", "off"):
                flash_attn = "auto"
            # Quantisierter V-Cache geht in llama.cpp nur mit Flash Attention
            # ("quantized V cache requires flash_attn") -> bei "aus" V auf f16 stellen statt Startabbruch
            fa_fixed_v = flash_attn == "off" and cache_type_v != "f16"
            if fa_fixed_v:
                cache_type_v = "f16"
            # Apple Silicon: Metal ist immer da und wird von llama-server automatisch genutzt.
            # Nur falls kein Metal-Gerät gefunden wird (z. B. falscher Build): reiner CPU-Modus.
            mtl = metal_device()
            gpu_available = mtl is not None
            ngl = body.get("ngl", 99) if gpu_available else 0
            device_flag = [] if gpu_available else ["--device", "none"]
            threads = body.get("threads", CPU_PERF)
            threads_batch = body.get("threads_batch", CPU_PERF)
            batch_size = body.get("batch_size", 512)
            ubatch_size = body.get("ubatch_size", 512)
            mcp_proxy = body.get("mcp_proxy", False)
            mcp_flag = ["--webui-mcp-proxy"] if mcp_proxy else []
            spec_type = SPEC_ALIASES.get(body.get("spec_type", "none"), body.get("spec_type", "none"))
            spec_flag = []
            if spec_type and spec_type != "none":
                spec_flag += ["--spec-type", spec_type, "--spec-draft-n-max", str(body.get("spec_draft_n_max", 4))]
                model_draft = body.get("model_draft", "")
                if model_draft:
                    spec_flag += ["-md", model_draft]
                if spec_type == "ngram-mod":
                    spec_flag += ["--spec-ngram-mod-n-match", "24", "--spec-ngram-mod-n-min", "48", "--spec-ngram-mod-n-max", "64"]
            
            # Validierungswarnung: MTP mit non-MTP-Draft
            model_draft = body.get("model_draft", "")
            if spec_type == "draft-mtp" and model_draft and "mtp" not in model_draft.lower():
                print(f"⚠️  MTP benötigt einen MTP-Head (mtp-*.gguf), kein reguläres Draft-Modell: {model_draft}")
            moe_flag = []
            if body.get("cpu_moe", False):
                try:
                    n_cpu_moe = max(0, int(body.get("n_cpu_moe", 15)))
                except:
                    n_cpu_moe = 15
                moe_flag += ["--n-cpu-moe", str(n_cpu_moe)]
            use_jinja = body.get("use_jinja", True)
            router_mode = body.get("router_mode", False)
            globals()["_router_mode"] = router_mode
            if router_mode:
                # Bestes Verzeichnis für Router-Modus: das mit den meisten .gguf-Dateien
                _best_dir = body.get("models_dir") or ""
                if not _best_dir:
                    _best_count = 0
                    for d in models_dirs:
                        p = Path(d)
                        if p.exists():
                            _c = len([f for f in p.rglob("*.gguf") if not f.name.startswith("mtp-")])
                            if _c > _best_count:
                                _best_count = _c
                                _best_dir = d
                if not _best_dir and models_dirs:
                    _best_dir = models_dirs[0]
                models_dir = _best_dir
                models_max = body.get("models_max", 1)
                models_preset = body.get("models_preset", "")
                cmd = [
                    server_bin,
                    "--models-dir",   models_dir,
                    "--models-max",   str(models_max),
                ]
                if models_preset:
                    cmd += ["--models-preset", models_preset]
                cmd += [
                    "-ngl",           str(ngl),
                    "--ctx-size",     str(body.get("ctx_size", 4096)),
                    "--threads",      str(threads),
                    "--threads-batch", str(threads_batch),
                    "--port",         str(SERVER_PORT),
                    "--host",         SERVER_HOST,
                    "--cache-type-k", cache_type_k,
                    "--cache-type-v", cache_type_v,
                    "--batch-size",   str(batch_size),
                    "--ubatch-size",  str(ubatch_size),
                    "--n-predict", str(body.get("max_tokens", 2048)),
                ] + device_flag + mcp_flag + moe_flag
                # spec_flag only if no per-model INI (global default)
                if not models_preset:
                    cmd += spec_flag
            else:
                cmd = [
                    server_bin,
                    "-m",             body["model"],
                    "-ngl",           str(ngl),
                    "--ctx-size",     str(body.get("ctx_size", 4096)),
                    "--threads",      str(threads),
                    "--threads-batch", str(threads_batch),
                    "--port",         str(SERVER_PORT),
                    "--host",         SERVER_HOST,
                    "--cache-type-k", cache_type_k,
                    "--cache-type-v", cache_type_v,
                    "--batch-size",   str(batch_size),
                    "--ubatch-size",  str(ubatch_size),
                    "--n-predict", str(body.get("max_tokens", 2048)),
                ] + device_flag + mcp_flag + spec_flag + moe_flag
            reasoning = body.get("reasoning", "deepseek")
            chat_template = body.get("chat_template", "")
            if chat_template == "gptoss":
                reasoning = "none"
            if reasoning in ("auto", "none", "deepseek", "deepseek-legacy"):
                cmd += ["--reasoning-format", reasoning]
            base = os.path.dirname(os.path.abspath(__file__))
            if chat_template == "gptoss":
                cmd += ["--chat-template-file", os.path.join(base, "gptoss_fixed.jinja")]
            elif chat_template == "qwen":
                cmd += ["--chat-template-file", os.path.join(base, "qwen_fixed.jinja")]
            elif chat_template == "gemma":
                cmd += ["--chat-template-file", os.path.join(base, "gemma_fixed.jinja")]
            elif use_jinja:
                cmd += ["--jinja"]
            sampling_preset = body.get("sampling_preset", "default")
            if sampling_preset == "custom":
                cmd += ["--temp", str(body.get("sampling_temp", 0.80)),
                        "--repeat-penalty", str(body.get("sampling_repeat", 1.00)),
                        "--top-k", str(body.get("sampling_top_k", 40)),
                        "--top-p", str(body.get("sampling_top_p", 0.95))]
                extra = body.get("sampling_extra", "").strip()
                if extra:
                    cmd += shlex.split(extra)
            elif sampling_preset != "default":
                _sp = {
                    "chat":     (0.70, 1.10, 40,  0.90),
                    "creative": (0.90, 1.15, 60,  0.95),
                    "code":     (0.50, 1.15, 30,  0.85),
                }
                if sampling_preset in _sp:
                    t, r, k, p = _sp[sampling_preset]
                    cmd += ["--temp", str(t), "--repeat-penalty", str(r), "--top-k", str(k), "--top-p", str(p)]
            cmd += ["--flash-attn", flash_attn]
            # Chat-Seite des Launchers (http://localhost:<Launcher-Port>) darf llama-server abfragen.
            # Neue Builds (ab ~b12800) lassen bei --host 127.0.0.1 sonst nur Anfragen von der eigenen
            # WebUI zu (403 für fremde Origins). Nur EINE Origin: eine Liste mit Komma schickt
            # llama-server unverändert als Access-Control-Allow-Origin zurück, das lehnen Browser ab.
            cmd += ["--cors-origins", f"http://localhost:{LAUNCHER_PORT}"]
            # Router-Modus: modelfile.ini generieren falls kein Preset angegeben
            if body.get("router_mode", False) and not body.get("models_preset", ""):
                # Bestes Verzeichnis für Router-Modus: das mit den meisten .gguf-Dateien
                _best_dir = body.get("models_dir") or ""
                if not _best_dir:
                    _best_count = 0
                    for d in models_dirs:
                        p = Path(d)
                        if p.exists():
                            _c = len([f for f in p.rglob("*.gguf") if not f.name.startswith("mtp-")])
                            if _c > _best_count:
                                _best_count = _c
                                _best_dir = d
                if not _best_dir and models_dirs:
                    _best_dir = models_dirs[0]
                models_dir = _best_dir
                preset_path = os.path.join(LAUNCHER_DIR, "modelfile.ini")
                _generate_modelfile_ini(preset_path, models_dir, body)
                cmd += ["--models-preset", preset_path]
            if not os.path.isfile(server_bin):
                self.send_json({"ok": False, "error": "llama-server nicht gefunden: " + server_bin}, 500)
                return
            log_pending.clear()
            log_buffer.clear()
            _note("llama.cpp: " + build["name"] + (" (" + build["version"] + ")" if build["version"] else ""))
            _bv = re.match(r"b(\d+)", build["version"] or "")
            if (arch or "").startswith("inkling") and _bv and int(_bv.group(1)) < 12849:
                _note("⚠ Inkling braucht einen neueren Build (≥ b12849) – unter 'llama.cpp Build' wählen.")
            _note("GPU: " + (mtl["desc"] + " → Metal (" + mtl["name"] + ", " + str(mtl["total_mb"]) + " MiB nutzbar)"
                             if gpu_available else "kein Metal-Gerät gefunden → CPU-Modus (--device none, -ngl 0)"))
            if fa_fixed_v:
                _note("Flash Attention aus → Cache V auf f16 gesetzt "
                                   "(quantisierter V-Cache geht nur mit Flash Attention).")
            if force_f16:
                _note("Architektur " + (arch or "gemma") + " → KV-Cache auf f16 gesetzt "
                                   "(q4_0/q8_0 liefert bei Gemma unbrauchbare Antworten).")
            try:
                with proc_lock:
                    server_process = subprocess.Popen(
                        cmd, stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        cwd=build["root"] if os.path.isdir(build["root"]) else None,
                    )
                _current_model = Path(body.get("model", "")).name
                threading.Thread(target=_drain_stderr, args=(server_process,), daemon=True).start()
                self.send_json({"ok": True, "gpu": gpu_available})
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)}, 500)

        elif self.path == "/api/stop":
            with proc_lock:
                _stop_process(server_process)
            globals()["_router_mode"] = False
            # llama-server, den ein früherer Launcher hinterlassen hat, ebenfalls beenden
            foreign = foreign_llama_server(SERVER_PORT)
            if foreign and not stop_foreign(foreign["pid"]):
                self.send_json({"ok": False, "error": "Fremder llama-server (PID %d) konnte nicht beendet werden"
                                                      % foreign["pid"]})
                return
            self.send_json({"ok": True})

        elif self.path == "/api/model-info":
            path = body.get("path", "")
            if not path.endswith(".gguf") or not os.path.isfile(path):
                self.send_json({"ok": False, "error": "Keine GGUF-Datei"})
                return
            self.send_json(model_info(path))

        elif self.path == "/api/fit-check":
            model_path = body.get("model", "")
            if not model_path.endswith(".gguf") or not os.path.isfile(model_path):
                self.send_json({"available": False, "reason": "Kein Modell gewählt"})
                return
            # dieselben Anpassungen wie /api/start, damit die Prognose zum echten Start passt
            ck, cv = body.get("cache_type_k", "f16"), body.get("cache_type_v", "f16")
            arch = gguf_architecture(model_path)
            if (arch or "").startswith("gemma") or "gemma" in Path(model_path).name.lower():
                ck = cv = "f16"
            fa = body.get("flash_attn", "auto")
            fa = fa if fa in ("auto", "on", "off") else "auto"
            if fa == "off" and cv != "f16":
                cv = "f16"
            spec = SPEC_ALIASES.get(body.get("spec_type", "none"), body.get("spec_type", "none"))
            try:
                params = {
                    "build": _build_for(body.get("build", "")), "model": model_path,
                    "ctx": int(body.get("ctx_size", 4096)), "cache_k": ck, "cache_v": cv,
                    "flash_attn": fa, "batch": int(body.get("batch_size", 512)),
                    "ubatch": int(body.get("ubatch_size", 512)), "ngl": int(body.get("ngl", 99)),
                    "n_cpu_moe": max(0, int(body.get("n_cpu_moe", 0))) if body.get("cpu_moe") else 0,
                    "draft": body.get("model_draft", "") if spec in ("draft-mtp", "draft-simple") else "",
                }
            except (TypeError, ValueError):
                self.send_json({"available": False, "reason": "Ungültige Werte"})
                return
            res = fit_check(params)
            res["moe"] = bool(model_info(model_path).get("experts"))
            self.send_json(res)

        elif self.path == "/api/mtp-for-model":
            # passenden MTP-Kopf im Modellordner finden: mtp-<Basisname>.gguf, wobei der
            # Modellname mit dem Basisnamen beginnt (gemma-4-26B-A4B-it-UD-Q4_K_M -> mtp-gemma-4-26B-A4B-it)
            model = Path(body.get("path", ""))
            best = ""
            stem = model.name.lower()[:-5] if model.name.lower().endswith(".gguf") else model.name.lower()
            try:
                for f in model.parent.glob("mtp-*.gguf"):
                    core = f.name.lower()[4:-5]
                    if core and stem.startswith(core) and len(core) > len(Path(best).name) - 9:
                        best = str(f)
            except OSError:
                pass
            self.send_json({"path": best})

        elif self.path == "/api/file-exists":
            p = body.get("path", "")
            self.send_json({"exists": os.path.isfile(p)})

        elif self.path == "/api/dirs/add":
            path = body.get("path", "").strip()
            if not path:
                self.send_json({"ok": False, "error": "Kein Pfad angegeben"})
                return
            p = Path(path)
            if not p.exists():
                self.send_json({"ok": False, "error": "Verzeichnis nicht gefunden: " + path})
                return
            if path not in models_dirs:
                models_dirs.append(path)
            self.send_json({"ok": True, "dirs": models_dirs})

        elif self.path == "/api/dirs/remove":
            path = body.get("path", "")
            if path in models_dirs and len(models_dirs) > 1:
                models_dirs.remove(path)
            self.send_json({"ok": True, "dirs": models_dirs})

        elif self.path == "/api/tts":
            try:
                wav = mac_tts(body.get("text", ""), body.get("voice", ""))
                self.send_json({"ok": True,
                                "audio": "data:audio/wav;base64," + base64.b64encode(wav).decode()})
            except ValueError as e:
                self.send_json({"ok": False, "error": str(e)})
            except Exception:
                self.send_json({"ok": False, "error": "TTS fehlgeschlagen."}, 500)

        else:
            self.send_response(404)
            self.end_headers()

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        self.send_response(200 if not origin or origin in ALLOWED_ORIGINS else 403)
        _cors_headers(self)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

def main():
    import platform
    if sys.platform != "darwin" or platform.machine() != "arm64":
        sys.exit("Diese Version ist für macOS auf Apple Silicon (M1–M6). "
                 "Für Intel-Macs mit AMD-eGPU: https://github.com/bagueDev/Vega56-64-MacOs-LLAMA.CPP-Launcher")
    print(f"bagueDev Community Launcher for macOS ARM v{VERSION}  ->  http://localhost:{LAUNCHER_PORT}")
    print(f"Modelle:      {', '.join(models_dirs)}")
    if not BUILDS:
        print(f"⚠️  llama-server nicht gefunden: {LLAMA_SERVER} – Pfad in config.json prüfen")
    for b in BUILDS:
        print(f"llama.cpp:    {b['name']} {b['version']}  ({b['server']})")
    mtl = metal_device()
    print("GPU:          " + (f"{mtl['desc']} · Metal {mtl['name']} · {mtl['total_mb']} MiB nutzbar"
                              if mtl else "kein Metal-Gerät gefunden → CPU-Modus"))
    print(f"CPU:          {CPU_PERF} P-Kerne + {CPU_EFF} E-Kerne")
    print("Sensoren:     " + ("powermetrics aktiv" if powermetrics() is not None
                              else "ohne Leistungswerte – einmalig ./setup_sensors.sh ausführen"))
    print(f"llama-server: Host {SERVER_HOST}" + ("  (im LAN erreichbar)" if SERVER_HOST == "0.0.0.0" else ""))
    print("Ctrl+C zum Beenden\n")

    httpd = http.server.HTTPServer(("localhost", LAUNCHER_PORT), Handler)

    def _on_signal(signum, frame):
        raise KeyboardInterrupt
    # kill / Terminal-Fenster schließen: wie Ctrl+C, damit llama-server nicht verwaist weiterläuft
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGHUP, _on_signal)

    def open_browser():
        import time
        time.sleep(0.8)
        webbrowser.open(f"http://localhost:{LAUNCHER_PORT}")

    threading.Thread(target=open_browser, daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nBeende...")
        _stop_process(server_process)
        httpd.server_close()

if __name__ == "__main__":
    main()
