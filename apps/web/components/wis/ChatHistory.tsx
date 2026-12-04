"use client";

import { Check, Loader2, MessageSquare, Pencil, Search, Trash2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useChatSessions, type ChatSessionSummary } from "@/app/RuntimeProvider";
import { cn } from "@/lib/utils";

function bucketLabel(iso: string): "Today" | "Yesterday" | "Previous 7 days" | "Older" {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Older";
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;
  const startWeek = startToday - 7 * 86_400_000;
  const t = date.getTime();
  if (t >= startToday) return "Today";
  if (t >= startYesterday) return "Yesterday";
  if (t >= startWeek) return "Previous 7 days";
  return "Older";
}

export function ChatHistory({ onNavigate }: { onNavigate?: () => void }) {
  const {
    sessionId,
    sessions,
    loadingSessions,
    loadingThread,
    selectSession,
    deleteSession,
    renameSession,
  } = useChatSessions();

  const [query, setQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) =>
        (s.title || "").toLowerCase().includes(q) ||
        (s.summary || "").toLowerCase().includes(q),
    );
  }, [sessions, query]);

  const groups = useMemo(() => {
    const map = new Map<string, ChatSessionSummary[]>();
    for (const s of filtered) {
      const label = bucketLabel(s.updated_at || s.created_at);
      const arr = map.get(label) ?? [];
      arr.push(s);
      map.set(label, arr);
    }
    return Array.from(map.entries());
  }, [filtered]);

  const commitRename = async (id: string) => {
    const trimmed = draftTitle.trim();
    setEditingId(null);
    if (trimmed) {
      await renameSession(id, trimmed);
    }
  };

  return (
    <div className="mt-4 flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between px-2 text-[9.5px] font-semibold tracking-[0.16em] text-[var(--wis-muted)] uppercase">
        <span>Chat history</span>
        {loadingThread ? <Loader2 className="size-3 animate-spin text-sky-400" /> : null}
      </div>

      {sessions.length > 3 ? (
        <div className="relative mt-2 px-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-3 -translate-y-1/2 text-[var(--wis-muted)] opacity-60" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search chats..."
            className="w-full rounded-lg border border-[var(--wis-border)] bg-[var(--wis-card)] py-1.5 pr-2.5 pl-7 text-[11px] text-[var(--wis-text)] placeholder:text-[var(--wis-muted)]/60 focus:border-sky-400/40 focus:outline-none"
          />
        </div>
      ) : null}

      <div className="mt-2 min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {loadingSessions ? (
          <div className="px-2.5 py-2 text-[11px] text-[var(--wis-muted)] opacity-70">
            Loading history...
          </div>
        ) : groups.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[var(--wis-border)] px-2.5 py-3 text-[11px] leading-relaxed text-[var(--wis-muted)] opacity-75">
            {query ? "No matching chats." : "Your research threads persist here across reloads."}
          </div>
        ) : (
          groups.map(([label, items]) => (
            <div key={label} className="space-y-0.5">
              <div className="px-2 text-[9.5px] font-medium text-[var(--wis-muted)] opacity-60">
                {label}
              </div>
              {items.map((item) => {
                const active = item.id === sessionId;
                const isEditing = editingId === item.id;
                const displayTitle = item.title?.trim() || "Untitled brief";
                return (
                  <div
                    key={item.id}
                    className={cn(
                      "group flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[11.5px] transition",
                      active
                        ? "border border-sky-400/25 bg-sky-400/[0.08] text-[var(--wis-text)]"
                        : "border border-transparent text-[var(--wis-muted)] hover:bg-[var(--wis-card)] hover:text-[var(--wis-text)]",
                    )}
                  >
                    {isEditing ? (
                      <form
                        className="flex min-w-0 flex-1 items-center gap-1"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void commitRename(item.id);
                        }}
                      >
                        <input
                          type="text"
                          autoFocus
                          value={draftTitle}
                          onChange={(e) => setDraftTitle(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") setEditingId(null);
                          }}
                          className="min-w-0 flex-1 rounded bg-[var(--wis-panel)] px-1.5 py-0.5 text-[11px] text-[var(--wis-text)] ring-1 ring-sky-400/40 focus:outline-none"
                        />
                        <button
                          type="submit"
                          aria-label="Save chat title"
                          className="rounded p-0.5 text-emerald-400 hover:bg-emerald-400/10"
                        >
                          <Check className="size-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          aria-label="Cancel rename"
                          className="rounded p-0.5 text-[var(--wis-muted)] hover:bg-white/10"
                        >
                          <X className="size-3" />
                        </button>
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            void selectSession(item.id);
                            onNavigate?.();
                          }}
                          className="flex min-w-0 flex-1 items-center gap-2 text-left"
                          title={displayTitle}
                        >
                          <MessageSquare
                            className={cn(
                              "size-3 shrink-0",
                              active ? "text-sky-400" : "opacity-55",
                            )}
                          />
                          <span className="min-w-0 flex-1 truncate">{displayTitle}</span>
                        </button>
                        <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setEditingId(item.id);
                              setDraftTitle(displayTitle);
                            }}
                            aria-label="Rename chat"
                            className="rounded p-1 text-[var(--wis-muted)] hover:bg-[var(--wis-card)] hover:text-[var(--wis-text)]"
                          >
                            <Pencil className="size-3" />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              void deleteSession(item.id);
                            }}
                            aria-label="Delete chat"
                            className="rounded p-1 text-[var(--wis-muted)] hover:bg-red-500/10 hover:text-red-400"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
