# Slicer Web — fatia STL/3MF/OBJ com o PrusaSlicer (linha de comandos) e envia o G-code para a impressora.
FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive PIP_BREAK_SYSTEM_PACKAGES=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends prusa-slicer xvfb xauth python3 python3-pip curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && (xvfb-run -a prusa-slicer --help | head -1)

RUN pip3 install --no-cache-dir "flask==3.*" "gunicorn==23.*"

COPY app /app
COPY profiles /defaults/profiles

RUN set -e; V=/app/static/vendor; mkdir -p $V; B=https://cdn.jsdelivr.net/npm/three@0.160.0; \
    curl -fsSL $B/build/three.module.min.js -o $V/three.module.min.js; \
    curl -fsSL $B/examples/jsm/controls/OrbitControls.js -o $V/OrbitControls.js; \
    curl -fsSL $B/examples/jsm/loaders/STLLoader.js -o $V/STLLoader.js

ENV DATA_DIR=/data PORT=8097
VOLUME /data
EXPOSE 8097
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fs http://127.0.0.1:${PORT}/healthz || exit 1
# Na 1.ª vez copia os perfis de exemplo para /data/profiles (depois edita-os lá; nunca são reescritos)
CMD ["sh", "-c", "mkdir -p $DATA_DIR/profiles && cp -rn /defaults/profiles/. $DATA_DIR/profiles/ && [ -f $DATA_DIR/printers.json ] || cp /app/printers.example.json $DATA_DIR/printers.json; exec gunicorn --chdir /app -w 1 --threads 8 --timeout 1200 -b 0.0.0.0:${PORT} app:app"]
