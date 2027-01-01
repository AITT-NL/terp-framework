import { useId, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { Icon } from "../icons";
import { Button } from "../ui/Button";
import type { BadgeTone } from "../ui/Badge";
import type { UiText } from "../uiText";

import { DataViewExpandToggle } from "./DataViewExpandableRow";
import { DataViewRowActions } from "./DataViewRowActions";
import { openRecordLink } from "./recordLink";
import { barMaxima, useCellRenderer, useDataViewText } from "./internal";
import type { DataViewColumn, DataViewRowAction } from "./types";

export interface CardArrangement<T> {
  /** Group the records on the current grid page by a localised category. */
  groupCardsBy?: (row: T) => UiText;
  /** Non-modal side preview, disclosed below the chosen card in a narrow list. Labels name each preview action. */
  cardPreview?: { label: (row: T) => UiText; render: (row: T) => ReactNode };
}

export interface DataViewCardListProps<T> extends CardArrangement<T> {
  presentation?: "grid" | "list";
  inlinePreview?: boolean;
  gridColumns?: "auto" | "two" | "three" | "four";
  rows: T[];
  columns: DataViewColumn<T>[];
  getRowId: (row: T) => string;
  onRowClick?: (row: T) => void;
  getRowLabel?: (row: T) => UiText;
  getRowTone?: (row: T) => BadgeTone | null;
  /** Escape hatch for fully custom cards. */
  renderCard?: (row: T) => ReactNode;
  // Selection
  selectionEnabled: boolean;
  isSelected: (rowId: string) => boolean;
  onToggleSelected: (rowId: string) => void;
  // Expansion
  renderExpanded?: (row: T) => ReactNode;
  isRowExpandable?: (row: T) => boolean;
  isExpanded: (rowId: string) => boolean;
  onToggleExpanded: (rowId: string) => void;
  // Actions
  rowActions?: (row: T) => DataViewRowAction<T>[];
}

/**
 * The stacked card layout: visible columns become a title and labelled facts,
 * with `mobileSlot` setting their roles and `renderCard` as a full
 * escape hatch. Selection, row actions and expansion keep working in card view
 * (standard actions collapse into the ellipsis menu).
 */
export function DataViewCardList<T>(props: DataViewCardListProps<T>) {
  const { strings, resolve, format } = useDataViewText();
  const columns = props.columns.filter((column) => column.meta?.mobileSlot !== "hidden");
  const titleColumn = columns.find((column) => column.meta?.mobileSlot === "title") ?? columns[0];
  const fields = columns.filter((column) => column !== titleColumn);
  const statusFields = fields.filter((column) => column.meta?.mobileSlot === "status");
  const metadata = [...statusFields, ...fields.filter((column) => column.meta?.mobileSlot !== "status")];
  const maxima = useMemo(() => barMaxima(props.columns, props.rows), [props.columns, props.rows]);

  const [previewId, setPreviewId] = useState<string>();
  const preview = props.presentation === "list" ? props.cardPreview : undefined;
  const panelId = useId();
  const inline = !!preview && props.inlinePreview;
  const current = preview && (props.rows.find(row => props.getRowId(row) === previewId) ??
    (inline ? undefined : props.rows[0]));
  const grouped = props.presentation === "grid" ? props.groupCardsBy : undefined;
  const list = (items: T[]) => (
    <ul
      data-terp="dataview-card-list"
      data-layout={grouped || inline ? undefined : props.presentation}
      data-columns={!grouped && props.presentation === "grid" && props.gridColumns !== "auto" ? props.gridColumns : undefined}
    >
      {items.map((row) => {
        const rowId = props.getRowId(row);
        const expandable = props.isRowExpandable?.(row) ?? true;
        const expanded = expandable && props.isExpanded(rowId);
        const clickable = props.onRowClick !== undefined;
        const tone = props.getRowTone?.(row) ?? null;
        return (
          <li key={rowId}>
            <div
              onClick={clickable ? () => props.onRowClick?.(row) : openRecordLink}
              data-terp="dataview-card"
              data-clickable={clickable || undefined}
              data-previewed={preview && row === current ? "true" : undefined}
              data-tone={tone ?? undefined}
            >
              {clickable && (
                <button
                  type="button"
                  data-terp="dataview-row-open"
                  aria-label={format(strings.openRow, {
                    label: resolve(props.getRowLabel?.(row) ?? ""),
                  })}
                  onClick={(event) => {
                    event.stopPropagation();
                    props.onRowClick?.(row);
                  }}
                />
              )}
              <div data-terp="dataview-card-main">
                {props.renderExpanded !== undefined && expandable && (
                  <DataViewExpandToggle
                    expanded={expanded}
                    onToggle={() => props.onToggleExpanded(rowId)}
                  />
                )}
                {props.selectionEnabled && (
                  <span onClick={(event) => event.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label={resolve(strings.selectRow)}
                      checked={props.isSelected(rowId)}
                      onChange={() => props.onToggleSelected(rowId)}
                    />
                  </span>
                )}
                <div data-terp="dataview-card-body">
                  {props.renderCard !== undefined ? (
                    props.renderCard(row)
                  ) : (
                    <DefaultCardBody
                      recordTitle={!clickable}
                      row={row}
                      titleColumn={titleColumn}
                      fields={metadata}
                      maxima={maxima}
                    />
                  )}
                </div>
                {preview && (
                  <Button size="sm" variant="ghost" aria-label={resolve(preview.label(row))}
                    aria-pressed={inline ? undefined : row === current}
                    aria-expanded={inline ? row === current : undefined}
                    aria-controls={row === current ? panelId : undefined}
                    onClick={event => {
                      event.stopPropagation();
                      setPreviewId(inline && row === current ? undefined : rowId);
                    }}>
                    <Icon name={inline && row === current ? "eye-off" : "eye"} />
                  </Button>
                )}
                {props.rowActions !== undefined && (
                  <DataViewRowActions
                    row={row}
                    actions={props.rowActions(row)}
                    layout="menu"
                    isMobile
                  />
                )}
              </div>
              {expanded && props.renderExpanded !== undefined && (
                <div data-terp="dataview-card-expanded">
                  {props.renderExpanded(row)}
                </div>
              )}
            </div>
            {inline && preview && row === current && (
              <div id={panelId} data-part="inline-preview">{preview.render(row)}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
  if (grouped) {
    // Preserve query order within groups and the order in which groups first occur.
    const groups = new Map<string, T[]>();
    for (const row of props.rows) {
      const label = resolve(grouped(row));
      const items = groups.get(label);
      if (items) items.push(row);
      else groups.set(label, [row]);
    }
    return (
      <div data-terp="dataview-board">
        {Array.from(groups, ([name, items]) => (
          <section key={name}>
            <h2>{name} <span>{items.length}</span></h2>
            {list(items)}
          </section>
        ))}
      </div>
    );
  }
  if (preview && !inline && current !== undefined) {
    return (
      <div data-terp="dataview-inspector">
        {list(props.rows)}
        <div id={panelId} aria-live="polite" aria-atomic="true">{preview.render(current)}</div>
      </div>
    );
  }
  return list(props.rows);
}

function DefaultCardBody<T>({
  recordTitle,
  row,
  titleColumn,
  fields,
  maxima,
}: {
  recordTitle: boolean;
  row: T;
  titleColumn: DataViewColumn<T> | undefined;
  fields: DataViewColumn<T>[];
  maxima: ReadonlyMap<string, number>;
}) {
  const renderCell = useCellRenderer();
  const { resolve } = useDataViewText();
  return (
    <div data-terp="dataview-card-fields">
      {titleColumn && (
        <div data-terp="dataview-card-heading">
          <div
            data-terp="dataview-card-title"
            data-record-title={(recordTitle && titleColumn.meta?.mobileSlot === "title") || undefined}
          >
            {renderCell(titleColumn, row, maxima)}
          </div>
        </div>
      )}
      {fields.length > 0 && (
        <dl>
          {fields.map((column) => {
            const status = column.meta?.mobileSlot === "status";
            return (
              <div key={column.id} data-terp="dataview-card-meta">
                <dt>{resolve(column.meta?.label ?? column.header)}</dt>
                <dd data-terp={status ? "dataview-card-status" : undefined}>
                  {renderCell(column, row, maxima)}
                </dd>
              </div>
            );
          })}
        </dl>
      )}
    </div>
  );
}
