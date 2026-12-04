"use client";

import { useState } from "react";
import { AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api-client";

type InteractionCardsProps = {
  answer: {
    run_id?: string;
    collection?: Record<string, any>;
  };
  onClarify?: (answer: string) => Promise<void> | void;
  onApprove?: (actionId: string) => Promise<void> | void;
  onReject?: (actionId: string) => Promise<void> | void;
  onReconcile?: (executionId: string, confirmedSuccess: boolean) => Promise<void> | void;
};

export function InteractionCards({
  answer,
  onClarify,
  onApprove,
  onReject,
  onReconcile,
}: InteractionCardsProps) {
  const collection = answer.collection ?? {};
  const clarification = collection.clarification;
  const card = collection.action_card;
  const execution = collection.execution;
  const [clarificationText, setClarificationText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const runId = answer.run_id;

  async function clarify() {
    if (!runId || !clarificationText.trim()) return;
    setBusy(true);
    try {
      if (onClarify) await onClarify(clarificationText);
      else await apiFetch(`/v1/runs/${runId}/resume`, { method: "POST", body: JSON.stringify({ answer: clarificationText }) });
      setMessage("Clarification sent");
    } finally {
      setBusy(false);
    }
  }

  async function approve(approved: boolean) {
    if (!runId || !card?.id) return;
    setBusy(true);
    try {
      if (approved && onApprove) await onApprove(card.id);
      else if (!approved && onReject) await onReject(card.id);
      else await apiFetch(`/v1/runs/${runId}/approve`, { method: "POST", body: JSON.stringify({ action_id: card.id, approved }) });
      setMessage(approved ? "Action approved" : "Action rejected");
    } finally {
      setBusy(false);
    }
  }

  async function reconcile(confirmedSuccess: boolean) {
    if (!runId || !execution?.id) return;
    setBusy(true);
    try {
      if (onReconcile) await onReconcile(execution.id, confirmedSuccess);
      else {
        await apiFetch(`/v1/runs/${runId}/reconcile`, {
          method: "POST",
          body: JSON.stringify({
            execution_id: execution.id,
            type: "owner_attestation",
            value: confirmedSuccess ? "Owner confirmed success" : "Owner confirmed failure",
            confirmed_success: confirmedSuccess,
          }),
        });
      }
      setMessage("Reconciliation recorded");
    } finally {
      setBusy(false);
    }
  }

  if (!clarification && !card && execution?.state !== "effect_unknown") return null;

  return (
    <div className="my-3 space-y-3">
      {clarification ? (
        <section className="rounded-2xl border border-sky-400/20 bg-sky-400/[0.04] p-4">
          <h4 className="text-sm font-semibold text-sky-200">More details needed</h4>
          <p className="mt-1 text-sm text-zinc-300">{clarification.message}</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <input
              value={clarificationText}
              onChange={(event) => setClarificationText(event.target.value)}
              className="min-w-48 flex-1 rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-sm"
              placeholder="Your answer"
            />
            <Button type="button" size="sm" onClick={clarify} disabled={busy || !clarificationText.trim()}>Send</Button>
          </div>
        </section>
      ) : null}
      {card ? (
        <section className="rounded-2xl border border-emerald-400/20 bg-emerald-400/[0.04] p-4">
          <div className="flex items-center gap-2 text-emerald-200">
            <ShieldCheck className="size-4" />
            <h4 className="text-sm font-semibold">Approval required</h4>
          </div>
          <div className="mt-2 space-y-1 text-sm text-zinc-200">
            {(card.line_items ?? []).map((item: any, index: number) => (
              <div key={index}>{item.description}{item.seats ? ` · ${item.seats.join(", ")}` : ""}</div>
            ))}
            {card.total ? <div className="font-semibold">{card.currency} {card.total}</div> : null}
          </div>
          <div className="mt-3 flex gap-2">
            <Button type="button" size="sm" onClick={() => approve(true)} disabled={busy}><CheckCircle2 className="size-3.5" /> Approve</Button>
            <Button type="button" variant="outline" size="sm" onClick={() => approve(false)} disabled={busy}>Reject</Button>
          </div>
        </section>
      ) : null}
      {execution?.state === "effect_unknown" ? (
        <section className="rounded-2xl border border-amber-400/20 bg-amber-400/[0.04] p-4">
          <div className="flex items-center gap-2 text-amber-200">
            <AlertTriangle className="size-4" />
            <h4 className="text-sm font-semibold">Reconcile this action</h4>
          </div>
          <p className="mt-1 text-sm text-zinc-300">The action was dispatched, but its outcome is unknown.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button type="button" size="sm" onClick={() => reconcile(true)} disabled={busy}>Confirmed success</Button>
            <Button type="button" variant="outline" size="sm" onClick={() => reconcile(false)} disabled={busy}>Confirmed failure</Button>
          </div>
        </section>
      ) : null}
      {message ? <div className="text-[11px] text-emerald-300">{message}</div> : null}
    </div>
  );
}
