"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

const NAV = [
  { href: "/", label: "Dashboard", icon: "▚" },
  { href: "/companies", label: "Companies", icon: "☰" },
  { href: "/filings", label: "Filings", icon: "▤" },
  { href: "/announcements", label: "Announcements", icon: "◍" },
  { href: "/jobs", label: "Jobs", icon: "⚙" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[240px_1fr]">
      <aside
        className={`${
          menuOpen ? "block" : "hidden"
        } border-b border-ink-700 bg-ink-900 lg:sticky lg:top-0 lg:block lg:h-screen lg:border-b-0 lg:border-r`}
      >
        <div className="flex items-center gap-3 px-5 py-5">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-accent-600 font-bold text-ink-950">
            Fi
          </div>
          <div>
            <div className="text-sm font-semibold text-mist-200">Finosauras</div>
            <div className="text-[11px] uppercase tracking-wider text-mist-400">
              Concall Intelligence
            </div>
          </div>
        </div>
        <nav className="px-3 pb-6">
          {NAV.map((item) => {
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMenuOpen(false)}
                className={`mt-1 flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${
                  active
                    ? "bg-ink-700 font-medium text-mist-200"
                    : "text-mist-400 hover:bg-ink-800 hover:text-mist-300"
                }`}
              >
                <span aria-hidden className="w-4 text-center text-xs opacity-70">
                  {item.icon}
                </span>
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="mx-3 mb-6 rounded-lg border border-ink-700 bg-ink-850 p-3 text-[11px] leading-relaxed text-mist-400">
          Real-time NSE &amp; BSE earnings-call transcript pipeline. Data is
          served live from the API — nothing on this dashboard is mocked.
        </div>
      </aside>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-10 flex items-center justify-between border-b border-ink-700 bg-ink-900/90 px-4 py-3 backdrop-blur lg:px-8">
          <button
            type="button"
            className="rounded-lg border border-ink-600 px-3 py-1.5 text-sm text-mist-300 lg:hidden"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label="Toggle navigation"
          >
            ☰
          </button>
          <div className="hidden text-sm text-mist-400 lg:block">
            {NAV.find((item) =>
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href),
            )?.label ?? "Concall Intelligence"}
          </div>
          <div className="text-xs text-mist-400">
            earnings-call transcript intelligence · NSE / BSE
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
