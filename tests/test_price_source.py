import asyncio

import httpx
import pytest
from pydantic import ValidationError
from redis.exceptions import RedisError

from app.catalog.price_source import SourceError, fetch_source
from app.infrastructure.config import Settings


class Gate:
    def __init__(self):
        self.keys = set()

    async def set(self, key, value, *, ex, nx):
        assert ex >= 60 and nx and value == "1"
        if key in self.keys:
            return False
        self.keys.add(key)
        return True


def config(**kw):
    return Settings(_env_file=None, price_kie_enabled=True, price_openrouter_enabled=True, **kw)


@pytest.mark.parametrize("field", ["price_kie_url", "price_openrouter_url"])
def test_unreviewed_target_rejected_at_startup(field):
    with pytest.raises(ValidationError):
        config(**{field: "https://example.org/"})


async def test_external_input_and_disabled_source_never_get_a_slot():
    gate = Gate()
    for name in ("https://example.org/", "kie?key=private", "openrouter", "kie"):
        with pytest.raises(SourceError, match="disabled|unknown"):
            await fetch_source(name, gate, Settings(_env_file=None, price_kie_enabled=False,
                                                    price_openrouter_enabled=False))
    assert not gate.keys


@pytest.mark.parametrize(("source", "url", "media"), [
    ("kie", "https://kie.ai/pricing", "text/html"),
    ("openrouter", "https://openrouter.ai/api/v1/models", "application/json"),
])
async def test_concurrent_reads_share_one_slot_and_no_auth(source, url, media):
    calls = []

    async def respond(request):
        calls.append(request)
        assert str(request.url) == url and request.method == "GET"
        assert not {"authorization", "cookie", "x-api-key"} & request.headers.keys()
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-type": media + "; charset=UTF-8"},
                              stream=httpx.ByteStream(b"sample"))

    gate = Gate()
    results = await asyncio.gather(*(fetch_source(source, gate, config(), transport=httpx.MockTransport(respond))
                                     for _ in range(3)), return_exceptions=True)
    assert len(calls) == 1
    assert sum(isinstance(x, SourceError) and str(x) == "cooldown" for x in results) == 2
    doc, = [x for x in results if not isinstance(x, Exception)]
    assert doc.url == url and doc.raw == b"sample" and doc.retrieved_at.utcoffset() is not None
    assert "sample" not in repr(doc)


@pytest.mark.parametrize(("status", "reason"), [(302, "redirect"), (403, "forbidden"), (429, "rate_limit"),
                                                (500, "status"), (206, "status"), (0, "transport")])
async def test_failure_does_not_follow_redirect_retry_or_leak_data(status, reason):
    calls = []

    async def respond(request):
        calls.append(request)
        if not status:
            raise httpx.ReadTimeout("private")
        return httpx.Response(status, headers={"location": "https://example.org/private"}, content=b"private")

    gate = Gate()
    for expected in [reason, "cooldown"]:
        with pytest.raises(SourceError) as err:
            await fetch_source("kie", gate, config(), transport=httpx.MockTransport(respond))
        assert str(err.value) == expected
    assert len(calls) == 1


@pytest.mark.parametrize(("headers", "body"), [
    ({"content-type": "application/json"}, b"wrong"),
    ({"content-type": "text/html", "content-encoding": "gzip"}, b"invalid"),
    ({"content-type": "text/html", "content-length": "5000"}, b"short"),
    ({"content-type": "text/html", "content-length": "6"}, b"short"),
    ({"content-type": "text/html"}, b"x" * 1025),
    ({"content-type": "text/html"}, b""),
])
async def test_invalid_or_unbounded_body_rejected(headers, body):
    transport = httpx.MockTransport(lambda req: httpx.Response(200, headers=headers, stream=httpx.ByteStream(body)))
    with pytest.raises(SourceError, match="payload"):
        await fetch_source("kie", Gate(), config(price_source_max_bytes=1024), transport=transport)


async def test_redis_failure_blocks_http():
    class Down:
        async def set(self, *args, **kwargs):
            raise RedisError("private")

    with pytest.raises(SourceError, match="gate_unavailable"):
        await fetch_source("kie", Down(), config())
