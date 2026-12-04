"use client";

import { useState } from "react";
import { Globe2, Loader2, Play } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api-client";

type BrowserControlProps = {
  sessionId: string;
  headless: boolean;
  liveViewUrl?: string | null;
  onTakeover?: () => void;
  onResume?: () => void;
};

export function BrowserControl({
  sessionId,
  headless,
  liveViewUrl: initialLiveViewUrl,
  onTakeover,
  onResume,
}: BrowserControlProps) {
  const [busy, setBusy] = useState(false);
  const [humanControl, setHumanControl] = useState(false);
  const [resumed, setResumed] = useState(false);
  const [liveViewUrl, setLiveViewUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (headless) return null;

  async function showBrowser() {
    setBusy(true);
    setError(null);
    try {
      const response = await apiFetch(`/v1/browser/sessions/${sessionId}/show`, {
        method: "POST",
        body: JSON.stringify({ reason: "user_takeover" }),
      });
      const data = await response.json();
      setLiveViewUrl(data.live_view_url ?? null);
      setHumanControl(true);
      setResumed(false);
      onTakeover?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to open browser");
    } finally {
      setBusy(false);
    }
  }

  async function resume() {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/v1/browser/sessions/${sessionId}/resume`, { method: "POST", body: "{}" });
      setHumanControl(false);
      setResumed(true);
      onResume?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to resume automation");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" onClick={showBrowser} disabled={busy || humanControl}>
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : <Globe2 className="size-3.5" />}
          Show Browser
        </Button>
        {liveViewUrl ? (
          <Button type="button" variant="ghost" size="sm" onClick={() => window.open(liveViewUrl, "_blank", "noopener,noreferrer")}>
            Open Live View
          </Button>
        ) : null}
        {humanControl ? (
          <Button type="button" size="sm" onClick={resume} disabled={busy}>
            <Play className="size-3.5" /> Resume Automation
          </Button>
        ) : null}
      </div>
      {humanControl ? <div className="text-[11px] text-amber-300">Human control active</div> : null}
      {resumed ? <div className="text-[11px] text-emerald-300">Automation resumed</div> : null}
      {error ? <div className="text-[11px] text-red-300">{error}</div> : null}
    </div>
  );
}
