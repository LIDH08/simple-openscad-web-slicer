# OpenSCAD Web — compila .scad no servidor e mostra o modelo 3D no browser.
# Base: imagem oficial do OpenSCAD (dev = versão recente, com o motor Manifold, muito mais rápido).
# Se essa imagem falhar, usa: docker compose build --build-arg BASE=debian:bookworm-slim
ARG BASE=openscad/openscad:dev
FROM ${BASE}

USER root
ENV DEBIAN_FRONTEND=noninteractive PIP_BREAK_SYSTEM_PACKAGES=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip curl ca-certificates git fonts-dejavu-core fonts-liberation2 \
 && (command -v openscad >/dev/null || apt-get install -y --no-install-recommends openscad) \
 && rm -rf /var/lib/apt/lists/* \
 && openscad --version

RUN pip3 install --no-cache-dir "flask==3.*" "gunicorn==23.*"

# Bibliotecas OpenSCAD populares (use <BOSL2/std.scad>, include <MCAD/...>)
RUN mkdir -p /opt/scadlibs \
 && git clone --depth 1 https://github.com/BelfrySCAD/BOSL2.git /opt/scadlibs/BOSL2 \
 && git clone --depth 1 https://github.com/openscad/MCAD.git /opt/scadlibs/MCAD \
 && rm -rf /opt/scadlibs/*/.git

COPY app /app

# Editor (CodeMirror) e visualizador 3D (three.js) servidos localmente — funciona sem internet no telemóvel
RUN set -e; V=/app/static/vendor; mkdir -p $V; B=https://cdn.jsdelivr.net/npm; \
    for f in \
      "three@0.160.0/build/three.module.min.js three.module.min.js" \
      "three@0.160.0/examples/jsm/controls/OrbitControls.js OrbitControls.js" \
      "three@0.160.0/examples/jsm/loaders/STLLoader.js STLLoader.js" \
      "codemirror@5.65.16/lib/codemirror.min.js codemirror.min.js" \
      "codemirror@5.65.16/lib/codemirror.min.css codemirror.min.css" \
      "codemirror@5.65.16/mode/clike/clike.min.js clike.min.js" \
      "codemirror@5.65.16/theme/material-darker.min.css material-darker.min.css" \
      "codemirror@5.65.16/addon/edit/matchbrackets.min.js matchbrackets.min.js" \
      "codemirror@5.65.16/addon/edit/closebrackets.min.js closebrackets.min.js"; do \
      set -- $f; curl -fsSL "$B/$1" -o "$V/$2"; done

ENV DATA_DIR=/data PORT=8096 OPENSCADPATH=/data/libraries:/opt/scadlibs
VOLUME /data
EXPOSE 8096
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fs http://127.0.0.1:${PORT}/healthz || exit 1
CMD ["sh", "-c", "mkdir -p $DATA_DIR/projects $DATA_DIR/libraries $DATA_DIR/out && exec gunicorn --chdir /app -w 1 --threads 8 --timeout 900 -b 0.0.0.0:${PORT} app:app"]
