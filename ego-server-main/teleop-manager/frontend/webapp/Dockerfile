# ─────────────────────────────────────────────────────────────
# Dockerfile for webapp (Bun server with HTML imports)
# ─────────────────────────────────────────────────────────────
FROM oven/bun:1 AS deps

WORKDIR /app
COPY package.json bun.lock* ./
COPY patches/ patches/
RUN bun install --frozen-lockfile 2>/dev/null || bun install

FROM oven/bun:1-slim
WORKDIR /app

COPY --from=deps /app/node_modules ./node_modules
COPY . .

ENV NODE_ENV=production
RUN bun run build
EXPOSE 3000

CMD ["bun", "src/index.ts"]
