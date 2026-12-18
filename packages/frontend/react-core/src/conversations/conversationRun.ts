/** Replay a recorded conversation run. The caller supplies the pinned event schema validator. */
export type ConversationEventValidator = (value: unknown) => boolean;
type Data = Record<string, unknown>;
interface Interrupt {
  id: string;
  reason: string;
  message?: string;
  toolCallId?: string;
  expiresAt?: string;
  metadata?: { terp?: { options?: { value: string }[] } };
}
interface Event {
  type: string;
  messageId: string;
  threadId?: string;
  runId?: string;
  toolCallId: string;
  toolCallName: string;
  activityType: string;
  parentMessageId?: string;
  delta: string;
  content: unknown;
  metadata?: { terp?: { subtitle?: string; reason?: string } };
  name: string;
  value: unknown;
  outcome: { type: string; interrupts?: Interrupt[] };
  usage?: unknown[];
  message: string;
  code?: string;
}

export type ConversationItem =
  | { kind: "text"; id: string; text: string }
  | { kind: "tool"; id: string; name: string; args: string; status: string;
      parent?: string; subtitle?: string; result?: unknown }
  | { kind: "activity"; id: string; type: string; content: unknown };

export interface ConversationRun {
  items: ConversationItem[];
  outcome: string | null;
  context: unknown;
  handoff: unknown;
  usage: unknown[];
  interrupt: Data | null;
  error: Data | null;
}

export class ConversationStreamError extends Error {
  constructor(
    readonly at: number,
    readonly rule: string,
    /** Only the accepted prefix. Never expose the rejected event or resume this run. */
    readonly partial?: Readonly<ConversationRun>,
  ) {
    super(`Conversation event ${at} violates ${rule}`);
  }
}

// Cap nesting before the schema validator or JSON encoder recurses. The input is parsed JSON.
function safe(value: unknown, depth = 1): boolean {
  if (typeof value === "string") {
    return !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\ud800-\udfff]/u.test(value);
  }
  if (value === null || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "object") return false;
  return depth <= 64 && Object.entries(value).every(([key, item]) =>
    safe(key) && safe(item, depth + 1));
}

function realDay(instant: string) {
  const day = instant.slice(0, 10);
  const date = new Date(day + "T00:00:00Z");
  return !day.startsWith("0000") && Number.isFinite(date.valueOf()) &&
    date.toISOString().slice(0, 10) === day;
}

export function acceptsConversationEvent(value: unknown, matchesSchema: ConversationEventValidator): boolean {
  if (!safe(value) || !matchesSchema(value)) return false;
  if (new TextEncoder().encode(JSON.stringify(value)).length > 65536) return false;
  const event = value as Event;
  if (event.type !== "RUN_FINISHED") return true;
  return (event.outcome.interrupts ?? []).every(interrupt => {
    const values = interrupt.metadata?.terp?.options?.map(option => option.value) ?? [];
    return (!interrupt.expiresAt || realDay(interrupt.expiresAt)) && new Set(values).size === values.length;
  });
}

/** Read one complete run in wire order. An error carries the accepted prefix as a failed run. */
export function readConversationRun(events: readonly unknown[], matchesSchema: ConversationEventValidator): ConversationRun {
  const run: ConversationRun = {
    items: [], outcome: null, usage: [], context: null, handoff: null, interrupt: null, error: null,
  };
  const failure = (at: number, rule: string) => new ConversationStreamError(at, rule, {
    ...run, outcome: "error", interrupt: null,
    error: { code: rule, message: `Conversation event ${at} violates ${rule}` },
  });
  let first: Event | undefined;
  const items = new Map<string, ConversationItem>();
  const names = new Map<string, string>();
  const activities = new Map<string, string>();
  const open = new Set<string>();
  const calls = new Map<string, "open" | "ended" | "answered">();
  const add = (item: ConversationItem) => { items.set(item.id, item); run.items.push(item); };
  for (const [at, raw] of events.entries()) {
    if (!acceptsConversationEvent(raw, matchesSchema)) throw failure(at, "events-are-valid");
    const e = raw as Event;
    const { type, messageId: id, toolCallId: call } = e;
    const broken: string[] = [];
    const terminal = type === "RUN_FINISHED" || type === "RUN_ERROR";
    if ((at === 0) !== (type === "RUN_STARTED")) broken.push("starts-with-run-started");
    if (run.outcome !== null) broken.push("ends-with-one-terminal");
    if (run.handoff && !terminal) broken.push("handoff-precedes-the-terminal");
    if (first && ((e.threadId !== undefined && first.threadId !== e.threadId) ||
        (e.runId !== undefined && first.runId !== e.runId))) broken.push("one-run");
    const named = type === "TOOL_CALL_START" ? call : id;
    const previous = names.get(named);
    if (["TEXT_MESSAGE_START", "TOOL_CALL_START", "TOOL_CALL_RESULT", "ACTIVITY_SNAPSHOT"].includes(type)) {
      if (previous && (previous !== type || type === "TOOL_CALL_RESULT")) broken.push("message-id-names-one-thing");
      if (type === "ACTIVITY_SNAPSHOT" && activities.has(id) && activities.get(id) !== e.activityType) {
        broken.push("message-id-names-one-thing");
      }
    }
    if ((type === "TEXT_MESSAGE_START" && previous === type) ||
        (["TEXT_MESSAGE_END", "TEXT_MESSAGE_CONTENT"].includes(type) && !open.has(id))) {
      broken.push("text-message-lifecycle");
    }
    if ((type === "TOOL_CALL_START" && calls.has(call)) ||
        (["TOOL_CALL_ARGS", "TOOL_CALL_END"].includes(type) && calls.get(call) !== "open") ||
        (type === "TOOL_CALL_RESULT" && calls.get(call) !== "ended")) broken.push("tool-call-lifecycle");
    if (type === "TOOL_CALL_START" && e.parentMessageId && names.get(e.parentMessageId) !== "TEXT_MESSAGE_START") {
      broken.push("references-are-known");
    }
    if (type === "RUN_FINISHED") {
      const waiting = new Set((e.outcome.interrupts ?? []).flatMap(i => i.toolCallId ? [i.toolCallId] : []));
      if ([...waiting].some(key => calls.get(key) !== "ended")) broken.push("references-are-known");
      if (open.size || [...calls].some(([key, state]) => state !== "answered" && !waiting.has(key))) {
        broken.push("closed-before-finish");
      }
    }
    if (broken.length) throw failure(at, broken.sort()[0]);

    const text = items.get(id);
    const tool = items.get(call);
    switch (type) {
      case "RUN_STARTED": first = e; break;
      case "TEXT_MESSAGE_START":
        names.set(id, type); open.add(id);
        add({kind: "text", id, text: ""}); break;
      case "TEXT_MESSAGE_CONTENT":
        if (text?.kind === "text") text.text += e.delta;
        break;
      case "TEXT_MESSAGE_END": open.delete(id); break;
      case "TOOL_CALL_START": {
        names.set(call, type); calls.set(call, "open");
        const subtitle = e.metadata?.terp?.subtitle;
        add({kind: "tool", id: call, name: e.toolCallName, args: "", status: "unfinished",
          ...(subtitle !== undefined && {subtitle}), ...(e.parentMessageId && {parent: e.parentMessageId})});
        break;
      }
      case "TOOL_CALL_ARGS":
        if (tool?.kind === "tool") tool.args += e.delta;
        break;
      case "TOOL_CALL_END": calls.set(call, "ended"); break;
      case "TOOL_CALL_RESULT":
        names.set(id, type); calls.set(call, "answered");
        if (tool?.kind === "tool") {
          tool.status = (e.metadata?.terp as {status?: string} | undefined)?.status ?? "completed";
          tool.result = e.content;
        }
        break;
      case "ACTIVITY_SNAPSHOT":
        names.set(id, type); activities.set(id, e.activityType);
        if (text?.kind === "activity") text.content = e.content;
        else if (e.activityType === "terp.compaction") add({kind: "activity", id, type: e.activityType, content: e.content});
        break;
      case "CUSTOM":
        if (e.name === "terp.context") run.context = e.value;
        if (e.name === "terp.handoff") run.handoff = e.value;
        break;
      case "RUN_FINISHED":
        run.outcome = e.metadata?.terp?.reason === "steered" ? "steered" : e.outcome.type;
        run.usage = e.usage ?? [];
        for (const i of e.outcome.interrupts ?? []) {
          const { id, reason, message, toolCallId } = i;
          run.interrupt = {id, reason, ...(message !== undefined && {message}), ...(toolCallId && {toolCallId}), ...i.metadata?.terp};
          const pending = toolCallId ? items.get(toolCallId) : undefined;
          if (pending?.kind === "tool") pending.status = "waiting";
        }
        break;
      case "RUN_ERROR":
        run.outcome = "error"; run.usage = e.usage ?? [];
        run.error = { message: e.message, ...(e.code !== undefined && {code: e.code}) };
        break;
    }
  }
  if (!events.length) throw failure(0, "starts-with-run-started");
  if (run.outcome === null) throw failure(events.length, "ends-with-one-terminal");
  return run;
}
