# DoubleA docs site

Explains DoubleA step by step for people. The agent-facing source of truth stays in the repo's markdown
(`AGENTS.md`, `index.md`, `spec.md`, `specs/`); this site explains it and links back to the code.
Spec: [../specs/docs-site.md](../specs/docs-site.md).

```bash
make docs          # dev server on http://localhost:4000 (pnpm install + next dev)
make docs-build    # static site in docs-site/out (served by nginx later)
make docs-check    # docs:check + typecheck + lint
```

Stack: Next.js 16 (static export) · Fumadocs 17 (notebook layout, MDX, Orama-style static search) ·
fumadocs-openapi · KaTeX · Mermaid · motion · IBM Plex Sans / Sans JP / Mono. Needs Node ≥ 22.18
(`.nvmrc`); `make docs` picks nvm's Node 24 when installed.

## Layout

```
content/docs/<section>/<page>.mdx      English (source)
content/docs/<section>/<page>.ja.mdx   Japanese twin (same structure, same components)
content/docs/<section>/meta.json       order + sidebar title/icon (meta.ja.json for the JA title)
openapi/work-svc.json                  dumped from work-svc's code by `pnpm docs:sync`
data/generated.json                    RPC methods, params, handlers, public paths (by docs:sync)
scripts/docs-data.mjs                  sync / check
components/                            MDX components (below); components/ui = shadcn layer
```

Sections: `overview`, `api`, `auth`, `data`, `config`, `agents`, `knowledge`, `reliability`, `math`.
The REST reference (`/docs/api/rest/*`) is generated from the OpenAPI file: never hand-write it.

## Writing rules

1. **Read the code and `specs/` first.** Never invent endpoints, fields, numbers or guarantees. If the code
   and a spec disagree, describe the code and add a short `<Callout type="warn">` naming the mismatch.
2. **Label status.** Frontmatter `status: built | in-progress | planned | mixed` (sidebar dot + badge).
   Inline: `<Status value="planned" />`. Built = in the code today. In progress = partly in the code /
   being built now. Planned = only in specs or requirements. Targets (99.9 %, "no bottleneck") are design
   targets: say how they would be met and measured, never that they are achieved.
3. **Link the files.** Start each page with `<Sources>` holding `<Src path="…" />` chips (repo-relative,
   folders end in `/`). `docs:check` fails when a path no longer exists. Use `line={n}` only for stable
   anchors (a function definition), since lines move.
4. **Step by step.** Lead with one short paragraph that says what the page answers. Then numbered steps
   (`<Steps>`/`<Step>`) or short sections, one idea each. Sentences short and plain. No marketing words.
5. **A diagram where it helps** (most pages): fenced ` ```mermaid ` blocks. Flowchart (`flowchart LR/TD`),
   `sequenceDiagram`, `erDiagram`, `stateDiagram-v2`. C4 style = flowchart with `subgraph` boundaries and
   labels like `W["<b>work-svc</b><br/>FastAPI · :8100"]`. Keep diagrams ≤ ~15 nodes; split big ones.
   Theme colours come from the section; do not add `style`/`classDef` colours.
6. **Math** with KaTeX: inline `$…$`, block `$$…$$` on their own lines. Define every symbol below the formula.
7. **Code**: fenced blocks with a language and `title="path"` when it is a real file excerpt. Quote ≤ 25
   lines of real code; otherwise paraphrase and link with `<Src>`. JSON-RPC examples use `json`.
8. **Japanese**: `page.ja.mdx` mirrors the English page 1:1 (same headings order, components, code, math,
   diagrams). Translate prose, headings, table text, callouts and Mermaid labels; keep code, identifiers,
   file paths, JSON keys, method names and numbers unchanged. Natural technical Japanese (です・ます調),
   no machine-literal phrasing. On RPC pages keep the `### \`method.name\`` headings exactly.

## MDX components (no import needed)

| Component                                                                              | Use                                                          |
| -------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `<Sources>` + `<Src path="services/…" line={12} />`                                    | Files this page describes (top of page)                      |
| `<Status value="built" />`, `<StatusLegend />`                                         | Built / In progress / Planned badge                          |
| `<Callout type="info\|warn\|error" title="…">`                                         | Notes, spec/code mismatches, caveats                         |
| `<Steps>` `<Step>`                                                                     | Numbered walkthroughs (put a `###` heading inside each Step) |
| `<Tabs items={['Request','Response']}>` `<Tab value="Request">`                        | Request/response pairs                                       |
| `<Cards>` `<Card title href description />`                                            | "Read next" links at the end of a page                       |
| `<Accordions>` `<Accordion title>`                                                     | Long optional detail                                         |
| `<TypeTable type={{ field: { type: 'string', description: '…', required: true } }} />` | Field tables                                                 |
| `<Files>` `<Folder name defaultOpen>` `<File name>`                                    | Folder layouts                                               |
| `<RpcTable service="work-svc" />`                                                      | All JSON-RPC methods of a service, from the code             |
| `<RpcParams service="oce-svc" method="runs.start" />`                                  | Params of one method, from the code                          |
| `<Fact k="operations" />`                                                              | Live counts (`operations`, `schemas`, `rpc.work-svc`, …)     |
| `<Kbd>⌘K</Kbd>`                                                                        | Keys                                                         |
| `<Checklist title="…" items={[{ label: '…', done: true }]} />`                         | A plan's boxes with a progress bar (affectUI port)           |
| `<RestIndex />`                                                                        | List of generated REST tag pages with operation counts       |

Anchor links into a Japanese page need a custom id on the translated heading: `## 承認 [#approvals]`.
shadcn/ui components live in `components/ui/` (add more with `pnpm dlx shadcn@latest add <name>`); affectUI ports in
`components/affect/` (MIT, see its LICENSE).

`docs:check` requires a `### \`name\``section for every JSON-RPC method on`api/rpc-<service>.mdx`(and its`.ja.mdx`), and fails for documented methods that left the code.
