"""Slicer Web — fatia modelos com o PrusaSlicer (CLI) e envia o G-code para Moonraker/OctoPrint."""
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import threading
import time
import urllib.request
from functools import wraps
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request, send_file

DATA = Path(os.environ.get("DATA_DIR", "/data"))
MODELS, GCODE, PROFILES = DATA / "models", DATA / "gcode", DATA / "profiles"
USER = os.environ.get("APP_USER", "admin")
PASSWORD = os.environ.get("APP_PASSWORD", "")
TIMEOUT = int(os.environ.get("SLICE_TIMEOUT", "900"))
KEEP_DAYS = int(os.environ.get("KEEP_DAYS", "14"))
SLICER = shlex.split(os.environ.get("SLICER_CMD", "xvfb-run -a prusa-slicer"))
MODEL_EXT = {".stl", ".3mf", ".obj", ".amf", ".step", ".stp"}

for d in (MODELS, GCODE, PROFILES / "printer", PROFILES / "print", PROFILES / "filament"):
    d.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024
lock = threading.Lock()


def auth_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if PASSWORD:
            au = request.authorization
            if not au or au.username != USER or au.password != PASSWORD:
                return Response("Autenticação necessária", 401, {"WWW-Authenticate": 'Basic realm="Slicer Web"'})
        return f(*a, **kw)
    return wrapper


def printers():
    p = DATA / "printers.json"
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except json.JSONDecodeError as e:
        return {"_error": f"printers.json inválido: {e}"}
    return {k: v for k, v in cfg.items() if not k.startswith("_")}


def profile_list(kind):
    return sorted(f.name for f in (PROFILES / kind).glob("*.ini"))


def profile_path(kind, name):
    p = (PROFILES / kind / os.path.basename(name or ""))
    if not p.is_file():
        abort(400, f"Perfil {kind} não encontrado: {name}")
    return p


def ini_value(path, key):
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(rf"^\s*{re.escape(key)}\s*=\s*(.*)$", line)
        if m:
            return m.group(1).strip()
    return None


PROFILE_KEYS = {
    "print": ["layer_height", "first_layer_height", "perimeters", "top_solid_layers", "bottom_solid_layers",
              "fill_density", "fill_pattern", "brim_width", "skirts", "perimeter_speed", "infill_speed"],
    "filament": ["filament_type", "temperature", "first_layer_temperature", "bed_temperature",
                 "first_layer_bed_temperature", "min_fan_speed", "max_fan_speed"],
}


def profile_values(kind):
    out = {}
    for name in profile_list(kind):
        path = PROFILES / kind / name
        out[name] = {k: v for k in PROFILE_KEYS[kind] if (v := ini_value(path, k)) is not None}
        first = path.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        out[name]["_note"] = first[0].lstrip("# ").strip() if first and first[0].startswith("#") else ""
    return out


def bed_center(printer_ini):
    shape = ini_value(printer_ini, "bed_shape") or "0x0,200x0,200x200,0x200"
    pts = [tuple(map(float, p.split("x"))) for p in shape.split(",")]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)


def model_meta(mid):
    if not re.fullmatch(r"[a-z0-9]{12}", mid or ""):
        abort(400, "id inválido")
    m = MODELS / f"{mid}.json"
    if not m.exists():
        abort(404, "Modelo não encontrado (pode ter sido limpo)")
    return json.loads(m.read_text())


def cleanup():
    lim = time.time() - KEEP_DAYS * 86400
    for d in (MODELS, GCODE):
        for f in d.iterdir():
            if f.stat().st_mtime < lim:
                f.unlink(missing_ok=True)


def store_model(filename, data):
    ext = Path(filename).suffix.lower()
    if ext not in MODEL_EXT:
        abort(400, f"Formato não suportado ({ext}). Usa STL, 3MF, OBJ, AMF ou STEP.")
    mid = secrets.token_hex(6)
    (MODELS / f"{mid}{ext}").write_bytes(data)
    meta = {"id": mid, "name": Path(filename).stem[:80], "ext": ext, "size": len(data), "time": int(time.time())}
    (MODELS / f"{mid}.json").write_text(json.dumps(meta))
    cleanup()
    return meta


def parse_gcode_stats(path):
    stats, tail = {}, b""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 60000))
        tail = f.read().decode("utf-8", "replace")
    pats = {"time": r"estimated printing time \(normal mode\) = (.+)", "filament_g": r"filament used \[g\] = ([\d.]+)",
            "filament_mm": r"filament used \[mm\] = ([\d.]+)", "cost": r"filament cost = ([\d.]+)",
            "layer_height": r"^; layer_height = ([\d.]+)", "fill": r"^; fill_density = (\S+)",
            "temp": r"^; temperature = (\d+)", "bed": r"^; bed_temperature = (\d+)", "filament_type": r"^; filament_type = (\S+)"}
    for k, p in pats.items():
        m = re.search(p, tail, re.M)
        if m:
            stats[k] = m.group(1).strip()
    with open(path, "rb") as f:
        stats["layers"] = sum(1 for line in f if line.startswith(b";AFTER_LAYER_CHANGE") or line.startswith(b";LAYER_CHANGE"))
    stats["size"] = size
    # primeiras linhas executáveis (o G-code inicial que vai para a impressora)
    start = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith((";LAYER_CHANGE", ";AFTER_LAYER_CHANGE", ";BEFORE_LAYER_CHANGE")) and start:
                break
            t = line.strip()
            if t and not t.startswith(";"):
                start.append(t)
            if len(start) >= 40:
                break
    stats["start_gcode"] = start
    m = re.search(r"^\s*([A-Z_][A-Z0-9_]*START[A-Z0-9_]*)\b", "\n".join(start), re.M)
    stats["start_macro"] = m.group(1) if m else None
    return stats


# ---------------------------------------------------------------- páginas
@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/")
@auth_required
def index():
    return render_template("index.html")


@app.get("/api/config")
@auth_required
def config():
    prs = printers()
    out = {"printers": [], "print": profile_list("print"), "filament": profile_list("filament"),
           "values": {"print": profile_values("print"), "filament": profile_values("filament")},
           "printer_profiles": profile_list("printer"), "error": prs.pop("_error", None) if "_error" in prs else None}
    for key, p in prs.items():
        prof = PROFILES / "printer" / p.get("profile", "")
        cx, cy, w, h = bed_center(prof) if prof.is_file() else (0, 0, 0, 0)
        out["printers"].append({"id": key, "name": p.get("name", key), "profile": p.get("profile"),
                                "default_filament": p.get("default_filament"), "can_send": p.get("type") in ("moonraker", "octoprint") and bool(p.get("url")) and "XXX" not in p.get("url", ""),
                                "type": p.get("type", "none"), "bed": [w, h], "ok": prof.is_file()})
    if not out["printers"]:  # sem printers.json: usa os perfis diretamente
        for f in out["printer_profiles"]:
            cx, cy, w, h = bed_center(PROFILES / "printer" / f)
            out["printers"].append({"id": f, "name": f[:-4], "profile": f, "can_send": False, "type": "none", "bed": [w, h], "ok": True})
    return jsonify(out)


@app.post("/api/models")
@auth_required
def upload_model():
    """Multipart (campo 'file') ou corpo binário com ?name=peca.stl (usado pelo OpenSCAD Web)."""
    if "file" in request.files:
        f = request.files["file"]
        meta = store_model(f.filename, f.read())
    else:
        meta = store_model(request.args.get("name", "modelo.stl"), request.get_data())
    return jsonify({"ok": True, **meta})


@app.get("/api/models/<mid>")
@auth_required
def get_model(mid):
    return jsonify(model_meta(mid))


@app.get("/api/models/<mid>/file")
@auth_required
def model_file(mid):
    meta = model_meta(mid)
    return send_file(MODELS / f"{mid}{meta['ext']}", download_name=meta["name"] + meta["ext"], max_age=0)


@app.get("/api/models")
@auth_required
def list_models():
    items = [json.loads(f.read_text()) for f in MODELS.glob("*.json")]
    return jsonify(sorted(items, key=lambda m: m["time"], reverse=True)[:30])


@app.post("/api/slice")
@auth_required
def slice_model():
    b = request.get_json(force=True) or {}
    meta = model_meta(b.get("model"))
    pr = next((p for p in config().get_json()["printers"] if p["id"] == b.get("printer")), None)
    if not pr:
        abort(400, "Impressora desconhecida")
    pini = profile_path("printer", pr["profile"])
    cmd = SLICER + ["--export-gcode", "--load", str(pini), "--load", str(profile_path("print", b.get("print"))),
                    "--load", str(profile_path("filament", b.get("filament")))]
    o = b.get("overrides") or {}

    def num(k, lo, hi):
        try:
            v = float(o[k])
        except (KeyError, TypeError, ValueError):
            return None
        return min(max(v, lo), hi)

    if (v := num("layer_height", 0.04, 0.6)) is not None:
        cmd += ["--layer-height", f"{v:g}"]
    if (v := num("fill_density", 0, 100)) is not None:
        cmd += ["--fill-density", f"{v:g}%"]
    if (v := num("perimeters", 1, 20)) is not None:
        cmd += ["--perimeters", str(int(v))]
    if (v := num("top_solid_layers", 0, 30)) is not None:
        cmd += ["--top-solid-layers", str(int(v))]
    if (v := num("bottom_solid_layers", 0, 30)) is not None:
        cmd += ["--bottom-solid-layers", str(int(v))]
    if o.get("fill_pattern") in ("gyroid", "grid", "cubic", "rectilinear", "honeycomb", "adaptivecubic", "lightning",
                                 "triangles", "concentric"):
        cmd += ["--fill-pattern", o["fill_pattern"]]
    if (v := num("fan", 0, 100)) is not None:
        cmd += ["--min-fan-speed", str(int(v)), "--max-fan-speed", str(int(v))]
    if (v := num("brim_width", 0, 50)) is not None:
        cmd += ["--brim-width", f"{v:g}"]
    if (v := num("temperature", 150, 320)) is not None:
        cmd += ["--temperature", str(int(v)), "--first-layer-temperature", str(int(v))]
    if (v := num("bed_temperature", 0, 130)) is not None:
        cmd += ["--bed-temperature", str(int(v)), "--first-layer-bed-temperature", str(int(v))]
    sup = o.get("support", "none")
    if sup in ("buildplate", "everywhere"):
        cmd += ["--support-material", "--support-material-auto"]
        if sup == "buildplate":
            cmd += ["--support-material-buildplate-only"]
    for axis, opt in (("rotate_x", "--rotate-x"), ("rotate_y", "--rotate-y"), ("rotate", "--rotate")):
        if (v := num(axis, -360, 360)):
            cmd += [opt, f"{v:g}"]
    if (v := num("scale", 1, 1000)) and v != 100:
        cmd += ["--scale", f"{v:g}%"]
    copies = int(num("copies", 1, 50) or 1)
    cx, cy, _, _ = bed_center(pini)
    if copies > 1:
        cmd += ["--duplicate", str(copies)]
    else:
        cmd += ["--center", f"{cx:g},{cy:g}"]
    if o.get("extra"):
        # opções extra no formato chave=valor por linha, ex.: "seam_position=rear"
        for line in str(o["extra"]).splitlines():
            if re.fullmatch(r"\s*[a-z_]+\s*=\s*[^\n]+", line):
                k, v = (s.strip() for s in line.split("=", 1))
                if k.startswith(("output", "load", "export", "datadir", "save", "loglevel")):
                    continue
                cmd += [f"--{k.replace('_', '-')}", v]

    short = re.sub(r"[^\w\-]+", "_", meta["name"])[:40]
    pname = re.sub(r"[^\w\-]+", "_", pr["name"])[:20]
    fil = Path(b.get("filament")).stem
    out = GCODE / f"{short}_{pname}_{fil}_{meta['id']}.gcode"
    cmd += ["--output", str(out), str(MODELS / f"{meta['id']}{meta['ext']}")]

    if not lock.acquire(timeout=5):
        return jsonify({"ok": False, "log": "Já está a fatiar outro modelo. Espera que termine."}), 429
    try:
        t0 = time.time()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                env={**os.environ, "HOME": str(DATA)})
        try:
            log, _ = proc.communicate(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            log = (proc.communicate()[0] or "") + f"\nCancelado após {TIMEOUT}s."
        ok = proc.returncode == 0 and out.exists() and out.stat().st_size > 0
        res = {"ok": ok, "seconds": round(time.time() - t0, 1), "log": log.strip(),
               "cmd": " ".join(shlex.quote(c) for c in cmd)}
        if ok:
            res.update({"gcode": out.name, "stats": parse_gcode_stats(out), "can_send": pr["can_send"],
                        "printer": pr["id"], "printer_type": pr.get("type")})
        return jsonify(res)
    finally:
        lock.release()


@app.get("/gcode/<path:name>")
@auth_required
def gcode_file(name):
    p = (GCODE / os.path.basename(name))
    if not p.is_file():
        abort(404)
    return send_file(p, mimetype="text/x-gcode", as_attachment=request.args.get("dl") == "1", max_age=0)


def multipart(fields, file_field, filename, data):
    boundary = "----slicerweb" + secrets.token_hex(8)
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


@app.post("/api/send")
@auth_required
def send_to_printer():
    b = request.get_json(force=True) or {}
    p = printers().get(b.get("printer"))
    g = GCODE / os.path.basename(b.get("gcode", ""))
    if not p or not g.is_file():
        abort(400, "Impressora ou G-code inválido")
    start = bool(b.get("start"))
    url = p.get("url", "").rstrip("/")
    headers = {}
    if p.get("type") == "moonraker":
        endpoint = url + "/server/files/upload"
        body, ct = multipart({"root": "gcodes", "print": "true" if start else "false"}, "file", g.name, g.read_bytes())
        if p.get("api_key"):
            headers["X-Api-Key"] = p["api_key"]
    elif p.get("type") == "octoprint":
        endpoint = url + "/api/files/local"
        body, ct = multipart({"select": "true" if start else "false", "print": "true" if start else "false"},
                             "file", g.name, g.read_bytes())
        headers["X-Api-Key"] = p.get("api_key", "")
    else:
        abort(400, "Esta impressora não tem envio configurado (printers.json)")
    headers["Content-Type"] = ct
    try:
        with urllib.request.urlopen(urllib.request.Request(endpoint, data=body, headers=headers, method="POST"),
                                    timeout=120) as r:
            return jsonify({"ok": True, "status": r.status, "started": start,
                            "response": r.read(2000).decode("utf-8", "replace")})
    except Exception as e:  # noqa: BLE001
        detail = e.read(500).decode("utf-8", "replace") if hasattr(e, "read") else ""
        return jsonify({"ok": False, "error": f"{e} {detail}".strip()}), 502


@app.get("/api/printer/<pid>/status")
@auth_required
def printer_status(pid):
    p = printers().get(pid)
    if not p or p.get("type") != "moonraker" or "XXX" in p.get("url", ""):
        return jsonify({"ok": False, "error": "Sem Moonraker configurado"})
    url = p["url"].rstrip("/")
    hdr = {"X-Api-Key": p["api_key"]} if p.get("api_key") else {}

    def get(path):
        with urllib.request.urlopen(urllib.request.Request(url + path, headers=hdr), timeout=4) as r:
            return json.loads(r.read())["result"]
    try:
        objs = get("/printer/objects/list")["objects"]
        st = get("/printer/objects/query?print_stats&display_status&extruder&heater_bed&webhooks")["status"]
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": f"Sem ligação ao Moonraker: {e}"})
    macros = sorted(o.split(" ", 1)[1].upper() for o in objs if o.startswith("gcode_macro "))
    ps, ds = st.get("print_stats", {}), st.get("display_status", {})
    return jsonify({"ok": True, "macros": macros, "klippy": st.get("webhooks", {}).get("state"),
                    "state": ps.get("state"), "file": ps.get("filename"), "progress": ds.get("progress"),
                    "print_time": ps.get("print_duration"),
                    "extruder": [round(st.get("extruder", {}).get(k) or 0) for k in ("temperature", "target")],
                    "bed": [round(st.get("heater_bed", {}).get(k) or 0) for k in ("temperature", "target")]})


@app.get("/api/profiles/<kind>/<name>")
@auth_required
def read_profile(kind, name):
    if kind not in ("printer", "print", "filament"):
        abort(404)
    return Response(profile_path(kind, name).read_text(encoding="utf-8"), mimetype="text/plain; charset=utf-8")


@app.post("/api/profiles/<kind>/<name>")
@auth_required
def write_profile(kind, name):
    """Guarda/edita um perfil .ini pela página (ou carrega um exportado do PrusaSlicer)."""
    if kind not in ("printer", "print", "filament"):
        abort(404)
    name = re.sub(r"[^\w\- .]", "_", os.path.basename(name)).strip()
    if not name.endswith(".ini"):
        name += ".ini"
    (PROFILES / kind / name).write_text(request.get_data(as_text=True), encoding="utf-8")
    return jsonify({"ok": True, "name": name})
