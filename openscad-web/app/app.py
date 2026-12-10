"""OpenSCAD Web — colar código .scad, renderizar no servidor e ver/descarregar o modelo no telemóvel."""
import io
import json
import os
import urllib.parse
import re
import shutil
import signal
import subprocess
import threading
import time
import zipfile
from functools import wraps
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request, send_file

DATA = Path(os.environ.get("DATA_DIR", "/data"))
PROJ = DATA / "projects"
OUT = DATA / "out"
USER = os.environ.get("APP_USER", "admin")
PASSWORD = os.environ.get("APP_PASSWORD", "")
TIMEOUT = int(os.environ.get("RENDER_TIMEOUT", "600"))
OPENSCAD = os.environ.get("OPENSCAD_BIN", "openscad")
FORMATS = {"stl": ("binstl", "model/stl"), "3mf": ("3mf", "model/3mf"), "off": ("off", "text/plain"),
           "amf": ("amf", "application/xml"), "dxf": ("dxf", "image/vnd.dxf"), "svg": ("svg", "image/svg+xml")}

for d in (PROJ, OUT, DATA / "libraries"):
    d.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
render_lock = threading.Lock()

DEFAULT_CODE = """// Parâmetros (aparecem no separador "Parâmetros")
largura = 40;      // [10:1:150]
profundidade = 30; // [10:1:150]
altura = 15;       // [5:0.5:60]
parede = 2;        // [0.8:0.2:5]
// Arredondar cantos?
arredondado = true;

$fn = 48;

module caixa(l, p, a, r) {
    if (r) hull() for (x = [r, l - r], y = [r, p - r]) translate([x, y, 0]) cylinder(h = a, r = r);
    else cube([l, p, a]);
}

difference() {
    caixa(largura, profundidade, altura, arredondado ? 4 : 0);
    translate([parede, parede, parede])
        caixa(largura - 2 * parede, profundidade - 2 * parede, altura, arredondado ? 4 - parede : 0);
}
"""


# ---------------------------------------------------------------- utilitários
def auth_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if PASSWORD:
            au = request.authorization
            if not au or au.username != USER or au.password != PASSWORD:
                return Response("Autenticação necessária", 401, {"WWW-Authenticate": 'Basic realm="OpenSCAD Web"'})
        return f(*a, **kw)
    return wrapper


def safe_name(name):
    name = re.sub(r"[^\w\- .]", "_", (name or "").strip(), flags=re.UNICODE).strip(" .")
    if not name:
        abort(400, "Nome inválido")
    return name[:80]


def proj_dir(name):
    return PROJ / safe_name(name)


def main_file(d):
    return d / "main.scad"


def detect_features():
    feats = {"version": "?", "manifold": False}
    try:
        v = subprocess.run([OPENSCAD, "--version"], capture_output=True, text=True, timeout=20)
        feats["version"] = (v.stdout + v.stderr).strip().splitlines()[-1]
        h = subprocess.run([OPENSCAD, "--help"], capture_output=True, text=True, timeout=20)
        txt = h.stdout + h.stderr
        feats["manifold"] = "--backend" in txt and "manifold" in txt.lower()
        feats["enable_manifold"] = (not feats["manifold"]) and "manifold" in txt
    except Exception as e:  # noqa: BLE001
        feats["version"] = f"OpenSCAD não encontrado ({e})"
    return feats


FEATURES = detect_features()


def to_scad_literal(v):
    """Converte valor vindo do formulário para literal OpenSCAD seguro para -D."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ",".join(to_scad_literal(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def parse_messages(log):
    msgs = []
    for line in log.splitlines():
        m = re.match(r"^(ERROR|WARNING|TRACE|DEPRECATED|ECHO)\b:?\s*(.*)", line)
        if m:
            ln = re.search(r"line (\d+)", line)
            fm = re.search(r'in file ([^,]+?),', line)
            fname = fm.group(1).strip('"') if fm else ""
            msgs.append({"type": m.group(1), "text": m.group(2),
                         "line": int(ln.group(1)) if ln else None,
                         "main": (not fname) or fname.endswith("main.scad")})
    return msgs


def run_openscad(d, fmt, params):
    ext = fmt if fmt in FORMATS else "stl"
    export_fmt, _ = FORMATS[ext]
    out = OUT / f"{d.name}.{ext}"
    tmp = OUT / f".{d.name}.tmp.{ext}"
    cmd = [OPENSCAD, "-o", str(tmp), "--export-format", export_fmt]
    if FEATURES.get("manifold"):
        cmd += ["--backend", "manifold"]
    elif FEATURES.get("enable_manifold"):
        cmd += ["--enable", "manifold"]
    for k, v in (params or {}).items():
        if re.fullmatch(r"[A-Za-z_$][\w$]*", k):
            cmd += ["-D", f"{k}={to_scad_literal(v)}"]
    cmd.append(str(main_file(d)))
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)
    try:
        log, _ = proc.communicate(timeout=TIMEOUT)
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        log, _ = proc.communicate()
        timed_out = True
        log += f"\nERROR: Render cancelado após {TIMEOUT}s (RENDER_TIMEOUT)."
    dt = time.time() - t0
    ok = (not timed_out) and proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0
    if ok:
        tmp.replace(out)
    else:
        tmp.unlink(missing_ok=True)
    if ok and "Current top level object is empty" in log:
        ok = False
    return {"ok": ok, "seconds": round(dt, 2), "log": log.strip(), "messages": parse_messages(log),
            "file": f"/out/{d.name}.{ext}?t={int(time.time())}" if ok else None,
            "size": out.stat().st_size if ok else 0, "format": ext, "cmd": " ".join(cmd[1:])}


# ---------------------------------------------------------------- páginas
@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/")
@auth_required
def index():
    return render_template("index.html", features=FEATURES, default_code=DEFAULT_CODE)


# ---------------------------------------------------------------- API
@app.get("/api/projects")
@auth_required
def list_projects():
    items = []
    for d in sorted(PROJ.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if d.is_dir() and main_file(d).exists():
            items.append({"name": d.name, "mtime": int(main_file(d).stat().st_mtime),
                          "files": len([f for f in d.rglob("*") if f.is_file()])})
    return jsonify(items)


@app.get("/api/projects/<name>")
@auth_required
def get_project(name):
    d = proj_dir(name)
    if not main_file(d).exists():
        abort(404)
    files = sorted(str(f.relative_to(d)) for f in d.rglob("*") if f.is_file())
    return jsonify({"name": d.name, "code": main_file(d).read_text(encoding="utf-8", errors="replace"),
                    "files": files})


@app.post("/api/projects/<name>")
@auth_required
def save_project(name):
    d = proj_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    main_file(d).write_text((request.get_json(force=True) or {}).get("code", ""), encoding="utf-8")
    return jsonify({"ok": True, "name": d.name})


@app.post("/api/projects/<name>/rename")
@auth_required
def rename_project(name):
    d = proj_dir(name)
    new = proj_dir((request.get_json(force=True) or {}).get("to", ""))
    if not d.exists():
        abort(404)
    if new.exists():
        return jsonify({"ok": False, "error": "Já existe um projeto com esse nome"}), 409
    d.rename(new)
    return jsonify({"ok": True, "name": new.name})


@app.delete("/api/projects/<name>")
@auth_required
def delete_project(name):
    d = proj_dir(name)
    if d.exists():
        shutil.rmtree(d)
    for f in OUT.glob(f"{d.name}.*"):
        f.unlink(missing_ok=True)
    return jsonify({"ok": True})


@app.post("/api/import")
@auth_required
def import_project():
    """Aceita um .scad solto ou um .zip (com main.scad ou outro .scad + ficheiros auxiliares)."""
    f = request.files.get("file")
    if not f or not f.filename:
        abort(400, "Sem ficheiro")
    base = re.sub(r"\.(scad|zip)$", "", f.filename, flags=re.I)
    name = safe_name(request.form.get("name") or base)
    d = PROJ / name
    data = f.read()
    if f.filename.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = [m for m in z.infolist() if not m.is_dir() and "__MACOSX" not in m.filename]
            prefix = os.path.commonpath([m.filename for m in members]) if len(members) > 1 else ""
            if prefix and any(m.filename == prefix for m in members):
                prefix = os.path.dirname(prefix)
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True)
            for m in members:
                rel = os.path.relpath(m.filename, prefix) if prefix else m.filename
                target = (d / rel).resolve()
                if not str(target).startswith(str(d.resolve()) + os.sep):
                    continue  # ignora caminhos perigosos (../)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(m))
        if not main_file(d).exists():
            scads = sorted(d.rglob("*.scad"), key=lambda p: (len(p.parts), p.name))
            if not scads:
                shutil.rmtree(d)
                return jsonify({"ok": False, "error": "O zip não tem nenhum ficheiro .scad"}), 400
            src = scads[0]
            rel = src.relative_to(d).as_posix()
            main_file(d).write_text(f'// Ficheiro principal importado: {rel}\ninclude <{rel}>\n', encoding="utf-8")
    else:
        d.mkdir(parents=True, exist_ok=True)
        main_file(d).write_bytes(data)
    return jsonify({"ok": True, "name": d.name})


@app.post("/api/projects/<name>/files")
@auth_required
def upload_aux(name):
    """Ficheiros auxiliares (STL para import(), SVG/DXF, .scad incluídos)."""
    d = proj_dir(name)
    if not d.exists():
        abort(404)
    saved = []
    for f in request.files.getlist("file"):
        fn = safe_name(os.path.basename(f.filename))
        if fn == "main.scad":
            continue
        f.save(d / fn)
        saved.append(fn)
    return jsonify({"ok": True, "files": saved})


@app.post("/api/render")
@auth_required
def render():
    body = request.get_json(force=True) or {}
    d = proj_dir(body.get("name") or "sem-nome")
    d.mkdir(parents=True, exist_ok=True)
    if "code" in body:
        main_file(d).write_text(body["code"], encoding="utf-8")
    if not render_lock.acquire(timeout=5):
        return jsonify({"ok": False, "busy": True, "log": "Já está um render a correr. Espera que termine.",
                        "messages": []}), 429
    try:
        return jsonify(run_openscad(d, body.get("format", "stl"), body.get("params")))
    finally:
        render_lock.release()


@app.get("/out/<path:fname>")
@auth_required
def out_file(fname):
    p = (OUT / fname).resolve()
    if p.parent != OUT.resolve() or not p.exists():
        abort(404)
    ext = p.suffix.lstrip(".")
    mime = FORMATS.get(ext, (None, "application/octet-stream"))[1]
    return send_file(p, mimetype=mime, as_attachment=request.args.get("dl") == "1", download_name=p.name,
                     max_age=0)


@app.get("/api/projects/<name>/zip")
@auth_required
def download_zip(name):
    d = proj_dir(name)
    if not d.exists():
        abort(404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in d.rglob("*"):
            if f.is_file():
                z.write(f, f"{d.name}/{f.relative_to(d)}")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=f"{d.name}.zip")


SLICER_URL = os.environ.get("SLICER_URL", "").rstrip("/")          # interno, ex.: http://slicer-web:8097
SLICER_PUBLIC = os.environ.get("SLICER_PUBLIC_URL", "").rstrip("/")  # o que o telemóvel abre; vazio = mesmo IP, porta abaixo
SLICER_PUBLIC_PORT = os.environ.get("SLICER_PUBLIC_PORT", "8097")


@app.post("/api/to-slicer")
@auth_required
def to_slicer():
    """Envia o último STL renderizado deste projeto para o Slicer Web e devolve o link para o abrir."""
    import base64
    import urllib.request
    if not SLICER_URL:
        return jsonify({"ok": False, "error": "SLICER_URL não configurado no docker-compose"}), 400
    d = proj_dir((request.get_json(force=True) or {}).get("name"))
    stl = OUT / f"{d.name}.stl"
    if not stl.exists():
        return jsonify({"ok": False, "error": "Faz primeiro ▶ Render"}), 400
    req = urllib.request.Request(f"{SLICER_URL}/api/models?name={urllib.parse.quote(d.name)}.stl", data=stl.read_bytes(),
                                 method="POST", headers={"Content-Type": "application/octet-stream"})
    if PASSWORD:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            j = json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": f"Slicer indisponível: {e}"}), 502
    public = SLICER_PUBLIC or f"{request.scheme}://{request.host.split(':')[0]}:{SLICER_PUBLIC_PORT}"
    back = request.host_url.rstrip("/")
    return jsonify({"ok": True, "url": f"{public}/?model={j['id']}&from={urllib.parse.quote(back)}"})


@app.get("/api/info")
@auth_required
def info():
    libs = sorted(p.name for base in (Path("/opt/scadlibs"), DATA / "libraries") if base.exists()
                  for p in base.iterdir() if p.is_dir())
    return jsonify({**FEATURES, "libraries": libs, "timeout": TIMEOUT})
