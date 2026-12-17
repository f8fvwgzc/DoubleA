// The MDX collection. Kept apart from lib/source.ts because the macro compiler evaluates this file
// at build time (see https://fumadocs.dev/docs/mdx/macro).
import { defineDocs } from 'fumadocs-mdx/macro';
import { applyMdxPreset } from 'fumadocs-mdx/config';
import { metaSchema, pageSchema } from 'fumadocs-core/source/schema';
import { remarkMdxMermaid } from 'fumadocs-core/mdx-plugins';
import { z } from 'zod';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';

export const docs = defineDocs({
  dir: 'content/docs',
  docs: {
    // `status`: Built / In progress / Planned label of the page (sidebar dot + badge under the title).
    schema: pageSchema.extend({
      status: z.enum(['built', 'in-progress', 'planned', 'mixed']).optional(),
    }),
    // Collection-level options replace the defaults, so the Fumadocs preset is applied explicitly.
    mdxOptions: applyMdxPreset({
      remarkPlugins: (v) => [remarkMath, remarkMdxMermaid, ...v],
      // KaTeX runs before the syntax highlighter (Fumadocs math guide).
      rehypePlugins: (v) => [rehypeKatex, ...v],
      rehypeCodeOptions: {
        themes: { light: 'github-light', dark: 'github-dark' },
        fallbackLanguage: 'text',
        // Shiki has no Cedar grammar; Rust's highlighting fits its syntax well enough.
        langAlias: { cedar: 'rust', cedarschema: 'typescript', pg: 'graphql' },
      },
    }),
  },
  meta: {
    schema: metaSchema,
  },
});
