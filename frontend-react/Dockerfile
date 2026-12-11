FROM node:22-alpine AS builder
WORKDIR /app

COPY frontend-react/package.json frontend-react/package-lock.json ./
RUN npm ci

COPY frontend-react/ ./
RUN npx tsc --noEmit && npm run build

FROM caddy:2-alpine
COPY --from=builder /app/dist /srv/frontend
COPY Caddyfile /etc/caddy/Caddyfile

EXPOSE 80 443
