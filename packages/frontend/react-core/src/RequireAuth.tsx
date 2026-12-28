import { useState } from "react";
import type { ReactNode } from "react";

import { ChooseTenant } from "./ChooseTenant";
import { ErrorState } from "./ErrorState";
import { FailedWithoutShell, ReloadPage } from "./failedPage";
import { useAuth, useTenant } from "./TerpProvider";
import { useStrings } from "./uiText";

export interface RequireAuthProps {
  /** Rendered while no user is signed in (e.g. a login view). */
  fallback: ReactNode;
  /** Rendered while the provider is checking a persisted session (default: nothing). */
  pending?: ReactNode;
  /**
   * Rendered when the boot session check got no answer at all — the backend did not
   * respond, or the connection failed. Defaults to a page that says so and offers to load
   * it again, never to the login view: offering a sign-in form that cannot possibly
   * succeed sends the reader to check their password for a problem that is not theirs.
   */
  unreachable?: ReactNode;
  children: ReactNode;
}

/** What is said when no answer came. No page has named the app in the tab yet, so its name is what the tab says. */
function Unreachable() {
  const strings = useStrings();
  const [app] = useState(() => document.title);
  return (
    <FailedWithoutShell app={app}>
      <ErrorState
        title={strings.backendUnreachableTitle}
        description={strings.backendUnreachableDescription}
        action={<ReloadPage />}
      />
    </FailedWithoutShell>
  );
}

/**
 * Render `children` only when a user is signed in, otherwise `fallback` (typically a login
 * view). Pair with the router so the authenticated app mounts only once there is a session;
 * the backend still enforces authorization on every request.
 *
 * Three states, not two. "Nobody is signed in" and "the server never answered" used to
 * be the same branch, and because a fetch to a dead proxy target hangs instead of
 * failing, the second one rendered `pending` — nothing — for as long as the page was
 * open. A blank screen with an empty console is the least diagnosable failure the stack
 * can produce, so it now says what happened.
 *
 * And a fourth, in an app with tenants: somebody who belongs to several and has not said where they
 * want to work is asked that first ({@link ChooseTenant}, ADR 0284).
 */
export function RequireAuth({
  fallback,
  pending = null,
  unreachable,
  children,
}: RequireAuthProps) {
  const auth = useAuth();
  const tenant = useTenant();
  if (auth.loading()) return <>{pending}</>;
  if (auth.unreachable()) return <>{unreachable ?? <Unreachable />}</>;
  if (auth.currentUser() === null) return <>{fallback}</>;
  if (tenant.several && tenant.current === null) return <ChooseTenant />;
  return <>{children}</>;
}
