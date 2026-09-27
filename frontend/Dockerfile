# ビルドコンテキストはリポジトリのルート（deploy/caddy/Caddyfile を使うため）
FROM node:24-alpine AS build
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /web/dist /srv
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
