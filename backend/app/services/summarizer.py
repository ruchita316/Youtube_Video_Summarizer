import asyncio
from collections.abc import AsyncIterator, Sequence
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.schemas import SummaryMode, VideoMetadata

MAX_SINGLE_PASS_CHARS = 350_000
CHUNK_SIZE_CHARS = 250_000
RETRYABLE_STATUS_CODES = {404, 429, 500, 502, 503, 504}

MODE_INSTRUCTIONS: dict[SummaryMode, str] = {
    "concise": (
        "Provide a crisp, high-signal summary in Markdown:\n"
        "1. **Overview** (2-3 sentences)\n"
        "2. **Core Takeaways** (3-5 concise bullet points)\n"
        "Keep it brief and scannable."
    ),
    "detailed": (
        "Provide a comprehensive, well-structured summary in Markdown:\n"
        "1. **Overview** (one short paragraph)\n"
        "2. **Key Takeaways** (bulleted list of main ideas)\n"
        "3. **Detailed Breakdown** (organized by topic/theme with clear subheadings and relevant [MM:SS] timestamps)\n"
        "4. **Actionable Insights / Conclusions** (if applicable)"
    ),
    "bullets": (
        "Summarize the entire video purely as clear, grouped Markdown bullet points:\n"
        "- Group bullets under short bold topic headers\n"
        "- Include specific facts, numbers, tools, or examples mentioned\n"
        "- End with a 1-sentence **Bottom Line**"
    ),
    "timestamps": (
        "Create a chronological, chapter-by-chapter timeline in Markdown:\n"
        "- Use `[MM:SS]` or `[H:MM:SS]` timestamps from the transcript for each major topic shift\n"
        "- Give each timestamp a clear title and 1-3 sentences explaining what is covered\n"
        "- Start with a 2-sentence **Overview** at the top"
    ),
}


class MissingAPIKeyError(RuntimeError):
    """Raised when GEMINI_API_KEY is not configured."""


class GeminiServiceError(RuntimeError):
    """Raised when Gemini fails after retries and fallback models."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class StreamReset:
    """Marker yielded when a stream retries after partial output."""


def _format_api_error(exc: Exception) -> tuple[str, int]:
    if isinstance(exc, genai_errors.APIError):
        code = exc.code or 502
        msg = exc.message or str(exc)
        if code == 503:
            return (
                "Gemini is temporarily experiencing high demand (503). Please try again in a few seconds.",
                503,
            )
        if code == 429:
            return (
                "Gemini API rate limit reached (429). Please wait a moment and try again.",
                429,
            )
        return (f"Gemini API error ({code}): {msg}", code)
    return (f"Summarization failed: {exc}", 502)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        return (exc.code in RETRYABLE_STATUS_CODES) or (
            exc.status in {"UNAVAILABLE", "RESOURCE_EXHAUSTED", "INTERNAL"}
        )
    return isinstance(exc, (TimeoutError, ConnectionError))


class GeminiSummarizer:
    """Summarizes video transcripts using Google Gemini with retry & model fallback."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        fallback_models: Sequence[str] = ("gemini-3.5-flash", "gemini-3.1-flash-lite"),
    ) -> None:
        self.api_key = api_key.strip()
        self.model = model
        self.fallback_models = [m for m in fallback_models if m and m != model]
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self.api_key or self.api_key == "your_gemini_api_key_here":
            raise MissingAPIKeyError(
                "GEMINI_API_KEY is not configured. Add it to backend/.env."
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _candidate_attempts(self) -> list[tuple[str, float]]:
        """Return (model_name, backoff_before_attempt_seconds) sequence."""
        attempts: list[tuple[str, float]] = [
            (self.model, 0.0),
            (self.model, 1.0),
        ]
        for fallback in self.fallback_models:
            attempts.append((fallback, 0.5))
        return attempts

    def _build_prompt(
        self, video: VideoMetadata, transcript: str, mode: SummaryMode
    ) -> str:
        instructions = MODE_INSTRUCTIONS[mode]
        return (
            f"Video Title: {video.title}\n"
            f"Channel: {video.author_name}\n"
            f"Video URL: {video.url}\n\n"
            f"Task:\n{instructions}\n\n"
            "Rules:\n"
            "- Base your summary strictly on the provided transcript.\n"
            "- If the transcript is in another language, summarize in clear English.\n"
            "- Do not invent facts or timestamps not supported by the transcript.\n\n"
            f"Transcript:\n{transcript}"
        )

    def _split_chunks(self, transcript: str) -> list[str]:
        chunks: list[str] = []
        lines = transcript.splitlines()
        current: list[str] = []
        current_len = 0
        for line in lines:
            line_len = len(line) + 1
            if current and current_len + line_len > CHUNK_SIZE_CHARS:
                chunks.append("\n".join(current))
                current = [line]
                current_len = line_len
            else:
                current.append(line)
                current_len += line_len
        if current:
            chunks.append("\n".join(current))
        return chunks

    async def _generate_with_retry(
        self,
        contents: str,
        config: types.GenerateContentConfig | None = None,
    ) -> str:
        client = self._get_client()
        last_exc: Exception | None = None

        for model_name, delay in self._candidate_attempts():
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                response = await client.aio.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
                return (response.text or "").strip()
            except Exception as exc:
                last_exc = exc
                if not _is_retryable(exc):
                    break

        assert last_exc is not None
        msg, status_code = _format_api_error(last_exc)
        raise GeminiServiceError(msg, status_code=status_code) from last_exc

    async def _prepare_prompt(
        self, video: VideoMetadata, transcript: str, mode: SummaryMode
    ) -> str:
        if len(transcript) <= MAX_SINGLE_PASS_CHARS:
            return self._build_prompt(video, transcript, mode)

        # Map-Reduce fallback for unusually long multi-hour transcripts
        chunks = self._split_chunks(transcript)
        partial_summaries: list[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            text = await self._generate_with_retry(
                contents=(
                    f"Summarize part {idx}/{len(chunks)} of the video '{video.title}', "
                    "preserving key points and [MM:SS] timestamps:\n\n"
                    f"{chunk}"
                ),
            )
            if text:
                partial_summaries.append(f"### Part {idx}\n{text}")

        combined = "\n\n".join(partial_summaries)
        return self._build_prompt(video, combined, mode)

    async def summarize(
        self, video: VideoMetadata, transcript: str, mode: SummaryMode
    ) -> str:
        prompt = await self._prepare_prompt(video, transcript, mode)
        return await self._generate_with_retry(
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.3),
        )

    async def summarize_stream(
        self, video: VideoMetadata, transcript: str, mode: SummaryMode
    ) -> AsyncIterator[str | StreamReset]:
        client = self._get_client()
        prompt = await self._prepare_prompt(video, transcript, mode)
        last_exc: Exception | None = None
        emitted_any = False

        for model_name, delay in self._candidate_attempts():
            if delay > 0:
                await asyncio.sleep(delay)
            if emitted_any:
                yield StreamReset()
                emitted_any = False

            try:
                stream = await client.aio.models.generate_content_stream(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(temperature=0.3),
                )
                async for chunk in stream:
                    if chunk.text:
                        emitted_any = True
                        yield chunk.text
                return
            except Exception as exc:
                last_exc = exc
                if not _is_retryable(exc):
                    break

        assert last_exc is not None
        msg, status_code = _format_api_error(last_exc)
        raise GeminiServiceError(msg, status_code=status_code) from last_exc
