from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from google.genai import errors as genai_errors

from app import main
from app.schemas import VideoMetadata
from app.services.cache import SummaryCache
from app.services.summarizer import (
    GeminiSummarizer,
    MissingAPIKeyError,
    StreamReset,
)
from app.services.youtube import InvalidYouTubeURLError, extract_video_id


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?t=42", "dQw4w9WgXcQ"),
        ("https://youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/live/dQw4w9WgXcQ?feature=share", "dQw4w9WgXcQ"),
        ("youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ],
)
def test_extract_video_id_valid(url: str, expected: str) -> None:
    assert extract_video_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://vimeo.com/123456789",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/channel/UC123456",
    ],
)
def test_extract_video_id_invalid(url: str) -> None:
    with pytest.raises(InvalidYouTubeURLError):
        extract_video_id(url)


class FakeSummarizer:
    def __init__(self, summary: str = "## Overview\nTest summary.") -> None:
        self.summary = summary
        self.calls = 0

    async def summarize(self, video: VideoMetadata, transcript: str, mode: str) -> str:
        self.calls += 1
        return f"{self.summary} ({mode})"

    async def summarize_stream(self, video: VideoMetadata, transcript: str, mode: str):
        self.calls += 1
        yield "## Overview\n"
        yield f"Streamed ({mode})"


def test_summarize_and_cache_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = str(tmp_path / "test.db")
    cache = SummaryCache(db_file)
    cache.init_db()
    summarizer = FakeSummarizer()

    async def fake_meta(video_id: str) -> VideoMetadata:
        return VideoMetadata(
            video_id=video_id,
            title="Demo Video",
            author_name="Demo Channel",
            thumbnail_url=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            url=f"https://www.youtube.com/watch?v={video_id}",
        )

    async def fake_transcript(video_id: str) -> str:
        return "[00:01] Hello world\n[00:05] This is a test video."

    monkeypatch.setattr(main, "fetch_video_metadata", fake_meta)
    monkeypatch.setattr(main, "fetch_transcript", fake_transcript)

    main.app.dependency_overrides[main.get_cache] = lambda: cache
    main.app.dependency_overrides[main.get_summarizer] = lambda: summarizer

    try:
        client = TestClient(main.app)

        # First call hits fake summarizer and stores in SQLite cache
        resp1 = client.post(
            "/api/summarize",
            json={"url": "https://youtu.be/dQw4w9WgXcQ", "mode": "concise"},
        )
        assert resp1.status_code == 200
        body1 = resp1.json()
        assert body1["cached"] is False
        assert body1["video"]["title"] == "Demo Video"
        assert "Test summary. (concise)" in body1["summary"]
        assert summarizer.calls == 1

        # Second call returns cached result without calling summarizer again
        resp2 = client.post(
            "/api/summarize",
            json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "mode": "concise"},
        )
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["cached"] is True
        assert summarizer.calls == 1

        # History endpoint shows the saved item
        hist = client.get("/api/history")
        assert hist.status_code == 200
        assert len(hist.json()) == 1
        assert hist.json()[0]["video_id"] == "dQw4w9WgXcQ"

        # Stream endpoint with force_refresh streams SSE events
        stream_resp = client.post(
            "/api/summarize/stream",
            json={
                "url": "https://youtu.be/dQw4w9WgXcQ",
                "mode": "bullets",
                "force_refresh": True,
            },
        )
        assert stream_resp.status_code == 200
        assert "event: metadata" in stream_resp.text
        assert "event: chunk" in stream_resp.text
        assert "Streamed (bullets)" in stream_resp.text
        assert "event: done" in stream_resp.text
    finally:
        main.app.dependency_overrides.clear()


def test_missing_api_key_returns_500(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = SummaryCache(str(tmp_path / "test.db"))
    cache.init_db()

    class BrokenSummarizer:
        async def summarize(self, video: VideoMetadata, transcript: str, mode: str) -> str:
            raise MissingAPIKeyError("GEMINI_API_KEY is not configured.")

    async def fake_meta(video_id: str) -> VideoMetadata:
        return VideoMetadata(
            video_id=video_id,
            title="Demo",
            author_name="Chan",
            thumbnail_url="https://example.com/thumb.jpg",
            url=f"https://www.youtube.com/watch?v={video_id}",
        )

    async def fake_transcript(video_id: str) -> str:
        return "[00:00] hello"

    monkeypatch.setattr(main, "fetch_video_metadata", fake_meta)
    monkeypatch.setattr(main, "fetch_transcript", fake_transcript)
    main.app.dependency_overrides[main.get_cache] = lambda: cache
    main.app.dependency_overrides[main.get_summarizer] = lambda: BrokenSummarizer()

    try:
        client = TestClient(main.app)
        resp = client.post(
            "/api/summarize",
            json={"url": "https://youtu.be/dQw4w9WgXcQ", "mode": "detailed"},
        )
        assert resp.status_code == 500
        assert "GEMINI_API_KEY" in resp.json()["detail"]
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_stream_retries_and_falls_back_on_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    summarizer = GeminiSummarizer(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        fallback_models=["gemini-3.5-flash"],
    )
    video = VideoMetadata(
        video_id="dQw4w9WgXcQ",
        title="Demo",
        author_name="Chan",
        thumbnail_url="https://example.com/thumb.jpg",
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    )
    models_tried: list[str] = []

    class FakeChunk:
        def __init__(self, text: str) -> None:
            self.text = text

    class FakeModels:
        async def generate_content_stream(self, *, model: str, contents: str, config=None):
            models_tried.append(model)
            if model == "gemini-3.5-flash-lite":
                async def failing_stream():
                    yield FakeChunk("Partial ")
                    raise genai_errors.ServerError(
                        503,
                        {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}},
                    )

                return failing_stream()

            async def ok_stream():
                yield FakeChunk("Recovered summary")

            return ok_stream()

    class FakeAio:
        models = FakeModels()

    class FakeClient:
        aio = FakeAio()

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(summarizer, "_get_client", lambda: FakeClient())
    monkeypatch.setattr("app.services.summarizer.asyncio.sleep", no_sleep)

    events: list[str | StreamReset] = []
    async for item in summarizer.summarize_stream(video, "[00:00] hello", "concise"):
        events.append(item)

    assert models_tried == [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
    ]
    assert isinstance(events[1], StreamReset)
    assert events[-1] == "Recovered summary"
