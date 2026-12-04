"use client";

import { useAui } from "@assistant-ui/react";
import {
  Activity,
  ArrowUpRight,
  Building2,
  Globe2,
  MapPin,
  ShieldAlert,
  Sparkles,
  TrendingUp,
  Virus,
} from "lucide-react";

const PROMPTS = [
  {
    icon: Globe2,
    label: "Live events",
    title: "What changed in India today?",
    prompt: "What are the latest trends and events happening across India today? Break it down by state.",
    tone: "sky",
  },
  {
    icon: ShieldAlert,
    label: "Cyber",
    title: "Latest exploited CVEs",
    prompt: "What are the most important newly exploited vulnerabilities this week? Include CISA KEV and NVD context.",
    tone: "red",
  },
  {
    icon: MapPin,
    label: "Geospatial",
    title: "Earthquakes in Japan",
    prompt: "Show me the latest earthquakes in Japan today with magnitude, depth, and official alerts.",
    tone: "emerald",
  },
  {
    icon: Building2,
    label: "Company",
    title: "Micron AI roles",
    prompt: "Bring me Micron Technology job openings focused on AI, with locations and requirements.",
    tone: "amber",
  },
  {
    icon: Virus,
    label: "Health",
    title: "Outbreaks this week",
    prompt: "What disease outbreaks and health alerts are active this week? Include WHO and CDC sources.",
    tone: "violet",
  },
  {
    icon: TrendingUp,
    label: "Markets",
    title: "What moved today?",
    prompt: "What are the biggest market and commodity moves today, and what is driving them?",
    tone: "sky",
  },
];

const TONE: Record<string, string> = {
  sky: "border-sky-400/20 bg-sky-400/[0.06] text-sky-300",
  red: "border-red-400/20 bg-red-400/[0.06] text-red-300",
  emerald: "border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-300",
  amber: "border-amber-400/20 bg-amber-400/[0.06] text-amber-300",
  violet: "border-violet-400/20 bg-violet-400/[0.06] text-violet-300",
};

export function WISWelcome() {
  const aui = useAui();
  const ask = (prompt: string) => {
    aui.composer.setText(prompt);
    aui.composer.send();
  };

  return (
    <div className="mx-auto w-full max-w-3xl px-2 py-8">
      <div className="mb-8 flex flex-col items-start gap-3">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-400/20 bg-sky-400/[0.06] px-3 py-1 text-[10.5px] font-medium tracking-wider text-sky-300 uppercase">
          <span className="size-1.5 animate-pulse rounded-full bg-emerald-400" />
          Multi-source intelligence online
        </span>
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-50 sm:text-4xl">
          Ask the world what changed.
        </h1>
        <p className="max-w-xl text-[13.5px] leading-relaxed text-zinc-400">
          WIS fuses web search, specialised datasets, sensors, realtime feeds, and a
          knowledge graph — then answers with an evidence-linked brief, not a generic
          summary.
        </p>
      </div>

      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
        {PROMPTS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.title}
              type="button"
              onClick={() => ask(item.prompt)}
              className="group flex h-full flex-col items-start gap-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 text-left transition hover:-translate-y-0.5 hover:border-white/15 hover:bg-white/[0.04]"
            >
              <span className={`flex size-8 items-center justify-center rounded-xl border ${TONE[item.tone]}`}>
                <Icon className="size-4" />
              </span>
              <span className="min-w-0">
                <span className="block text-[10px] font-medium tracking-wider text-zinc-500 uppercase">
                  {item.label}
                </span>
                <span className="mt-0.5 block text-[13px] font-medium leading-snug text-zinc-200">
                  {item.title}
                </span>
              </span>
              <span className="mt-auto flex w-full items-center justify-between text-[10.5px] text-zinc-600 transition group-hover:text-sky-300">
                <span className="inline-flex items-center gap-1">
                  <Sparkles className="size-3" /> Run brief
                </span>
                <ArrowUpRight className="size-3.5" />
              </span>
            </button>
          );
        })}
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-3 text-[10.5px] text-zinc-600">
        <span className="inline-flex items-center gap-1">
          <Activity className="size-3" /> live collection
        </span>
        <span className="text-zinc-600">·</span>
        <span>web + datasets + sensors</span>
        <span className="text-zinc-600">·</span>
        <span>claim-level provenance</span>
        <span className="text-zinc-600">·</span>
        <span>local + global</span>
      </div>
    </div>
  );
}
