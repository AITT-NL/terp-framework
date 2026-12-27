// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ErrorMessagesProvider } from "./errorMessages";
import type { ErrorMessages } from "./errorMessages";
import { LOCALE_EN, LOCALE_NL, LocaleProvider } from "./locale";
import { LoginView } from "./LoginView";
import { TerpProvider, useAuth } from "./TerpProvider";
import { ApiError } from "./unwrap";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function stubFetch() {
  // The provider probes /auth/refresh on mount; a 401 keeps the session signed out.
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async () => json({}, 401)),
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("LoginView dev credentials", () => {
  it("offers no fill button unless devCredentials is passed", async () => {
    stubFetch();
    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView />
      </TerpProvider>,
    );
    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.queryByRole("button", { name: "Fill dev credentials" })).toBeNull();
  });

  it("fills the form with the dev credentials on click", async () => {
    stubFetch();
    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView
          devCredentials={{
            email: "admin@example.test",
            password: "correct horse battery staple",
          }}
        />
      </TerpProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Fill dev credentials" }));
    // By label, not by placeholder. Reaching for a placeholder here was itself a symptom:
    // it was the only handle these inputs had.
    expect(screen.getByLabelText("Email")).toHaveValue("admin@example.test");
    expect(screen.getByLabelText("Password")).toHaveValue("correct horse battery staple");
  });
});

describe("LoginView accessible names", () => {
  it("labels both credentials so they survive typing and can be addressed by name", async () => {
    // The first screen of every Terp app, and it was labelled by placeholder alone. A
    // placeholder is not an accessible name and it disappears the moment someone types, so
    // the field a user is halfway through filling had nothing identifying it (WCAG 3.3.2)
    // — and `getByLabel` could not find either input, which made the one screen every app
    // ships the one screen its own tests could not address by name.
    stubFetch();
    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView />
      </TerpProvider>,
    );
    await screen.findByRole("heading", { name: "Sign in" });

    const email = screen.getByLabelText("Email");
    const password = screen.getByLabelText("Password");
    expect(email).toHaveAttribute("type", "email");
    expect(password).toHaveAttribute("type", "password");

    // The name has to survive typing, which is the whole difference from a placeholder.
    fireEvent.change(email, { target: { value: "someone@example.test" } });
    expect(screen.getByLabelText("Email")).toHaveValue("someone@example.test");

    // And the autocomplete tokens stay, so a password manager still offers to fill.
    expect(email).toHaveAttribute("autocomplete", "username");
    expect(password).toHaveAttribute("autocomplete", "current-password");
  });
});

describe("LoginView named parts", () => {
  it("names each credential and the submit button for a caller that cannot read the labels", async () => {
    // `@terpjs/conformance` signs in to every Terp app through this screen, and it used to find
    // the controls by their English names — so an app that boots in any other locale failed its
    // own conformance suite before it had written a line. It finds them by marker path now,
    // which makes each path a cross-package contract: it has to land on exactly the control the
    // helper means to fill. The dev fill button is rendered so a submit part wrapped around the
    // wrong button, or around both, fails rather than passing by being the only candidate.
    stubFetch();
    const { container } = render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView devCredentials={{ email: "admin@example.test", password: "pw" }} />
      </TerpProvider>,
    );
    await screen.findByRole("heading", { name: "Sign in" });

    const only = (selector: string) => {
      const found = container.querySelectorAll(selector);
      expect(found, selector).toHaveLength(1);
      return found[0];
    };
    expect(only('[data-terp="login-email"] [data-terp="input"]')).toBe(
      screen.getByLabelText("Email"),
    );
    expect(only('[data-terp="login-password"] [data-terp="input"]')).toBe(
      screen.getByLabelText("Password"),
    );
    expect(only('[data-terp="login-submit"] [data-terp="button"]')).toBe(
      screen.getByRole("button", { name: "Sign in" }),
    );
  });
});

/** The platform's error envelope, as the sign-in answers it. */
function refusal(code: string, detail: string, status: number): () => Promise<Response> {
  return async () => json({ code, detail, request_id: "req-1" }, status);
}

const WRONG_PAIR = refusal("authentication_required", "Authentication is required.", 401);
const TOO_MANY = refusal(
  "too_many_attempts",
  "Too many failed attempts. Please wait a moment and try again.",
  429,
);
const NO_ANSWER = async (): Promise<Response> => {
  throw new TypeError("Failed to fetch");
};
const SIGNED_IN = async () => json({ access_token: "token", token_type: "bearer" });

/** Nobody is signed in at boot; `login` and `me` answer the sign-in and the read after it. */
function answerSignIn(
  login: () => Promise<Response>,
  me: () => Promise<Response> = refusal("not_found", "Not found.", 404),
) {
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const { url } = input as Request;
      if (url.endsWith("/api/v1/auth/login")) return login();
      if (url.endsWith("/api/v1/me/")) return me();
      return json({}, 401);
    }),
  );
}

function renderLogin(locale = "en", messages: ErrorMessages = {}) {
  render(
    <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }} defaultLocale={locale}>
      <TerpProvider baseUrl="https://api.test">
        <ErrorMessagesProvider messages={messages}>
          <LoginView />
        </ErrorMessagesProvider>
      </TerpProvider>
    </LocaleProvider>,
  );
}

function submit() {
  const form = document.querySelector('[data-terp="login-form"]');
  expect(form).not.toBeNull();
  fireEvent.submit(form as Element);
}

/** The whole text of the alert, so a sentence that is only part of it does not pass. */
async function signInAlert(): Promise<string | null> {
  submit();
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveAttribute("data-terp", "login-error");
  return alert.textContent;
}

describe("LoginView says why the sign-in did not work", () => {
  const FAILED = "Sign-in failed. Check your credentials.";
  const FAILED_NL = "Inloggen mislukt. Controleer je gegevens.";
  const WAIT = "Too many requests at once. Wait a moment and try again.";
  const WAIT_NL = "Te veel verzoeken tegelijk. Wacht even en probeer het opnieuw.";
  const SERVER = "Something went wrong on the server. Try again in a moment.";
  const SERVER_NL = "Er ging iets mis op de server. Probeer het zo opnieuw.";
  const CLOSED = "The desk is closed until Monday.";

  it.each([
    ["a wrong address or password", WRONG_PAIR, FAILED, FAILED_NL],
    // The screen has no field for a code, so it does not ask for one.
    [
      "an account with a second factor",
      refusal("mfa_required", "Enter the code and try again.", 401),
      FAILED,
      FAILED_NL,
    ],
    [
      "another 401 that has a wording",
      refusal("invalid_token", "The token is invalid.", 401),
      "Your session is invalid. Sign in again.",
      "Je sessie is ongeldig. Log opnieuw in.",
    ],
    ["too many attempts", TOO_MANY, WAIT, WAIT_NL],
    ["too many requests", refusal("rate_limited", "Too many requests.", 429), WAIT, WAIT_NL],
    ["a full line", refusal("password_checks_busy", "Too many passwords.", 503), WAIT, WAIT_NL],
    [
      "a failing server",
      refusal("internal_error", "An unexpected error occurred.", 500),
      SERVER,
      SERVER_NL,
    ],
    [
      "no answer",
      NO_ANSWER,
      "The application cannot reach its server.",
      "De applicatie kan de server niet bereiken.",
    ],
    [
      "an account with a role that the app does not have",
      refusal("undeclared_role", "No such role.", 403),
      "This account has a role that this app does not have. Ask an administrator to give it another role.",
      "Dit account heeft een rol die deze app niet kent. Vraag een beheerder om het een andere rol te geven.",
    ],
    ["a code without a wording", refusal("desk_closed", CLOSED, 403), CLOSED, CLOSED],
    ["a 401 without a code", async () => new Response("<p>Unauthorized</p>", { status: 401 }), FAILED, FAILED_NL],
    [
      "a proxy whose server is down",
      async () => new Response("<p>Bad gateway</p>", { status: 502 }),
      "The application cannot reach its server.",
      "De applicatie kan de server niet bereiken.",
    ],
    ["a failing server without a code", async () => new Response(null, { status: 500 }), SERVER, SERVER_NL],
    [
      "a request that the API could not read",
      async () => json({ detail: [{ loc: ["body", "email"], msg: "Too long." }] }, 422),
      FAILED,
      FAILED_NL,
    ],
    [
      "an answer that is not one of the API",
      async () => new Response("<!doctype html>", { status: 200 }),
      FAILED,
      FAILED_NL,
    ],
    ["an empty answer", async () => new Response(null, { status: 204 }), FAILED, FAILED_NL],
  ])("%s", async (_case, login, english, dutch) => {
    answerSignIn(login);
    renderLogin("en");
    expect(await signInAlert()).toBe(english);
    cleanup();
    renderLogin("nl");
    expect(await signInAlert()).toBe(dutch);
  });

  it.each([
    [
      "a failing server",
      refusal("internal_error", "An unexpected error occurred.", 500),
      "Something went wrong on the server. Try again in a moment.",
    ],
    [
      "no answer in time",
      async (): Promise<Response> => {
        throw new DOMException("signal timed out", "TimeoutError");
      },
      "The application cannot reach its server.",
    ],
    ["an empty answer", async () => new Response(null, { status: 204 }), FAILED],
  ])("when the read of the account after it meets %s", async (_case, me, words) => {
    answerSignIn(SIGNED_IN, me);
    renderLogin();
    expect(await signInAlert()).toBe(words);
  });

  it("lets an app's own words win", async () => {
    answerSignIn(TOO_MANY);
    renderLogin("en", {
      too_many_attempts: { id: "errors.wait", message: "Have a coffee first." },
    });
    expect(await signInAlert()).toBe("Have a coffee first.");
    cleanup();
    answerSignIn(refusal("mfa_required", "Enter the code and try again.", 401));
    renderLogin("en", { mfa_required: "Sign in on the page with the code." });
    expect(await signInAlert()).toBe("Sign in on the page with the code.");
  });

  it("keeps an app's words for an ended session away from a wrong password", async () => {
    answerSignIn(WRONG_PAIR);
    renderLogin("en", { authentication_required: "Your session ended." });
    expect(await signInAlert()).toBe(FAILED);
  });

  it("clears the message when the next try starts", async () => {
    let answer: (response: Response) => void = () => {};
    const login = vi
      .fn<() => Promise<Response>>()
      .mockImplementationOnce(TOO_MANY)
      .mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    answerSignIn(login);
    renderLogin();
    expect(await signInAlert()).toBe(WAIT);

    const button = screen.getByRole("button", { name: "Sign in" });
    button.focus();
    submit();
    await waitFor(() => expect(login).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("alert")).toBeNull();
    // A browser takes the focus from a button that is switched off; jsdom does not.
    button.blur();
    answer(await WRONG_PAIR());
    expect((await screen.findByRole("alert")).textContent).toBe(FAILED);
    await waitFor(() => expect(button).toHaveFocus());
  });
});

describe("auth.login for a sign-in screen of an app's own", () => {
  function OwnLogin({ onRefused }: { onRefused: (error: unknown) => void }) {
    const auth = useAuth();
    return (
      <button
        type="button"
        onClick={() => void auth.login({ email: "a@example.test", password: "pw" }).catch(onRefused)}
      >
        Go
      </button>
    );
  }

  it.each([
    ["a refusal", TOO_MANY, { name: "ApiError", code: "too_many_attempts", status: 429 }],
    ["no answer", NO_ANSWER, { name: "TypeError" }],
  ])("rejects with an Error that says why after %s", async (_case, login, expected) => {
    answerSignIn(login);
    const onRefused = vi.fn<(error: unknown) => void>();
    render(
      <TerpProvider baseUrl="https://api.test">
        <OwnLogin onRefused={onRefused} />
      </TerpProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Go" }));
    await waitFor(() => expect(onRefused).toHaveBeenCalledOnce());
    const error = onRefused.mock.calls[0]?.[0];
    expect(error).toBeInstanceOf(Error);
    expect(error).toMatchObject(expected);
    expect(error instanceof ApiError).toBe(expected.name === "ApiError");
  });
});
