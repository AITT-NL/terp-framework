import type { ReactNode } from "react";

import { useTabTitle } from "./arrival";
import { Button } from "./ui/Button";
import { useStrings } from "./uiText";

/** The heading of a page that failed. It is the `errorTitle` of a message, without the full stop of a sentence. */
export function useFailedTitle(): string {
  return useStrings().errorTitle.replace(/[.。]$/, "");
}

/** The one thing to do about a page that failed. */
export function ReloadPage() {
  return <Button onClick={() => window.location.reload()}>{useStrings().reloadPage}</Button>;
}

/** The page for a failure that leaves no menu, framed as the sign-in is. *app* is what the tab calls the app. */
export function FailedWithoutShell({ app, children }: { app: string; children: ReactNode }) {
  const title = useFailedTitle();
  useTabTitle(title, app);
  return (
    <main data-terp="login-view">
      <div data-terp="login-card">
        <h1 data-terp="login-title">{title}</h1>
        {children}
      </div>
    </main>
  );
}
