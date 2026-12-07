# Single-container image for Render (or any PaaS that gives one web port).
# Inside: Caddy on $PORT routes /api, /ws, /media, /static, /django-admin, /health to Django (uvicorn, ASGI)
# and everything else to the Next.js server. Build context: repository root.
FROM node:20-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
ENV BACKEND_URL=http://127.0.0.1:8000 NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM caddy:2.8 AS caddy

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/netpilot XDG_DATA_HOME=/home/netpilot/.local/share XDG_CONFIG_HOME=/home/netpilot/.config
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=caddy /usr/bin/caddy /tmp/caddy
# The upstream binary carries a cap_net_bind_service file capability, which hosts like Render refuse for non-root
# users ("Operation not permitted"). A plain copy drops it; we listen on an unprivileged port anyway.
RUN cp /tmp/caddy /usr/local/bin/caddy && rm /tmp/caddy && chmod 755 /usr/local/bin/caddy
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY --from=web /web/.next/standalone /app/web
COPY --from=web /web/.next/static /app/web/.next/static
COPY --from=web /web/public /app/web/public
COPY deploy/render/Caddyfile /app/Caddyfile
COPY deploy/render/start.sh /app/start.sh
# Render passes service environment variables to `docker build` as build args.
ARG NETPILOT_DEMO_PASSWORD
ARG SEED_DEMO
# Same key the running service uses, so encrypted demo fields (e.g. PPPoE passwords) decrypt at runtime.
ARG NETPILOT_FIELD_ENCRYPTION_KEY
# Bake a migrated (and, for demos, seeded) SQLite database into the image so a free instance waking from sleep
# starts in seconds instead of re-running ~200 migrations. Ignored when DATABASE_URL points at PostgreSQL.
# The steps live in a script so the build log shows only the script name: values of build args written inline in a
# RUN line are printed in Render's build log (the encryption key and demo password included).
COPY deploy/render/build_db.sh /tmp/build_db.sh
RUN sh /tmp/build_db.sh && rm /tmp/build_db.sh
USER netpilot
EXPOSE 10000
CMD ["/app/start.sh"]
