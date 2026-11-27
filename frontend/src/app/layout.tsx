import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "Finosauras · Concall Intelligence",
  description:
    "Real-time NSE/BSE earnings-call transcript ingestion, extraction and AI summaries",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-ink-950 font-sans antialiased">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
