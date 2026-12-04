"use client";

import { useState } from "react";
import { CheckCircle2, Globe, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";

type GoogleAuthButtonProps = {
  sessionId: string;
  scope?: string;
  profile?: string;
  profileName?: string;
  userDataDir?: string;
  className?: string;
};

type AuthState = "idle" | "starting" | "waiting_auth" | "ready" | "error";

export function GoogleAuthButton({
  sessionId,
  scope = "default",
  profile,
  profileName = "Default",
  userDataDir,
  className,
}: GoogleAuthButtonProps) {
  const [state, setState] = useState<AuthState>("idle");
  const [message, setMessage] = useState<string | null>(null);
  const [liveViewUrl, setLiveViewUrl] = useState<string | null>(null);

  async function start() {
    setState("starting");
    setMessage(null);
    try {
      const res = await fetch("/wis-api/v1/auth/google/start", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          scope,
          profile: profile ?? null,
          profile_name: profileName,
          user_data_dir: userDataDir ?? null,
          current_url: "https://accounts.google.com/",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Failed to start Google auth");
      const url = data.live_view_url as string | null;
      setLiveViewUrl(url);
      setState("waiting_auth");
      setMessage(data.message || "Sign in with Google in the isolated browser, then confirm.");
      if (url) window.open(url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setState("error");
      setMessage(err instanceof Error ? err.message : "Failed to start Google auth");
    }
  }

  async function finish() {
    setState("starting");
    setMessage(null);
    try {
      const res = await fetch("/wis-api/v1/auth/google/finish", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          scope,
          profile: profile ?? null,
          profile_name: profileName,
          user_data_dir: userDataDir ?? null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Failed to finish Google auth");
      setState("ready");
      setMessage("Google auth ready for browser-use Chrome profile.");
    } catch (err) {
      setState("error");
      setMessage(err instanceof Error ? err.message : "Failed to finish Google auth");
    }
  }

  return (
    <div className={className}>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" onClick={start} disabled={state === "starting"}>
          {state === "starting" ? <Loader2 className="size-3.5 animate-spin" /> : <Globe className="size-3.5" />}
          Google Auth
        </Button>
        {state === "waiting_auth" ? (
          <Button type="button" size="sm" onClick={finish}>
            <CheckCircle2 className="size-3.5" /> I signed in
          </Button>
        ) : null}
        {liveViewUrl ? (
          <Button type="button" variant="ghost" size="sm" onClick={() => window.open(liveViewUrl, "_blank", "noopener,noreferrer")}>
            Open Live View
          </Button>
        ) : null}
      </div>
      {message ? <div className="mt-1 text-[11px] text-[var(--wis-muted)]">{message}</div> : null}
    </div>
  );
}
