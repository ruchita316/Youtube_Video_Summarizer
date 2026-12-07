export type SummaryMode = "concise" | "detailed" | "bullets" | "timestamps";

export interface VideoMetadata {
  video_id: string;
  title: string;
  author_name: string;
  thumbnail_url: string;
  url: string;
}

export interface HistoryItem {
  video_id: string;
  mode: SummaryMode;
  title: string;
  author_name: string;
  thumbnail_url: string;
  url: string;
  summary: string;
  transcript_chars: number;
  created_at: string;
}

export interface StreamMetadataPayload {
  video: VideoMetadata;
  mode: SummaryMode;
  cached: boolean;
  transcript_chars: number;
}
