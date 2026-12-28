// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ErrorState } from "./ErrorState";
import { ErrorMessagesProvider, useErrorMessage } from "./errorMessages";
import { LOCALE_EN, LOCALE_NL, LocaleProvider } from "./locale";
import { UiTextProvider } from "./uiText";
import { ApiError, unwrap } from "./unwrap";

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
    ["last_admin_protected", 409, "Dit is de laatste actieve beheerder. Maak eerst iemand anders beheerder."],
    ["self_admin_action_protected", 409, "Dit kun je niet met je eigen account doen. Vraag het een andere beheerder."],
    ["own_membership", 409, "Dit kun je niet met je eigen account doen. Vraag het een andere beheerder."],
    ["address_taken", 409, "Een ander account heeft dit e-mailadres al. Gebruik een ander adres."],
    ["no_such_account", 404, "Geen account gevonden met dat e-mailadres."],
    ["content_type_not_allowed", 415, "Dit soort bestand is hier niet toegestaan. Kies een ander bestand."],
    ["content_type_mismatch", 415, "De inhoud van dit bestand past niet bij de bestandssoort. Kies een ander bestand."],
    ["file_quarantined", 403, "Dit bestand is tegengehouden door de viruscontrole en kan niet worden gedownload."],
    ["file_storage_failed", 502, "Er ging iets mis op de server. Probeer het zo opnieuw."],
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

describe("a request that the app itself did not answer", () => {
  /** The error that a page gets for an answer of something in between, such as a proxy. */
  function answered(status: number, error: unknown = "<h1>Bad gateway</h1>"): unknown {
    try {
      return unwrap({ error, response: new Response(null, { status }) });
    } catch (failure) {
      return failure;
    }
  }

  function renderDutch(error: unknown, own: Record<string, string> = {}) {
    render(
      <LocaleProvider locales={{ nl: LOCALE_NL, en: LOCALE_EN }} defaultLocale="nl">
        <ErrorMessagesProvider messages={own}>
          <Probe error={error} />
        </ErrorMessagesProvider>
      </LocaleProvider>,
    );
    return screen.getByRole("status");
  }

  it.each([
    [502, "De applicatie kan de server niet bereiken."],
    [503, "De applicatie kan de server niet bereiken."],
    [504, "De applicatie kan de server niet bereiken."],
    [500, "Er ging iets mis op de server. Probeer het zo opnieuw."],
    [413, "Dit is te groot om te versturen. Maak het kleiner en probeer het opnieuw."],
    [429, "Te veel verzoeken tegelijk. Wacht even en probeer het opnieuw."],
    [404, "Het verzoek is mislukt. Probeer opnieuw."],
  ])("says what the status %i of a proxy means, in the active locale", (status, words) => {
    expect(renderDutch(answered(status))).toHaveTextContent(words);
  });

  it("keeps the words that an app has for such a failure", () => {
    expect(renderDutch(answered(500, undefined), { internal_error: "Bel de helpdesk." })).toHaveTextContent(
      "Bel de helpdesk.",
    );
  });

  it.each([
    ["a sentence without a code", { detail: "The desk is closed until Monday." }],
    ["the fields that are wrong", { detail: [{ loc: ["body", "title"], msg: "Too long." }] }],
  ])("leaves %s to the server that said it", (_case, answer) => {
    expect(renderDutch(answered(503, answer))).toHaveTextContent("(none)");
  });
});

describe("a password that the app refuses", () => {
  const DETAIL = "Weak password: must be at least 14 characters; must not be a common or easily guessed password.";
  const short = { code: "password_too_short", loc: "", msg: "must be at least 14 characters", limit: 14 };
  const simple = { code: "password_too_simple", loc: "", msg: "must mix at least 3 of", limit: 3 };
  const common = { code: "password_too_common", loc: "", msg: "must not be common" };

  function say(locale: string, details?: unknown, own: Record<string, string> = {}) {
    render(
      <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }} defaultLocale={locale}>
        <ErrorMessagesProvider messages={own}>
          <ErrorState error={refused({ code: "weak_password", detail: DETAIL, details, request_id: "-" })} />
        </ErrorMessagesProvider>
      </LocaleProvider>,
    );
    return screen.getByRole("alert");
  }

  /** The error that a page gets for this answer of the server. */
  function refused(answer: object): unknown {
    try {
      return unwrap({ error: answer, response: new Response(null, { status: 422 }) });
    } catch (error) {
      return error;
    }
  }

  it("says what it must have, with the numbers of the app and in its language", () => {
    expect(say("nl", [short, common])).toHaveTextContent(
      "Gebruik minstens 14 tekens. Kies een wachtwoord dat moeilijker te raden is, zonder veelgebruikte woorden.",
    );
    cleanup();
    expect(say("nl", [simple])).toHaveTextContent(
      "Gebruik minstens 3 van deze soorten tekens: kleine letters, hoofdletters, cijfers en andere tekens.",
    );
    cleanup();
    expect(say("en", [short])).toHaveTextContent("Use at least 14 characters.");
  });

  it.each([
    ["an older server gives no reasons", undefined],
    ["a reason has no words here", [short, { code: "password_was_leaked", loc: "", msg: "was in a leak" }]],
    ["a reason comes without its number", [{ ...short, limit: undefined }]],
  ])("keeps the sentence of the server when %s", (_case, details) => {
    expect(say("nl", details)).toHaveTextContent(DETAIL);
  });

  it("gives the words of the app itself when it has them", () => {
    expect(say("nl", [short], { weak_password: "Vraag de helpdesk om een wachtwoord." })).toHaveTextContent(
      "Vraag de helpdesk om een wachtwoord.",
    );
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
