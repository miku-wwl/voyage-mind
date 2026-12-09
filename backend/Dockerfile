FROM python:3.13.9-slim-trixie AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN python -m pip install --no-cache-dir uv==0.13.13 \
    && uv sync --locked --no-dev

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY container-entrypoint.py ./container-entrypoint.py
RUN libffi_path="$(find /usr/lib -name libffi.so.8 -print -quit)" \
    && test -n "$libffi_path" \
    && mkdir -p "/runtime$(dirname "$libffi_path")" \
    && cp -L "$libffi_path" "/runtime$libffi_path" \
    && mkdir -p /runtime/usr/local/bin /runtime/usr/local/lib \
    && cp -a /usr/local/bin/python* /runtime/usr/local/bin/ \
    && cp -a /usr/local/lib/libpython3.13.so* /runtime/usr/local/lib/ \
    && cp -a /usr/local/lib/python3.13 /runtime/usr/local/lib/ \
    && rm -rf /runtime/usr/local/lib/python3.13/site-packages \
      /runtime/usr/local/lib/python3.13/ensurepip \
      /runtime/usr/local/lib/python3.13/test \
      /runtime/usr/local/lib/python3.13/idlelib \
      /runtime/usr/local/lib/python3.13/turtledemo

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:46bae1955087b0be4992274c775bbc94896c664fad4a45c0ab0cbbb6d4cf47ea AS runtime

ARG VOYAGEMIND_VERSION=2.0.1
ARG VOYAGEMIND_REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/miku-wwl/voyage-mind" \
      org.opencontainers.image.revision="${VOYAGEMIND_REVISION}" \
      org.opencontainers.image.version="${VOYAGEMIND_VERSION}"

ENV PATH=/app/.venv/bin:/usr/local/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY --from=build /runtime/usr/local /usr/local
COPY --from=build /runtime/usr/lib/ /usr/lib/
COPY --from=build /app/.venv ./.venv
COPY --from=build /app/alembic.ini ./alembic.ini
COPY --from=build /app/migrations ./migrations
COPY --from=build /app/app ./app
COPY --from=build /app/container-entrypoint.py ./container-entrypoint.py

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=30s --retries=4 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

ENTRYPOINT ["/app/.venv/bin/python", "/app/container-entrypoint.py"]
