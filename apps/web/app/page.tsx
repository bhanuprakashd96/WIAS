"use client";

import { useAui } from "@assistant-ui/react";
import {
  Binary,
  Command,
  Database,
  Globe2,
  Menu,
  PanelRight,
  Plus,
  Radio,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { useState } from "react";
import { useChatSessions } from "@/app/RuntimeProvider";
import { Thread } from "@/components/assistant-ui/elements/thread.aui";
import { BriefMessage } from "@/components/wis/BriefMessage";
import { ChatHistory } from "@/components/wis/ChatHistory";
import { LiveRail } from "@/components/wis/LiveRail";
import { ThemeToggle } from "@/components/wis/ThemeToggle";
import { WISWelcome } from "@/components/wis/Welcome";
import { cn } from "@/lib/utils";

const THREAD_COMPONENTS = {
  AssistantMessage: BriefMessage,
  Welcome: WISWelcome,
};

const PLANES = [
  { icon: Globe2, label: "Web search", detail: "wigolo · ddgs" },
  { icon: Radio, label: "Realtime", detail: "7 pollers" },
  { icon: Database, label: "Datasets", detail: "GDELT · USGS · GDACS" },
  { icon: ShieldCheck, label: "Cyber", detail: "KEV · NVD" },
  { icon: Binary, label: "Registries", detail: "GLEIF · OpenAlex" },
];

export default function Home() {
  const aui = useAui();
  const { sessionId, sessions, newSession } = useChatSessions();
  const [panel, setPanel] = useState<"nav" | "ops" | null>(null);
  const [planesOpen, setPlanesOpen] = useState(false);
  const activeSession = sessions.find((s) => s.id === sessionId);
  const activeTitle = activeSession?.title?.trim() || "Intelligence brief";

  return (
    <main className="wis-app">
      {panel ? (
        <button
          type="button"
          aria-label="Close panel"
          className="wis-backdrop"
          onClick={() => setPanel(null)}
        />
      ) : null}

      <aside className={cn("wis-left", panel === "nav" && "is-open")}>
        <div className="flex items-center justify-between gap-2 px-1">
          <div className="flex items-center gap-2.5">
            <span className="flex size-9 items-center justify-center rounded-xl border border-sky-400/25 bg-gradient-to-br from-sky-400/20 to-emerald-400/10 shadow-[0_0_24px_-8px_rgba(56,189,248,0.6)]">
              <Sparkles className="size-4 text-sky-300" />
            </span>
            <div>
              <div className="text-[15px] font-semibold tracking-[0.22em] text-[var(--wis-text)]">WIS</div>
              <div className="text-[9.5px] tracking-wider text-[var(--wis-muted)] uppercase">
                Intelligence workspace
              </div>
            </div>
          </div>
          <button
            type="button"
            className="wis-mobile-close"
            onClick={() => setPanel(null)}
            aria-label="Close navigation"
          >
            <X className="size-4" />
          </button>
        </div>

        <button
          type="button"
          onClick={() => {
            aui.composer.setText("");
            newSession();
            setPanel(null);
          }}
          className="mt-4 flex w-full items-center justify-center gap-1.5 rounded-xl border border-sky-400/25 bg-sky-400/[0.08] px-3 py-2 text-[12px] font-medium text-sky-200 transition hover:bg-sky-400/[0.14]"
        >
          <Plus className="size-3.5" /> New chat
        </button>

        <ChatHistory onNavigate={() => setPanel(null)} />

        <div className="mt-2 border-t border-[var(--wis-border)] pt-2">
          <button
            type="button"
            onClick={() => setPlanesOpen((v) => !v)}
            className="flex w-full items-center justify-between px-2 py-1 text-[9.5px] font-semibold tracking-[0.16em] text-[var(--wis-muted)] uppercase hover:text-[var(--wis-text)]"
          >
            <span>Collection planes</span>
            <span className="font-mono text-[9px] opacity-60">{planesOpen ? "−" : "+"}</span>
          </button>
          {planesOpen ? (
            <div className="mt-1 space-y-0.5">
              {PLANES.map((plane) => {
                const Icon = plane.icon;
                return (
                  <div
                    key={plane.label}
                    className="flex items-center gap-2 rounded-lg px-2 py-1 text-[10.5px] text-[var(--wis-muted)]"
                  >
                    <Icon className="size-3 opacity-60" />
                    <span className="min-w-0 flex-1 truncate">{plane.label}</span>
                    <span className="truncate font-mono text-[9px] opacity-50">{plane.detail}</span>
                  </div>
                );
              })}
            </div>
          ) : null}
        </div>

        <div className="mt-2 space-y-1.5 border-t border-[var(--wis-border)] pt-2.5">
          <div className="flex items-center justify-between rounded-lg bg-[var(--wis-card)] px-2.5 py-1.5 text-[10px] text-[var(--wis-muted)]">
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="size-3 text-emerald-400/80" /> A4 autonomy
            </span>
            <span className="font-mono opacity-60">v0.1</span>
          </div>
        </div>
      </aside>

      <section className="wis-center">
        <header className="wis-topbar">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              className="wis-mobile-btn"
              onClick={() => setPanel("nav")}
              aria-label="Open navigation"
            >
              <Menu className="size-4" />
            </button>
            <div className="flex min-w-0 items-center gap-2 text-[11px] text-[var(--wis-muted)]">
              <span className="font-semibold tracking-[0.22em] text-[var(--wis-text)] sm:hidden">WIS</span>
              <span className="hidden text-[var(--wis-muted)] sm:inline">Workspace</span>
              <span className="hidden text-[var(--wis-muted)] opacity-50 sm:inline">/</span>
              <span className="hidden truncate text-[var(--wis-text)] sm:inline">{activeTitle}</span>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className="hidden items-center gap-1.5 rounded-lg border border-[var(--wis-border)] bg-[var(--wis-card)] px-2 py-1 text-[10px] text-[var(--wis-muted)] sm:flex">
              <Command className="size-3" /> K
              <span className="opacity-50">commands</span>
            </span>
            <ThemeToggle compact />
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-2 py-1 text-[10px] font-medium text-emerald-300">
              <span className="size-1.5 animate-pulse rounded-full bg-emerald-400" />
              LIVE
            </span>
            <button
              type="button"
              className="wis-mobile-btn"
              onClick={() => setPanel("ops")}
              aria-label="Open operations"
            >
              <PanelRight className="size-4" />
            </button>
          </div>
        </header>
        <div className="wis-thread">
          <Thread components={THREAD_COMPONENTS} />
        </div>
      </section>

      <aside className={cn("wis-right", panel === "ops" && "is-open")}>
        <div className="flex items-center justify-between px-1 pb-2">
          <span className="text-[10px] font-semibold tracking-[0.16em] text-[var(--wis-muted)] uppercase">
            Operations
          </span>
          <div className="flex items-center gap-2">
            <span className="font-mono text-[9.5px] opacity-50">REALTIME</span>
            <button
              type="button"
              className="wis-mobile-close"
              onClick={() => setPanel(null)}
              aria-label="Close operations"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>
        <LiveRail />
      </aside>
    </main>
  );
}
