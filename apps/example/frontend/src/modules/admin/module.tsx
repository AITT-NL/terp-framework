import { defineModuleManifest } from "@terpjs/contract";

import { AccessGrantsAdmin } from "./AccessGrantsAdmin";
import { WebhookDeliveriesAdmin } from "./WebhookDeliveriesAdmin";
import { WebhooksAdmin } from "./WebhooksAdmin";

// The app-specific admin surfaces this example adds NEXT TO the packaged admin area
// (react-core ships the /admin hub + users/groups/audit screens in every app): the
// subject-scoped access-grants browser and the webhooks capability's subscriptions +
// deliveries. Each asks for the right its routes ask for (ADR 0283), so whoever the app gives
// that right finds the page; the backend checks every call.
export const manifest = defineModuleManifest({
  name: "admin",
  routes: [
    { path: "/admin/grants", view: "AccessGrantsAdmin", permission: "terp.access.read" },
    { path: "/admin/webhooks", view: "WebhooksAdmin", permission: "terp.webhooks.read" },
    { path: "/admin/webhooks/deliveries", view: "WebhookDeliveriesAdmin", permission: "terp.webhooks.read" },
  ],
  nav: [
    {
      label: { id: "admin.grants.title", message: "Access grants" },
      to: "/admin/grants",
      permission: "terp.access.read",
      icon: "key",
    },
    {
      label: { id: "admin.webhooks.title", message: "Webhooks" },
      to: "/admin/webhooks",
      permission: "terp.webhooks.read",
      icon: "zap",
    },
  ],
});

export const views = { AccessGrantsAdmin, WebhooksAdmin, WebhookDeliveriesAdmin };
