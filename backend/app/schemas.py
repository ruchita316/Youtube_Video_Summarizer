from typing import Literal
from pydantic import BaseModel, Field

SummaryMode = Literal["concise", "detailed", "bullets", "timestamps"]


class SummarizeRequest(BaseModel):
    url: str = Field(..., min_length=5, description="YouTube video URL")
    mode: SummaryMode = Field(default="detailed", description="Summary output style")
    force_refresh: bool = Field(default=False, description="Bypass cached summary if true")


class VideoMetadata(BaseModel):
    video_id: str
    title: str
    author_name: str
    thumbnail_url: str
    url: str


class SummarizeResponse(BaseModel):
    video: VideoMetadata
    mode: SummaryMode
    summary: str
    cached: bool
    transcript_chars: int
    created_at: str


class HistoryItem(BaseModel):
    video_id: str
    mode: SummaryMode
    title: str
    author_name: str
    thumbnail_url: str
    url: str
    summary: str
    transcript_chars: int
    created_at: str
