from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import __version__
from app.api.learning import router as learning_router
from app.api.providers import router as providers_router
from app.api.request_limits import LimitRequestBody
from app.api.router import router
from app.config.settings import settings
from app.execution.signals import event_notifications
from app.execution.worker import ExecutionWorker
from app.tools.providers import close_travel_providers

span_exporter = InMemorySpanExporter(max_spans=100)
tracer_provider = TracerProvider()
tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
trace.set_tracer_provider(tracer_provider)
tracer = trace.get_tracer("voyagemind.api", __version__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    with event_notifications():
        worker = ExecutionWorker()
        application.state.execution_worker = worker
        worker.start()
        try:
            yield
        finally:
            await asyncio.to_thread(worker.close)
            close_travel_providers()


app = FastAPI(
    title="VoyageMind API",
    summary="Local-first autonomous travel planning research runtime",
    version=__version__,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(LimitRequestBody)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Last-Event-ID", "X-Request-ID"],
)
app.include_router(router, prefix="/api")
app.include_router(providers_router, prefix="/api")
app.include_router(learning_router, prefix="/api")


@app.middleware("http")
async def trace_request(request: Request, call_next):
    request_id = str(uuid.uuid4())
    with tracer.start_as_current_span("http.request") as span:
        span.set_attribute("request.id", request_id)
        span.set_attribute("http.request.method", request.method)
        span.set_attribute("http.route", request.url.path)
        response = await call_next(request)
        span.set_attribute("http.response.status_code", response.status_code)
        response.headers["X-Request-ID"] = request_id
        return response


@app.get("/api/observability/traces")
def recent_traces() -> list[dict[str, object]]:
    spans = span_exporter.get_finished_spans()
    return [
        {
            "trace_id": format(span.context.trace_id, "032x"),
            "span_id": format(span.context.span_id, "016x"),
            "name": span.name,
            "start_time_unix_nano": span.start_time,
            "end_time_unix_nano": span.end_time,
            "attributes": dict(span.attributes or {}),
            "status": span.status.status_code.name,
        }
        for span in spans
    ]
