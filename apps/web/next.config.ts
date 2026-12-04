import type { NextConfig } from "next";

const config: NextConfig = {
  reactStrictMode: true,
  allowedDevOrigins: ["127.0.0.1", "192.168.1.10"],
  // /wis-api/* is proxied by app/wis-api/[...path]/route.ts so SSE
  // responses are streamed instead of buffered by a rewrite.
};

export default config;
