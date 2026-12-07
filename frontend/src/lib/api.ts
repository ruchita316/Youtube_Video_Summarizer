import { HistoryItem, StreamMetadataPayload, SummaryMode } from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export async function fetchHistory(): Promise<HistoryItem[]> {
  const resp = await fetch(`${API_BASE}/api/history`, {
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error("Failed to load recent summaries.");
  }
  return resp.json();
}

interface StreamHandlers {
  onMetadata: (meta: StreamMetadataPayload) => void;
  onChunk: (delta: string) => void;
  onReset?: () => void;
  onDone: (createdAt: string) => void;
  onError: (detail: string) => void;
}

export async function summarizeVideoStream(
  url: string,
  mode: SummaryMode,
  forceRefresh: boolean,
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`${API_BASE}/api/summarize/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, mode, force_refresh: forceRefresh }),
    signal,
  });

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson?.detail) detail = String(errJson.detail);
    } catch {
      // keep default error detail
    }
    handlers.onError(detail);
    return;
  }

  if (!resp.body) {
    handlers.onError("Streaming response body was empty.");
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const processBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];

    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) {
        eventName = rawLine.slice(6).trim();
      } else if (rawLine.startsWith("data:")) {
        dataLines.push(rawLine.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    const payload = JSON.parse(dataLines.join("\n"));

    if (eventName === "metadata") {
      handlers.onMetadata(payload as StreamMetadataPayload);
    } else if (eventName === "chunk") {
      handlers.onChunk(String(payload.text ?? ""));
    } else if (eventName === "reset") {
      handlers.onReset?.();
    } else if (eventName === "done") {
      handlers.onDone(String(payload.created_at ?? ""));
    } else if (eventName === "error") {
      handlers.onError(String(payload.detail ?? "Summarization error."));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      if (block.trim()) processBlock(block);
    }
  }

  if (buffer.trim()) {
    processBlock(buffer);
  }
}
