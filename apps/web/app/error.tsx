"use client";

export default function Error({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main className="flex min-h-dvh items-center justify-center bg-[var(--wis-bg)] p-6 text-[var(--wis-text)]">
      <section className="max-w-md rounded-2xl border border-[var(--wis-border)] bg-[var(--wis-panel)] p-6">
        <h1 className="text-lg font-semibold">Something went wrong</h1>
        <p className="mt-2 text-sm text-[var(--wis-muted)]">The view failed safely. Try again or reload.</p>
        <button
          type="button"
          onClick={reset}
          className="mt-4 rounded-lg border border-[var(--wis-border)] bg-[var(--wis-card)] px-3 py-2 text-sm"
        >
          Try again
        </button>
      </section>
    </main>
  );
}
