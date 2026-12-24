// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ErrorState } from "./ErrorState";
import { ErrorMessagesProvider, useErrorMessage } from "./errorMessages";
import { LOCALE_EN, LOCALE_NL, LocaleProvider } from "./locale";
import { UiTextProvider } from "./uiText";
import { ApiError } from "./unwrap";

afterEach(cleanup);

function Probe({ error }: { error: unknown }) {
  const messageForCode = useErrorMessage();
  return <output>{messageForCode(error) ?? "(none)"}</output>;
}

describe("useErrorMessage", () => {
  it("maps a known code to the default client-owned copy", () => {
    render(<Probe error={new ApiError("backend detail", { code: "stale_data", status: 409 })} />);

    expect(screen.getByRole("status")).toHaveTextContent(
      "This item was changed by someone else. Refresh and try again.",
    );
  });

  it.each([
    ["rate_limited", 429, "Te veel verzoeken tegelijk. Wacht even en probeer het opnieuw."],
    ["too_many_attempts", 429, "Te veel verzoeken tegelijk. Wacht even en probeer het opnieuw."],
    ["password_checks_busy", 503, "Te veel verzoeken tegelijk. Wacht even en probeer het opnieuw."],
    ["request_too_large", 413, "Dit is te groot om te versturen. Maak het kleiner en probeer het opnieuw."],
    ["internal_error", 500, "Er ging iets mis op de server. Probeer het zo opnieuw."],
    ["idempotency_in_flight", 409, "Dit wordt nog verwerkt. Wacht even en kijk dan opnieuw."],
    ["non_finite_number", 422, "Sommige velden zijn ongeldig. Controleer het formulier en probeer het opnieuw."],
    ["required_value", 422, "Sommige velden zijn ongeldig. Controleer het formulier en probeer het opnieuw."],
    ["value_not_storable", 422, "Sommige velden zijn ongeldig. Controleer het formulier en probeer het opnieuw."],
  ])("words %s, which the platform emits, in the active locale", (code, status, words) => {
    // Their English detail used to reach a Dutch screen as written: the rate limiter's
    // "Too many requests; please retry later." under "Er is iets misgegaan.".
    render(
      <LocaleProvider locales={{ nl: LOCALE_NL, en: LOCALE_EN }} defaultLocale="nl">
        <Probe error={new ApiError("English detail", { code, status })} />
      </LocaleProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent(words);
  });

  it("returns null for unknown codes and non-envelope errors", () => {
    render(
      <>
        <Probe error={new ApiError("backend detail", { code: "freight_locked", status: 409 })} />
        <Probe error={new Error("plain")} />
        <Probe error="boom" />
      </>,
    );

    for (const status of screen.getAllByRole("status")) {
      expect(status).toHaveTextContent("(none)");
    }
  });

  it("lets nested providers override and extend the map, resolving UiText descriptors", () => {
    render(
      <ErrorMessagesProvider
        messages={{
          stale_data: { id: "errors.stale", message: "Someone edited this. Reload." },
        }}
      >
        <ErrorMessagesProvider messages={{ freight_locked: "This freight is locked." }}>
          <Probe error={new ApiError("x", { code: "stale_data", status: 409 })} />
          <Probe error={new ApiError("x", { code: "freight_locked", status: 409 })} />
        </ErrorMessagesProvider>
      </ErrorMessagesProvider>,
    );

    const statuses = screen.getAllByRole("status");
    expect(statuses[0]).toHaveTextContent("Someone edited this. Reload.");
    expect(statuses[1]).toHaveTextContent("This freight is locked.");
  });
});

describe("useErrorMessage under a locale", () => {
  it.each([
    ["en", "idempotency_not_supported", 400, "This action does not support automatic retries. Contact support to continue."],
    ["nl", "idempotency_not_supported", 400, "Deze actie ondersteunt geen automatische herhalingen. Neem contact op met ondersteuning om verder te gaan."],
    ["en", "idempotency_replay_not_authorized", 409, "The earlier result cannot be shown. Check the current status before submitting this action again."],
    ["nl", "idempotency_replay_not_authorized", 409, "Het eerdere resultaat kan niet worden getoond. Controleer de huidige status voordat je deze actie opnieuw verstuurt."],
  ])("renders %s wording for %s without falling back to backend detail", (locale, code, status, words) => {
    render(
      <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }} defaultLocale={locale}>
        <ErrorState error={new ApiError("Unlocalized backend detail.", { code, status })} />
      </LocaleProvider>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(words);
    expect(screen.queryByText("Unlocalized backend detail.")).not.toBeInTheDocument();
  });

  it("words the platform's codes in the active locale, and an app's map still wins", () => {
    // The built-in wording used to be an English map that was the context's default, and a
    // plain string resolves as-is, so these two read in English under the Dutch catalog while
    // that catalog was reported complete.
    render(
      <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }} defaultLocale="nl">
        <ErrorMessagesProvider messages={{ not_found: "Geen factuur met dit nummer." }}>
          <Probe error={new ApiError("x", { code: "permission_denied", status: 403 })} />
          <Probe error={new ApiError("x", { code: "not_found", status: 404 })} />
        </ErrorMessagesProvider>
      </LocaleProvider>,
    );

    const statuses = screen.getAllByRole("status");
    expect(statuses[0]).toHaveTextContent("Je hebt geen toestemming om dit te doen.");
    expect(statuses[1]).toHaveTextContent("Geen factuur met dit nummer.");
  });
});

describe("ErrorState with coded errors", () => {
  it("prefers the mapped message over the backend detail for known codes", () => {
    render(
      <ErrorState
        error={new ApiError("Backend-produced detail.", { code: "permission_denied", status: 403 })}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "You do not have permission to do this.",
    );
    expect(screen.queryByText("Backend-produced detail.")).not.toBeInTheDocument();
  });

  it("falls back to the backend detail for unknown codes", () => {
    render(
      <UiTextProvider>
        <ErrorState error={new ApiError("Module-specific detail.", { code: "freight_locked", status: 409 })} />
      </UiTextProvider>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Module-specific detail.");
  });
});
