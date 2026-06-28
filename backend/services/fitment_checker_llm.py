"""
fitment_checker_llm.py
======================
Gemini-based mechanical fitment checker — SEPARATE from the regex approach.

Sends the engineering drawing PDF directly to Gemini 1.5 Flash and asks it
to extract features and validate fitment between two user-selected parts.

Public API:
    check_fitment_llm(pdf_path, part_a, part_b, bom_rows, api_key) -> result dict
    (same response shape as check_fitment_between_parts in fitment_checker.py)
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types as genai_types

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Prompt template
# ---------------------------------------------------------------------------

_PROMPT = """You are a mechanical engineering analyst reviewing an engineering drawing PDF.

I need you to check the mechanical fitment between two specific parts:
  Part A: {part_a}
  Part B: {part_b}

BOM (Bill of Materials) context:
{bom_text}

Instructions:
1. Find Part A and Part B in the drawing pages.
2. Extract ALL mechanical features for each part:
   - Threaded holes (tapped): note size (e.g. M8x1.25), count, and depth if shown
   - Through holes / clearance holes: note diameter and count
   - External threads (bolts/screws): note size and count
3. Apply ISO 286 knowledge:
   - M8 bolt needs Ø8.4-9.0 clearance hole
   - M12 bolt needs Ø12.5-13.5 clearance hole
   - M4 bolt needs Ø4.3-4.8 clearance hole
4. Check if Part A and Part B can physically interface. Common interfaces:
   - THREAD_MATCH: tapped hole in one part, bolt in other (same M-size = PASS)
   - CLEARANCE_FIT: clearance hole in one, bolt in other (ISO range = PASS)
   - CLEARANCE_TO_TAPPED: bolt passes through clearance hole in A, threads into tapped hole in B
5. Count matters: if 4 tapped holes exist but only 2 bolts, report WARNING.

Respond ONLY with valid JSON in this exact format:
{{
  "part_a_profile": {{
    "description": "...",
    "gender": "MALE or FEMALE or NEUTRAL",
    "threads": [
      {{"label": "4x M8x1.25 TAPPED", "size": "M8", "type": "TAPPED", "count": 4, "nominal_mm": 8.0}}
    ],
    "hole_patterns": [
      {{"label": "2xO15.0", "diameter": 15.0, "count": 2, "type": "PLAIN"}}
    ]
  }},
  "part_b_profile": {{
    "description": "...",
    "gender": "MALE or FEMALE or NEUTRAL",
    "threads": [],
    "hole_patterns": []
  }},
  "results": [
    {{
      "interface_type": "THREAD_MATCH",
      "feature_a": "4x M8x1.25 TAPPED",
      "feature_b": "M8x1.25 BOLT",
      "status": "PASS",
      "message": "M8 tapped hole matches M8 bolt. (4 holes <-> 4 fasteners)"
    }}
  ],
  "summary": {{
    "total": 1,
    "pass": 1,
    "fail": 0,
    "warning": 0
  }},
  "llm_notes": "Any observations or caveats about the drawing or fitment."
}}

If a part has no detected features or is not found in the drawing, explain in llm_notes and return empty arrays.
Respond with JSON only — no markdown, no code fences, no extra text.
"""


# ---------------------------------------------------------------------------
# Core function
# ---------------------------------------------------------------------------

def check_fitment_llm(
    pdf_path: str,
    part_a: str,
    part_b: str,
    bom_rows: List[Dict],
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Send the PDF to Gemini and get a fitment analysis between part_a and part_b.

    Returns a dict with the same shape as check_fitment_between_parts():
        {results, summary, part_a_profile, part_b_profile, llm_notes}
    """
    key = api_key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise ValueError("GEMINI_API_KEY not set. Pass it via environment or api_key parameter.")

    client = genai.Client(api_key=key)

    # Build BOM context string
    bom_lines = []
    for row in (bom_rows or []):
        pn   = row.get("part_number", "")
        desc = row.get("description", "")
        qty  = row.get("qty", 1)
        bom_lines.append(f"  {pn}  qty={qty}  {desc}")
    bom_text = "\n".join(bom_lines) if bom_lines else "  (no BOM data)"

    # Read PDF bytes
    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    pdf_size_mb = len(pdf_bytes) / (1024 * 1024)
    logger.info(f"[LLM] PDF size: {pdf_size_mb:.2f} MB — sending to Gemini")

    prompt = _PROMPT.format(
        part_a=part_a,
        part_b=part_b,
        bom_text=bom_text,
    )

    # Call Gemini using new SDK
    # Model can be overridden via GEMINI_MODEL env var
    model_name = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    response = client.models.generate_content(
        model=model_name,
        contents=[
            genai_types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            prompt,
        ],
    )
    print(f"[LLM] Model used: {model_name}")

    raw = response.text.strip()
    logger.debug(f"[LLM] Raw response:\n{raw[:500]}")
    print(f"[LLM] Raw response (first 600 chars):\n{raw[:600]}")

    # Parse JSON — strip any accidental code fences
    json_str = re.sub(r'^```(?:json)?\s*', '', raw, flags=re.MULTILINE)
    json_str = re.sub(r'\s*```$', '', json_str, flags=re.MULTILINE).strip()

    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        logger.error(f"[LLM] JSON parse error: {e}\nRaw: {raw[:300]}")
        # Return a graceful error result
        return _error_result(part_a, part_b, f"LLM returned invalid JSON: {e}")

    # Ensure required keys exist with defaults
    data.setdefault("results", [])
    data.setdefault("summary", {})
    data.setdefault("part_a_profile", {"description": part_a, "threads": [], "hole_patterns": []})
    data.setdefault("part_b_profile", {"description": part_b, "threads": [], "hole_patterns": []})
    data.setdefault("llm_notes", "")

    # Recompute summary from results in case LLM got counts wrong
    results = data["results"]
    data["summary"] = {
        "total":   len(results),
        "pass":    sum(1 for r in results if r.get("status") == "PASS"),
        "fail":    sum(1 for r in results if r.get("status") == "FAIL"),
        "warning": sum(1 for r in results if r.get("status") == "WARNING"),
    }

    return data


# ---------------------------------------------------------------------------
# Error helper
# ---------------------------------------------------------------------------

def _error_result(part_a: str, part_b: str, message: str) -> Dict[str, Any]:
    return {
        "results": [{
            "interface_type": "GENERAL",
            "feature_a": part_a,
            "feature_b": part_b,
            "status": "WARNING",
            "message": message,
        }],
        "summary": {"total": 1, "pass": 0, "fail": 0, "warning": 1},
        "part_a_profile": {"description": part_a, "threads": [], "hole_patterns": []},
        "part_b_profile": {"description": part_b, "threads": [], "hole_patterns": []},
        "llm_notes": message,
    }
