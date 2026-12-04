"use client";

export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <main className="flex min-h-dvh items-center justify-center bg-white p-6 text-black">
          <section className="max-w-md rounded-2xl border border-black/10 p-6">
            <h1 className="text-lg font-semibold">Something went wrong</h1>
            <p className="mt-2 text-sm text-black/70">The app failed safely. Try again or reload.</p>
            <button type="button" onClick={reset} className="mt-4 rounded-lg border border-black/10 px-3 py-2 text-sm">
              Try again
            </button>
          </section>
        </main>
      </body>
    </html>
  );
}
