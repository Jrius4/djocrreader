"""CORS wrapper ASGI app fronting the internal vLLM server on :8100.

Recent vLLM builds dropped --allowed-cors-origins, so browser clients get
blocked by CORS preflights. This proxy adds permissive CORS headers and
forwards everything else to vLLM.

Auth is checked HERE as well as upstream, and that is not belt-and-braces —
it is load-bearing.

vLLM's --api-key middleware rejects on the request headers, before it reads
the body. An OCR request body is a multi-megabyte base64 image, so the proxy
is still writing it when vLLM answers 401 and closes the socket: the write
fails with EPIPE, urllib raises URLError rather than HTTPError, and the caller
sees a broken connection instead of "401 Unauthorized". Clients then read that
as a cold start and retry for another 48 seconds against a key that will never
work.

Checking the bearer before forwarding makes a wrong key what it should be: an
instant, unambiguous 401 carrying CORS headers. vLLM's own --api-key stays the
real enforcement — this only short-circuits the rejection it was going to make
anyway.
"""
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

import hmac
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger("cors_wrapper")

UPSTREAM = "http://127.0.0.1:8100"

# The same secret vLLM was launched with (Modal secret `unlimited-ocr-auth`).
# Empty means vLLM got no --api-key either, so the endpoint is unauthenticated
# and this proxy must not invent a check of its own.
API_KEY = os.environ.get("API_KEY", "")

# Say so at startup. The wrapper inherits API_KEY from the container (the
# Modal secret), and if that ever stops arriving the failure is invisible:
# the proxy just stops pre-checking and vLLM goes back to rejecting requests
# mid-upload. One line in `modal app logs` turns that into something you can
# see. The key itself is never logged, only whether there is one.
logger.warning(
    "cors_wrapper: bearer pre-check %s",
    "ENABLED" if API_KEY else "DISABLED (no API_KEY in the environment)",
)

# Hop-by-hop headers belong to a single connection and must not be relayed.
# Everything else is forwarded, deliberately: an allowlist here is one typo
# away from silently dropping Authorization and producing exactly the 401 this
# module exists to explain.
HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
    # urllib sets these itself from the body and the target.
    "content-length", "host",
    # Dropped so vLLM always answers uncompressed. This proxy relays the body
    # verbatim but rebuilds the headers, so a Content-Encoding on the way back
    # would be lost and the client would get undecodable bytes. The hop is
    # localhost; compressing it buys nothing anyway.
    "accept-encoding",
})

BODY_METHODS = ("POST", "PUT", "PATCH")

# Paths served without a bearer. Only /health, and only because
# glm_ocr_snapshot.py's _wait_ready probes it before the key is in play.
#
# This is an allowlist rather than the "/v1 prefix" test vLLM uses, because the
# image sets VLLM_SERVER_DEV_MODE=1, which exposes /sleep and /wake_up -- and
# those do not start with /v1, so vLLM's own --api-key middleware ignores them
# too. Combined with unauthenticated=True at the Modal layer, that left anyone
# on the internet able to POST /sleep and unload the model from the GPU. Worse
# than it sounds: /health keeps answering 200 afterwards, so nothing detects it
# while every inference request hangs until its timeout.
OPEN_PATHS = frozenset({"/health"})


def authorized(request):
    """Mirror vLLM's own --api-key rule, exactly.

    "Exactly" is the whole point, in both directions:

    * Stricter than vLLM and we would reject calls the server would have
      served — inventing a new failure mode.
    * More lenient and we would forward a request vLLM then rejects on its
      headers, which is precisely the 401-mid-upload that breaks the pipe.
      Accepting a lowercase "bearer" scheme, say, would do it.

    So this replicates vllm.entrypoints.openai.api_server's middleware for the
    paths vLLM actually guards: OPTIONS is exempt (CORS preflights carry no
    credentials) and the header must equal "Bearer <key>" verbatim.

    It is deliberately *stricter* in one place. vLLM guards only /v1, which
    leaves the dev-mode /sleep and /wake_up routes open; see OPEN_PATHS. Being
    stricter there cannot produce the 401-mid-upload this module exists to
    prevent, because those routes take no large body -- and the alternative is
    a public kill switch for the GPU.

    Compared in constant time. A naive == leaks the token's prefix through
    response timing, and this endpoint is public on the internet.
    """
    if not API_KEY:
        return True
    if request.method == "OPTIONS":
        return True
    if request.url.path in OPEN_PATHS:
        return True
    provided = request.headers.get("authorization", "")
    # Encoded because compare_digest rejects non-ASCII str outright, and the
    # header is attacker-controlled.
    return hmac.compare_digest(provided.encode("utf-8"),
                               ("Bearer " + API_KEY).encode("utf-8"))


async def proxy(request):
    # Before the body: rejecting after an 8 MB upload is the bug, not the fix.
    if not authorized(request):
        return JSONResponse(
            {"error": {
                "message": (
                    "Invalid or missing bearer token. Send "
                    "'Authorization: Bearer <API_KEY>' using the key from the "
                    "Modal secret this app was deployed with."
                ),
                "type": "invalid_request_error",
                "code": "invalid_api_key",
            }},
            status_code=401,
        )

    body = await request.body()
    qs = str(request.url.query)
    target = UPSTREAM + request.url.path + (("?" + qs) if qs else "")
    req = urllib.request.Request(
        target,
        data=(body if request.method in BODY_METHODS else None),
        method=request.method,
    )
    for name, value in request.headers.items():
        if name.lower() not in HOP_BY_HOP:
            req.add_header(name, value)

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
    except (urllib.error.URLError, OSError) as e:
        # The safety net. Any upstream that answers early and closes breaks the
        # write with EPIPE, which arrives here as URLError rather than
        # HTTPError. Returning a real response keeps this a proxy error the
        # caller can read, instead of an ASGI traceback and a dropped socket.
        return JSONResponse(
            {"error": {
                "message": "Upstream vLLM connection failed: {}".format(e),
                "type": "api_connection_error",
                "code": "upstream_unavailable",
            }},
            status_code=502,
        )


routes = [
    Route(
        "/{path:path}",
        proxy,
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
]

app = Starlette(
    routes=routes,
    middleware=[
        Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]),
    ],
)
