import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export async function uploadPdf(file) {
  const formData = new FormData();
  formData.append("file", file);

  const res = await axios.post(`${API_BASE_URL}/upload`, formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 0, // No timeout - wait indefinitely for LLM processing
  });

  return res.data;
}

// ── Material Reference Table ─────────────────────────────────────────────────

export async function getMaterialReference() {
  const res = await axios.get(`${API_BASE_URL}/material-reference`);
  return res.data; // { rows: [...] }
}

export async function uploadMaterialExcel(file) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await axios.post(`${API_BASE_URL}/material-reference/upload-excel`, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return res.data; // { rows: [...] }
}

export async function saveMaterialReference(rows) {
  const res = await axios.post(`${API_BASE_URL}/material-reference/save`, { rows });
  return res.data; // { saved: N }
}

export async function resetMaterialReference() {
  const res = await axios.post(`${API_BASE_URL}/material-reference/reset`);
  return res.data; // { reset: true, rows: [...] }
}

// ── Fitment Validation ────────────────────────────────────────────────────────

export async function runFitmentCheck(jobId) {
  const res = await axios.post(`${API_BASE_URL}/fitment/${jobId}`, {}, {
    timeout: 0, // No timeout - wait indefinitely for LLM processing
  });
  return res.data; // { fitment_results, fitment_summary, fitment_profiles, assembly_graph }
}

export async function checkFitmentPair(jobId, partA, partB) {
  const res = await axios.post(`${API_BASE_URL}/fitment/${jobId}/check-pair`, {
    part_a: partA,
    part_b: partB,
  });
  return res.data; // { results, summary, part_a_profile, part_b_profile }
}

export async function checkFitmentPairLLM(jobId, partA, partB) {
  const res = await axios.post(`${API_BASE_URL}/fitment/${jobId}/check-pair-llm`, {
    part_a: partA,
    part_b: partB,
  }, {
    timeout: 120000, // 2 min — Gemini with PDF can take time
  });
  return res.data; // { results, summary, part_a_profile, part_b_profile, llm_notes, mode: "llm" }
}
