import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { Providers } from "./providers";
import { RuntimeProvider } from "./RuntimeProvider";

export const metadata: Metadata = {
  title: "WIS — Web Intelligence System",
  description: "Multi-source, realtime intelligence with verifiable answers.",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <Providers>
          <RuntimeProvider>{children}</RuntimeProvider>
        </Providers>
      </body>
    </html>
  );
}
