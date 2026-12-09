FROM node:26.5.0-bookworm-slim AS build

RUN npm install --global pnpm@12.23.0
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build
RUN test -s /app/dist/THIRD_PARTY_NOTICES.txt
RUN libatomic_path="$(find /usr/lib -name libatomic.so.1 -print -quit)" \
    && test -n "$libatomic_path" \
    && mkdir -p "/runtime$(dirname "$libatomic_path")" \
    && cp -L "$libatomic_path" "/runtime$libatomic_path"

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:46bae1955087b0be4992274c775bbc94896c664fad4a45c0ab0cbbb6d4cf47ea AS runtime

ARG VOYAGEMIND_VERSION=2.1.0
ARG VOYAGEMIND_REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/miku-wwl/voyage-mind" \
      org.opencontainers.image.revision="${VOYAGEMIND_REVISION}" \
      org.opencontainers.image.version="${VOYAGEMIND_VERSION}"

ENV NODE_ENV=production VOYAGEMIND_BACKEND_URL=http://backend:8000
WORKDIR /app
COPY --from=build /usr/local/bin/node /usr/local/bin/node
COPY --from=build /runtime/usr/lib/ /usr/lib/
COPY --from=build /app/dist ./dist
COPY --from=build /app/serve.mjs ./serve.mjs

EXPOSE 4173
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s --retries=4 \
  CMD ["/usr/local/bin/node", "-e", "fetch('http://127.0.0.1:4173/').then(r => { if (!r.ok) process.exit(1) }).catch(() => process.exit(1))"]
CMD ["/usr/local/bin/node", "serve.mjs"]
