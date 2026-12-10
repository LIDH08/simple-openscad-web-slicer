# syntax=docker/dockerfile:1
# Orca Web — fatia com o OrcaSlicer (linha de comandos, sem ecrã) usando perfis importados de G-code do Orca.
# Versão: docker compose build --build-arg ORCA_VERSION=v2.3.1 orca-web   (por omissão: a última)
FROM ubuntu:24.04

ARG ORCA_VERSION=latest
ENV DEBIAN_FRONTEND=noninteractive PIP_BREAK_SYSTEM_PACKAGES=1 LANG=C.UTF-8 LC_ALL=C.UTF-8

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl python3 python3-pip xvfb xauth \
      libgtk-3-0t64 libwebkit2gtk-4.1-0 libgl1 libegl1 libglu1-mesa libgles2 libosmesa6 \
      libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libsecret-1-0 libsoup-3.0-0 \
      libfuse2t64 locales fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir "flask==3.*" "gunicorn==23.*"

# Descarrega o AppImage do OrcaSlicer (Linux, Ubuntu 24.04) da página de releases e extrai-o (não precisa de FUSE)
RUN set -e; cd /opt; \
    if [ "$ORCA_VERSION" = "latest" ]; then API=https://api.github.com/repos/SoftFever/OrcaSlicer/releases/latest; \
    else API=https://api.github.com/repos/SoftFever/OrcaSlicer/releases/tags/$ORCA_VERSION; fi; \
    curl -fsSL "$API" -o release.json; \
    python3 - <<'EOF'
import json, re
r = json.load(open("/opt/release.json"))
assets = [a for a in r["assets"] if a["name"].lower().endswith(".appimage") and "linux" in a["name"].lower()]
pick = ([a for a in assets if "2404" in a["name"]] or [a for a in assets if "ubuntu" in a["name"].lower()] or assets)[0]
open("/opt/orca_url", "w").write(pick["browser_download_url"])
open("/opt/orca_tag", "w").write(r["tag_name"])
print("OrcaSlicer", r["tag_name"], pick["name"])
EOF
RUN set -e; cd /opt; curl -fsSL "$(cat orca_url)" -o orca.AppImage; chmod +x orca.AppImage; \
    ./orca.AppImage --appimage-extract >/dev/null; mv squashfs-root orca; rm orca.AppImage; \
    ln -s /opt/orca/AppRun /usr/local/bin/orca-slicer

# Listas oficiais de definições (impressora / processo / filamento), tiradas do código do OrcaSlicer desta versão
RUN set -e; cd /opt; curl -fsSL "https://raw.githubusercontent.com/SoftFever/OrcaSlicer/$(cat orca_tag)/src/libslic3r/Preset.cpp" -o Preset.cpp; \
    python3 - <<'EOF'
import json, re
src = open("/opt/Preset.cpp", encoding="utf-8", errors="replace").read()
out = {}
for kind, var in (("process", "s_Preset_print_options"), ("filament", "s_Preset_filament_options"), ("machine", "s_Preset_printer_options")):
    m = re.search(var + r"\s*\{(.*?)\};", src, re.S)
    if not m:
        raise SystemExit("Não encontrei " + var + " no Preset.cpp")
    out[kind] = sorted(set(re.findall(r'"([a-z0-9_]+)"', m.group(1))))
    print(kind, len(out[kind]), "definições")
json.dump(out, open("/opt/orca_keys.json", "w"))
EOF

COPY app /app
RUN set -e; V=/app/static/vendor; mkdir -p $V; B=https://cdn.jsdelivr.net/npm/three@0.160.0; \
    curl -fsSL $B/build/three.module.min.js -o $V/three.module.min.js; \
    curl -fsSL $B/examples/jsm/controls/OrbitControls.js -o $V/OrbitControls.js; \
    curl -fsSL $B/examples/jsm/loaders/STLLoader.js -o $V/STLLoader.js

ENV DATA_DIR=/data PORT=8098 ORCA_KEYS=/opt/orca_keys.json
VOLUME /data
EXPOSE 8098
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fs http://127.0.0.1:${PORT}/healthz || exit 1
CMD ["sh", "-c", "mkdir -p $DATA_DIR && ([ -f $DATA_DIR/printers.json ] || cp /app/printers.example.json $DATA_DIR/printers.json); exec gunicorn --chdir /app -w 1 --threads 8 --timeout 1800 -b 0.0.0.0:${PORT} app:app"]
