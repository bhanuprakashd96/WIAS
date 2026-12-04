"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  AssistantRuntimeProvider,
  useLocalRuntime,
  type ChatModelAdapter,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import { API_BASE } from "@/lib/api";
import { uploadFile } from "@/lib/api-client";

const STORAGE_KEY = "wis_active_session_id";

type OpenAIMessage = { role: string; content: string };

export interface ChatSessionSummary {
  id: string;
  title: string;
  summary: string;
  entities: string[];
  created_at: string;
  updated_at: string;
}

interface ChatTurnDTO {
  seq: number;
  role: "user" | "assistant" | "system";
  content: string;
  ui_content?: string;
  run_id?: string | null;
  ts: string;
}

interface ChatSessionsContextValue {
  sessionId: string;
  sessions: ChatSessionSummary[];
  loadingSessions: boolean;
  loadingThread: boolean;
  selectSession: (id: string) => Promise<void>;
  newSession: () => void;
  deleteSession: (id: string) => Promise<void>;
  renameSession: (id: string, title: string) => Promise<void>;
  refreshSessions: () => Promise<void>;
}

const ChatSessionsContext = createContext<ChatSessionsContextValue | null>(null);

export function useChatSessions(): ChatSessionsContextValue {
  const ctx = useContext(ChatSessionsContext);
  if (!ctx) {
    throw new Error("useChatSessions must be used inside RuntimeProvider");
  }
  return ctx;
}

function makeSessionId(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return `web_${crypto.randomUUID()}`;
  }
  return `web_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function turnsToThreadMessages(sessionId: string, turns: ChatTurnDTO[]): ThreadMessageLike[] {
  return turns
    .filter((t) => t.role === "user" || t.role === "assistant")
    .map((t) => {
      const text = t.ui_content || t.content || "";
      const parsedDate = t.ts ? new Date(t.ts) : new Date();
      return {
        id: `${sessionId}_${t.seq}`,
        role: t.role,
        createdAt: Number.isNaN(parsedDate.getTime()) ? new Date() : parsedDate,
        content: [{ type: "text" as const, text }],
      };
    });
}

function toOpenAIMessages(messages: readonly any[]): OpenAIMessage[] {
  return messages.map((message) => ({
    role: message.role,
    content: (message.content ?? [])
      .filter((part: any) => part.type === "text")
      .map((part: any) => part.text)
      .join("\n"),
  }));
}

const uploadedFilesBySession = new Map<string, WeakMap<File, string>>();

async function collectUploadIds(messages: readonly any[], sessionId: string): Promise<string[]> {
  let cache = uploadedFilesBySession.get(sessionId);
  if (!cache) {
    cache = new WeakMap<File, string>();
    uploadedFilesBySession.set(sessionId, cache);
  }
  const uploadIds: string[] = [];
  for (const message of messages) {
    for (const attachment of message.attachments ?? []) {
      if (attachment.file instanceof File) {
        const cached = cache.get(attachment.file);
        if (cached) {
          uploadIds.push(cached);
        } else {
          const uploaded = await uploadFile(attachment.file, sessionId);
          cache.set(attachment.file, uploaded.id);
          uploadIds.push(uploaded.id);
        }
      }
    }
  }
  return Array.from(new Set(uploadIds));
}

function createWISAdapter(
  getSessionId: () => string,
  onRunFinished: () => void,
): ChatModelAdapter {
  return {
    async *run({ messages, abortSignal }) {
      const sid = getSessionId();
      let runId: string | null = null;
      let completed = false;
      let reasoningText = "";
      let contentText = "";

      const buildContent = () => {
        const parts: Array<{ type: "reasoning"; text: string } | { type: "text"; text: string }> = [];
        if (reasoningText) {
          parts.push({ type: "reasoning" as const, text: reasoningText });
        }
        if (contentText) {
          parts.push({ type: "text" as const, text: contentText });
        }
        return parts;
      };

      const processLine = (raw: string): boolean => {
        const line = raw.trim();
        if (!line.startsWith("data:")) return false;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") {
          completed = true;
          return false;
        }
        let chunk: any;
        try {
          chunk = JSON.parse(payload);
        } catch {
          return false;
        }
        const choice = chunk.choices?.[0];
        const delta = choice?.delta ?? {};
        let changed = false;
        if (delta.reasoning_content) {
          reasoningText += delta.reasoning_content;
          changed = true;
        }
        if (delta.content) {
          contentText += delta.content;
          changed = true;
        }
        if (choice?.finish_reason === "stop") {
          completed = true;
        }
        return changed;
      };

      try {
        const uploadIds = await collectUploadIds(messages, sid);
        const response = await fetch(`${API_BASE}/v1/chat/completions`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Session-Id": sid,
          },
          body: JSON.stringify({
            model: "deeprelay/deepseek-v4.1-flash",
            session_id: sid,
            upload_ids: uploadIds,
            messages: toOpenAIMessages(messages),
            stream: true,
          }),
          signal: abortSignal,
        });

        if (!response.ok || !response.body) {
          let detail = `${response.status} ${response.statusText}`.trim();
          try {
            const errJson = await response.json();
            if (errJson?.detail) detail = String(errJson.detail);
          } catch {
            // Keep HTTP status fallback.
          }
          throw new Error(`WIS API error: ${detail}`);
        }

        runId = response.headers.get("X-WIS-Run-Id");
        if (typeof window !== "undefined") {
          window.localStorage.setItem(STORAGE_KEY, sid);
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() ?? "";
          let dirty = false;
          for (const raw of lines) {
            if (processLine(raw)) dirty = true;
          }
          if (dirty) {
            yield { content: buildContent() };
          }
        }
        buffer += decoder.decode();
        if (buffer.trim() && processLine(buffer)) {
          yield { content: buildContent() };
        }

        if (!completed && runId && !abortSignal?.aborted) {
          try {
            const sessionRes = await fetch(`${API_BASE}/v1/chat/sessions/${encodeURIComponent(sid)}`, {
              cache: "no-store",
            });
            if (sessionRes.ok) {
              const data = await sessionRes.json();
              const turns = Array.isArray(data?.turns) ? data.turns : [];
              const last = [...turns]
                .reverse()
                .find((turn: any) => turn.role === "assistant" && turn.run_id === runId);
              const recovered = last?.ui_content || last?.content || "";
              if (recovered) {
                contentText = recovered;
                yield { content: buildContent() };
                completed = true;
              }
            }
          } catch {
            // Recovery is best-effort; the run remains available on reload.
          }
        }
      } finally {
        if (runId && !completed && abortSignal?.aborted) {
          try {
            const stateRes = await fetch(`${API_BASE}/v1/runs/${runId}`, { cache: "no-store" });
            const state = stateRes.ok ? String((await stateRes.json())?.status || "") : "";
            if (!["succeeded", "degraded", "failed", "abstained", "cancelled"].includes(state)) {
              void fetch(`${API_BASE}/v1/runs/${runId}/cancel`, {
                method: "POST",
                credentials: "same-origin",
                keepalive: true,
              }).catch(() => undefined);
            }
          } catch {
            // If the state check fails, do not cancel a possibly finished run.
          }
        }
        onRunFinished();
      }
    },
  };
}

export function RuntimeProvider({ children }: Readonly<{ children: ReactNode }>) {
  const [sessionId, setSessionId] = useState<string>(() => makeSessionId());
  const sessionIdRef = useRef(sessionId);
  const didBootstrap = useRef(false);

  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [loadingThread, setLoadingThread] = useState(false);

  const refreshSessions = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/v1/chat/sessions?limit=40`, { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data?.sessions)) {
        setSessions(data.sessions);
      }
    } catch {
      // Backend might be restarting momentarily.
    } finally {
      setLoadingSessions(false);
    }
  }, [setSessions]);

  const adapter = useMemo(
    () =>
      createWISAdapter(
        () => sessionId,
        () => {
          void refreshSessions();
        },
      ),
    [sessionId, refreshSessions],
  );

  const runtime = useLocalRuntime(adapter);

  const selectSession = useCallback(
    async (id: string) => {
      setLoadingThread(true);
      try {
        const res = await fetch(`${API_BASE}/v1/chat/sessions/${encodeURIComponent(id)}`, {
          cache: "no-store",
        });
        if (!res.ok) {
          if (typeof window !== "undefined" && window.localStorage.getItem(STORAGE_KEY) === id) {
            window.localStorage.removeItem(STORAGE_KEY);
          }
          return;
        }
        const data = await res.json();
        const turns: ChatTurnDTO[] = Array.isArray(data?.turns) ? data.turns : [];
        const threadMessages = turnsToThreadMessages(id, turns);
        try {
          if (runtime.thread.getState().isRunning) runtime.thread.cancelRun();
        } catch {
          // Ignore if no active run.
        }
        sessionIdRef.current = id;
        setSessionId(id);
        if (typeof window !== "undefined") {
          window.localStorage.setItem(STORAGE_KEY, id);
        }
        runtime.thread.reset(threadMessages);
      } finally {
        setLoadingThread(false);
      }
    },
    [runtime],
  );

  const newSession = useCallback(() => {
    try {
      if (runtime.thread.getState().isRunning) runtime.thread.cancelRun();
    } catch {
      // Ignore if no active run.
    }
    const fresh = makeSessionId();
    sessionIdRef.current = fresh;
    setSessionId(fresh);
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(STORAGE_KEY);
    }
    runtime.thread.reset([]);
  }, [runtime]);

  const deleteSession = useCallback(
    async (id: string) => {
      try {
        const res = await fetch(`${API_BASE}/v1/chat/sessions/${encodeURIComponent(id)}`, {
          method: "DELETE",
        });
        if (!res.ok) return;
        setSessions((prev) => prev.filter((s) => s.id !== id));
        if (sessionIdRef.current === id) {
          newSession();
        }
      } catch {
        // Ignore transient network errors.
      }
    },
    [newSession],
  );

  const renameSession = useCallback(async (id: string, title: string) => {
    const clean = title.trim();
    if (!clean) return;
    try {
      const res = await fetch(`${API_BASE}/v1/chat/sessions/${encodeURIComponent(id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: clean }),
      });
      if (!res.ok) return;
      setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, title: clean } : s)));
    } catch {
      // Ignore transient network errors.
    }
  }, [setSessions]);

  useEffect(() => {
    if (didBootstrap.current) return;
    didBootstrap.current = true;
    setTimeout(() => void refreshSessions(), 0);
    if (typeof window === "undefined") return;
    const savedId = window.localStorage.getItem(STORAGE_KEY);
    if (savedId) {
      setTimeout(() => void selectSession(savedId), 0);
    }
  }, [refreshSessions, selectSession]);

  const ctxValue = useMemo<ChatSessionsContextValue>(
    () => ({
      sessionId,
      sessions,
      loadingSessions,
      loadingThread,
      selectSession,
      newSession,
      deleteSession,
      renameSession,
      refreshSessions,
    }),
    [
      sessionId,
      sessions,
      loadingSessions,
      loadingThread,
      selectSession,
      newSession,
      deleteSession,
      renameSession,
      refreshSessions,
    ],
  );

  return (
    <ChatSessionsContext.Provider value={ctxValue}>
      <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>
    </ChatSessionsContext.Provider>
  );
}
