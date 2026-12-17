// oxlint-disable import/no-unassigned-import -- fonts and the global stylesheet
import "@fontsource-variable/inter/wght.css";
import "./index.css";
// oxlint-enable import/no-unassigned-import
import { render } from "solid-js/web";
import { Router } from "@solidjs/router";
import { FeedbackHost } from "~/components/custom/feedback/FeedbackHost";
import { langReady } from "~/i18n";
import { startDeployWatch } from "~/lib/deploy";
import { startTheme } from "~/lib/theme";
import { bootAuth } from "~/stores/auth";
import { Providers } from "./app/Providers";
import { Root } from "./app/Root";
import { routes } from "./app/routes";

startTheme();
// Deploys: /version.json is checked when a lazy chunk is gone, on a timer and on tab show; a newer
// build turns on updateReady (no reload there). Root then reloads on the next navigation; a page that
// failed to render reloads once (src/lib/deploy.ts).
startDeployWatch();
void bootAuth(); // Root shows a splash until the session is restored (or known to be absent)

// Render once the saved language is loaded, so a Japanese user never sees an English flash.
void langReady().then(() =>
  render(
    () => (
      <Providers>
        <Router root={Root}>{routes}</Router>
        <FeedbackHost />
      </Providers>
    ),
    document.getElementById("root")!,
  ),
);
