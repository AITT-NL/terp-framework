import { useState } from "react";
import {
  Badge, Button, Card, DataView, DetailList, DetailPage, Field, FormPage, Grid, HubCard, HubPage,
  Icon, InMemoryDataViewRepository, Input, Link, OverviewPage, PageActions, Select, Stack, Text, Timeline,
  type DataViewColumn,
} from "@terpjs/react-core";

type Sync = {
  id: string;
  name: string;
  status: "Active" | "Failed" | "Paused" | "Draft";
  rows: number;
  source: string;
  days: number;
};

const initial: Sync[] = [
  { id: "s1", name: "Customer master", status: "Active", rows: 1284, source: "ERP", days: 90 },
  { id: "s2", name: "Sales orders", status: "Failed", rows: 407, source: "Web store", days: 30 },
  { id: "s3", name: "Warehouse stock", status: "Paused", rows: 52, source: "ERP", days: 60 },
  { id: "s4", name: "Ledger entries", status: "Active", rows: 9310, source: "Finance", days: 90 },
];
const tones = { Active: "success", Failed: "danger", Paused: "warning", Draft: "neutral" } as const;
const columns: DataViewColumn<Sync>[] = [
  { id: "name", header: "Name", accessor: row => row.name, meta: { mobileSlot: "title" },
    cell: row => <Link to={"/records/syncs/" + row.id}>{row.name}</Link> },
  { id: "source", header: "Source", accessor: row => row.source },
  { id: "status", header: "Status", accessor: row => row.status, meta: { mobileSlot: "status" },
    cell: row => <Badge tone={tones[row.status]} label={row.status} /> },
  { id: "rows", header: "Rows", accessor: row => row.rows, meta: { mobileSlot: "subtitle" } },
];
const hub = { label: "Records", to: "/records" };
const overview = { label: "Sync definitions", to: "/records/syncs" };

/** The review has no backend. Keep sample edits in this tab across page and palette changes. */
const storage = "terp.workbench.review.syncs";
function readRows(): Sync[] {
  try {
    const saved = sessionStorage.getItem(storage);
    if (saved) return JSON.parse(saved);
  } catch { /* The examples also work in a storage-restricted browser. */ }
  return initial;
}

export function ReviewWorkflow({ id, link }: {
  id: string;
  link: (id: string, record?: string) => string;
}) {
  const [rows] = useState(readRows);
  const recordId = new URLSearchParams(location.search).get("record");
  const current = rows.find(row => row.id === recordId);
  const [error, setError] = useState("");
  const go = (screen: string, record?: string) => location.assign(link(screen, record));
  const create = <Button icon={<Icon name="plus" size="1em" />} onClick={() => go("form-page")}>New sync</Button>;
  if (id === "hub-page") {
    return (
      <HubPage title="Records" actions={create}>
        <HubCard to="/records/syncs" icon={<Icon name="layers" />} title="Sync definitions"
          description="Manage sources and retention." stat={rows.length + " definitions"} />
        <HubCard to="/records/attention" icon={<Icon name="list" />} title="Needs attention"
          description="Check failed and paused syncs." stat={rows.filter(row => row.status === "Failed" || row.status === "Paused").length + " to review"} />
      </HubPage>
    );
  }
  if (id === "form-page") {
    return (
      <FormPage title={current ? "Edit sync definition" : "New sync definition"} parents={[overview]}>
        <Stack as="form" gap={4} onSubmit={event => {
          event.preventDefault();
          const form = event.currentTarget as HTMLFormElement;
          const values = new FormData(form);
          const name = String(values.get("name")).trim();
          if (!name || rows.some(row => row.id !== current?.id && row.name.toLowerCase() === name.toLowerCase())) {
            setError(name ? "This name is already in use." : "Enter a name.");
            form.querySelector("input")?.focus();
            return;
          }
          const row: Sync = {
            id: current?.id ?? "s" + (rows.length + 1), name,
            status: current?.status ?? "Draft", rows: current?.rows ?? 0,
            source: String(values.get("source")), days: Number(values.get("days")),
          };
          try {
            sessionStorage.setItem(storage, JSON.stringify([row, ...rows.filter(r => r.id !== row.id)]));
          } catch {
            setError("This browser cannot save the example in this tab.");
            return;
          }
          go("detail-page", row.id);
        }}>
          <Field label="Name" error={error || undefined}>
            <Input name="name" required defaultValue={current?.name} placeholder="e.g. Contact updates" onChange={() => setError("")} />
          </Field>
          <Field label="Source system">
            <Select name="source" defaultValue={current?.source ?? "ERP"}
              options={["ERP", "Finance", "Web store"].map(label => ({ label, value: label }))} />
          </Field>
          <Field label="Retention (days)" hint="Keep run history for 1 to 3650 days.">
            <Input name="days" type="number" defaultValue={current?.days ?? 90} required min={1} max={3650} />
          </Field>
          <PageActions
            secondary={<Button type="button" variant="secondary" onClick={() => current ? go("detail-page", current.id) : go("overview-page")}>Cancel</Button>}
            primary={<Button type="submit">{current ? "Save changes" : "Create"}</Button>}
          />
        </Stack>
      </FormPage>
    );
  }
  if (id === "detail-page") {
    const row = current ?? rows[0]!;
    return (
      <DetailPage title={row.name} parents={[hub, overview]} badges={<Badge tone={tones[row.status]} label={row.status} />}
        actions={<Button onClick={() => go("form-page", row.id)}>Edit sync</Button>}>
        <Grid template="2:1">
          <Card title="Configuration">
            <DetailList layout="aligned" items={[
              { label: "Source", value: row.source },
              { label: "Destination", value: "Ledger" },
              { label: "Retention", value: row.days + " days" },
            ]} />
          </Card>
          <Card title="Schedule">
            <Text>{row.status === "Draft" ? "Not scheduled" : "Daily at 02:00 UTC"}</Text>
            <Text tone="muted">{row.status === "Failed" ? "Check the source connection." :
              row.status === "Paused" ? "Schedule paused" : row.status === "Draft" ? "Saved as a draft" : "Automatic sync enabled"}</Text>
          </Card>
        </Grid>
        {row.status !== "Draft" && <Card title="Recent runs">
          <Timeline label="Recent runs" events={[
            { when: "2026-04-03T02:00:00Z", label: row.status === "Failed" ? "Connection failed" : "Completed",
              tone: row.status === "Failed" ? "danger" : "success", detail: row.rows + " rows processed" },
            { when: "2026-04-02T02:00:00Z", label: "Completed", tone: "success", detail: (row.rows - 12) + " rows processed" },
          ]} />
        </Card>}
      </DetailPage>
    );
  }
  const attention = id === "attention-page";
  const repository = new InMemoryDataViewRepository(
    attention ? rows.filter(row => row.status === "Failed" || row.status === "Paused") : rows,
    { getRowId: row => row.id, getValue: (row, key) => row[key as keyof Sync], searchFields: ["name", "source"] },
  );
  return (
    <OverviewPage title={attention ? "Needs attention" : "Sync definitions"} actions={attention ? undefined : create}>
      <Text tone="muted">{attention ? "Failed or paused syncs that need review." : "Manage the connections that move records into the ledger."}</Text>
      <DataView repository={repository} columns={columns} />
    </OverviewPage>
  );
}
