import { createContext, useCallback, useContext, useMemo } from "react";
import type { ReactNode } from "react";

import { fillPlaceholders, useStrings, useUiText } from "./uiText";
import type { TerpStrings, UiText } from "./uiText";
import { isUnanswered } from "./unanswered";
import { ApiError } from "./unwrap";

/**
 * Client-owned messages for the platform's stable error codes.
 *
 * The backend serialises every failure into the uniform envelope
 * `{ code, detail, request_id }`: `code` is a stable machine identifier from
 * the typed `AppError` taxonomy (`terp.core.errors`), `detail` the message the
 * backend produced. Mapping codes to copy here lets the UI evolve (and
 * localise) failure wording without a backend deploy; codes without an entry
 * simply fall back to the backend `detail`, so the map never has to be
 * complete. Values are {@link UiText}, resolved through the UiText seam like
 * every other framework string.
 */
export type ErrorMessages = Record<string, UiText>;

/**
 * The wording for the core `AppError` taxonomy, read from the active locale.
 *
 * These were an exported map of English strings, the context's default value, so a plain
 * string resolved as-is and a `permission_denied` read "You do not have permission to do this."
 * under every locale — while the Dutch catalog was reported complete, because the check walks
 * `TerpStrings` and these were not in it. They are `errorCode*` keys of that table now, so a
 * locale catalog translates them and a non-English one that leaves one out is refused.
 */
function builtInErrorMessages(strings: TerpStrings): ErrorMessages {
  return {
    bad_request: strings.errorCodeBadRequest,
    validation_failed: strings.errorCodeValidationFailed,
    // The field says what it needs; this is the sentence for a form without that field.
    required_value: strings.errorCodeValidationFailed,
    value_not_storable: strings.errorCodeValidationFailed,
    invalid_token: strings.errorCodeInvalidToken,
    authentication_required: strings.errorCodeAuthenticationRequired,
    permission_denied: strings.errorCodePermissionDenied,
    exceeds_own_authority: strings.errorCodeExceedsOwnAuthority,
    tenant_required: strings.errorCodeTenantRequired,
    no_tenant: strings.errorCodeNoTenant,
    not_a_member: strings.errorCodeNotAMember,
    not_found: strings.errorCodeNotFound,
    conflict: strings.errorCodeConflict,
    stale_data: strings.errorCodeStaleData,
    rate_limited: strings.errorCodeRateLimited,
    // The sign-in's own two: too many wrong passwords, and too many passwords to check at once.
    too_many_attempts: strings.errorCodeRateLimited,
    password_checks_busy: strings.errorCodeRateLimited,
    request_too_large: strings.errorCodeRequestTooLarge,
    internal_error: strings.errorCodeInternalError,
    // The middleware's own refusals. A malformed or reused idempotency key and a NaN in a body
    // are the client's mistakes, which a reader can only retry or correct, so they take the
    // generic wording; a request still running is the one with advice of its own.
    non_finite_number: strings.errorCodeValidationFailed,
    invalid_idempotency_key: strings.errorCodeBadRequest,
    idempotency_key_mismatch: strings.errorCodeBadRequest,
    idempotency_body_too_large: strings.errorCodeRequestTooLarge,
    idempotency_unavailable: strings.errorCodeInternalError,
    idempotency_in_flight: strings.errorCodeStillProcessing,
    idempotency_not_supported: strings.errorCodeIdempotencyNotSupported,
    idempotency_replay_not_authorized: strings.errorCodeIdempotencyReplayNotAuthorized,
    // The core's other refusals: work another process holds is still being done, work whose
    // lease ran out is a conflict to refresh past, and sealed configuration that cannot be read
    // is the server's failure. A weak password is worded by its reasons: see `wordedReasons`.
    lease_held: strings.errorCodeStillProcessing,
    lease_lost: strings.errorCodeConflict,
    secrets_error: strings.errorCodeInternalError,
    // The capabilities that react-core has a screen or a control for. What only whoever runs the
    // server can repair is the server's failure.
    last_admin_protected: strings.errorCodeLastAdminProtected,
    self_admin_action_protected: strings.errorCodeOwnAccount,
    own_membership: strings.errorCodeOwnAccount,
    address_taken: strings.errorCodeAddressTaken,
    no_such_account: strings.userNotFound,
    undeclared_role: strings.errorCodeUndeclaredRole,
    content_type_not_allowed: strings.errorCodeFileTypeNotAllowed,
    content_type_malformed: strings.errorCodeFileTypeNotAllowed,
    content_type_mismatch: strings.errorCodeFileContentMismatch,
    file_quarantined: strings.errorCodeFileQuarantined,
    file_storage_failed: strings.errorCodeInternalError,
    storage_profile_unknown: strings.errorCodeInternalError,
    storage_sdk_missing: strings.errorCodeInternalError,
    file_reference_undeclared: strings.errorCodeInternalError,
    tenant_context_missing: strings.errorCodeInternalError,
    realtime_unavailable: strings.errorCodeInternalError,
  };
}

/**
 * The words for a refusal that is worded by its reasons, each with the number of the app's own
 * policy: "Use at least 12 characters." `null` when one of them has no words here, or misses its
 * number: then the server's sentence says more than the rest would.
 */
function wordedReasons(error: unknown, strings: TerpStrings): string | null {
  if (!(error instanceof ApiError) || error.reasons.length === 0) return null;
  const words = new Map([
    ["password_too_short", strings.passwordTooShort],
    ["password_too_simple", strings.passwordTooSimple],
    ["password_too_common", strings.passwordTooCommon],
  ]);
  const said: string[] = [];
  for (const { code, limit } of error.reasons) {
    const template = words.get(code);
    if (template === undefined || (limit === undefined && template.includes("{limit}"))) return null;
    said.push(limit === undefined ? template : fillPlaceholders(template, { limit }));
  }
  return said.join(" ");
}

/**
 * What it means that something before the app answered in its place, or that nothing did: the code
 * of the platform that says the same, or the words themselves where there is no such code.
 */
function unansweredWords(error: object, messages: ErrorMessages, strings: TerpStrings): UiText {
  // Nothing at all came back, or a gateway says that the server behind it does not answer.
  if (!(error instanceof ApiError) || [502, 503, 504].includes(error.status)) {
    return strings.backendUnreachableTitle;
  }
  if (error.status === 413) return messages.request_too_large!;
  if (error.status === 429) return messages.rate_limited!;
  return error.status >= 500 ? messages.internal_error! : strings.requestFailed;
}

/** The app's own map only; the built-in wording is read from the locale at every use. */
const ErrorMessagesContext = createContext<ErrorMessages>({});

export interface ErrorMessagesProviderProps {
  /** Per-code overrides and additions, merged over any outer provider's map. */
  messages: ErrorMessages;
  children: ReactNode;
}

/**
 * Override or extend the code→message map for a subtree. Wrap the app once to
 * register module-specific codes, or to reword a built-in one — its translated
 * wording already comes from the active locale; nests, so a module can add its
 * own codes without touching the app shell.
 */
export function ErrorMessagesProvider({ messages, children }: ErrorMessagesProviderProps) {
  const parent = useContext(ErrorMessagesContext);
  const value = useMemo(() => ({ ...parent, ...messages }), [parent, messages]);
  return <ErrorMessagesContext.Provider value={value}>{children}</ErrorMessagesContext.Provider>;
}

/**
 * Resolve a caught failure to display copy: the mapped message for the error's
 * stable `code` when one is registered, else what its reasons say when all of those have words (a
 * weak password), else `null` (callers fall back to the error's own message — the backend `detail`). Reads the error's `code`
 * property, as carried by `ApiError` thrown from `unwrap`. A request of `useTerpClient` that the app
 * itself did not answer, because the connection or the server was gone, has no code and is worded too.
 */
export function useErrorMessage(): (error: unknown) => string | null {
  const appMessages = useContext(ErrorMessagesContext);
  const strings = useStrings();
  const resolve = useUiText();
  // The app's map over the built-in wording, so an app still overrides a platform code.
  const messages = useMemo(
    () => ({ ...builtInErrorMessages(strings), ...appMessages }),
    [strings, appMessages],
  );
  return useCallback(
    (error: unknown) => {
      if (error === null || typeof error !== "object") {
        return null;
      }
      const { code } = error as { code?: unknown };
      if (typeof code !== "string") {
        return isUnanswered(error) ? resolve(unansweredWords(error, messages, strings)) : null;
      }
      const message = messages[code];
      return message === undefined ? wordedReasons(error, strings) : resolve(message);
    },
    [messages, resolve, strings],
  );
}
