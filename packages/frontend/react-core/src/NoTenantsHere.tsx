import { Page } from "./Page";
import { useStrings } from "./uiText";

/**
 * The pages of ADR 0284 in an app without tenants. Their addresses exist in every app and the server
 * has nothing to answer there, so they ask it nothing, and say what a page says that is not for you.
 */
export function NoTenantsHere() {
  return <Page title={useStrings().unauthorized}>{null}</Page>;
}
