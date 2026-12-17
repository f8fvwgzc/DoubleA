import generated from '@/data/generated.json';
import { Src } from './src';

type Param = { name: string; type: string; default: string | null; note?: string };
type Method = {
  name: string;
  file: string;
  line: number;
  params: Param[];
  model?: string;
  returns: string;
  doc: string;
};
type Service = 'work-svc' | 'context-svc' | 'oce-svc';

const rpc = generated.rpc as Record<Service, Method[]>;

function sig(m: Method) {
  const ps = m.params.map((p) => `${p.name}${p.default !== null ? '?' : ''}`).join(', ');
  return `${m.name}(${ps})`;
}

/** Every JSON-RPC method of a service, read from the code by `pnpm docs:sync`. */
export function RpcTable({ service }: { service: Service }) {
  const methods = rpc[service];
  return (
    <div className="not-prose my-4 overflow-x-auto rounded-lg border">
      <table className="w-full text-sm">
        <thead className="bg-fd-muted/50 text-left text-xs text-fd-muted-foreground">
          <tr>
            <th className="px-3 py-2 font-medium">Method and params (? = optional)</th>
            <th className="px-3 py-2 font-medium">Returns</th>
            <th className="px-3 py-2 font-medium">Handler</th>
          </tr>
        </thead>
        <tbody>
          {methods.map((m) => (
            <tr key={m.name} className="border-t align-top">
              <td className="px-3 py-2">
                <a
                  href={`#${m.name.replaceAll('.', '')}`}
                  className="font-mono text-[0.8rem] hover:underline"
                >
                  {sig(m)}
                </a>
                {m.doc ? <div className="mt-0.5 text-xs text-fd-muted-foreground">{m.doc}</div> : null}
              </td>
              <td className="px-3 py-2 font-mono text-xs">{m.returns || '—'}</td>
              <td className="px-3 py-2">
                <Src path={m.file} line={m.line} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="border-t px-3 py-1.5 text-xs text-fd-muted-foreground">
        {methods.length} methods · extracted from <code>@rpc.method(…)</code> handlers by{' '}
        <code>pnpm docs:sync</code>
      </div>
    </div>
  );
}

/** The params of one method as a compact table (types and defaults straight from the handler). */
export function RpcParams({ service, method }: { service: Service; method: string }) {
  const m = rpc[service].find((x) => x.name === method);
  if (!m) return <p className="text-fd-error">Unknown method {method} — run pnpm docs:sync.</p>;
  if (!m.params.length) return <p className="text-sm text-fd-muted-foreground">No params.</p>;
  return (
    <div className="not-prose my-3 overflow-x-auto rounded-lg border">
      <table className="w-full text-sm">
        <thead className="bg-fd-muted/50 text-left text-xs text-fd-muted-foreground">
          <tr>
            <th className="px-3 py-1.5 font-medium">Param{m.model ? ` (${m.model})` : ''}</th>
            <th className="px-3 py-1.5 font-medium">Type</th>
            <th className="px-3 py-1.5 font-medium">Default</th>
          </tr>
        </thead>
        <tbody>
          {m.params.map((p) => (
            <tr key={p.name} className="border-t align-top">
              <td className="px-3 py-1.5 font-mono text-xs">
                {p.name}
                {p.note ? <div className="font-sans text-fd-muted-foreground">{p.note}</div> : null}
              </td>
              <td className="px-3 py-1.5 font-mono text-xs">{p.type}</td>
              <td className="px-3 py-1.5 font-mono text-xs">{p.default ?? 'required'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Small numbers for prose: <Fact k="rpc.work-svc" /> etc. */
export function Fact({
  k,
}: {
  k: 'operations' | 'schemas' | 'rpc.work-svc' | 'rpc.context-svc' | 'rpc.oce-svc';
}) {
  if (k === 'operations') return <>{generated.openapi.operations}</>;
  if (k === 'schemas') return <>{generated.openapi.schemas}</>;
  return <>{rpc[k.slice(4) as Service].length}</>;
}
