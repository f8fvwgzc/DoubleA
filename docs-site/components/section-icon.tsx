import {
  Activity,
  Bot,
  Braces,
  Database,
  Network,
  ShieldCheck,
  Sigma,
  SlidersHorizontal,
  Waypoints,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { ICON_COLOR } from '@/lib/sections';

// Only the section icons, so the bundle does not carry all of Lucide. Names match meta.json "icon".
const ICONS: Record<string, LucideIcon> = {
  Activity,
  Bot,
  Braces,
  Database,
  Network,
  ShieldCheck,
  Sigma,
  SlidersHorizontal,
  Waypoints,
};

/** Sidebar/page-tree icon: a Lucide icon tinted with its section's hue. */
export function SectionIcon({ name }: { name: string }) {
  const Icon = ICONS[name];
  if (!Icon) return null;
  const c = ICON_COLOR[name];
  return (
    <Icon
      className="section-icon"
      style={c ? ({ '--c-light': c.light, '--c-dark': c.dark } as React.CSSProperties) : undefined}
    />
  );
}
