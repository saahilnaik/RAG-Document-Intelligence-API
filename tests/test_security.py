"""Rate limits, upload decompression-bomb guards and input bounds."""
import io
import zipfile
from uuid import uuid4

import fakeredis
import pytest

from core.config import get_settings
from core.rate_limit import InMemoryRateLimiter, RedisRateLimiter
from core.uploads import check_zip


def _ask(client):
    return client.post("/ask", json={"question": "q", "session_id": str(uuid4())})


def _docx(payload_bytes: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"\0" * payload_bytes)
    return buf.getvalue()


# ── rate limiting ───────────────────────────────────────────────────────────

def test_ask_rate_limited_per_user(client, bob_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_ASK_PER_MINUTE", 2)
    assert _ask(client).status_code == 200
    assert _ask(client).status_code == 200
    r = _ask(client)
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= 60
    # Another user's budget is separate.
    assert _ask(bob_client).status_code == 200


def test_stream_shares_ask_budget(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_ASK_PER_MINUTE", 1)
    assert _ask(client).status_code == 200
    r = client.post("/ask/stream", json={"question": "q", "session_id": str(uuid4())})
    assert r.status_code == 429


def test_rate_limit_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_ASK_PER_MINUTE", 1)
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_ENABLED", False)
    for _ in range(3):
        assert _ask(client).status_code == 200


def test_evaluate_and_upload_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_EVALUATE_PER_MINUTE", 1)
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_UPLOAD_PER_MINUTE", 1)
    body = {"question": "q", "answer": "a", "contexts": ["c"]}
    assert client.post("/evaluate", json=body).status_code == 200
    assert client.post("/evaluate", json=body).status_code == 429

    def up():
        return client.post("/upload", files={"file": ("a.txt", io.BytesIO(b"hi"), "text/plain")})

    assert up().status_code == 202
    assert up().status_code == 429


def test_unauthenticated_request_is_401_not_429(anon_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_ASK_PER_MINUTE", 1)
    assert _ask(anon_client).status_code == 401


def test_rate_limiter_fails_open(client, monkeypatch):
    from core import rate_limit

    class Broken:
        def hit(self, *a, **k):
            raise ConnectionError("redis down")

    monkeypatch.setattr(rate_limit, "rate_limiter", Broken())
    assert _ask(client).status_code == 200


@pytest.mark.parametrize(
    "limiter", [InMemoryRateLimiter(), RedisRateLimiter(fakeredis.FakeRedis())], ids=["memory", "redis"]
)
def test_limiter_window_resets(limiter):
    t = 60 * 16_667 + 20.0  # 20 s into a minute window
    assert limiter.hit("k", 2, now=t) == (True, 40)
    assert limiter.hit("k", 2, now=t + 1)[0] is True
    assert limiter.hit("k", 2, now=t + 2)[0] is False
    assert limiter.hit("other", 2, now=t + 2)[0] is True
    assert limiter.hit("k", 2, now=t + 60)[0] is True  # next window


# ── decompression bombs ─────────────────────────────────────────────────────

def test_check_zip():
    assert check_zip(_docx(1000), 10_000) == "ok"
    assert check_zip(_docx(20_000), 10_000) == "too_large"
    assert check_zip(b"PK\x03\x04 not really a zip", 10_000) == "invalid"


def test_upload_rejects_docx_bomb(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "MAX_UNCOMPRESSED_UPLOAD_MB", 1)
    bomb = _docx(2 * 1024 * 1024)  # compresses to a few KB
    assert len(bomb) < 100_000
    r = client.post("/upload", files={"file": ("b.docx", io.BytesIO(bomb), "application/octet-stream")})
    assert r.status_code == 413


def test_upload_rejects_corrupt_docx(client):
    r = client.post(
        "/upload", files={"file": ("b.docx", io.BytesIO(b"PK\x03\x04garbage"), "application/octet-stream")}
    )
    assert r.status_code == 415


def test_upload_accepts_valid_docx(client):
    r = client.post("/upload", files={"file": ("ok.docx", io.BytesIO(_docx(100)), "application/octet-stream")})
    assert r.status_code == 202


def test_extract_text_stops_at_char_limit(tmp_path, monkeypatch):
    from services.document_processor import DocumentTooLargeError, extract_text

    monkeypatch.setattr(get_settings(), "MAX_EXTRACTED_CHARS", 100)
    f = tmp_path / "big.txt"
    f.write_text("x" * 101)
    with pytest.raises(DocumentTooLargeError):
        extract_text(str(f), ".txt")
    f.write_text("x" * 100)
    assert extract_text(str(f), ".txt")[0].page_content == "x" * 100


# ── input bounds ────────────────────────────────────────────────────────────

def test_max_question_chars_setting_enforced(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "MAX_QUESTION_CHARS", 10)
    body = {"question": "x" * 11, "session_id": str(uuid4())}
    assert client.post("/ask", json=body).status_code == 422
    assert client.post("/ask/stream", json=body).status_code == 422


def test_evaluate_context_length_capped(client):
    body = {"question": "q", "answer": "a", "contexts": ["x" * 8001]}
    assert client.post("/evaluate", json=body).status_code == 422


def test_delete_is_scoped_to_owner(client, mock_vector_store):
    r = client.post("/upload", files={"file": ("a.txt", io.BytesIO(b"hi"), "text/plain")})
    doc_id = r.json()["doc_id"]
    assert client.delete(f"/documents/{doc_id}").status_code == 204
    mock_vector_store.delete_document.assert_called_once_with(doc_id, owner_id="alice")


def test_vector_delete_filter_includes_owner():
    from services.vector_store import VectorStoreManager

    assert VectorStoreManager._where("d1", "alice") == {"$and": [{"owner_id": "alice"}, {"doc_id": "d1"}]}
