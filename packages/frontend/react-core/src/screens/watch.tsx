/**
 * What `frontend-screens` sees of an app that starts itself: the router the app builds, and the
 * errors that React hands to a boundary and says nowhere else (ADR 0257).
 *
 * `screens.tsx` puts both in place with `vi.mock`, so an app is watched however it starts. This
 * module may not import what it watches.
 */
import type { AnyRouter } from "@tanstack/react-router";
import type { ModuleManifest } from "@terpjs/contract";
import type { ErrorInfo } from "react";
import type * as Client from "react-dom/client";

import type * as Router from "../router";

/** An error a screen threw, and React's own account of where. */
export interface Thrown {
  error: unknown;
  stack: string;
  /** The router was still on its way to the next screen, so the one that is left threw it. */
  isLeft?: boolean;
}

export const watched = {
  router: undefined as AnyRouter | undefined,
  manifests: [] as readonly ModuleManifest[],
  /** The app said that this person may not see the screen. */
  denied: false,
  thrown: [] as Thrown[],
  roots: [] as Client.Root[],
  /** The routes that were shown when the router was last sent to an address. */
  from: null as string | null,
};

/** The routes whose screens the router shows now, which are the old ones while it is on its way. */
export const shownRoutes = (): string | undefined => watched.router?.state.matches.map(({ id }) => id).join();

export function watchRouter(real: typeof Router): typeof Router {
  return {
    ...real,
    buildAppRouter(manifests, options) {
      const Refusal = options.unauthorized;
      const router = real.buildAppRouter(manifests, {
        ...options,
        unauthorized: () => {
          watched.denied = true;
          return Refusal ? <Refusal /> : null;
        },
      });
      Object.assign(watched, { router, manifests });
      return router;
    },
  };
}

export function watchRoots(real: typeof Client): typeof Client {
  const createRoot: typeof Client.createRoot = (host, options) => {
    const keep = (error: unknown, info: ErrorInfo) => {
      const isLeft = watched.router?.state.status === "pending" && shownRoutes() === watched.from;
      watched.thrown.push({ error, stack: info.componentStack ?? "", isLeft });
    };
    const root = real.createRoot(host, { ...options, onCaughtError: keep, onUncaughtError: keep });
    watched.roots.push(root);
    return root;
  };
  return { ...real, createRoot, default: { ...real, createRoot } } as typeof Client;
}
