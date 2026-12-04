"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";

const OPTIONS = [
  { value: "light", icon: Sun, label: "Light" },
  { value: "dark", icon: Moon, label: "Dark" },
  { value: "system", icon: Monitor, label: "System" },
] as const;

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const { theme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(() => () => {}, () => true, () => false);

  if (!mounted) {
    return (
      <div className="h-7 w-[86px] rounded-lg border border-[var(--wis-border)] bg-[var(--wis-card)]" />
    );
  }

  return (
    <div
      className="flex items-center gap-0.5 rounded-lg border border-[var(--wis-border)] bg-[var(--wis-card)] p-0.5"
      role="group"
      aria-label="Theme"
    >
      {OPTIONS.map((option) => {
        const Icon = option.icon;
        const active = theme === option.value;
        return (
          <button
            key={option.value}
            type="button"
            onClick={() => setTheme(option.value)}
            aria-label={option.label}
            title={option.label}
            className={cn(
              "flex items-center justify-center rounded-md transition",
              compact ? "size-7" : "size-6",
              active
                ? "bg-[var(--wis-accent-soft)] text-[var(--wis-accent)]"
                : "text-[var(--wis-muted)] hover:text-[var(--wis-text)]",
            )}
          >
            <Icon className="size-3.5" />
          </button>
        );
      })}
    </div>
  );
}
