import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";

const sampleKey = "terp.workbench.review.syncs";
const prefix = "terp-phone-";

function readSample() {
  try {
    return sessionStorage.getItem(sampleKey);
  } catch {
    return null; // Storage-restricted tabs can still browse the sample.
  }
}

// Only the sample form participates. Keep unfinished values in memory in the
// outer document, separate from saved rows, exports and gallery examples.
export type ReviewDraft = { name: string; source: string; days: string };
type Drafts = Map<string, ReviewDraft>;
function update(drafts: Drafts, key: string, value: ReviewDraft | null) {
  if (value === null) drafts.delete(key);
  else if (typeof value?.name === "string" && typeof value.source === "string" && typeof value.days === "string") {
    drafts.set(key, value);
  }
}

// Use the same private port on a server and offline. A local file may have
// different storage in a frame, and the two documents never share React state.
export function usePhoneSession(frame: RefObject<HTMLIFrameElement | null>, drafts: Drafts) {
  const [name] = useState(() => prefix + crypto.getRandomValues(new Uint32Array(4)).join("-"));
  useLayoutEffect(() => {
    let active: MessagePort | undefined;
    const connect = (event: MessageEvent) => {
      const file = location.protocol === "file:" && event.origin === "null";
      if (event.source !== frame.current?.contentWindow || event.data?.name !== name ||
          (!file && event.origin !== location.origin)) return;
      const key = event.data.key;
      const port = event.ports[0];
      if (!port || (key !== null && typeof key !== "string")) return;
      active?.close();
      active = port;
      port.postMessage({ data: readSample(), draft: key === null ? null : drafts.get(key) ?? null });
      port.onmessage = ({ data }) => {
        if (key === null) return;
        if (data?.type === "draft") {
          update(drafts, key, data.value);
        } else if (data?.type === "save" && typeof data.value === "string") {
          try {
            sessionStorage.setItem(sampleKey, data.value);
            drafts.delete(key);
            port.postMessage(true);
          } catch {
            port.postMessage(false);
          }
        }
      };
    };
    window.addEventListener("message", connect);
    return () => {
      window.removeEventListener("message", connect);
      active?.close();
    };
  }, [frame, name, drafts]);
  return name;
}

export function useSampleSession(previewing: boolean, key: string | null) {
  const params = new URLSearchParams(location.search);
  const phone = window.parent !== window && window.name.startsWith(prefix) && params.get("frame") === "phone";
  const port = useRef<MessagePort | null>(null);
  const [drafts] = useState<Drafts>(() => new Map());
  const [draft, setDraft] = useState<ReviewDraft | null>(null);
  const [snapshot, setSnapshot] = useState<string | null>();
  useLayoutEffect(() => {
    if (!phone) {
      // On exit pick up edits from the phone without remounting the desktop form.
      if (!previewing && key !== null) setDraft(drafts.get(key) ?? null);
      return;
    }
    const { port1, port2 } = new MessageChannel();
    port.current = port1;
    port1.onmessage = ({ data }) => {
      setDraft(data.draft);
      setSnapshot(data.data);
    };
    const origin = location.protocol === "file:" ? "*" : location.origin;
    window.parent.postMessage({ name: window.name, key }, origin, [port2]);
    return () => port1.close();
  }, [phone, key, previewing, drafts]);

  const data = useMemo(() => phone ? snapshot : readSample(), [phone, snapshot, previewing]);
  function changeDraft(value: ReviewDraft | null) {
    if (key === null) return;
    setDraft(value);
    if (port.current) port.current.postMessage({ type: "draft", value });
    else update(drafts, key, value);
  }
  async function save(value: string) {
    const channel = port.current;
    if (!channel) {
      sessionStorage.setItem(sampleKey, value);
      if (key !== null) drafts.delete(key);
      return;
    }
    await new Promise<void>((resolve, reject) => {
      channel.onmessage = ({ data }) => data === true ? resolve() : reject(new Error("Sample save failed"));
      channel.postMessage({ type: "save", value });
    });
  }
  return { data, save, drafts, draft, changeDraft };
}
