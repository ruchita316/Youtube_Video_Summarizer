"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  Check,
  Clock,
  Copy,
  ExternalLink,
  History,
  Loader2,
  RefreshCw,
  Sparkles,
  Youtube,
} from "lucide-react";
import { fetchHistory, summarizeVideoStream } from "@/lib/api";
import { HistoryItem, SummaryMode, VideoMetadata } from "@/lib/types";

const MODE_OPTIONS: { value: SummaryMode; label: string; hint: string }[] = [
  { value: "detailed", label: "Detailed", hint: "Overview, takeaways & breakdown" },
  { value: "concise", label: "Concise", hint: "Quick 30-second read" },
  { value: "bullets", label: "Bullet Points", hint: "Grouped high-signal notes" },
  { value: "timestamps", label: "Timestamps", hint: "Chronological chapter guide" },
];

export default function Home() {
  const [url, setUrl] = useState("");
  const [mode, setMode] = useState<SummaryMode>("detailed");
  const [forceRefresh, setForceRefresh] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [video, setVideo] = useState<VideoMetadata | null>(null);
  const [summary, setSummary] = useState("");
  const [cached, setCached] = useState(false);
  const [transcriptChars, setTranscriptChars] = useState<number | null>(null);

  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [copied, setCopied] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const loadHistory = async () => {
    try {
      const items = await fetchHistory();
      setHistory(items);
    } catch {
      // Backend might not be running yet on initial render
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!url.trim() || loading) return;

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);
    setVideo(null);
    setSummary("");
    setCached(false);
    setTranscriptChars(null);

    try {
      await summarizeVideoStream(
        url.trim(),
        mode,
        forceRefresh,
        {
          onMetadata: (meta) => {
            setVideo(meta.video);
            setCached(meta.cached);
            setTranscriptChars(meta.transcript_chars);
          },
          onChunk: (delta) => {
            setSummary((prev) => prev + delta);
          },
          onReset: () => {
            setSummary("");
          },
          onDone: () => {
            setLoading(false);
            loadHistory();
          },
          onError: (detail) => {
            setError(detail);
            setLoading(false);
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(
          err instanceof Error
            ? err.message
            : "Could not reach the FastAPI backend. Make sure it is running on port 8000."
        );
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = async () => {
    if (!summary) return;
    await navigator.clipboard.writeText(summary);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const selectHistoryItem = (item: HistoryItem) => {
    setError(null);
    setUrl(item.url);
    setMode(item.mode);
    setVideo({
      video_id: item.video_id,
      title: item.title,
      author_name: item.author_name,
      thumbnail_url: item.thumbnail_url,
      url: item.url,
    });
    setSummary(item.summary);
    setCached(true);
    setTranscriptChars(item.transcript_chars);
  };

  return (
    <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6 lg:px-8">
      {/* Header */}
      <header className="mb-8 flex flex-col gap-2 border-b border-zinc-800 pb-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-red-500/15 text-red-400">
              <Youtube className="h-5 w-5" />
            </span>
            <h1 className="text-2xl font-semibold tracking-tight text-white">
              YouTube Video Summarizer
            </h1>
          </div>
          <p className="mt-1.5 text-sm text-zinc-400">
            Paste any YouTube link to extract captions and stream structured notes via{" "}
            <span className="text-zinc-200 font-medium">gemini-3.5-flash-lite</span>.
          </p>
        </div>
        <span className="inline-flex w-fit items-center gap-1.5 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-300">
          <Sparkles className="h-3.5 w-3.5" />
          FastAPI + Next.js
        </span>
      </header>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        {/* Left/Main Column */}
        <section className="space-y-6 lg:col-span-8">
          <form
            onSubmit={handleSubmit}
            className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5 shadow-lg"
          >
            <label
              htmlFor="yt-url"
              className="mb-2 block text-sm font-medium text-zinc-200"
            >
              YouTube Video URL
            </label>
            <div className="flex flex-col gap-3 sm:flex-row">
              <input
                id="yt-url"
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://www.youtube.com/watch?v=..."
                className="flex-1 rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
              <button
                type="submit"
                disabled={loading || !url.trim()}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Summarizing...
                  </>
                ) : (
                  <>
                    <Sparkles className="h-4 w-4" />
                    Summarize
                  </>
                )}
              </button>
            </div>

            {/* Mode selector */}
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {MODE_OPTIONS.map((opt) => {
                const active = mode === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setMode(opt.value)}
                    className={`rounded-xl border px-3 py-2 text-left transition ${
                      active
                        ? "border-indigo-500 bg-indigo-500/15 text-white"
                        : "border-zinc-800 bg-zinc-950/60 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                    }`}
                  >
                    <div className="text-xs font-semibold">{opt.label}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-400">
                      {opt.hint}
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="mt-3 flex items-center justify-between text-xs text-zinc-400">
              <label className="inline-flex cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  checked={forceRefresh}
                  onChange={(e) => setForceRefresh(e.target.checked)}
                  className="rounded border-zinc-700 bg-zinc-950 text-indigo-600 focus:ring-indigo-500"
                />
                <span className="inline-flex items-center gap-1">
                  <RefreshCw className="h-3 w-3" />
                  Bypass cache (regenerate)
                </span>
              </label>
            </div>
          </form>

          {/* Error Banner */}
          {error && (
            <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
              {error}
            </div>
          )}

          {/* Video Card + Summary */}
          {(video || summary) && (
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-6 shadow-lg">
              {video && (
                <div className="mb-6 flex flex-col gap-4 border-b border-zinc-800 pb-5 sm:flex-row sm:items-center">
                  <img
                    src={video.thumbnail_url}
                    alt={video.title}
                    className="h-24 w-40 rounded-lg border border-zinc-800 object-cover"
                  />
                  <div className="min-w-0 flex-1">
                    <h2 className="line-clamp-2 text-lg font-semibold text-white">
                      {video.title}
                    </h2>
                    <p className="mt-1 text-sm text-zinc-400">
                      {video.author_name}
                    </p>
                    <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs">
                      <span
                        className={`rounded-full px-2.5 py-0.5 font-medium ${
                          cached
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-indigo-500/15 text-indigo-300"
                        }`}
                      >
                        {cached ? "Cached" : "Generated by Gemini 3.5 Flash Lite"}
                      </span>
                      {transcriptChars !== null && (
                        <span className="text-zinc-400">
                          {transcriptChars.toLocaleString()} transcript chars
                        </span>
                      )}
                      <a
                        href={video.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300"
                      >
                        Watch on YouTube
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </div>
                </div>
              )}

              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  Summary ({mode})
                </span>
                {summary && (
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800/80 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700"
                  >
                    {copied ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        Copy Markdown
                      </>
                    )}
                  </button>
                )}
              </div>

              {summary ? (
                <article className="markdown-body text-sm">
                  <ReactMarkdown>{summary}</ReactMarkdown>
                </article>
              ) : loading ? (
                <div className="flex items-center gap-2 py-8 text-sm text-zinc-400">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                  Fetching transcript and generating summary...
                </div>
              ) : null}
            </div>
          )}
        </section>

        {/* Sidebar: Recent Summaries */}
        <aside className="lg:col-span-4">
          <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5">
            <div className="mb-4 flex items-center gap-2">
              <History className="h-4 w-4 text-zinc-400" />
              <h2 className="text-sm font-semibold text-white">
                Recent Summaries
              </h2>
            </div>

            {history.length === 0 ? (
              <p className="text-xs leading-relaxed text-zinc-500">
                Your summarized videos will appear here for instant reload from SQLite cache.
              </p>
            ) : (
              <ul className="space-y-3">
                {history.map((item) => (
                  <li key={`${item.video_id}-${item.mode}`}>
                    <button
                      type="button"
                      onClick={() => selectHistoryItem(item)}
                      className="flex w-full items-start gap-3 rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-2.5 text-left transition hover:border-zinc-700 hover:bg-zinc-900"
                    >
                      <img
                        src={item.thumbnail_url}
                        alt={item.title}
                        className="h-12 w-20 shrink-0 rounded-md object-cover"
                      />
                      <div className="min-w-0 flex-1">
                        <p className="line-clamp-2 text-xs font-medium text-zinc-200">
                          {item.title}
                        </p>
                        <div className="mt-1 flex items-center gap-2 text-[11px] text-zinc-500">
                          <span className="capitalize text-indigo-400">
                            {item.mode}
                          </span>
                          <span className="inline-flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            {new Date(item.created_at).toLocaleDateString()}
                          </span>
                        </div>
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </main>
  );
}
