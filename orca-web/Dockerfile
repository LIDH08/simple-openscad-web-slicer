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
      squashfs-tools locales fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir "flask==3.*" "gunicorn==23.*"

# Descarrega o AppImage do OrcaSlicer (Linux, Ubuntu 24.04) da página de releases e extrai-o (não precisa de FUSE)
RUN set -e; cd /opt; \
    if [ "$ORCA_VERSION" = "latest" ]; then API=https://api.github.com/repos/SoftFever/OrcaSlicer/releases/latest; \
    else API=https://api.github.com/repos/SoftFever/OrcaSlicer/releases/tags/$ORCA_VERSION; fi; \
    curl -fsSL "$API" -o release.json; \
    python3 - <<'EOF'
import json, platform
r = json.load(open("/opt/release.json"))
arm = platform.machine().lower() in ("aarch64", "arm64")
def is_arm(n): return any(t in n.lower() for t in ("aarch64", "arm64"))
assets = [a for a in r["assets"] if a["name"].lower().endswith(".appimage") and "linux" in a["name"].lower()
          and is_arm(a["name"]) == arm]
if not assets:
    raise SystemExit("Nenhum AppImage Linux para " + platform.machine() + ": " + ", ".join(a["name"] for a in r["assets"]))
pick = ([a for a in assets if "2404" in a["name"]] or [a for a in assets if "ubuntu" in a["name"].lower()] or assets)[0]
open("/opt/orca_url", "w").write(pick["browser_download_url"])
open("/opt/orca_tag", "w").write(r["tag_name"])
print("OrcaSlicer", r["tag_name"], pick["name"])
EOF
# Extrai a imagem squashfs que vem dentro do AppImage sem o executar (o início do ficheiro é um ELF;
# o squashfs começa logo a seguir à tabela de secções do ELF)
RUN set -e; cd /opt; curl -fsSL "$(cat orca_url)" -o orca.AppImage; \
    OFF=$(python3 -c "import struct;d=open('/opt/orca.AppImage','rb').read(64);b=d[4];e='<' if d[5]==1 else '>';print(struct.unpack(e+'Q',d[40:48])[0]+struct.unpack(e+'H',d[60:62])[0]*struct.unpack(e+'H',d[58:60])[0] if b==2 else struct.unpack(e+'I',d[32:36])[0]+struct.unpack(e+'H',d[48:50])[0]*struct.unpack(e+'H',d[46:48])[0])"); \
    echo "squashfs em $OFF"; unsquashfs -q -o "$OFF" -d /opt/orca orca.AppImage; rm orca.AppImage; \
    chmod +x /opt/orca/AppRun; ln -s /opt/orca/AppRun /usr/local/bin/orca-slicer; ls /opt/orca | head

# Listas oficiais de definições, tiradas do código do OrcaSlicer desta versão:
#   impressora = s_Preset_printer_options + s_Preset_machine_limits_options + extruder_option_keys (PrintConfig.cpp)
#   processo   = s_Preset_print_options;  filamento = s_Preset_filament_options
RUN set -e; cd /opt; T=$(cat orca_tag); R=https://raw.githubusercontent.com/SoftFever/OrcaSlicer/$T/src/libslic3r; \
    curl -fsSL "$R/Preset.cpp" -o Preset.cpp; curl -fsSL "$R/PrintConfig.cpp" -o PrintConfig.cpp; \
    python3 - <<'EOF'
import json, re
pre = open("/opt/Preset.cpp", encoding="utf-8", errors="replace").read()
pc = open("/opt/PrintConfig.cpp", encoding="utf-8", errors="replace").read()
def vec(src, var, required=True):
    m = re.search(re.escape(var) + r"\s*(?:=\s*)?\{(.*?)\};", src, re.S)
    if not m:
        if required:
            raise SystemExit("Não encontrei " + var)
        print("aviso: não encontrei", var); return []
    return re.findall(r'"([a-z0-9_]+)"', m.group(1))
out = {"process": vec(pre, "s_Preset_print_options"), "filament": vec(pre, "s_Preset_filament_options"),
       "machine": vec(pre, "s_Preset_printer_options") + vec(pre, "s_Preset_machine_limits_options", False)
                  + vec(pc, "m_extruder_option_keys", False) + vec(pc, "m_extruder_retract_keys", False)}
out = {k: sorted(set(v)) for k, v in out.items()}
for k, v in out.items(): print(k, len(v), "definições")
for k in ("retraction_length", "retraction_speed", "wipe", "z_hop", "machine_max_acceleration_x"):
    print(k, "->", [g for g, v in out.items() if k in v] or "NENHUMA")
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
