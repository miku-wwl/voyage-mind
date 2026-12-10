from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class LimitRequestBody:
    """Bound JSON mutations before FastAPI assembles their body."""

    def __init__(self, app: ASGIApp, maximum: int = 1_000_000) -> None:
        self.app = app
        self.maximum = maximum

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        large = JSONResponse({"detail": "Request exceeds the API body limit."}, status_code=413)
        declared = dict(scope["headers"]).get(b"content-length")
        if declared and declared.isdigit() and (len(declared) > 10 or int(declared) > self.maximum):
            await large(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.maximum:
                await large(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        buffered = True

        async def replay() -> Message:
            nonlocal buffered
            if not buffered:
                return await receive()
            buffered = False
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)
