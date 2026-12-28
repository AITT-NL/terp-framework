import { StrictMode, useMemo, useState } from "react";
import {
  Alert, Button, ConfirmDialog, DataView, Field, InMemoryDataViewRepository, Input, Page, PageActions, Stack,
} from "@terpjs/react-core";
import type { DataViewColumn } from "@terpjs/react-core";

/**
 * A page behind `?questions` that asks before it does something, from each place a question comes
 * from. The specimens show a dialog at rest; what becomes of the focus and of Escape shows only
 * when a person opens one, presses its button and gets an answer. The answer comes when a test
 * gives it, so that no test waits for a clock: `answer()` is yes, and `answer("...")` refuses.
 */
declare global {
  interface Window {
    answer?: (refusal?: string) => void;
  }
}

interface Order {
  id: string;
  name: string;
}
const ORDERS: Order[] = ["Lamp", "Chair", "Table"].map((name) => ({ id: name, name }));
const COLUMNS: DataViewColumn<Order>[] = [
  { id: "name", header: "Order", accessor: (order) => order.name, meta: { mobileSlot: "title" } },
];

/** The request of the dialog that is open. */
function useAnswer() {
  const [isPending, setPending] = useState(false);
  const [problem, setProblem] = useState<string>();
  return {
    isPending,
    problem,
    forget: () => setProblem(undefined),
    ask: (done: () => void) => {
      setPending(true);
      window.answer = (refusal) => {
        setPending(false);
        setProblem(refusal);
        if (refusal === undefined) done();
      };
    },
  };
}

export function Questions() {
  return <StrictMode><Orders /></StrictMode>;
}

function Orders() {
  const [orders, setOrders] = useState(ORDERS);
  const [removing, setRemoving] = useState<Order | null>(null);
  const [asks, setAsks] = useState<"close" | "rename" | null>(null);
  const [name, setName] = useState("");
  const { isPending, problem, forget, ask } = useAnswer();
  const repository = useMemo(
    () => new InMemoryDataViewRepository(orders, { getRowId: (order) => order.id, getValue: (order) => order.name }),
    [orders],
  );
  const close = () => {
    setAsks(null);
    forget();
  };
  return (
    <Page
      title="Orders"
      actions={
        <PageActions
          primary={<Button onClick={() => setAsks("close")}>Close the day</Button>}
          overflow={[{ label: "Rename the list", onSelect: () => setAsks("rename") }]}
        />
      }
    >
      <DataView<Order>
        viewId="workbench.questions"
        repository={repository}
        columns={COLUMNS}
        rowActions={() => [{ label: "Remove", variant: "destructive", onClick: setRemoving }]}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => {
          setRemoving(null);
          forget();
        }}
        onConfirm={() => ask(() => {
          setOrders(orders.filter((order) => order !== removing));
          setRemoving(null);
        })}
        title="Remove this order?"
        description={(
          <Stack gap={3}>
            {/* A row does not wrap by itself, so this is where a word of a button can break. */}
            <Stack direction="row">
              It is gone for everybody, with all that was written about it and every file that came with it.
              <Button>Preview</Button>
            </Stack>
            {problem !== undefined && <Alert tone="danger">{problem}</Alert>}
          </Stack>
        )}
        confirmLabel="Remove"
        destructive
        isPending={isPending}
      />
      {/* There only while it asks, as an app may write it too. */}
      {asks === "close" && (
        <ConfirmDialog open onOpenChange={close} onConfirm={close} title="Close the day?" />
      )}
      <ConfirmDialog
        open={asks === "rename"}
        onOpenChange={close}
        onConfirm={() => ask(close)}
        title="Rename the list"
        description={<Field label="New name" error={problem}><Input value={name} onChange={(event) => setName(event.target.value)} /></Field>}
        confirmLabel="Rename"
        isPending={isPending}
      />
    </Page>
  );
}
