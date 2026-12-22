"""A module that compresses for a phone still gets its page read and completed by the shell that serves it."""
import asyncio
import gzip
import types

from fusion.native_response import NativeResponse

PAGE = b"<!doctype html><html><head><title>x</title></head><body><main>" + b"text " * 500 + b"</main></body></html>"


async def compresses(scope, receive, send):
    asked = dict(scope["headers"]).get(b"accept-encoding", b"")
    packed = b"gzip" in asked
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html; charset=utf-8")] + ([(b"content-encoding", b"gzip")] if packed else [])})
    await send({"type": "http.response.body", "body": gzip.compress(PAGE) if packed else PAGE})


def test_a_page_asked_from_a_phone_comes_readable(tmp_path):
    module = types.SimpleNamespace(lock=asyncio.Lock(), app=compresses, stopping=False, data_dir=tmp_path, requests={}, spec={"id": "part", "name": "Part"})
    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/part/", "query_string": b"", "headers": [(b"accept-encoding", b"gzip"), (b"x-forwarded-for", b"10.0.0.9")]}
    asyncio.run(NativeResponse(module, "", name="Whole", product="whole", on_quit=None)(scope, receive, send))
    head, body = dict(sent[0]["headers"]), b"".join(m.get("body", b"") for m in sent[1:])
    assert b"content-encoding" not in head and b"text text </main>" in body and b"</html>" in body and body != PAGE
    assert int(head.get(b"content-length", len(body))) == len(body)
