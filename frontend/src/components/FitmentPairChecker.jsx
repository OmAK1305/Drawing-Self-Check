import React, { useState, useMemo } from "react";
import { checkFitmentPair, checkFitmentPairLLM } from "../api.js";

/**
 * Component for checking fitment between two user-selected parts
 * No LLM needed - user explicitly selects which parts to check
 */

export default function FitmentPairChecker({ jobId, bomResults, fitmentProfiles }) {
  const [partA, setPartA] = useState("");
  const [partB, setPartB] = useState("");
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const [savedResults, setSavedResults] = useState([]);
  const [activeView, setActiveView] = useState("checker"); // "checker" | "results"

  // LLM state — completely separate
  const [llmLoading, setLlmLoading] = useState(false);
  const [llmResults, setLlmResults] = useState(null);
  const [llmError, setLlmError] = useState(null);

  // Enrich BOM parts with profile data
  const enrichedParts = useMemo(() => {
    return bomResults.map((item) => {
      const partNumber = item.part_number;
      const profile = fitmentProfiles?.[partNumber];
      
      return {
        partNumber,
        description: item.description || profile?.description || "",
        hasThreads: profile?.threads?.length > 0,
        hasHoles: profile?.hole_patterns?.length > 0,
      };
    }).filter(p => p.partNumber);
  }, [bomResults, fitmentProfiles]);

  const handleCheckFitment = async () => {
    if (!partA || !partB) {
      setError("Please select both parts");
      return;
    }

    if (partA === partB) {
      setError("Please select two different parts");
      return;
    }

    setLoading(true);
    setError(null);
    setResults(null);

    try {
      const data = await checkFitmentPair(jobId, partA, partB);
      setResults(data);
    } catch (err) {
      const errorMessage = err.response?.data?.detail || err.message || "Failed to check fitment";
      setError(errorMessage);
      console.error("Fitment check error:", err);
    } finally {
      setLoading(false);
    }
  };

  const handleReset = () => {
    setPartA("");
    setPartB("");
    setResults(null);
    setError(null);
    setLlmResults(null);
    setLlmError(null);
  };

  const handleCheckLLM = async () => {
    if (!partA || !partB) { setLlmError("Please select both parts"); return; }
    if (partA === partB) { setLlmError("Please select two different parts"); return; }
    setLlmLoading(true);
    setLlmError(null);
    setLlmResults(null);
    try {
      const data = await checkFitmentPairLLM(jobId, partA, partB);
      setLlmResults(data);
    } catch (err) {
      setLlmError(err.response?.data?.detail || err.message || "AI check failed");
    } finally {
      setLlmLoading(false);
    }
  };

  const handleSaveToResults = () => {
    if (results && !results.error) {
      const newResult = {
        id: Date.now(),
        partA,
        partB,
        timestamp: new Date().toISOString(),
        ...results,
      };
      setSavedResults(prev => [...prev, newResult]);
      // Reset for next check
      setPartA("");
      setPartB("");
      setResults(null);
    }
  };

  const handleClearResults = () => {
    setSavedResults([]);
  };

  const handleRemoveResult = (id) => {
    setSavedResults(prev => prev.filter(r => r.id !== id));
  };

  // Get selected part info
  const selectedPartAInfo = enrichedParts.find(p => p.partNumber === partA);
  const selectedPartBInfo = enrichedParts.find(p => p.partNumber === partB);

  return (
    <div className="fitment-pair-checker">
      {/* Tabs */}
      <div style={{ 
        borderBottom: "1px solid var(--color-border)", 
        marginBottom: 16,
        display: "flex",
        gap: 8,
      }}>
        <button
          onClick={() => setActiveView("checker")}
          style={{
            padding: "8px 16px",
            fontSize: 13,
            fontWeight: 600,
            background: activeView === "checker" ? "var(--color-brand)" : "transparent",
            color: activeView === "checker" ? "#fff" : "var(--color-text-secondary)",
            border: "none",
            borderBottom: activeView === "checker" ? "2px solid var(--color-brand)" : "2px solid transparent",
            cursor: "pointer",
            transition: "all 0.15s",
          }}
        >
          Check Pair
        </button>
        <button
          onClick={() => setActiveView("results")}
          style={{
            padding: "8px 16px",
            fontSize: 13,
            fontWeight: 600,
            background: activeView === "results" ? "var(--color-brand)" : "transparent",
            color: activeView === "results" ? "#fff" : "var(--color-text-secondary)",
            border: "none",
            borderBottom: activeView === "results" ? "2px solid var(--color-brand)" : "2px solid transparent",
            cursor: "pointer",
            transition: "all 0.15s",
          }}
        >
          Saved Results ({savedResults.length})
        </button>
      </div>

      {/* Check Pair View */}
      {activeView === "checker" && (
        <>
      {/* Part Selection */}
      <div className="pair-selector-card">
        <h3 className="pair-selector-title">Select Parts to Check</h3>
        <p className="pair-selector-subtitle">
          Choose two parts to validate their mechanical compatibility
        </p>

        <div className="pair-selector-grid">
          {/* Part A Selector */}
          <div className="part-selector">
            <label htmlFor="part-a-select" className="part-selector-label">
              Part A
            </label>
            <select
              id="part-a-select"
              value={partA}
              onChange={(e) => setPartA(e.target.value)}
              className="part-selector-dropdown enhanced-dropdown"
              disabled={loading}
            >
              <option value="">-- Select Part A --</option>
              {enrichedParts.map((part) => {
                return (
                  <option 
                    key={part.partNumber} 
                    value={part.partNumber}
                  >
                    {part.partNumber} - {part.description.substring(0, 50)}{part.description.length > 50 ? "..." : ""}
                  </option>
                );
              })}
            </select>
            {selectedPartAInfo && (
              <div style={{
                marginTop: 8,
                fontSize: 11,
                color: "var(--color-text-tertiary)",
                padding: "6px 10px",
                background: "var(--color-surface-raised)",
                borderRadius: 4,
                borderLeft: `3px solid var(--color-brand)`,
              }}>
                {selectedPartAInfo.description}
              </div>
            )}
          </div>

          {/* Part B Selector */}
          <div className="part-selector">
            <label htmlFor="part-b-select" className="part-selector-label">
              Part B
            </label>
            <select
              id="part-b-select"
              value={partB}
              onChange={(e) => setPartB(e.target.value)}
              className="part-selector-dropdown enhanced-dropdown"
              disabled={loading}
            >
              <option value="">-- Select Part B --</option>
              {enrichedParts.map((part) => {
                return (
                  <option 
                    key={part.partNumber} 
                    value={part.partNumber}
                  >
                    {part.partNumber} - {part.description.substring(0, 50)}{part.description.length > 50 ? "..." : ""}
                  </option>
                );
              })}
            </select>
            {selectedPartBInfo && (
              <div style={{
                marginTop: 8,
                fontSize: 11,
                color: "var(--color-text-tertiary)",
                padding: "6px 10px",
                background: "var(--color-surface-raised)",
                borderRadius: 4,
                borderLeft: `3px solid var(--color-brand)`,
              }}>
                {selectedPartBInfo.description}
              </div>
            )}
          </div>
        </div>

        {/* Action Buttons */}
        <div className="pair-selector-actions">
          <button
            onClick={handleCheckFitment}
            disabled={loading || !partA || !partB}
            className="btn-check-fitment"
          >
            {loading ? "Checking..." : "Check Fitment"}
          </button>
          {/* LLM check temporarily hidden per user request */}
          {/* <button
            onClick={handleCheckLLM}
            disabled={llmLoading || !partA || !partB}
            className="btn-check-fitment"
          >
            {llmLoading ? "Checking..." : "Check Fitment"}
          </button> */}
          {(results || llmResults) && (
            <>
              <button onClick={handleReset} className="btn-reset" disabled={loading || llmLoading}>
                Reset
              </button>
              {results && (
                <button
                  onClick={handleSaveToResults}
                  className="btn-save"
                  disabled={loading || results.error}
                  style={{
                    padding: "0.625rem 1.25rem",
                    background: "var(--color-success)",
                    color: "white",
                    border: "none",
                    borderRadius: "var(--radius-md)",
                    fontSize: "var(--text-sm)",
                    fontWeight: 500,
                    cursor: "pointer",
                    transition: "background var(--duration) var(--ease)",
                  }}
                >
                  Save to Results
                </button>
              )}
            </>
          )}
        </div>

        {/* Error Message */}
        {error && (
          <div className="error-message">
            <span className="error-icon">⚠️</span>
            {error}
          </div>
        )}
      </div>

      {/* Results Display */}
      {results && !results.error && (
        <div className="fitment-results-section">
          {/* Summary */}
          <div className="results-summary">
            <h3 className="results-title">
              Fitment Check: {partA} ↔ {partB}
            </h3>
            <div className="summary-stats">
              <div className="stat-item stat-total">
                <span className="stat-label">Total Checks</span>
                <span className="stat-value">{results.summary.total}</span>
              </div>
              <div className="stat-item stat-pass">
                <span className="stat-label">Pass</span>
                <span className="stat-value">{results.summary.pass}</span>
              </div>
              <div className="stat-item stat-warning">
                <span className="stat-label">Warning</span>
                <span className="stat-value">{results.summary.warning}</span>
              </div>
              <div className="stat-item stat-fail">
                <span className="stat-label">Fail</span>
                <span className="stat-value">{results.summary.fail}</span>
              </div>
            </div>
          </div>

          {/* Part Profiles */}
          <div className="part-profiles-grid">
            {/* Part A Profile */}
            <div className="part-profile-card">
              <h4 className="profile-title">
                {partA} <span className="profile-gender">({results.part_a_profile.gender})</span>
              </h4>
              <div className="profile-details">
                <p className="profile-description">{results.part_a_profile.description}</p>
                {results.part_a_profile.threads.length > 0 && (
                  <div className="profile-feature">
                    <strong>Threads:</strong> {results.part_a_profile.threads.map((t) => t.label).join(", ")}
                  </div>
                )}
                {results.part_a_profile.hole_patterns.length > 0 && (
                  <div className="profile-feature">
                    <strong>Holes:</strong>{" "}
                    {results.part_a_profile.hole_patterns.map((h) => `${h.count}×Ø${h.diameter}`).join(", ")}
                  </div>
                )}
              </div>
            </div>

            {/* Part B Profile */}
            <div className="part-profile-card">
              <h4 className="profile-title">
                {partB} <span className="profile-gender">({results.part_b_profile.gender})</span>
              </h4>
              <div className="profile-details">
                <p className="profile-description">{results.part_b_profile.description}</p>
                {results.part_b_profile.threads.length > 0 && (
                  <div className="profile-feature">
                    <strong>Threads:</strong> {results.part_b_profile.threads.map((t) => t.label).join(", ")}
                  </div>
                )}
                {results.part_b_profile.hole_patterns.length > 0 && (
                  <div className="profile-feature">
                    <strong>Holes:</strong>{" "}
                    {results.part_b_profile.hole_patterns.map((h) => `${h.count}×Ø${h.diameter}`).join(", ")}
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Results Table */}
          {results.results.length > 0 ? (
            <div className="results-table-container">
              <table className="results-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Interface Type</th>
                    <th>Feature A</th>
                    <th>Feature B</th>
                    <th>Status</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {results.results.map((result, idx) => (
                    <tr key={idx} className={`status-${result.status.toLowerCase()}`}>
                      <td>{idx + 1}</td>
                      <td>{result.interface_type}</td>
                      <td>{result.feature_a}</td>
                      <td>{result.feature_b}</td>
                      <td>
                        <span className={`status-badge status-${result.status.toLowerCase()}`}>
                          {result.status}
                        </span>
                      </td>
                      <td className="message-cell">{result.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="no-results">
              <p>No fitment checks performed between these parts.</p>
              <p className="no-results-hint">
                This may indicate that the parts don't have compatible features (e.g., no matching threads or holes).
              </p>
            </div>
          )}
        </div>
      )}

      {/* Error from backend */}
      {results && results.error && (
        <div className="error-message">
          <span className="error-icon">⚠️</span>
          {results.error}
        </div>
      )}

      {/* LLM Error */}
      {llmError && (
        <div className="error-message">
          <span className="error-icon">⚠️</span>
          Error: {llmError}
        </div>
      )}

      {/* LLM Results */}
      {llmResults && !llmError && (
        <div className="fitment-results-section" style={{ marginTop: 24 }}>
          {/* Badge */}
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>
              Fitment Check: {partA} ↔ {partB}
            </h3>
          </div>

          {/* Summary */}
          <div className="summary-stats" style={{ marginBottom: 16 }}>
            <div className="stat-item stat-total"><span className="stat-label">Total</span><span className="stat-value">{llmResults.summary.total}</span></div>
            <div className="stat-item stat-pass"><span className="stat-label">Pass</span><span className="stat-value">{llmResults.summary.pass}</span></div>
            <div className="stat-item stat-warning"><span className="stat-label">Warning</span><span className="stat-value">{llmResults.summary.warning}</span></div>
            <div className="stat-item stat-fail"><span className="stat-label">Fail</span><span className="stat-value">{llmResults.summary.fail}</span></div>
          </div>

          {/* Part Profiles from LLM */}
          <div className="part-profiles-grid" style={{ marginBottom: 16 }}>
            <div className="part-profile-card">
              <h4 className="profile-title">{partA} <span className="profile-gender">({llmResults.part_a_profile?.gender})</span></h4>
              <div className="profile-details">
                <p className="profile-description">{llmResults.part_a_profile?.description}</p>
                {llmResults.part_a_profile?.threads?.length > 0 && (
                  <div className="profile-feature"><strong>Threads:</strong> {llmResults.part_a_profile.threads.map(t => t.label).join(", ")}</div>
                )}
                {llmResults.part_a_profile?.hole_patterns?.length > 0 && (
                  <div className="profile-feature"><strong>Holes:</strong> {llmResults.part_a_profile.hole_patterns.map(h => `${h.count}×Ø${h.diameter}`).join(", ")}</div>
                )}
              </div>
            </div>
            <div className="part-profile-card">
              <h4 className="profile-title">{partB} <span className="profile-gender">({llmResults.part_b_profile?.gender})</span></h4>
              <div className="profile-details">
                <p className="profile-description">{llmResults.part_b_profile?.description}</p>
                {llmResults.part_b_profile?.threads?.length > 0 && (
                  <div className="profile-feature"><strong>Threads:</strong> {llmResults.part_b_profile.threads.map(t => t.label).join(", ")}</div>
                )}
                {llmResults.part_b_profile?.hole_patterns?.length > 0 && (
                  <div className="profile-feature"><strong>Holes:</strong> {llmResults.part_b_profile.hole_patterns.map(h => `${h.count}×Ø${h.diameter}`).join(", ")}</div>
                )}
              </div>
            </div>
          </div>

          {/* Results Table */}
          {llmResults.results.length > 0 ? (
            <div className="results-table-container">
              <table className="results-table">
                <thead><tr><th>#</th><th>Interface Type</th><th>Feature A</th><th>Feature B</th><th>Status</th><th>Message</th></tr></thead>
                <tbody>
                  {llmResults.results.map((r, idx) => (
                    <tr key={idx} className={`status-${r.status.toLowerCase()}`}>
                      <td>{idx + 1}</td>
                      <td>{r.interface_type}</td>
                      <td>{r.feature_a}</td>
                      <td>{r.feature_b}</td>
                      <td><span className={`status-badge status-${r.status.toLowerCase()}`}>{r.status}</span></td>
                      <td className="message-cell">{r.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="no-results"><p>No fitment interfaces detected.</p></div>
          )}

          {/* LLM Notes */}
          {llmResults.llm_notes && (
            <div style={{
              marginTop: 12, padding: "10px 14px",
              background: "var(--color-surface-raised)",
              border: "1px solid var(--color-border)",
              borderRadius: "var(--radius-md)",
              fontSize: 12, color: "var(--color-text-secondary)",
            }}>
              <strong>Notes:</strong> {llmResults.llm_notes}
            </div>
          )}
        </div>
      )}
        </>
      )}

      {/* Saved Results View */}
      {activeView === "results" && (
        <div className="saved-results-view">
          {savedResults.length === 0 ? (
            <div className="no-results">
              <p>No saved results yet.</p>
              <p className="no-results-hint">
                Check part pairs and click "Save to Results" to build your fitment report.
              </p>
            </div>
          ) : (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
                <h3 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>
                  Saved Fitment Checks ({savedResults.length})
                </h3>
                <button
                  onClick={handleClearResults}
                  style={{
                    padding: "6px 12px",
                    background: "var(--color-error)",
                    color: "white",
                    border: "none",
                    borderRadius: "var(--radius-sm)",
                    fontSize: 12,
                    fontWeight: 500,
                    cursor: "pointer",
                  }}
                >
                  Clear All
                </button>
              </div>

              {savedResults.map((result) => (
                <div key={result.id} className="saved-result-card" style={{
                  background: "var(--color-surface)",
                  border: "1px solid var(--color-border)",
                  borderRadius: "var(--radius-lg)",
                  padding: 16,
                  marginBottom: 16,
                }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                    <h4 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>
                      {result.partA} ↔ {result.partB}
                    </h4>
                    <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                      <span style={{ fontSize: 11, color: "var(--color-text-tertiary)" }}>
                        {new Date(result.timestamp).toLocaleString()}
                      </span>
                      <button
                        onClick={() => handleRemoveResult(result.id)}
                        style={{
                          padding: "4px 8px",
                          background: "transparent",
                          color: "var(--color-error)",
                          border: "1px solid var(--color-error)",
                          borderRadius: "var(--radius-sm)",
                          fontSize: 11,
                          cursor: "pointer",
                        }}
                      >
                        Remove
                      </button>
                    </div>
                  </div>

                  <div className="summary-stats" style={{ marginBottom: 12 }}>
                    <div className="stat-item stat-total">
                      <span className="stat-label">Total</span>
                      <span className="stat-value">{result.summary.total}</span>
                    </div>
                    <div className="stat-item stat-pass">
                      <span className="stat-label">Pass</span>
                      <span className="stat-value">{result.summary.pass}</span>
                    </div>
                    <div className="stat-item stat-warning">
                      <span className="stat-label">Warning</span>
                      <span className="stat-value">{result.summary.warning}</span>
                    </div>
                    <div className="stat-item stat-fail">
                      <span className="stat-label">Fail</span>
                      <span className="stat-value">{result.summary.fail}</span>
                    </div>
                  </div>

                  {result.results.length > 0 && (
                    <div className="results-table-container">
                      <table className="results-table">
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>Interface Type</th>
                            <th>Feature A</th>
                            <th>Feature B</th>
                            <th>Status</th>
                            <th>Message</th>
                          </tr>
                        </thead>
                        <tbody>
                          {result.results.map((r, idx) => (
                            <tr key={idx} className={`status-${r.status.toLowerCase()}`}>
                              <td>{idx + 1}</td>
                              <td>{r.interface_type}</td>
                              <td>{r.feature_a}</td>
                              <td>{r.feature_b}</td>
                              <td>
                                <span className={`status-badge status-${r.status.toLowerCase()}`}>
                                  {r.status}
                                </span>
                              </td>
                              <td className="message-cell">{r.message}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
