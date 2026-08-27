"""Tests for cors_wrapper.py, driven against a vLLM-shaped upstream.

Run it (the wrapper's deps are not in the backend's virtualenv):

    cd infra/glm-ocr
    uv run --with starlette --with httpx python test_cors_wrapper.py

This exists because the wrapper had a production crash that no amount of
reading would have caught. vLLM rejects a bad bearer on the request headers,
before it reads the body; the proxy was still writing a multi-megabyte base64
image, so the write died with EPIPE, urllib raised URLError instead of
HTTPError, and an uncaught exception took down the ASGI app. The caller saw a
dropped connection — indistinguishable from a scale-to-zero cold start — and
retried for another 48 seconds against a key that would never work.

The stub upstream below reproduces exactly that: it answers 401 on the headers
and closes WITHOUT draining the body. On the authorized path it drains first,
like a real server, because a stub that closes early on every request would
manufacture failures the wrapper is not responsible for.
"""
import asyncio
import importlib.util
import os
import socket
import sys
import threading

API_KEY = "test-key-abc123"
os.environ["API_KEY"] = API_KEY

heads = []  # full request heads the upstream actually received


def serve(sock):
    while True:
        try:
            conn, _ = sock.accept()
        except OSError:
            return
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        head = head.decode("latin-1")
        line = head.splitlines()[0] if head else ""
        heads.append(head)

        if ("Authorization: Bearer " + API_KEY) not in head and "/v1" in line:
            # vLLM's behaviour: reject on the headers, never drain, close.
            conn.sendall(
                b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 24\r\n"
                b"Connection: close\r\n\r\n{\"error\":\"Unauthorized\"}"
            )
            conn.close()
            continue

        length = 0
        for header in head.splitlines()[1:]:
            name, _, value = header.partition(":")
            if name.strip().lower() == "content-length":
                length = int(value.strip())
        received = len(rest)
        while received < length:
            chunk = conn.recv(65536)
            if not chunk:
                break
            received += len(chunk)

        body = b'{"ok":"proxied"}'
        conn.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body)
        )
        conn.shutdown(socket.SHUT_WR)
        conn.close()


def load(path):
    spec = importlib.util.spec_from_file_location("cors_wrapper", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


results = []


def check(name, passed, detail=""):
    results.append((name, passed, detail))


async def run(wrapper):
    import httpx

    # The body size is the point: this is what was in flight when the socket
    # closed under the old wrapper.
    big = "x" * (8 * 1024 * 1024)
    transport = httpx.ASGITransport(app=wrapper.app)

    async with httpx.AsyncClient(transport=transport, base_url="http://w") as c:
        before = len(heads)
        r = await c.post("/v1/chat/completions", json={"img": big},
                         headers={"Authorization": "Bearer WRONG"})
        check("a wrong key gets a clean 401", r.status_code == 401, str(r.status_code))
        check("...without shipping the body upstream", len(heads) == before,
              "upstream saw %d requests" % (len(heads) - before))
        check("...and the body names the cause", "invalid_api_key" in r.text,
              r.text[:80])

        r = await c.post("/v1/chat/completions", json={"img": "small"},
                         headers={"Authorization": "Bearer " + API_KEY})
        check("the right key is proxied", r.status_code == 200, r.text[:80])

        r = await c.post("/v1/chat/completions", json={"img": "small"},
                         headers={"Authorization": "bearer " + API_KEY})
        check("a lowercase scheme is refused, exactly as vLLM would",
              r.status_code == 401, str(r.status_code))

        r = await c.post("/v1/chat/completions", json={"img": "small"})
        check("a missing header is refused", r.status_code == 401, str(r.status_code))

        r = await c.get("/health")
        check("/health stays open for the startup probe in glm_ocr_snapshot.py",
              r.status_code == 200, str(r.status_code))

        # VLLM_SERVER_DEV_MODE=1 exposes these, and they do not start with /v1,
        # so neither vLLM's --api-key middleware nor a prefix test guards them.
        # Unauthenticated, POST /sleep is a public kill switch for the GPU: it
        # unloads the weights while /health keeps answering 200, so every later
        # inference hangs to its timeout with nothing reporting a fault.
        for route in ("/sleep?level=1", "/wake_up"):
            r = await c.post(route)
            check("an unauthenticated {} is refused".format(route.split("?")[0]),
                  r.status_code == 401, str(r.status_code))

        r = await c.post("/wake_up", headers={"Authorization": "Bearer " + API_KEY})
        check("...but /wake_up still works with the bearer",
              r.status_code < 400, str(r.status_code))

        r = await c.options("/v1/chat/completions",
                            headers={"Origin": "http://x.test",
                                     "Access-Control-Request-Method": "POST"})
        check("a CORS preflight is not auth-gated", r.status_code < 400,
              str(r.status_code))
        check("...and still carries CORS headers",
              "access-control-allow-origin" in r.headers, "")

        before = len(heads)
        await c.post("/v1/chat/completions", json={"img": "small"},
                     headers={"Authorization": "Bearer " + API_KEY,
                              "Accept-Encoding": "gzip, deflate, br"})
        forwarded = " ".join(heads[before:]).lower()
        check("the client's gzip is not relayed (reply headers are rebuilt)",
              "gzip" not in forwarded, forwarded[-120:])

        original = wrapper.UPSTREAM
        wrapper.UPSTREAM = "http://127.0.0.1:1"
        r = await c.get("/v1/models", headers={"Authorization": "Bearer " + API_KEY})
        check("a dead upstream is a 502, never an ASGI traceback",
              r.status_code == 502, str(r.status_code))
        check("...and the 502 explains itself",
              "upstream_unavailable" in r.text, r.text[:80])
        wrapper.UPSTREAM = original


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "cors_wrapper.py")

    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    threading.Thread(target=serve, args=(sock,), daemon=True).start()

    wrapper = load(path)
    wrapper.UPSTREAM = "http://127.0.0.1:%d" % sock.getsockname()[1]

    asyncio.run(run(wrapper))

    failed = 0
    for name, passed, detail in results:
        print(("  PASS  " if passed else "  FAIL  ") + name
              + (("   [" + detail + "]") if detail and not passed else ""))
        failed += 0 if passed else 1
    print("\n%d/%d checks passed" % (len(results) - failed, len(results)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
