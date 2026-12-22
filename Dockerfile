FROM docker.io/library/node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS frontend-builder
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend ./
RUN npm run build

FROM docker.io/library/python:3.12-slim-trixie@sha256:2b4f19dae3a777dfc3b76730bda1e82e1f66ab2a2686fa93ca78edbfb4f04ffe AS builder
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /build
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes --prefix=/install -r requirements.lock
COPY pyproject.toml README.md ./
COPY app ./app
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2 /build/app/api/static/
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/inter/files/inter-cyrillic-wght-normal.woff2 /build/app/api/static/
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/playfair-display/files/playfair-display-latin-wght-normal.woff2 /build/app/api/static/
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/playfair-display/files/playfair-display-cyrillic-wght-normal.woff2 /build/app/api/static/
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2 /build/app/api/static/
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-cyrillic-wght-normal.woff2 /build/app/api/static/
COPY media_probe ./media_probe
RUN pip install --no-cache-dir --prefix=/install --no-deps .
COPY ops/release/pillow_guard.py /tmp/pillow_guard.py
RUN PYTHONPATH=/install/lib/python3.12/site-packages python /tmp/pillow_guard.py --strip

FROM docker.io/library/python:3.12-slim-trixie@sha256:2b4f19dae3a777dfc3b76730bda1e82e1f66ab2a2686fa93ca78edbfb4f04ffe AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=production
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-dejavu-mono \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -r neironych && useradd -r -g neironych -d /app -s /usr/sbin/nologin neironych
RUN mkdir -p /data/support /data/generated-images && chown neironych:neironych /data/support /data/generated-images
COPY --from=builder /install /usr/local
RUN --mount=type=bind,source=ops/release/pillow_guard.py,target=/tmp/pillow_guard.py python /tmp/pillow_guard.py --check
COPY alembic ./alembic
COPY alembic.ini ./
COPY --from=frontend-builder /frontend/out /app/cabinet-ui
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/inter/LICENSE /app/font-licenses/inter.txt
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/playfair-display/LICENSE /app/font-licenses/playfair-display.txt
COPY --from=frontend-builder /frontend/node_modules/@fontsource-variable/jetbrains-mono/LICENSE /app/font-licenses/jetbrains-mono.txt
USER neironych
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/readiness', timeout=4)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
