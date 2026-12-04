import http from "node:http";
import https from "node:https";
import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const BACKEND = process.env.WIS_BACKEND_URL ?? "http://127.0.0.1:8000";

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const url = new URL(req.url);
  const target = new URL(`${BACKEND}/${path.join("/")}${url.search}`);

  const headers: Record<string, string> = {};
  req.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (lower === "host" || lower === "content-length" || lower === "connection") return;
    headers[key] = value;
  });
  headers["accept-encoding"] = "identity";

  const bodyBuf =
    req.method !== "GET" && req.method !== "HEAD" ? Buffer.from(await req.arrayBuffer()) : null;
  if (bodyBuf) {
    headers["content-length"] = String(bodyBuf.byteLength);
  }

  const transport = target.protocol === "https:" ? https : http;

  return await new Promise<Response>((resolve) => {
    let settled = false;
    const finish = (res: Response) => {
      if (settled) return;
      settled = true;
      resolve(res);
    };

    const upstreamReq = transport.request(
      target,
      {
        method: req.method,
        headers,
      },
      (upstreamRes) => {
        const out = new Headers();
        for (const [k, v] of Object.entries(upstreamRes.headers)) {
          if (v === undefined) continue;
          const lower = k.toLowerCase();
          if (lower === "content-length" || lower === "content-encoding" || lower === "transfer-encoding" || lower === "connection") {
            continue;
          }
          if (Array.isArray(v)) {
            for (const item of v) out.append(k, item);
          } else {
            out.set(k, v);
          }
        }
        out.set("cache-control", "no-cache, no-transform");
        out.set("x-accel-buffering", "no");

        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            let closed = false;
            const safeClose = () => {
              if (closed) return;
              closed = true;
              try {
                controller.close();
              } catch {
                // Already closed.
              }
            };
            const onAbort = () => {
              upstreamReq.destroy();
              safeClose();
            };
            req.signal.addEventListener("abort", onAbort, { once: true });

            upstreamRes.on("data", (chunk: Buffer) => {
              if (closed) return;
              try {
                controller.enqueue(new Uint8Array(chunk));
              } catch {
                upstreamReq.destroy();
                safeClose();
              }
            });
            upstreamRes.on("end", () => {
              req.signal.removeEventListener("abort", onAbort);
              safeClose();
            });
            upstreamRes.on("error", (err) => {
              req.signal.removeEventListener("abort", onAbort);
              if (!closed) {
                closed = true;
                try {
                  controller.error(err);
                } catch {
                  // Ignore.
                }
              }
            });
          },
          cancel() {
            upstreamReq.destroy();
          },
        });

        finish(
          new Response(stream, {
            status: upstreamRes.statusCode ?? 502,
            statusText: upstreamRes.statusMessage ?? "",
            headers: out,
          }),
        );
      },
    );

    // Disable Node HTTP socket idle timeout so long SSE research streams never drop.
    upstreamReq.setTimeout(0);

    const abortUpstream = () => {
      upstreamReq.destroy();
      finish(new Response(null, { status: 499, statusText: "Client Closed Request" }));
    };
    if (req.signal.aborted) {
      abortUpstream();
      return;
    }
    req.signal.addEventListener("abort", abortUpstream, { once: true });

    upstreamReq.on("error", (err) => {
      req.signal.removeEventListener("abort", abortUpstream);
      finish(
        Response.json(
          { detail: `WIS backend error: ${err.message}` },
          { status: 502 },
        ),
      );
    });

    if (bodyBuf) {
      upstreamReq.write(bodyBuf);
    }
    upstreamReq.end();
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
export const OPTIONS = proxy;
