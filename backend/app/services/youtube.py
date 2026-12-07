import asyncio
import re
from urllib.parse import parse_qs, urlparse

import httpx
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
)

from app.schemas import VideoMetadata

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


class InvalidYouTubeURLError(ValueError):
    """Raised when the provided string is not a valid YouTube video URL."""


class TranscriptUnavailableError(RuntimeError):
    """Raised when a video's transcript cannot be fetched."""


def extract_video_id(url: str) -> str:
    """Extract and validate an 11-character YouTube video ID from common URL formats."""
    candidate = url.strip()
    if not candidate:
        raise InvalidYouTubeURLError("Please provide a YouTube URL.")

    if "://" not in candidate:
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    host = parsed.netloc.lower()
    if host not in _YOUTUBE_HOSTS:
        raise InvalidYouTubeURLError("URL must be from youtube.com or youtu.be.")

    video_id: str | None = None
    path_parts = [part for part in parsed.path.split("/") if part]

    if "youtu.be" in host:
        video_id = path_parts[0] if path_parts else None
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [None])[0]
    elif len(path_parts) >= 2 and path_parts[0] in {"shorts", "embed", "live", "v"}:
        video_id = path_parts[1]

    if not video_id or not _VIDEO_ID_RE.match(video_id):
        raise InvalidYouTubeURLError(
            "Could not extract a valid 11-character YouTube video ID from the URL."
        )
    return video_id


def _format_timestamp(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours, rem = divmod(total_seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


async def fetch_video_metadata(video_id: str) -> VideoMetadata:
    """Fetch video title, channel, and thumbnail via YouTube oEmbed with fallback."""
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    fallback = VideoMetadata(
        video_id=video_id,
        title=f"YouTube Video ({video_id})",
        author_name="Unknown Channel",
        thumbnail_url=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        url=canonical_url,
    )
    oembed_url = f"https://www.youtube.com/oembed?url={canonical_url}&format=json"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(oembed_url)
            if resp.status_code != 200:
                return fallback
            data = resp.json()
            return VideoMetadata(
                video_id=video_id,
                title=data.get("title") or fallback.title,
                author_name=data.get("author_name") or fallback.author_name,
                thumbnail_url=data.get("thumbnail_url") or fallback.thumbnail_url,
                url=canonical_url,
            )
    except httpx.HTTPError:
        return fallback


def _fetch_transcript_sync(video_id: str) -> str:
    api = YouTubeTranscriptApi()
    try:
        transcript_list = api.list(video_id)
        try:
            transcript = transcript_list.find_transcript(["en", "en-US", "en-GB"])
        except NoTranscriptFound:
            available = list(transcript_list)
            if not available:
                raise TranscriptUnavailableError(
                    "No transcripts are available for this video."
                )
            transcript = available[0]
        fetched = transcript.fetch()
    except TranscriptsDisabled as exc:
        raise TranscriptUnavailableError(
            "Subtitles/captions are disabled for this video."
        ) from exc
    except VideoUnavailable as exc:
        raise TranscriptUnavailableError(
            "This YouTube video is unavailable or private."
        ) from exc
    except NoTranscriptFound as exc:
        raise TranscriptUnavailableError(
            "No transcript could be found for this video."
        ) from exc
    except TranscriptUnavailableError:
        raise
    except Exception as exc:
        raise TranscriptUnavailableError(
            f"Failed to fetch transcript: {exc}"
        ) from exc

    raw_items = fetched.to_raw_data()
    lines: list[str] = []
    for item in raw_items:
        text = (item.get("text") or "").replace("\n", " ").strip()
        if not text:
            continue
        ts = _format_timestamp(float(item.get("start", 0.0)))
        lines.append(f"[{ts}] {text}")

    formatted = "\n".join(lines).strip()
    if not formatted:
        raise TranscriptUnavailableError("The video transcript is empty.")
    return formatted


async def fetch_transcript(video_id: str) -> str:
    """Asynchronously fetch and format a YouTube video's transcript with timestamps."""
    return await asyncio.to_thread(_fetch_transcript_sync, video_id)
