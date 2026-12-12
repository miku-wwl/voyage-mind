FROM docker.io/library/postgres:18.7-alpine@sha256:4239b4eefbca93fc6c8acc998198c6fdccfdf74d1c05f4aebf882998bdc01411

ARG VOYAGEMIND_VERSION=2.2.3
ARG VOYAGEMIND_REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/miku-wwl/voyage-mind" \
      org.opencontainers.image.revision="${VOYAGEMIND_REVISION}" \
      org.opencontainers.image.version="${VOYAGEMIND_VERSION}" \
      org.opencontainers.image.title="VoyageMind PostgreSQL runtime"

# Preserve the official initialization scripts and replace their privilege drop helper.
RUN set -eu; \
    apk add --no-cache su-exec=0.3-r0; \
    for script in /usr/local/bin/docker-entrypoint.sh /usr/local/bin/docker-*-initdb.sh; do \
        grep -q 'exec gosu postgres ' "$script"; \
        sed -i 's/exec gosu postgres /exec su-exec postgres /' "$script"; \
    done; \
    rm /usr/local/bin/gosu; \
    ! command -v gosu; \
    test "$(su-exec postgres id -u)" = "$(id -u postgres)"
