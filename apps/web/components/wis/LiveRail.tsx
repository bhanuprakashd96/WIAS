"use client";

import {
  Activity,
  Database,
  ExternalLink,
  Globe2,
  Radio,
  ShieldCheck,
  Zap,
} from "lucide-react";
import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";

type LiveEvent = {
  source: string;
  origin?: string;
  kind: string;
  title: string;
  url: string;
  summary?: string;
  country?: string | null;
  score?: number;
};

const FILTERS = [
  { id: "all", label: "All" },
  { id: "news", label: "News" },
  { id: "quakes", label: "Quakes" },
  { id: "weather", label: "Weather" },
  { id: "health", label: "Health" },
  { id: "disaster", label: "Disaster" },
] as const;

type FilterId = (typeof FILTERS)[number]["id"];

function categoryOf(event: LiveEvent): FilterId {
  const origin = (event.origin || event.source || "").toLowerCase();
  if (origin.includes("usgs") || origin.includes("emsc")) return "quakes";
  if (origin.includes("gdacs")) return "disaster";
  if (origin.includes("nws") || origin.includes("weather")) return "weather";
  if (origin.includes("who") || origin.includes("cdc") || origin.includes("health")) return "health";
  if (origin.includes("gdelt") || origin.includes("rss") || origin.includes("news")) return "news";
  return "news";
}

const BADGE: Record<string, string> = {
  quakes: "border-emerald-400/20 bg-emerald-400/[0.08] text-emerald-300",
  disaster: "border-amber-400/20 bg-amber-400/[0.08] text-amber-300",
  weather: "border-sky-400/20 bg-sky-400/[0.08] text-sky-300",
  health: "border-violet-400/20 bg-violet-400/[0.08] text-violet-300",
  news: "border-zinc-400/20 bg-zinc-400/[0.06] text-zinc-300",
};

type SourceCatalog = {
  web: { id: string; name: string; enabled: boolean }[];
  specialized: { id: string; name: string; enabled: boolean; kind?: string }[];
  realtime: { running: boolean; pollers: string[]; events: number };
};

function Section({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: typeof Activity;
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-white/[0.07] bg-white/[0.02]">
      <header className="flex items-center justify-between gap-2 border-b border-white/[0.06] px-3 py-2.5">
        <div className="flex items-center gap-2 text-[10px] font-semibold tracking-[0.14em] text-zinc-500 uppercase">
          <Icon className="size-3.5 text-sky-300" />
          {title}
        </div>
        {action}
      </header>
      <div className="p-3">{children}</div>
    </section>
  );
}

export function LiveRail() {
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [catalog, setCatalog] = useState<SourceCatalog | null>(null);
  const [online, setOnline] = useState(false);
  const [filter, setFilter] = useState<FilterId>("all");

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const [eventsResponse, sourcesResponse] = await Promise.all([
          fetch(`${API_BASE}/v1/intel/recent?limit=8`, { cache: "no-store" }),
          fetch(`${API_BASE}/v1/sources`, { cache: "no-store" }),
        ]);
        if (cancelled) return;
        setOnline(eventsResponse.ok && sourcesResponse.ok);
        if (eventsResponse.ok) {
          const data = await eventsResponse.json();
          setEvents(data.events ?? []);
        }
        if (sourcesResponse.ok) {
          setCatalog(await sourcesResponse.json());
        }
      } catch {
        if (!cancelled) setOnline(false);
      }
    };
    void load();
    const timer = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const enabledSpecialized = catalog?.specialized.filter((item) => item.enabled) ?? [];
  const enabledWeb = catalog?.web.filter((item) => item.enabled) ?? [];

  return (
    <div className="space-y-3">
      <Section
        icon={Radio}
        title="System"
        action={
          <span className="inline-flex items-center gap-1.5 text-[10px] text-zinc-500">
            <span
              className={`size-1.5 rounded-full ${online ? "animate-pulse bg-emerald-400" : "bg-red-400"}`}
            />
            {online ? "online" : "offline"}
          </span>
        }
      >
        <div className="grid grid-cols-2 gap-2">
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-2.5 py-2">
            <div className="flex items-center gap-1 text-[9.5px] tracking-wider text-zinc-500 uppercase">
              <Globe2 className="size-3" /> Web
            </div>
            <div className="mt-1 text-[13px] font-semibold text-zinc-200">
              {enabledWeb.length || "—"}
            </div>
            <div className="truncate text-[9.5px] text-zinc-600">
              {enabledWeb.map((item) => item.id).join(" · ")}
            </div>
          </div>
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-2.5 py-2">
            <div className="flex items-center gap-1 text-[9.5px] tracking-wider text-zinc-500 uppercase">
              <Database className="size-3" /> Specialised
            </div>
            <div className="mt-1 text-[13px] font-semibold text-zinc-200">
              {enabledSpecialized.length || "—"}
            </div>
            <div className="truncate text-[9.5px] text-zinc-600">
              {enabledSpecialized.slice(0, 4).map((item) => item.id).join(" · ")}
            </div>
          </div>
        </div>
        <div className="mt-2 flex items-center justify-between rounded-xl border border-white/[0.06] bg-white/[0.02] px-2.5 py-2">
          <span className="flex items-center gap-1.5 text-[10.5px] text-zinc-400">
            <Zap className="size-3 text-amber-300" /> Realtime pollers
          </span>
          <span className="font-mono text-[11px] text-zinc-300">
            {catalog?.realtime.pollers.length ?? 0}
          </span>
        </div>
      </Section>

      <Section
        icon={Activity}
        title="Live intelligence"
        action={
          <span className="font-mono text-[10px] text-zinc-600">
            {catalog?.realtime.events ?? 0} stored
          </span>
        }
      >
        <div className="mb-2 flex flex-wrap gap-1">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setFilter(item.id)}
              className={`rounded-full border px-2 py-0.5 text-[9.5px] font-medium transition ${
                filter === item.id
                  ? "border-sky-400/25 bg-sky-400/10 text-sky-200"
                  : "border-[var(--wis-border)] text-[var(--wis-muted)] hover:text-[var(--wis-text)]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        {events.length ? (
          <div className="space-y-2">
            {events
              .filter((event) => filter === "all" || categoryOf(event) === filter)
              .map((event, index) => (
              <a
                key={`${event.url}-${index}`}
                href={event.url}
                target="_blank"
                rel="noreferrer"
                className="group block rounded-xl border border-white/[0.055] bg-white/[0.015] px-2.5 py-2 transition hover:border-sky-400/25 hover:bg-white/[0.03]"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[9px] tracking-wider uppercase ${BADGE[categoryOf(event)]}`}>
                    {event.origin || event.source || event.kind}
                  </span>
                  <ExternalLink className="size-3 text-zinc-700 transition group-hover:text-sky-300" />
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-zinc-300">
                  {event.title}
                </p>
                <div className="mt-1 flex items-center gap-2 text-[9.5px] text-zinc-600">
                  {event.country ? <span>{event.country}</span> : null}
                  {event.score ? <span>· {Math.round(event.score * 100)}%</span> : null}
                </div>
              </a>
            ))}
            {events.filter((event) => filter === "all" || categoryOf(event) === filter).length === 0 ? (
              <p className="py-2 text-center text-[11px] text-zinc-600">
                No {filter} events in the current window.
              </p>
            ) : null}
          </div>
        ) : (
          <p className="py-2 text-center text-[11px] text-zinc-600">
            Live feed is warming up.
          </p>
        )}
      </Section>

      <Section icon={ShieldCheck} title="Evidence policy">
        <ul className="space-y-1.5 text-[10.5px] leading-relaxed text-zinc-500">
          <li className="flex gap-2">
            <span className="mt-1.5 size-1 shrink-0 rounded-full bg-emerald-400/70" />
            Claim-level anchors and independent-domain corroboration
          </li>
          <li className="flex gap-2">
            <span className="mt-1.5 size-1 shrink-0 rounded-full bg-sky-400/70" />
            Single-source claims are labelled, never hidden
          </li>
          <li className="flex gap-2">
            <span className="mt-1.5 size-1 shrink-0 rounded-full bg-amber-400/70" />
            Gaps become next collection requirements
          </li>
        </ul>
      </Section>
    </div>
  );
}
