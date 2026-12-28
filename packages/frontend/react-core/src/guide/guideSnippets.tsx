// Typechecked guide snippets.
//
// `terp guide <topic>` is the first thing the golden rules point an author at, so a
// snippet in it that does not compile is worse than no snippet at all — this file
// shipped three lines of a DataView API that never existed. The blocks below are the
// real code the guide prints, compiled by the workspace typecheck and pinned to the
// guide text by tests/architecture/test_guide_snippets.py: change one and the other
// fails. Keep the block bodies byte-identical to the guide (modulo indentation).
import { useMemo } from "react";

import { defineModuleManifest } from "@terpjs/contract";

import { Authorized, useCan } from "../Authorized";
import { Link } from "../typography";
import { Button } from "../ui/Button";
import { DataView, HttpDataViewRepository, InMemoryDataViewRepository } from "../dataview";
import type { DataViewColumn } from "../dataview";
import { useTerpClient } from "../TerpProvider";
import { unwrap } from "../unwrap";

interface Row {
  id: string;
  title: string;
  status: string;
}

export function GuideDataViewSnippet({ rows }: { rows: Row[] }) {
  const columns: DataViewColumn<Row>[] = [
    { id: "title", header: "Title", accessor: (r) => r.title },
    { id: "status", header: "Status", accessor: (r) => r.status },
  ];
  // terp-guide-snippet: dataview
  const repo = useMemo(
    () =>
      new InMemoryDataViewRepository(rows, {
        getRowId: (r) => r.id,
        getValue: (r, col) => r[col as keyof Row],
        searchFields: ["title", "status"],
      }),
    [rows],
  );
  // terp-guide-snippet-end
  return (
    // terp-guide-snippet: dataview
    <DataView repository={repo} columns={columns} viewId="notes.list" />
    // terp-guide-snippet-end
  );
}

interface InvoiceRead {
  id: string;
  due_on: string;
}

/** What an app's generated schema says of its invoices list. */
interface InvoicePaths {
  "/api/v1/invoices/": {
    get: {
      parameters: { query?: { skip?: number; limit?: number; sort?: string[] } };
      responses: { 200: { content: { "application/json": { items: InvoiceRead[]; total: number } } } };
    };
  };
}

export function GuideServerDataViewSnippet() {
  const client = useTerpClient<InvoicePaths>();
  // terp-guide-snippet: dataview
  const repo = useMemo(
    () =>
      new HttpDataViewRepository<InvoiceRead>({
        getRowId: (i) => i.id,
        search: false, // the endpoint has no search: no search box
        sort: ["due_on"], // the columns it sorts; false when it sorts none
        request: async ({ skip, limit, sort }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/invoices/", {
              params: { query: { skip, limit, sort } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client],
  );
  // terp-guide-snippet-end
  return <DataView repository={repo} columns={[{ id: "due_on", header: "Due", accessor: (i) => i.due_on }]} />;
}

export const guideManifest = defineModuleManifest({
  name: "invoices",
  routes: [
    // terp-guide-snippet: frontend
    { path: "/invoices/new", view: "InvoiceForm", role: "editor" },
    // terp-guide-snippet-end
  ],
});

export function GuideWriteLinkSnippet() {
  return (
    // terp-guide-snippet: frontend
    <Authorized action="write" module="invoices">
      <Link to="/invoices/new">New invoice</Link>
    </Authorized>
    // terp-guide-snippet-end
  );
}

export function GuideGrantSnippet({ approve }: { approve: () => void }) {
  return (
    // terp-guide-snippet: frontend
    <Authorized action="write" module="invoices" permission="invoices.approve">
      <Button onClick={approve}>Approve</Button>
    </Authorized>
    // terp-guide-snippet-end
  );
}

export function GuideConditionSnippet() {
  // terp-guide-snippet: frontend
  const mayWrite = useCan("write", "invoices");
  // terp-guide-snippet-end
  return mayWrite ? <Button>Save</Button> : null;
}
