'use client';
import { motion, useReducedMotion } from 'motion/react';

// The real request path (specs/architecture.md): browser → ingress → work-svc → context-svc / oce-svc,
// each with its stores. Packets travel the edges with SVG animateMotion; hidden under reduced motion (CSS).
type Node = { id: string; x: number; y: number; w: number; label: string; sub: string; tone: string };

const NODES: Node[] = [
  { id: 'browser', x: 20, y: 150, w: 112, label: 'Browser', sub: 'Solid · :5173', tone: '#2563eb' },
  { id: 'ingress', x: 168, y: 150, w: 112, label: 'Ingress', sub: 'Vite proxy · F5', tone: '#475569' },
  { id: 'work', x: 316, y: 150, w: 120, label: 'work-svc', sub: 'REST · Cedar · :8100', tone: '#0f8a7e' },
  {
    id: 'context',
    x: 480,
    y: 56,
    w: 124,
    label: 'context-svc',
    sub: 'graph · search · :8101',
    tone: '#7c3aed',
  },
  { id: 'oce', x: 480, y: 244, w: 124, label: 'oce-svc', sub: 'agents · :8102', tone: '#be185d' },
  { id: 'pg', x: 316, y: 268, w: 120, label: 'Postgres', sub: 'work schema', tone: '#15803d' },
  { id: 'redis', x: 316, y: 36, w: 120, label: 'Redis', sub: 'pub/sub · runs', tone: '#c2410c' },
];

const EDGES: [string, string, number][] = [
  ['browser', 'ingress', 0],
  ['ingress', 'work', 0.4],
  ['work', 'context', 0.9],
  ['work', 'oce', 1.4],
  ['work', 'pg', 0.7],
  ['work', 'redis', 1.1],
];

const H = 46;
const center = (n: Node) => ({ x: n.x + n.w / 2, y: n.y + H / 2 });
const byId = Object.fromEntries(NODES.map((n) => [n.id, n]));

function edgePath(a: Node, b: Node) {
  const p = center(a);
  const q = center(b);
  const mx = (p.x + q.x) / 2;
  return `M${p.x},${p.y} C${mx},${p.y} ${mx},${q.y} ${q.x},${q.y}`;
}

export function SystemDiagram({ caption }: { caption: string }) {
  const reduce = useReducedMotion();
  return (
    <figure className="relative w-full">
      <svg viewBox="0 0 624 340" className="h-auto w-full" role="img" aria-label={caption}>
        <defs>
          <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" className="fill-fd-foreground/10" />
          </pattern>
        </defs>
        <rect width="624" height="340" fill="url(#dots)" rx="16" />
        {EDGES.map(([a, b], i) => (
          <motion.path
            key={`${a}-${b}`}
            id={`edge-${a}-${b}`}
            d={edgePath(byId[a], byId[b])}
            fill="none"
            className="stroke-fd-foreground/25"
            strokeWidth={1.25}
            initial={{ pathLength: 0 }}
            animate={{ pathLength: 1 }}
            transition={
              reduce ? { duration: 0 } : { duration: 0.7, delay: 0.15 + i * 0.08, ease: [0.22, 1, 0.36, 1] }
            }
          />
        ))}
        {EDGES.map(([a, b, delay]) => (
          <circle key={`p-${a}-${b}`} className="packet" r="3.2" fill={byId[b].tone} opacity="0.9">
            <animateMotion dur="2.4s" begin={`${1 + delay}s`} repeatCount="indefinite" rotate="auto">
              <mpath href={`#edge-${a}-${b}`} />
            </animateMotion>
          </circle>
        ))}
        {NODES.map((n, i) => (
          <motion.g
            key={n.id}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={
              reduce ? { duration: 0 } : { duration: 0.35, delay: 0.05 * i, ease: [0.22, 1, 0.36, 1] }
            }
          >
            <rect
              x={n.x}
              y={n.y}
              width={n.w}
              height={H}
              rx="10"
              className="fill-fd-background stroke-fd-foreground/15"
              strokeWidth="1"
            />
            <rect x={n.x + 10} y={n.y + 12} width="4" height="22" rx="2" fill={n.tone} />
            <text x={n.x + 22} y={n.y + 20} className="fill-fd-foreground text-[12.5px] font-semibold">
              {n.label}
            </text>
            <text x={n.x + 22} y={n.y + 35} className="fill-fd-muted-foreground font-mono text-[9.5px]">
              {n.sub}
            </text>
          </motion.g>
        ))}
      </svg>
      <figcaption className="mt-2 text-center text-xs text-fd-muted-foreground">{caption}</figcaption>
    </figure>
  );
}
