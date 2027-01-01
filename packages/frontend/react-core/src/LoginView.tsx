import { useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { LoginArt } from "./LoginArt";
import { useAppearance } from "./appearance";
import { BrandMark } from "./BrandMark";
import type { UiText } from "./uiText";
import { useErrorMessage } from "./errorMessages";
import { useAuth, useSso } from "./TerpProvider";
import { useStrings, useUiText } from "./uiText";
import { Button } from "./ui/Button";
import { Field } from "./Field";
import { Form } from "./Form";
import { Input } from "./ui/Input";
import type { SsoProvider } from "./sso";
import { ApiError } from "./unwrap";

export interface LoginViewProps {
  /** The product identity displayed on the signed-out screen. */
  title?: UiText;
  logo?: ReactNode;
  logoDark?: ReactNode;
  /**
   * SSO providers to offer alongside the credentials form (ADR 0058). Each renders a
   * "Continue with {label}" button that opens the provider flow through the session's
   * SSO seam; the redirect/callback completion is handled by `TerpProvider`.
   */
  ssoProviders?: readonly SsoProvider[];
  /**
   * Development-only convenience: when set, the form offers a button that fills these
   * credentials (typically the seeded dev admin). Gate it on the build, e.g.
   * `import.meta.env.DEV ? { email, password } : undefined`, so the credentials are
   * statically stripped from production bundles — never pass real secrets.
   */
  devCredentials?: DevCredentials;
}

/** The credentials the dev-only fill button enters — see {@link LoginViewProps.devCredentials}. */
export interface DevCredentials {
  email: string;
  password: string;
}

/**
 * The default signed-out screen: collects credentials and calls the auth session. Used by
 * {@link renderTerpApp}/`RequireAuth` unless an app supplies its own login view. Pass
 * {@link LoginViewProps.ssoProviders} to add SSO provider buttons under the form.
 *
 * A sign-in that did not work says why: the wording of the answer's code, or of a server that did not
 * answer (`useErrorMessage`, so an app's own words win), else the server's sentence for a code without
 * one. A wrong address or password always reads "Check your credentials", and so do another 401
 * without a wording and an answer of the server without a code.
 *
 * It renders no inline styles: the full-viewport page, the card, the brand row, both button
 * groups, the separator and the error line take their geometry and ink from the injected
 * react-core sheet (ADR 0094).
 *
 * Two things here used to be worked around and are not any more, which is worth recording
 * because the workarounds were both reasonable while they lasted. The buttons filled their
 * group through a rule on the GROUP, because `Button` declares `width: fit-content` — a
 * definite width, so a grid does not stretch them for free — and a prop for one internal
 * caller was API the package did not need. `Button` has `fullWidth` now, so the rule retires
 * and the four call sites say what they mean. And the submit button hand-rolled a busy state
 * out of `disabled` plus a swapped label; `loading` is that state, and it adds the spinner and
 * the `aria-busy` the hand-rolled version never had.
 *
 * The two credentials and the submit button each sit in a named part — `login-email`,
 * `login-password`, `login-submit` — for anything that has to find them without reading them.
 * Their labels are in whatever language the app ships, so an accessible name cannot be the
 * handle for a locale-agnostic caller, and `@terpjs/conformance` drives this screen in every
 * locale. The parts are `display: contents`: they generate no box, so each field and the button
 * stay grid items of the form and its gap falls between them exactly as before.
 */
export function LoginView({ title, logo, logoDark, ssoProviders = [], devCredentials }: LoginViewProps = {}) {
  const auth = useAuth();
  const sso = useSso();
  const strings = useStrings();
  const resolve = useUiText();
  const messageForCode = useErrorMessage();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /** The wording for the failure, except for the refusal every wrong credential gets. */
  function wording(failure: unknown): string | null {
    // The platform's words for this code ("Sign in to continue.") are for a session that ended.
    const refused =
      failure instanceof ApiError &&
      (failure.code === undefined ? failure.status === 401 : failure.code === "authentication_required");
    return refused ? null : messageForCode(failure);
  }

  function signInFailure(failure: unknown): string {
    const isCoded = failure instanceof ApiError && failure.code !== undefined && failure.status !== 401;
    return wording(failure) ?? (isCoded ? failure.message : strings.signInFailed);
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await auth.login({ email, password });
    } catch (failure) {
      setError(signInFailure(failure));
    } finally {
      setBusy(false);
    }
  }

  async function onSso(provider: SsoProvider) {
    setError(null);
    setBusy(true);
    try {
      // Navigates away on success; only a failed authorize fetch reaches the catch.
      await sso.begin(provider.name);
    } catch (failure) {
      setError(wording(failure) ?? strings.ssoFailed);
      setBusy(false);
    }
  }

  const ssoError =
    sso.error !== null && sso.error !== undefined
      ? (wording(sso.error) ?? strings.ssoFailed)
      : null;

  return (
    <LoginFrame title={title} logo={logo} logoDark={logoDark}>
      <Form data-terp="login-form" onSubmit={onSubmit}>
        {/* Labelled through `Field`, not by placeholder. A placeholder is not an
            accessible name and it disappears the moment someone types, so the field a
            user is halfway through filling has nothing identifying it — WCAG 3.3.2 asks
            for a label that survives typing. It also made these two inputs unreachable
            by `getByLabel`, so every app's very first screen was the one place its own
            tests could not address by name. The framework's own answer was already here:
            `Field` wraps the control in a `<label>`, which is why it needs no id wiring.
            The comment below is left because it dates the omission — an autocomplete
            token was considered for these fields and a label was not. */}
        <div data-terp="login-email">
          <Field label={strings.email}>
            <Input
              type="email"
              // Neither field declared an autocomplete token, so no password manager offered to
              // fill or save this form — the one place in the framework where that matters most.
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </Field>
        </div>
        <div data-terp="login-password">
          <Field label={strings.password}>
            <Input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </Field>
        </div>
        <div data-terp="login-submit">
          <Button type="submit" fullWidth loading={busy}>
            {busy ? strings.signingIn : strings.signIn}
          </Button>
        </div>
        {devCredentials ? (
          <Button
            type="button"
            variant="ghost"
            fullWidth
            disabled={busy}
            onClick={() => {
              setEmail(devCredentials.email);
              setPassword(devCredentials.password);
              setError(null);
            }}
          >
            {strings.fillDevCredentials}
          </Button>
        ) : null}
      </Form>
      {ssoProviders.length > 0 ? (
        <>
          <div data-terp="login-separator" aria-hidden="true">
            <span data-terp="login-separator-rule" />
            <span>{strings.orSeparator}</span>
            <span data-terp="login-separator-rule" />
          </div>
          <div data-terp="login-sso">
            {ssoProviders.map((provider) => (
              <Button
                key={provider.name}
                type="button"
                variant="secondary"
                fullWidth
                disabled={busy}
                onClick={() => void onSso(provider)}
              >
                {`${strings.continueWith} ${resolve(provider.label ?? provider.name)}`}
              </Button>
            ))}
          </div>
        </>
      ) : null}
      {error ?? ssoError ? (
        <p role="alert" data-terp="login-error">
          {error ?? ssoError}
        </p>
      ) : null}
    </LoginFrame>
  );
}

export type LoginFrameProps = Pick<LoginViewProps, "title" | "logo" | "logoDark"> & { children: ReactNode };

/** Shared visual frame for a custom signed-out screen. Authentication stays with its form. */
export function LoginFrame({ title, logo, logoDark, children }: LoginFrameProps) {
  const { signIn = "card" } = useAppearance();
  const resolve = useUiText();
  const strings = useStrings();
  return (
    <main data-terp="login-view" data-sign-in={signIn === "card" ? undefined : signIn}>
      {signIn !== "card" && <LoginArt scene={signIn} />}
      <div data-terp="login-card">
        <div data-terp="login-brand">
          <BrandMark logo={logo} logoDark={logoDark} />
          {title !== undefined ? <strong>{resolve(title)}</strong> : <h1 data-terp="login-title">{strings.signIn}</h1>}
        </div>
        {title !== undefined && <h1 data-terp="login-title">{strings.signIn}</h1>}
        {children}
      </div>
    </main>
  );
}
