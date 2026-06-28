import React, { useState, useMemo } from "react";

// ── Icons ──────────────────────────────────────────────────────────────────
function IconDownload() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/>
      <polyline points="7 10 12 15 17 10"/>
      <line x1="12" y1="15" x2="12" y2="3"/>
    </svg>
  );
}

function IconFileSearch() {
  return (
    <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
      <polyline points="14 2 14 8 20 8"/>
      <line x1="16" y1="13" x2="8" y2="13"/>
      <line x1="16" y1="17" x2="8" y2="17"/>
      <polyline points="10 9 9 9 8 9"/>
    </svg>
  );
}

function IconChevron({ open }) {
  return (
    <svg
      width="12" height="12"
      viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth={2.5}
      strokeLinecap="round" strokeLinejoin="round"
      aria-hidden
      style={{
        flexShrink: 0,
        transition: "transform 0.18s ease",
        transform: open ? "rotate(90deg)" : "rotate(0deg)",
      }}
    >
      <polyline points="9 18 15 12 9 6" />
    </svg>
  );
}

function StatusChip({ status }) {
  const map = {
    FOUND:    { cls: "status-chip status-chip--found",    label: "Found"    },
    STANDARD: { cls: "status-chip status-chip--standard", label: "Standard" },
    MISSING:  { cls: "status-chip status-chip--missing",  label: "Missing"  },
  };
  const cfg = map[status] || { cls: "status-chip", label: status };
  return (
    <span className={cfg.cls}>
      <span className="status-chip__dot" />
      {cfg.label}
    </span>
  );
}

function SkeletonRows() {
  return (
    <>
      {[80, 60, 90].map((w, i) => (
        <tr key={i}>
          <td style={{ padding: "12px" }}><div className="skeleton" style={{ height: 14, width: 24 }} /></td>
          <td style={{ padding: "12px" }}><div className="skeleton" style={{ height: 14, width: `${w}%` }} /></td>
          <td style={{ padding: "12px" }}><div className="skeleton" style={{ height: 14, width: "70%" }} /></td>
          <td style={{ padding: "12px" }}><div className="skeleton" style={{ height: 20, width: 70 }} /></td>
        </tr>
      ))}
    </>
  );
}

// ── Tree builder ───────────────────────────────────────────────────────────
/**
 * Given the flat results list from the backend (items like "1", "4", "4.1",
 * "4.1.2", …), build a tree where each node has { row, children }.
 *
 * A node with item "4.1" is a child of "4", and "4.1.2" is a child of "4.1".
 * Items whose item string is a plain integer (no dot) are top-level.
 */
function buildTree(rows) {
  // nodeMap: item-string → tree node
  const nodeMap = new Map();
  const roots = [];

  for (const row of rows) {
    const node = { row, children: [] };
    nodeMap.set(String(row.item), node);

    const parts = String(row.item).split(".");
    if (parts.length === 1) {
      // Top-level item (no dot)
      roots.push(node);
    } else {
      // Parent key = everything except the last segment
      const parentKey = parts.slice(0, -1).join(".");
      const parentNode = nodeMap.get(parentKey);
      if (parentNode) {
        parentNode.children.push(node);
      } else {
        // Orphaned node — still show it at root level rather than losing it
        roots.push(node);
      }
    }
  }

  return roots;
}

// ── Recursive row renderer ─────────────────────────────────────────────────
function TreeRows({ nodes, depth = 0, expandedSet, toggleExpanded, selectedItem, onRowClick }) {
  return (
    <>
      {nodes.map((node) => {
        const { row, children } = node;
        const hasChildren = children.length > 0;
        const isExpanded = expandedSet.has(String(row.item));
        const isSelected = selectedItem === row.item;

        // Indent sub-rows by depth level
        const indentPx = depth * 20;

        return (
          <React.Fragment key={`${row.item}_${row.part_number}`}>
            <tr
              className={isSelected ? "row--selected" : ""}
              style={{
                cursor: hasChildren ? "pointer" : "default",
                background: depth > 0
                  ? `color-mix(in srgb, var(--color-surface-alt, var(--color-surface)) ${100 - depth * 4}%, var(--color-brand-ghost, transparent))`
                  : undefined,
              }}
              onClick={() => {
                if (hasChildren) {
                  toggleExpanded(String(row.item));
                } else {
                  onRowClick?.(row.item);
                }
              }}
            >
              {/* ITEM column */}
              <td style={{ color: "var(--color-text-primary)", fontWeight: depth === 0 ? 600 : 500 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, paddingLeft: indentPx }}>
                  {/* Chevron — only show if there are children */}
                  {hasChildren ? (
                    <IconChevron open={isExpanded} />
                  ) : (
                    <span style={{ display: "inline-block", width: 12, flexShrink: 0 }} />
                  )}
                  <span>{row.item}</span>
                </div>
              </td>

              {/* PART NUMBER column */}
              <td style={{
                fontFamily: "monospace",
                fontSize: "var(--text-xs)",
                color: "var(--color-text-primary)",
                wordBreak: "break-all",
                paddingLeft: depth > 0 ? undefined : undefined,
              }}>
                {row.part_number}
              </td>

              {/* DESCRIPTION column */}
              <td style={{ color: "var(--color-text-secondary)" }}>
                {row.description}
              </td>

              {/* STATUS column */}
              <td>
                <StatusChip status={row.status} />
              </td>
            </tr>

            {/* Recursively render children, only if expanded */}
            {hasChildren && isExpanded && (
              <TreeRows
                nodes={children}
                depth={depth + 1}
                expandedSet={expandedSet}
                toggleExpanded={toggleExpanded}
                selectedItem={selectedItem}
                onRowClick={onRowClick}
              />
            )}
          </React.Fragment>
        );
      })}
    </>
  );
}

// ── Main component ─────────────────────────────────────────────────────────
export default function ResultsTable({ results, allResults, loading, error, selectedItem, onRowClick, annotatedPdfUrl }) {
  // Track which item keys are expanded
  const [expandedSet, setExpandedSet] = useState(new Set());

  const toggleExpanded = (itemKey) => {
    setExpandedSet((prev) => {
      const next = new Set(prev);
      if (next.has(itemKey)) {
        next.delete(itemKey);
      } else {
        next.add(itemKey);
      }
      return next;
    });
  };

  // Build tree from the flat results list
  const tree = useMemo(() => buildTree(results || []), [results]);

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 0 }}>

      {/* Section header */}
      <div style={{ padding: "12px 16px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, borderBottom: "1px solid var(--color-border)" }}>
        <div>
          <div style={{ fontWeight: 600, fontSize: "var(--text-sm)", color: "var(--color-text-primary)" }}>Validation Results</div>
          <div style={{ fontSize: "var(--text-xs)", color: "var(--color-text-secondary)" }}>
            {allResults?.length ? `${allResults.length} BOM items` : "Upload a PDF to begin"}
          </div>
        </div>
        {annotatedPdfUrl && (
          <a href={annotatedPdfUrl} download className="btn btn-primary btn-sm" style={{ textDecoration: "none" }}>
            <IconDownload />
            Download PDF
          </a>
        )}
      </div>

      {/* Error banner */}
      {error && (
        <div style={{ padding: "8px 16px" }}>
          <div className="alert alert--error">{error}</div>
        </div>
      )}

      {/* Table area */}
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
        {loading || results?.length ? (
          <table className="data-table">
            <thead>
              <tr>
                <th style={{ width: 72 }}>Item</th>
                <th style={{ width: 140 }}>Part Number</th>
                <th>Description</th>
                <th style={{ width: 100 }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <SkeletonRows />
              ) : (
                <TreeRows
                  nodes={tree}
                  depth={0}
                  expandedSet={expandedSet}
                  toggleExpanded={toggleExpanded}
                  selectedItem={selectedItem}
                  onRowClick={onRowClick}
                />
              )}
            </tbody>
          </table>
        ) : (
          /* Empty state */
          <div className="empty-state">
            <span className="empty-state__icon"><IconFileSearch /></span>
            <div className="empty-state__title">No results yet</div>
            <div className="empty-state__desc">
              {allResults?.length
                ? "No items match the current filter."
                : "Upload a drawing PDF above to validate the BOM."}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
