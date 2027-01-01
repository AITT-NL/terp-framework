import { useMemo, useState } from "react";
import type { LookAppearance, LookOverview } from "@terpjs/contract/looks";
import {
  Badge, Button, Card, DataView, DetailList, DetailPage, Field, FormPage, HubCard, HubPage,
  Icon, InMemoryDataViewRepository, Input, Link, OverviewPage, PageActions, ResourceList, Select, Stack, Stat, StatGroup, Text, Timeline,
  useResource, type DataViewColumn,
} from "@terpjs/react-core";

import type { ReviewDraft } from "./reviewSession";
import styles from "./ReviewWorkflow.module.css";

const sources = { ERP: "database", "Web store": "cart", Finance: "wallet" } as const;
type Sync = {
  id: string;
  name: string;
  status: "Active" | "Failed" | "Paused" | "Draft";
  rows: number;
  source: keyof typeof sources;
  days: number;
};

const initial: Sync[] = [
  { id: "s1", name: "Customer master", status: "Active", rows: 1284, source: "ERP", days: 90 },
  { id: "s2", name: "Sales orders", status: "Failed", rows: 407, source: "Web store", days: 30 },
  { id: "s3", name: "Warehouse stock", status: "Paused", rows: 52, source: "ERP", days: 60 },
  { id: "s5", name: "Open invoices", status: "Active", rows: 3701, source: "Finance", days: 180 },
  { id: "s6", name: "Product catalog", status: "Active", rows: 6352, source: "Web store", days: 30 },
  { id: "s4", name: "Ledger entries", status: "Active", rows: 9310, source: "Finance", days: 90 },
];
const tones = { Active: "success", Failed: "danger", Paused: "warning", Draft: "neutral" } as const;
const columns: DataViewColumn<Sync>[] = [
  { id: "name", header: "Name", accessor: row => row.name, meta: { mobileSlot: "title" },
    cell: row => (
      <Link to={"/records/syncs/" + row.id}>
        <span className={styles.record}>
          <Icon name={sources[row.source]} />
          <span>{row.name}</span>
        </span>
      </Link>
    ) },
  { id: "source", header: "Source", accessor: row => row.source },
  { id: "status", header: "Status", accessor: row => row.status, meta: { mobileSlot: "status" },
    cell: row => <Badge tone={tones[row.status]} label={row.status} /> },
  { id: "days", header: "Retention", accessor: row => row.days,
    cell: row => row.days === 1 ? "1 day" : row.days + " days", meta: { mobileSlot: "hidden" } },
  { id: "rows", header: "Rows processed", accessor: row => row.rows, bar: true, meta: { mobileSlot: "subtitle", width: "md" } },
];
const hub = { label: "Records", to: "/records" };
const overview = { label: "Sync definitions", to: "/records/syncs" };

/** The review has no backend. Keep sample edits in this tab across page and palette changes. */
function readRows(saved: string | null): Sync[] {
  try {
    const rows = saved && JSON.parse(saved);
    if (Array.isArray(rows) && rows.length && rows.every(row =>
      typeof row?.id === "string" && typeof row.name === "string" && Object.hasOwn(sources, row.source) &&
      Object.hasOwn(tones, row.status) && Number.isFinite(row.rows) && Number.isFinite(row.days)
    )) return rows;
  } catch { /* Discard an unreadable sample. */ }
  return initial;
}

// One sample history supplies the timeline and every plotted point. A new
// draft has never run, so there is no history or comparison to show for it.
function sampleRuns(row: Sync) {
  if (row.status === "Draft") return [];
  return [0, -12, -9, -38, -31, -17, -45].map((offset, index) => {
    const failed = index === 0 && row.status === "Failed";
    const when = new Date(Date.UTC(2026, 3, 3 - index, 2));
    const value = Math.max(0, row.rows + offset);
    return {
      when, value, label: failed ? "Connection failed" : "Completed",
      tone: failed ? "danger" as const : "success" as const,
      detail: value.toLocaleString("en") + " rows processed",
    };
  });
}

// Keep this screen close to the starter module. It deliberately omits
// presentation props so a change here exercises the framework defaults.
function Directory({ rows }: { rows: Sync[] }) {
  const [query, setQuery] = useState("");
  const resource = useResource<Sync, string>({
    list: async () => rows.filter(row => row.name.toLowerCase().includes(query.trim().toLowerCase()))
      .sort((a, b) => a.name.localeCompare(b.name, "en")),
  }, [rows, query]);
  return (
    <OverviewPage title="Directory" parents={[hub]}
      summary={
        <StatGroup>
          <Stat label="Definitions" value={rows.length} headline />
          <Stat label="Source systems" value={new Set(rows.map(row => row.source)).size} />
        </StatGroup>
      }>
      <Stack gap={2}>
        <Field label="Find a definition">
          <Input type="search" value={query} onChange={event => setQuery(event.target.value)} />
        </Field>
      </Stack>
      <ResourceList recordLinks itemLabel={row => row.name} resource={resource} emptyMessage="No definitions found."
        renderItem={row => (
          <Stack gap={2}>
            <Link to={"/records/syncs/" + row.id}><strong>{row.name}</strong></Link>
            <Text tone="muted">{row.source}</Text>
          </Stack>
        )} />
    </OverviewPage>
  );
}

export function ReviewWorkflow({ id, link, layout, sample, save, draft, changeDraft }: {
  draft: ReviewDraft | null;
  changeDraft: (value: ReviewDraft | null) => void;
  save: (data: string) => Promise<void>;
  sample: string | null;
  layout: LookOverview & LookAppearance;
  id: string;
  link: (id: string, record?: string) => string;
}) {
  const { summary, records, createAt, gridColumns, detail, composition, detailLayout, formLayout } = layout;
  const rows = useMemo(() => readRows(sample), [sample]);
  const attention = id === "attention-page";
  // Hold on to the collection while the preview changes so a search or sort survives.
  const repository = useMemo(() => new InMemoryDataViewRepository(
    attention ? rows.filter(row => row.status === "Failed" || row.status === "Paused") : rows,
    { getRowId: row => row.id, getValue: (row, key) => row[key as keyof Sync], searchFields: ["name", "source"] },
  ), [rows, attention]);
  const recordId = new URLSearchParams(location.search).get("record");
  const current = rows.find(row => row.id === recordId);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(false);
  const go = (screen: string, record?: string) => location.assign(link(screen, record));
  const inToolbar = createAt === "toolbar";
  const monitoring = composition === "monitor";
  const active = rows.filter(row => row.status === "Active").length;
  const needsReview = rows.filter(row => row.status === "Failed" || row.status === "Paused").length;
  const total = rows.reduce((sum, row) => sum + row.rows, 0);
  const icon = (name: "database" | "layers" | "check" | "bell") =>
    composition !== "index" && composition !== "board" && <Icon name={name} size="1.125em" />;
  const retention = (row: Sync) => row.days === 1 ? "1 day" : row.days + " days";
  const create = <Button icon={<Icon name="plus" size="1em" />} onClick={() => go("form-page")}>New sync</Button>;
  if (id === "directory-page") return <Directory rows={rows} />;
  if (id === "hub-page") {
    return (
      <HubPage title="Records" actions={create}>
        <HubCard to="/records/syncs" icon={<Icon name="layers" />} title="Sync definitions"
          description="Manage sources and retention." stat={rows.length + " definitions"} />
        <HubCard to="/records/attention" icon={<Icon name="bell" />} title="Needs attention"
          description="Check failed and paused syncs." stat={needsReview + " to review"} />
        <HubCard to="/records/directory" icon={<Icon name="list" />} title="Directory"
          description="Find a definition by name." stat={rows.length + " entries"} />
      </HubPage>
    );
  }
  if (id === "form-page") {
    const fields = draft ?? {
      name: current?.name ?? "", source: current?.source ?? "ERP", days: String(current?.days ?? 90),
    };
    const cancel = () => {
      changeDraft(null);
      if (current) go("detail-page", current.id);
      else go("overview-page");
    };
    return (
      <FormPage title={current ? "Edit sync definition" : "New sync definition"} parents={[overview]}
        description={formLayout === "split" || formLayout === "letter" || formLayout === "panel"
          ? "Choose where the data comes from and how long to keep the run history." : undefined}>
        <Stack as="form" gap={4} onSubmit={async event => {
          event.preventDefault();
          const form = event.currentTarget as HTMLFormElement;
          const values = new FormData(form);
          const name = String(values.get("name")).trim();
          if (!name || rows.some(row => row.id !== current?.id && row.name.toLowerCase() === name.toLowerCase())) {
            setError(name ? "This name is already in use." : "Enter a name.");
            return;
          }
          const row: Sync = {
            id: current?.id ?? "s" + (rows.length + 1), name,
            status: current?.status ?? "Draft", rows: current?.rows ?? 0,
            source: String(values.get("source")) as Sync["source"], days: Number(values.get("days")),
          };
          try {
            await save(JSON.stringify([row, ...rows.filter(r => r.id !== row.id)]));
          } catch {
            setError("This browser cannot save the example in this tab.");
            return;
          }
          go("detail-page", row.id);
        }}>
          <Field label="Name" icon="tag" error={error || undefined}>
            <Input name="name" required value={fields.name} placeholder="e.g. Contact updates"
              onChange={event => {
                setError("");
                changeDraft({ ...fields, name: event.target.value });
              }} />
          </Field>
          <Field label="Source system" icon="database">
            <Select name="source" value={fields.source} onValueChange={source => changeDraft({ ...fields, source })}
              options={Object.keys(sources).map(label => ({ label, value: label }))} />
          </Field>
          <Field label="Retention (days)" icon="clock" hint="Keep run history for 1 to 3650 days.">
            <Input name="days" type="number" value={fields.days} onChange={event => changeDraft({ ...fields, days: event.target.value })}
              required min={1} max={3650} />
          </Field>
          <PageActions
            secondary={<Button type="button" variant="secondary" onClick={cancel}>Cancel</Button>}
            primary={<Button type="submit" icon={<Icon name="check" size="1em" />}>{current ? "Save changes" : "Create"}</Button>}
          />
        </Stack>
      </FormPage>
    );
  }
  if (id === "detail-page") {
    const row = current ?? rows[0]!;
    const configuration = (
      <Card title="Configuration" titleIcon="settings">
        <DetailList layout={detailLayout === "register" || detailLayout === "tiles" || detailLayout === "bands" ? "grid" : "aligned"} items={[
          { label: "Source", value: row.source },
          { label: "Destination", value: "Ledger" },
          { label: "Retention", value: retention(row) },
        ]} />
      </Card>
    );
    const schedule = (
      <Card title="Schedule" titleIcon="calendar">
        <Text>{row.status === "Draft" ? "Not scheduled" : "Daily at 02:00 UTC"}</Text>
        <Text tone="muted">{row.status === "Failed" ? "Check the source connection." :
          row.status === "Paused" ? "Schedule paused" : row.status === "Draft" ? "Saved as a draft" : "Automatic sync enabled"}</Text>
      </Card>
    );
    const runs = sampleRuns(row);
    const history = runs.length > 0 && (
      <Card title="Recent runs" titleIcon="clock"
        actions={<Button variant="ghost" size="sm" aria-expanded={expanded}
          icon={<Icon name={expanded ? "x" : "plus"} />} onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show fewer" : "All " + runs.length + " runs"}
        </Button>}>
        <Timeline label="Recent runs" events={expanded ? runs : runs.slice(0, 2)} />
      </Card>
    );
    const metrics = detailLayout === "metrics";
    const figures = !!history && (detailLayout === "highlights" || metrics || detailLayout === "ledger");
    const position = rows.indexOf(row);
    const neighbor = (other?: Sync) => other && ({ label: other.name, to: "/records/syncs/" + other.id });
    const completed = runs.filter(run => run.tone === "success").length;
    return (
      <DetailPage columns={detail} title={row.name} parents={[hub, overview]} badges={<Badge tone={tones[row.status]} label={row.status} />}
        sequence={{
          label: "All sync definitions", position: { current: position + 1, total: rows.length },
          previous: neighbor(rows[position - 1]), next: neighbor(rows[position + 1]),
        }}
        summary={figures ? (
          <StatGroup layout={summary}>
            <Stat label="Rows processed" headline value={row.rows} icon={icon("database")}
              trend={metrics ? runs.slice().reverse().map(run => ({
                label: run.when.toISOString().slice(0, 10), value: run.value,
              })) : undefined} />
            <Stat label="Completed runs" value={completed + " of " + runs.length} icon={icon("check")} />
            <Stat label="Change since last run" value={row.rows - runs[1]!.value} icon={<Icon name="chart" />} />
          </StatGroup>
        ) : undefined}
        actions={<Button icon={<Icon name="edit" size="1em" />} onClick={() => go("form-page", row.id)}>Edit sync</Button>}>
        {configuration}
        {schedule}
        {history}
      </DetailPage>
    );
  }
  return (
    <OverviewPage title={attention ? "Needs attention" : "Sync definitions"} actions={attention || inToolbar ? undefined : create}
      summary={attention ? <Text tone="muted">Check the source or resume a paused sync.</Text> : (
        <StatGroup layout={summary}>
          <Stat icon={icon("database")} label="Rows processed" headline value={total}
            caption={monitoring ? "Across all sources" : undefined} />
          <Stat icon={icon("layers")} label="Definitions" value={rows.length}
            caption={monitoring ? new Set(rows.map(row => row.source)).size + " source systems" : undefined} />
          <Stat icon={icon("check")} label="Active" value={active}
            target={monitoring ? { max: rows.length } : undefined} />
          <Stat icon={icon("bell")} label="Needs attention" value={needsReview}
            target={monitoring ? { max: rows.length } : undefined} />
        </StatGroup>
      )}>
      <DataView desktopLayout={records} gridColumns={gridColumns}
        groupCardsBy={composition === "board" && records === "grid" ? row => row.status : undefined}
        cardPreview={composition === "inspector" && records === "list" ? {
          label: row => "Preview " + row.name,
          render: row => (
            <Card title={row.name}>
              <Stack gap={4}>
                <Stack direction="row"><Badge tone={tones[row.status]} label={row.status} /></Stack>
                <Stat icon={<Icon name={sources[row.source]} />} label="Rows processed" value={row.rows}
                  target={total > 0 ? { max: total } : undefined} caption="Share of all processed rows" />
                <DetailList layout="aligned" items={[
                  { label: "Source", value: row.source },
                  { label: "Retention", value: retention(row) },
                  { label: "Schedule", value: row.status === "Draft" ? "Not scheduled" : "Daily at 02:00 UTC" },
                ]} />
                <Button variant="outline" icon={<Icon name="edit" size="1em" />}
                  onClick={() => go("form-page", row.id)}>Edit sync</Button>
              </Stack>
            </Card>
          ),
        } : undefined}
        toolbarTrailing={!attention && inToolbar ? create : undefined}
        repository={repository} columns={columns} />
    </OverviewPage>
  );
}
