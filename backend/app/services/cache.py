import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from app.schemas import HistoryItem, SummaryMode, SummarizeResponse, VideoMetadata


class SummaryCache:
    """SQLite-backed cache for video summaries."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS summaries (
                    video_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    title TEXT NOT NULL,
                    author_name TEXT NOT NULL,
                    thumbnail_url TEXT NOT NULL,
                    url TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    transcript_chars INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (video_id, mode)
                )
                """
            )
            conn.commit()

    def get_summary(self, video_id: str, mode: SummaryMode) -> SummarizeResponse | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM summaries WHERE video_id = ? AND mode = ?",
                (video_id, mode),
            ).fetchone()
        if row is None:
            return None
        return SummarizeResponse(
            video=VideoMetadata(
                video_id=row["video_id"],
                title=row["title"],
                author_name=row["author_name"],
                thumbnail_url=row["thumbnail_url"],
                url=row["url"],
            ),
            mode=row["mode"],
            summary=row["summary"],
            cached=True,
            transcript_chars=row["transcript_chars"],
            created_at=row["created_at"],
        )

    def save_summary(
        self,
        video: VideoMetadata,
        mode: SummaryMode,
        summary: str,
        transcript_chars: int,
    ) -> str:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO summaries (
                    video_id, mode, title, author_name, thumbnail_url,
                    url, summary, transcript_chars, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id, mode) DO UPDATE SET
                    title = excluded.title,
                    author_name = excluded.author_name,
                    thumbnail_url = excluded.thumbnail_url,
                    url = excluded.url,
                    summary = excluded.summary,
                    transcript_chars = excluded.transcript_chars,
                    created_at = excluded.created_at
                """,
                (
                    video.video_id,
                    mode,
                    video.title,
                    video.author_name,
                    video.thumbnail_url,
                    video.url,
                    summary,
                    transcript_chars,
                    created_at,
                ),
            )
            conn.commit()
        return created_at

    def list_recent(self, limit: int = 20) -> list[HistoryItem]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM summaries ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            HistoryItem(
                video_id=row["video_id"],
                mode=row["mode"],
                title=row["title"],
                author_name=row["author_name"],
                thumbnail_url=row["thumbnail_url"],
                url=row["url"],
                summary=row["summary"],
                transcript_chars=row["transcript_chars"],
                created_at=row["created_at"],
            )
            for row in rows
        ]
