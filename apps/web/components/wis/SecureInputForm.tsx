"use client";

import { useState } from "react";
import { LockKeyhole } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api-client";

type SecureInputFormProps = {
  runId: string;
  fields: Array<{ name: string; label: string; type?: string }>;
  onSubmit?: (values: Record<string, string>) => Promise<void> | void;
};

export function SecureInputForm({ runId, fields, onSubmit }: SecureInputFormProps) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setSaved(false);
    setError(null);
    try {
      if (onSubmit) await onSubmit(values);
      else {
        await apiFetch(`/v1/runs/${runId}/secure-inputs`, {
          method: "POST",
          body: JSON.stringify({ values }),
        });
      }
      setSaved(true);
      setValues({});
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to save secure details");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="my-3 rounded-2xl border border-white/10 bg-white/[0.025] p-4">
      <div className="flex items-center gap-2 text-sm font-semibold text-zinc-200">
        <LockKeyhole className="size-4 text-sky-300" /> Secure details
      </div>
      <p className="mt-1 text-xs text-zinc-500">These values are encrypted and are not added to the chat transcript.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {fields.map((field) => (
          <label key={field.name} className="text-xs text-zinc-400">
            {field.label}
            <input
              type={field.type ?? "text"}
              value={values[field.name] ?? ""}
              onChange={(event) => setValues((current) => ({ ...current, [field.name]: event.target.value }))}
              className="mt-1 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-sm text-zinc-100"
            />
          </label>
        ))}
      </div>
      <Button type="button" size="sm" className="mt-3" onClick={submit} disabled={busy || !Object.values(values).some(Boolean)}>
        Save secure details
      </Button>
      {saved ? <div className="mt-2 text-[11px] text-emerald-300">Secure details saved</div> : null}
      {error ? <div className="mt-2 text-[11px] text-red-300">{error}</div> : null}
    </section>
  );
}
