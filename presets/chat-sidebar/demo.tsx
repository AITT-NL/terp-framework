import { useEffect, useReducer, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "@terpjs/contract/tokens.css";
import { Button, Stack, TerpMark } from "@terpjs/react-core";
import { Sidebar } from "./Sidebar";
import { examples, replay } from "./recorded";
import plan from "./plan.json";
import "./preview.css";

type Draft = { id: string; text: string };
type Message = { id: string; authorLabel: string; content: string };
type State = { messages: Message[]; running?: Draft; queued: Draft[] };
type Action =
  | { type: "submit"; draft: Draft }
  | { type: "finish"; id: string; answer: string }
  | { type: "remove"; id: string }
  | { type: "stop" }
  | { type: "resume" };

function start(state: State, running: Draft): State {
  return { ...state, running, messages: [...state.messages,
    { id: running.id, authorLabel: "You", content: running.text }] };
}

function update(state: State, action: Action): State {
  switch (action.type) {
    case "submit":
      return state.running || state.queued.length
        ? { ...state, queued: [...state.queued, action.draft] }
        : start(state, action.draft);
    case "remove":
      return { ...state, queued: state.queued.filter(item => item.id !== action.id) };
    case "stop":
      return { ...state, running: undefined };
    case "finish":
      if (state.running?.id !== action.id) return state;
      return update({ ...state, running: undefined, messages: [...state.messages,
        { id: action.id + "-answer", authorLabel: "Assistant", content: action.answer }] }, { type: "resume" });
    case "resume": {
      const [next, ...queued] = state.queued;
      return state.running || !next ? state : start({ ...state, queued }, next);
    }
  }
}

function Demo() {
  const main = useRef<HTMLElement>(null);
  function composerAction(action: Action) {
    // Restore focus before the initiating button disappears or becomes disabled.
    // Incoming replies and sample prompts must not steal it from other controls.
    main.current?.querySelector<HTMLTextAreaElement>("aside textarea")?.focus();
    dispatch(action);
  }
  const [draft, setDraft] = useState("");
  const [{ messages, running, queued }, dispatch] = useReducer(update, {
    messages: [{ id: "hello", authorLabel: "Assistant", content: "I can walk you through this inventory transfer. Choose a sample question to begin." }],
    queued: [],
  });
  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(() => {
      dispatch({ type: "finish", id: running.id, answer: replay(running.text) });
    }, 2400);
    return () => clearTimeout(timer);
  }, [running]);

  useEffect(() => {
    const log = main.current?.querySelector<HTMLElement>('aside [role="log"]');
    if (log) log.scrollTop = log.scrollHeight;
  }, [messages]);

  function submit(text: string) {
    dispatch({ type: "submit", draft: { id: crypto.randomUUID(), text } });
  }
  const busy = Boolean(running || queued.length);
  return (
    <>
      <header><TerpMark /><strong>Terp</strong><span> / </span>Module transfer</header>
      <main ref={main}>
        <section>
          <div className="overline">Transfer preview</div>
          <h1>Inventory</h1>
          <p>Review the files that travel with this module. The assistant uses sample answers and keeps this session in memory.</p>
          <dl>
            <div><dt>Backend</dt><dd>Inventory API</dd></div>
            <div><dt>Frontend</dt><dd>/inventory</dd></div>
            <div><dt>Database</dt><dd>Schema revision</dd></div>
            <div><dt>Records and role grants</dt><dd>Stay local</dd></div>
          </dl>
          <h2>Try a question</h2>
          <Stack gap={2} align="start">
            {examples.map(([text]) => (
              <Button key={text} variant="secondary" onClick={() => submit(text)}>{text}</Button>
            ))}
          </Stack>
          <p>Send a second question during a reply to test the queue.</p>
          <details>
            <summary>Preset details</summary>
            <p>Provider — {plan.providers["assistant@1"]}</p>
            <p>Attachments omitted — {plan.omitted.attachment}</p>
            <p>The context meter shows sample usage.</p>
          </details>
        </section>
        <Sidebar
          heading={<>
            <div className="heading"><h2>Transfer assistant</h2><span>Recorded</span></div>
            {!running && queued.length > 0 && (
              <Button variant="secondary" onClick={() => composerAction({ type: "resume" })}>Resume queue</Button>
            )}
          </>}
          label="Transfer assistant"
          transcriptLabel="Messages"
          messages={messages}
          workingLabel={running ? "Playing reply…" : undefined}
          context={{ label: "Context", usedTokens: 320, windowTokens: 2048 }}
          queue={{
            label: "Queued questions", queued: queued.map((item, index) => ({
              ...item, removeLabel: "Remove question " + (index + 1),
            })),
            onRemove: id => composerAction({ type: "remove", id }),
          }}
          composer={{
            draft, onDraftChange: setDraft, messageLabel: "Message", sendLabel: busy ? "Queue" : "Send",
            onSend(text) { composerAction({ type: "submit", draft: { id: crypto.randomUUID(), text } }); setDraft(""); },
            stop: running ? { label: "Stop", onStop: () => composerAction({ type: "stop" }) } : undefined,
          }}
        />
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Demo />);
