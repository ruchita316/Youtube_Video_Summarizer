import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "YouTube Video Summarizer — Gemini 3.5 Flash Lite",
  description: "Paste a YouTube URL to generate structured summaries powered by FastAPI and Gemini 3.5 Flash Lite.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
