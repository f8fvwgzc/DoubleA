import { loader } from 'fumadocs-core/source';
import { statusBadgesPlugin } from 'fumadocs-core/source/plugins/status-badges';
import { StatusDot } from '@/components/status';
import { SectionIcon } from '@/components/section-icon';
import { docsRoute } from './shared';
import { i18n } from './i18n';
import { docs } from './collections';
import { openapi } from './openapi';

// MDX pages + one generated page per work-svc OpenAPI tag under /docs/api/rest.
export const source = loader(
  {
    docs: docs.toFumadocsSource(),
    openapi: await openapi.staticSource({ baseDir: 'api/rest', per: 'tag', meta: true }),
  },
  {
    baseUrl: docsRoute,
    i18n,
    // meta.json / frontmatter `icon` = a Lucide name; section icons get their section hue.
    icon: (name) => (name ? <SectionIcon name={name} /> : undefined),
    plugins: [
      // frontmatter `status: built | in-progress | planned | mixed` → a dot in the sidebar
      statusBadgesPlugin({ renderBadge: (status) => <StatusDot value={status} /> }),
      openapi.loaderPlugin(),
    ],
  },
);
