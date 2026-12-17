import type { CSSProperties, ReactNode } from 'react';
import { cn } from '@/lib/cn';

// Entrance motion is CSS (app/global.css: .fade-in, .stagger-item): content is in the static HTML and
// visible without JS, server and client render the same markup, and prefers-reduced-motion turns it off.

/** Page content settles in on navigation: 8px rise + fade, 240ms. */
export function FadeIn({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  return (
    <div className={cn('fade-in', className)} style={delay ? { animationDelay: `${delay}s` } : undefined}>
      {children}
    </div>
  );
}

/** Children appear one after another (home page lists). */
export function Stagger({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={className}>{children}</div>;
}

export function StaggerItem({
  children,
  className,
  index = 0,
}: {
  children: ReactNode;
  className?: string;
  index?: number;
}) {
  return (
    <div
      className={cn('fade-in', className)}
      style={{ animationDelay: `${0.12 + index * 0.04}s` } as CSSProperties}
    >
      {children}
    </div>
  );
}
