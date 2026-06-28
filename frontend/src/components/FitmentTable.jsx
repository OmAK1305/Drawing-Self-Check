import React, { useState } from "react";
import FitmentPairChecker from "./FitmentPairChecker.jsx";

// ── Icons ─────────────────────────────────────────────────────────────────
function IconLink() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/>
      <path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/>
    </svg>
  );
}

// ── Profiles panel (expandable) ───────────────────────────────────────────
function ProfilesPanel({ profiles }) {
  const [open, setOpen] = useState(false);
  if (!profiles || Object.keys(profiles).length === 0) return null;

  return (
    <div style={{ borderTop: "1px solid var(--color-border)", padding: "0 16px 12px" }}>
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          background: "none", border: "none", cursor: "pointer",
          color: "var(--color-text-secondary)", fontSize: 11, fontWeight: 600,
          padding: "8px 0", display: "flex", alignItems: "center", gap: 6,
          letterSpacing: "0.03em", textTransform: "uppercase",
        }}
      >
        <span style={{ display: "inline-block", transform: open ? "rotate(90deg)" : "none", transition: "transform 0.2s" }}>▶</span>
        Extracted Dimension Profiles ({Object.keys(profiles).length} parts)
      </button>

      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 4 }}>
          {Object.entries(profiles).map(([pn, p]) => (
            <div key={pn} style={{
              background: "var(--color-surface-raised, var(--color-bg))",
              border: "1px solid var(--color-border)", borderRadius: 6, padding: "8px 12px",
            }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
                <span style={{ fontSize: 12, fontWeight: 700, color: "var(--color-text-primary)", fontFamily: "monospace" }}>{pn}</span>
                <span style={{ fontSize: 11, color: "var(--color-text-tertiary)" }}>{p.description}</span>
                <span style={{
                  marginLeft: "auto", fontSize: 10, fontWeight: 600,
                  padding: "1px 6px", borderRadius: 3,
                  background: p.gender === "male" ? "#dbeafe" : "#fce7f3",
                  color: p.gender === "male" ? "#1d4ed8" : "#be185d",
                }}>
                  {p.gender === "male" ? "♂ Male" : "♀ Female"}
                </span>
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                {(p.threads || []).map((t, i) => (
                  <span key={i} style={{
                    fontSize: 10, padding: "2px 6px", borderRadius: 3,
                    background: "var(--color-surface)", border: "1px solid var(--color-border)",
                    color: "var(--color-brand, #6366f1)", fontWeight: 600, fontFamily: "monospace",
                  }}>
                    {t.label}
                  </span>
                ))}
                {(p.bore_shaft_fits || []).map((b, i) => (
                  <span key={`b${i}`} style={{
                    fontSize: 10, padding: "2px 6px", borderRadius: 3,
                    background: "var(--color-surface)", border: "1px solid var(--color-border)",
                    color: "#7c3aed", fontWeight: 600, fontFamily: "monospace",
                  }}>
                    Ø{b.nominal} {b.fit_code}
                  </span>
                ))}
                {p.threads?.length === 0 && p.bore_shaft_fits?.length === 0 && (
                  <span style={{ fontSize: 10, color: "var(--color-text-tertiary)" }}>No thread/fit data extracted</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────
export default function FitmentTable({ fitmentProfiles, bomResults, loading, error, jobId }) {
  // Show empty / loading state
  if (loading) {
    return (
      <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", padding: 40 }}>
        <div style={{ textAlign: "center", color: "var(--color-text-tertiary)" }}>
          <div className="spinner" style={{ margin: "0 auto 12px" }} aria-label="Loading" />
          <div style={{ fontSize: 13 }}>Loading fitment data…</div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", padding: 40, color: "var(--color-error)", fontSize: 13 }}>
        {error}
      </div>
    );
  }

  if (!jobId) {
    return (
      <div style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: 40, gap: 10 }}>
        <IconLink />
        <div style={{ fontSize: 13, color: "var(--color-text-tertiary)", textAlign: "center" }}>
          Upload a drawing PDF to check fitment between parts.<br />
          <span style={{ fontSize: 11 }}>Validates thread compatibility, hole patterns, and mechanical fits.</span>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 0 }}>
      {/* Pair Checker View */}
      <div style={{ flex: 1, overflow: "auto", padding: 16 }}>
        <FitmentPairChecker
          jobId={jobId}
          bomResults={bomResults || []}
          fitmentProfiles={fitmentProfiles}
        />
      </div>

      {/* Profiles panel */}
      <ProfilesPanel profiles={fitmentProfiles} />
    </div>
  );
}
