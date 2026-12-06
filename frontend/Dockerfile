FROM node:26.5.0-bookworm-slim AS build

RUN npm install --global pnpm@12.23.0
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM node:26.5.0-bookworm-slim AS runtime
ENV NODE_ENV=production VOYAGEMIND_BACKEND_URL=http://backend:8000
WORKDIR /app
COPY --from=build --chown=node:node /app/dist ./dist
COPY --chown=node:node serve.mjs ./serve.mjs
USER node
EXPOSE 4173
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s --retries=4 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:4173/').then(r => { if (!r.ok) process.exit(1) }).catch(() => process.exit(1))"]
CMD ["node", "serve.mjs"]
