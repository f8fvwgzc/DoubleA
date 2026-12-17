# Agent skills in this repo

Ten UI skills picked from [ui-skills.com](https://www.ui-skills.com/skills) (2026-12-17) for DoubleA's
Linear-like web UI. Every file was read before it was added. Each SKILL.md starts with an "In DoubleA" block that
makes the skill follow AGENTS.md: SolidJS + Kobalte rather than React, `components/ui/` stays untouched, checks run in
the built-in browser on :5173 (NON_AGENTIC first), ask before installs, never commit. The text below that block is the
original. Each folder keeps its upstream LICENSE (all MIT).

| Skill | From (commit) | What it does | Runs |
|---|---|---|---|
| improve | shadcn/improve (cac56e1ebd3c) | Read-only audit of the repo; writes hand-off plans to aidlc-docs/construction/plans/ | `/improve` only |
| frontend-ui-engineering | addyosmani/agent-skills (57d90c8b288b) | Component structure, states, keyboard and ARIA, responsive checks | auto |
| emil-design-eng | emilkowalski/skills (2f93ed7588b9) | Design-engineering polish: when and how to animate, easing, press feedback | auto |
| break-ui | emilkowalski/skills | Stress-test a component with worst-case data (long en/ja text, 1,000+ rows, empty) | auto |
| fix-layout-shift | emilkowalski/skills | Find and fix layout shifts on load and after actions | `/fix-layout-shift` only |
| viewport-audit | jakubkrehel/skills (f8457b0f6c78) | Sweep every width from 320 to 1920 px and fix what breaks | `/viewport-audit` only |
| better-interface | jakubkrehel/skills | Whole-interface review that hands off to the better-* skills below | auto |
| better-accessibility | jakubkrehel/skills | Keyboard, focus, ARIA, forms, live regions, drag alternatives (WCAG 2.2) | auto |
| better-layout | jakubkrehel/skills | Grouping, alignment, hierarchy, truncation, hit areas | auto |
| better-writing | jakubkrehel/skills | Interface copy: labels, errors, empty states, en/ja i18n | auto |

Changes from upstream: the "In DoubleA" block; `disable-model-invocation: true` added to improve and
fix-layout-shift (viewport-audit already had it). Left out: review-animations (little motion here), pbakaus
harden/polish (already in the user-level `impeccable` skill), vercel-labs modern-web-guidance (needs the
agent-browser CLI and a remote npx tool).

To update one: re-download the upstream folder, read every file again, and keep the "In DoubleA" block.
