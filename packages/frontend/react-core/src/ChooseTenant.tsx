import { useEffect, useState } from "react";
import type { components } from "@terpjs/contract";

import { useErrorMessage } from "./errorMessages";
import { Field } from "./Field";
import { NoTenantsHere } from "./NoTenantsHere";
import { Page } from "./Page";
import { injectTerpStyles } from "./styles";
import { useAuth, useTenant, useTerpClient } from "./TerpProvider";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { useStrings } from "./uiText";
import { unwrap } from "./unwrap";

injectTerpStyles();

type OwnTenant = components["schemas"]["OwnTenantRead"];

/** How many are listed at once. Whoever belongs to more finds theirs by name. */
const LISTED = 20;
const SEARCH_DEBOUNCE_MS = 250;

/** The tenants somebody belongs to, by name; pressing one is choosing it. */
function OwnTenants() {
  const client = useTerpClient();
  const tenant = useTenant();
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  const [name, setName] = useState("");
  const [found, setFound] = useState<{ items: OwnTenant[]; total: number } | null>(null);
  const [searchable, setSearchable] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [choosing, setChoosing] = useState<string | null>(null);
  const [asked, setAsked] = useState(0);
  const said = (error: unknown): string =>
    messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed);

  useEffect(() => {
    const controller = new AbortController();
    const read = async () => {
      try {
        const page = unwrap(
          await client.GET("/api/v1/tenancy/mine", {
            params: { query: { limit: LISTED, name: name.trim() || undefined } },
            signal: controller.signal,
          }),
        );
        setFound(page);
        // They were taken out of all of them just now. The app has to know, and goes on without.
        if (page.total === 0 && name.trim() === "") await tenant.refresh();
        // It stays once it is there: a search that finds two would else take its own field away.
        if (page.total > page.items.length) setSearchable(true);
      } catch (error) {
        if (!controller.signal.aborted) setProblem(said(error));
      }
    };
    const timer = setTimeout(() => void read(), name === "" ? 0 : SEARCH_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
    // `said` only words a failure, and `tenant` is there to be told.
  }, [client, name, asked]);

  async function choose(id: string) {
    setChoosing(id);
    setProblem(null);
    try {
      if (!(await tenant.choose(id))) {
        setProblem(strings.errorCodeNotAMember);
        setAsked((count) => count + 1);
      }
    } catch (error) {
      setProblem(said(error));
    } finally {
      setChoosing(null);
    }
  }

  return (
    <div data-terp="choose-tenant" aria-busy={found === null && problem === null}>
      {searchable && (
        <Field label={strings.searchByName}>
          <Input
            type="search"
            value={name}
            maxLength={200}
            onChange={(event) => {
              setProblem(null);
              setName(event.target.value);
            }}
          />
        </Field>
      )}
      {problem !== null && (
        <p role="alert" data-terp="login-error">
          {problem}
        </p>
      )}
      {found !== null && found.items.length === 0 && <p>{strings.emptyList}</p>}
      {found !== null && found.items.length > 0 && (
        <ul data-terp="choose-tenant-list">
          {found.items.map((one) => (
            <li key={one.id}>
              <Button
                variant="secondary"
                disabled={choosing !== null || one.id === tenant.current?.id}
                aria-current={one.id === tenant.current?.id ? "true" : undefined}
                onClick={() => void choose(one.id)}
              >
                {choosing === one.id ? strings.working : one.name}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Where somebody works who belongs to several tenants (ADR 0284), asked once after they sign in.
 * {@link RequireAuth} shows it in place of the app, because no page has anything to show before
 * there is an answer. It is the second step of signing in, so it has the surface of {@link LoginView}.
 */
export function ChooseTenant() {
  const auth = useAuth();
  const strings = useStrings();
  return (
    <main data-terp="login-view">
      <div data-terp="login-card">
        <h1 data-terp="login-title">{strings.chooseTenant}</h1>
        <OwnTenants />
        <Button variant="ghost" onClick={() => void auth.logout()}>
          {strings.signOut}
        </Button>
      </div>
    </main>
  );
}

/** The page behind "Work somewhere else" in the {@link UserMenu}: the same choice, in the app. */
export function SwitchTenant() {
  const strings = useStrings();
  // Its address can be typed in an app without tenants too, and there is nothing to ask there.
  if (!useTenant().enabled) return <NoTenantsHere />;
  return (
    <Page title={strings.chooseTenant}>
      <div data-terp="admin-form">
        <OwnTenants />
      </div>
    </Page>
  );
}
