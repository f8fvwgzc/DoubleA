'use client';
import { useEffect, useId, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { motion, useReducedMotion } from 'motion/react';

type MermaidApi = typeof import('mermaid').default;
let loader: Promise<MermaidApi> | undefined;
const load = () => (loader ??= import('mermaid').then((m) => m.default));

/** Mix a #rrggbb colour with another (t = share of `b`). */
function mix(a: string, b: string, t: number) {
  const p = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return `#${x
    .map((v, i) =>
      Math.round(v + (y[i] - v) * t)
        .toString(16)
        .padStart(2, '0'),
    )
    .join('')}`;
}

/** Theme variables from the page's section hue (--sec), neutral everywhere else. */
function themeVars(sec: string, dark: boolean) {
  const bg = dark ? '#141414' : '#ffffff';
  const fg = dark ? '#ededed' : '#171717';
  const node = mix(sec, bg, dark ? 0.78 : 0.9);
  return {
    darkMode: dark,
    background: 'transparent',
    fontFamily: 'var(--font-plex-sans), var(--font-plex-jp), system-ui, sans-serif',
    fontSize: '14px',
    primaryColor: node,
    primaryBorderColor: mix(sec, bg, dark ? 0.35 : 0.45),
    primaryTextColor: fg,
    secondaryColor: dark ? '#1f1f1f' : '#f6f6f6',
    secondaryBorderColor: dark ? '#3a3a3a' : '#d9d9d9',
    secondaryTextColor: fg,
    tertiaryColor: dark ? '#191919' : '#fafafa',
    tertiaryBorderColor: dark ? '#333333' : '#e5e5e5',
    tertiaryTextColor: fg,
    lineColor: dark ? '#6b6b6b' : '#a3a3a3',
    textColor: fg,
    clusterBkg: dark ? '#181818' : '#fbfbfb',
    clusterBorder: dark ? '#333333' : '#e3e3e3',
    edgeLabelBackground: bg,
    noteBkgColor: mix(sec, bg, dark ? 0.85 : 0.93),
    noteBorderColor: mix(sec, bg, dark ? 0.5 : 0.6),
    noteTextColor: fg,
    actorBkg: node,
    actorBorder: mix(sec, bg, dark ? 0.35 : 0.45),
    actorTextColor: fg,
    signalColor: fg,
    signalTextColor: fg,
    labelBoxBkgColor: node,
    labelBoxBorderColor: mix(sec, bg, 0.45),
    activationBkgColor: mix(sec, bg, dark ? 0.7 : 0.82),
    activationBorderColor: sec,
    sequenceNumberColor: bg,
  };
}

/** Renders a ```mermaid block (remarkMdxMermaid turns fences into <Mermaid chart="…" />). */
export function Mermaid({ chart }: { chart: string }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '');
  const ref = useRef<HTMLElement>(null);
  const { resolvedTheme } = useTheme();
  const reduce = useReducedMotion();
  const [svg, setSvg] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    const dark = resolvedTheme === 'dark';
    const sec =
      (ref.current && getComputedStyle(ref.current).getPropertyValue('--sec').trim()) ||
      (dark ? '#a3a3a3' : '#525252');
    load()
      .then(async (mermaid) => {
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: 'strict',
          theme: 'base',
          themeVariables: themeVars(/^#[0-9a-f]{6}$/i.test(sec) ? sec : '#525252', dark),
          flowchart: { curve: 'basis', htmlLabels: true, padding: 12 },
          sequence: { mirrorActors: false, actorMargin: 40 },
          er: { layoutDirection: 'TB' },
        });
        const out = await mermaid.render(`m${id}${dark ? 'd' : 'l'}`, chart.trim());
        if (alive) {
          setSvg(out.svg);
          setError('');
        }
      })
      .catch((e: unknown) => alive && setError(String(e)));
    return () => {
      alive = false;
    };
  }, [chart, id, resolvedTheme]);

  if (error) {
    return (
      <pre className="overflow-auto rounded-lg border border-fd-error/50 p-3 text-xs text-fd-error">
        Mermaid error: {error}
      </pre>
    );
  }
  return (
    <motion.figure
      ref={ref}
      initial={false}
      animate={{ opacity: svg ? 1 : 0.4 }}
      transition={{ duration: reduce ? 0 : 0.3, ease: 'easeOut' }}
      className="mermaid-figure not-prose my-6 flex min-h-24 justify-center overflow-x-auto rounded-xl border p-4"
      // Mermaid output, rendered with securityLevel 'strict' from charts written in this repo.
      dangerouslySetInnerHTML={svg ? { __html: svg } : undefined}
    />
  );
}
