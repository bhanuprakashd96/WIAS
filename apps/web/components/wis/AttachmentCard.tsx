"use client";

import { Download, FileText, Loader2 } from "lucide-react";
import { useState } from "react";

import { API_BASE } from "@/lib/api";
import type { AnswerAttachment } from "@/lib/answer-metadata";

const FORMAT_LABEL: Record<string, string> = {
  pdf: "PDF",
  docx: "DOCX",
  html: "HTML",
  md: "Markdown",
};

function formatSize(bytes?: number): string {
  const value = Number(bytes ?? 0);
  if (!value) return "";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

export function AttachmentCard({ attachments }: { attachments: AnswerAttachment[] }) {
  if (!attachments.length) return null;
  return (
    <section className="border-b border-[var(--wis-border)] px-5 py-3">
      <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold tracking-wider text-[var(--wis-muted)] uppercase">
        <FileText className="size-3.5 text-sky-400" /> Generated documents
      </div>
      <div className="flex flex-wrap gap-2">
        {attachments.map((attachment) => (
          <a
            key={attachment.document_id}
            href={`${API_BASE}${attachment.download_url}`}
            download={attachment.filename}
            className="inline-flex items-center gap-2 rounded-xl border border-[var(--wis-border)] bg-[var(--wis-card)] px-3 py-2 text-[11.5px] text-[var(--wis-text)] transition hover:border-sky-400/40 hover:text-sky-400"
          >
            <span className="rounded-md bg-sky-400/10 px-1.5 py-0.5 text-[9.5px] font-semibold text-sky-400">
              {FORMAT_LABEL[attachment.format] || attachment.format.toUpperCase()}
            </span>
            <span className="max-w-[220px] truncate">{attachment.filename}</span>
            {attachment.size_bytes ? (
              <span className="text-[10px] text-[var(--wis-muted)]">{formatSize(attachment.size_bytes)}</span>
            ) : null}
            <Download className="size-3.5" />
          </a>
        ))}
      </div>
    </section>
  );
}

export function DocumentDownloadMenu({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");

  const download = async (format: string) => {
    setBusy(format);
    setError("");
    try {
      const response = await fetch(`${API_BASE}/v1/runs/${runId}/documents`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ format }),
      });
      if (!response.ok) throw new Error(`Document request failed: ${response.status}`);
      const data = await response.json();
      const url = data?.document?.download_url;
      if (!url) throw new Error("Document request returned no download URL");
      const anchor = document.createElement("a");
      anchor.href = `${API_BASE}${url}`;
      anchor.download = data?.document?.filename || "";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Document request failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] text-[var(--wis-muted)] transition hover:bg-[var(--wis-card)] hover:text-[var(--wis-text)]"
      >
        <Download className="size-3.5" /> Download
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 bottom-full z-20 mb-1 w-44 overflow-hidden rounded-xl border border-[var(--wis-border)] bg-[var(--wis-panel)] py-1 shadow-xl"
        >
          {(["pdf", "docx", "html", "md"] as const).map((format) => (
            <button
              key={format}
              type="button"
              role="menuitem"
              disabled={busy !== null}
              onClick={() => void download(format)}
              className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[11.5px] text-[var(--wis-text)] transition hover:bg-[var(--wis-card)] disabled:opacity-60"
            >
              {busy === format ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
              Download {FORMAT_LABEL[format]}
            </button>
          ))}
          {error ? <p className="px-3 py-1 text-[10px] text-red-400">{error}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
