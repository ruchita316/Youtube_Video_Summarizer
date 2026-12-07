import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.config import Settings, get_settings
from app.schemas import HistoryItem, SummarizeRequest, SummarizeResponse
from app.services.cache import SummaryCache
from app.services.summarizer import (
    GeminiServiceError,
    GeminiSummarizer,
    MissingAPIKeyError,
    StreamReset,
)
from app.services.youtube import (
    InvalidYouTubeURLError,
    TranscriptUnavailableError,
    extract_video_id,
    fetch_transcript,
    fetch_video_metadata,
)


def get_cache(settings: Settings = Depends(get_settings)) -> SummaryCache:
    return SummaryCache(settings.database_path)


def get_summarizer(settings: Settings = Depends(get_settings)) -> GeminiSummarizer:
    return GeminiSummarizer(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        fallback_models=settings.gemini_fallback_models,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    SummaryCache(settings.database_path).init_db()
    yield


app = FastAPI(
    title="YouTube Video Summarizer API",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "model": get_settings().gemini_model}


@app.get("/api/history", response_model=list[HistoryItem])
async def get_history(
    limit: int = 20,
    cache: SummaryCache = Depends(get_cache),
) -> list[HistoryItem]:
    return cache.list_recent(limit=min(max(limit, 1), 50))


@app.post("/api/summarize", response_model=SummarizeResponse)
async def summarize_video(
    payload: SummarizeRequest,
    cache: SummaryCache = Depends(get_cache),
    summarizer: GeminiSummarizer = Depends(get_summarizer),
) -> SummarizeResponse:
    try:
        video_id = extract_video_id(payload.url)
    except InvalidYouTubeURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not payload.force_refresh:
        cached = cache.get_summary(video_id, payload.mode)
        if cached is not None:
            return cached

    try:
        video = await fetch_video_metadata(video_id)
        transcript = await fetch_transcript(video_id)
        summary = await summarizer.summarize(video, transcript, payload.mode)
    except TranscriptUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except MissingAPIKeyError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Summarization failed: {exc}"
        ) from exc

    created_at = cache.save_summary(
        video=video,
        mode=payload.mode,
        summary=summary,
        transcript_chars=len(transcript),
    )
    return SummarizeResponse(
        video=video,
        mode=payload.mode,
        summary=summary,
        cached=False,
        transcript_chars=len(transcript),
        created_at=created_at,
    )


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/api/summarize/stream")
async def summarize_video_stream(
    payload: SummarizeRequest,
    cache: SummaryCache = Depends(get_cache),
    summarizer: GeminiSummarizer = Depends(get_summarizer),
) -> StreamingResponse:
    try:
        video_id = extract_video_id(payload.url)
    except InvalidYouTubeURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def event_generator() -> AsyncIterator[str]:
        if not payload.force_refresh:
            cached = cache.get_summary(video_id, payload.mode)
            if cached is not None:
                yield _sse_event(
                    "metadata",
                    {
                        "video": cached.video.model_dump(),
                        "mode": cached.mode,
                        "cached": True,
                        "transcript_chars": cached.transcript_chars,
                    },
                )
                yield _sse_event("chunk", {"text": cached.summary})
                yield _sse_event("done", {"created_at": cached.created_at})
                return

        try:
            video = await fetch_video_metadata(video_id)
            transcript = await fetch_transcript(video_id)
            yield _sse_event(
                "metadata",
                {
                    "video": video.model_dump(),
                    "mode": payload.mode,
                    "cached": False,
                    "transcript_chars": len(transcript),
                },
            )

            parts: list[str] = []
            async for item in summarizer.summarize_stream(
                video, transcript, payload.mode
            ):
                if isinstance(item, StreamReset):
                    parts.clear()
                    yield _sse_event("reset", {})
                else:
                    parts.append(item)
                    yield _sse_event("chunk", {"text": item})

            full_summary = "".join(parts).strip()
            created_at = cache.save_summary(
                video=video,
                mode=payload.mode,
                summary=full_summary,
                transcript_chars=len(transcript),
            )
            yield _sse_event("done", {"created_at": created_at})
        except (TranscriptUnavailableError, MissingAPIKeyError, GeminiServiceError) as exc:
            yield _sse_event("error", {"detail": str(exc)})
        except Exception as exc:
            yield _sse_event("error", {"detail": f"Summarization failed: {exc}"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
