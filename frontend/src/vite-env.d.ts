/// <reference types="vite/client" />
/* oxlint-disable no-underscore-dangle -- build-time globals, set by `define` in vite.config.ts */

/** "0.1.0+<git sha>.<source hash>": one id per build (vite.config.ts). Compared with /version.json to spot a deploy. */
declare const __APP_VERSION__: string;
/** Hash of openapi/work-svc.json: busts the persisted query cache only when the API shape changes. */
declare const __API_HASH__: string;
/** openapi/work-svc.json has POST /auth/refresh. False: sessions are bearer-only ("legacy"), never probed. */
declare const __AUTH_REFRESH__: boolean;
