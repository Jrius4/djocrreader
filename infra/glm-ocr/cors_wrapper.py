"""CORS wrapper ASGI app fronting the internal vLLM server on :8100.

Recent vLLM builds dropped --allowed-cors-origins, so browser clients get
blocked by CORS preflights. This tiny proxy adds permissive CORS headers
and forwards everything else to vLLM untouched. Auth stays end-to-end:
the Authorization header is forwarded verbatim to vLLM's --api-key check.
"""
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.routing import Route

import urllib.error
import urllib.request

UPSTREAM = "http://127.0.0.1:8100"
FORWARD_HEADERS = ("authorization", "content-type")


async def proxy(request):
    body = await request.body()
    qs = str(request.url.query)
    target = UPSTREAM + request.url.path + (("?" + qs) if qs else "")
    req = urllib.request.Request(
        target,
        data=(body if request.method in ("POST", "PUT", "PATCH") else None),
        method=request.method,
    )
    for h in FORWARD_HEADERS:
        if h in request.headers:
            req.add_header(h, request.headers[h])
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            return Response(
                r.read(),
                status_code=r.status,
                media_type=r.headers.get("content-type", "application/json"),
            )
    except urllib.error.HTTPError as e:
        return Response(
            e.read(),
            status_code=e.code,
            media_type=e.headers.get("content-type", "application/json"),
        )


routes = [Route("/{path:path}", proxy, methods=["GET", "POST", "PUT", "OPTIONS"])]

app = Starlette(
    routes=routes,
    middleware=[
        Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]),
    ],
)
