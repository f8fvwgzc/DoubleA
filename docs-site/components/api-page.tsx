'use client';
import { createOpenAPIPage } from 'fumadocs-openapi/ui';

// The site is a static export, so there is no proxy route for a "try it" playground,
// and work-svc is not reachable from it anyway: requests and responses are shown as examples.
export const OpenAPIPage = createOpenAPIPage({
  playground: { enabled: false },
  schemaUI: { showExample: true },
});
