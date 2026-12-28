import { ErrorState } from "./ErrorState";
import { useFailedTitle } from "./failedPage";
import { Page } from "./Page";
import { useStrings } from "./uiText";

/** The page that somebody may not open. It does not say what is there, or whether anything is. */
export function NoAccess() {
  const strings = useStrings();
  return (
    <Page title={useFailedTitle()}>
      <ErrorState title={strings.unauthorized} />
    </Page>
  );
}

/**
 * The pages of ADR 0284 in an app without tenants. Their addresses exist in every app and the server
 * has nothing to answer there, so they ask it nothing, and say what a page says that is not for you.
 */
export function NoTenantsHere() {
  return <NoAccess />;
}
