"""
fitment_checker.py
==================
Simple mechanical fitment checker for engineering drawing PDFs.

Strategy
--------
1. Parse each PDF page for PART NUMBER declarations — these are the part separators.
2. Each part gets the text block between its own PART NUMBER line and the next one.
   The FIRST part on a page also gets all drawing-area text that appears before any
   PART NUMBER declaration (where dimension callouts live).
3. Extract threads and holes from each block using regex.
4. Handle mirrored PDF text (e.g. '52.1x8Mx4' → '4xM8x1.25').
5. Match features between two user-selected parts using ISO 286 knowledge.

Public API
----------
    extract_fitment_data(pdf_path, bom_rows)              -> dict[pn, profile]
    check_fitment_between_parts(part_a, part_b, profiles) -> result dict
    check_fitment_for_upload(pdf_path, bom_rows)          -> full report dict
"""
from __future__ import annotations

import re
import logging
from typing import Any, Dict, List, Optional, Tuple

import pdfplumber

from .common import normalize_part_number, normalize_text, is_standard_part

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ISO 286 clearance hole map: bolt_nominal_mm -> (min_dia, max_dia)
# Medium fit (normal clearance) per ISO 286
# ---------------------------------------------------------------------------
_CLEARANCE_MAP: Dict[float, Tuple[float, float]] = {
    3.0:  (3.2,  3.6),
    4.0:  (4.3,  4.8),
    5.0:  (5.3,  5.8),
    6.0:  (6.4,  7.0),
    8.0:  (8.4,  9.0),
    10.0: (10.5, 11.0),
    12.0: (12.5, 13.5),
    14.0: (14.5, 15.5),
    16.0: (16.5, 17.5),
    20.0: (21.0, 22.0),
    24.0: (25.0, 26.0),
    30.0: (31.0, 33.0),
}


# ---------------------------------------------------------------------------
# Regex patterns
# ---------------------------------------------------------------------------

# Tapped thread: "M8x1.25 TAP", "2xM8 TAPPED", "M12x1.75 THREAD"
_RE_TAPPED = re.compile(
    r'(?:(\d{1,2})\s*[-×xX]\s*)?'        # optional count
    r'(M\d+(?:\.\d+)?)'                    # M-size
    r'(?:[×xX](\d{1,2}(?:\.\d+)?))?'     # optional pitch
    r'\s*(?:TAP(?:PED)?|THREAD(?:ED)?|THD)',
    re.IGNORECASE,
)

# Bare M-thread with count: "2xM8x1.25", "4-M12"
# First digit must be 1-9 to reject reversed dimensions like '03'
_RE_BARE_COUNT = re.compile(
    r'([1-9]\d?)\s*[-×xX]\s*(M\d+)(?:[xX](\d{1,2}(?:\.\d+)?))?',
    re.IGNORECASE,
)

# Bare single M-thread: "M12x1.75", "M8x1.25"
_RE_BARE_SINGLE = re.compile(
    r'(?<![/\w])(M\d+(?:\.\d+)?)(?:[xX](\d{1,2}(?:\.\d+)?))?(?!\d)',
    re.IGNORECASE,
)

# Bare count×pitch  "2 M4x0.7" (space separator)
# Negative lookbehind prevents matching trailing decimal digits e.g. '1.25 M12' → '25 M12'
# First digit must be 1-9 to reject dimension numbers like '03' (mirrored '30')
_RE_SPACE_COUNT = re.compile(
    r'(?<![.\d])([1-9]\d?)\s+(M\d+(?:\.\d+)?)(?:[xX](\d{1,2}(?:\.\d+)?))?',
    re.IGNORECASE,
)

# Explicit Ø hole: "2×Ø15", "Ø8.5"
_RE_HOLE = re.compile(
    r'(?:(\d{1,2})\s*[-×xX]\s*)?[ØΦ\u2205]\s*(\d+(?:\.\d+)?)',
    re.IGNORECASE,
)

# Bare count×diameter (no Ø symbol, Ø is geometric in PDF): "2x 15", "2x 9"
_RE_HOLE_BARE = re.compile(
    r'(\d{1,2})\s*[xX]\s*(\d+(?:\.\d+)?)(?!\s*[Mm])',
    re.IGNORECASE,
)

# Part number separator line
_RE_PN = re.compile(
    r'PART\s*NUMBER\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/\.]{2,40})',
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Mirrored-text helper
# Handles: '52.1x8Mx4' -> '4xM8x1.25', split lines '5.8' + 'x4' -> '4x8.5'
# ---------------------------------------------------------------------------

def _augment_mirrored(text: str) -> str:
    lines = text.splitlines()
    extras: List[str] = []
    _pure_dim = re.compile(r'^[\d.x×\-]+$', re.IGNORECASE)

    for i, line in enumerate(lines):
        s = line.strip()
        if len(s) > 3 and any(c.isdigit() for c in s) and any(c.isalpha() for c in s):
            extras.append(s[::-1])

        if i + 1 < len(lines):
            nx = lines[i + 1].strip()
            if (1 < len(s) <= 6 and 1 < len(nx) <= 6
                    and _pure_dim.match(s) and _pure_dim.match(nx)
                    and any(c.isdigit() for c in s) and any(c.isdigit() for c in nx)):
                combined = s + nx
                extras.append(combined[::-1])
                extras.append(nx + s)
                extras.append((nx + s)[::-1])

    return (text + '\n' + '\n'.join(extras)) if extras else text


# ---------------------------------------------------------------------------
# Feature extraction helpers
# ---------------------------------------------------------------------------

def _nominal(size: str) -> Optional[float]:
    m = re.match(r'M(\d+(?:\.\d+)?)', size, re.IGNORECASE)
    return float(m.group(1)) if m else None


def _extract_threads(text: str, gender: str = "NEUTRAL") -> List[Dict]:
    text = _augment_mirrored(text)
    seen: set = set()
    out: List[Dict] = []
    bare_type = "BOLT" if gender == "MALE" else "TAPPED"

    # Maximum plausible hole/thread count on a single part
    _MAX_COUNT = 20

    def _add(count, size, pitch, ttype):
        if count > _MAX_COUNT:
            return  # reject dimension numbers misread as counts
        size = size.upper()
        label = (f"{count}× " if count > 1 else "") + size
        if pitch:
            label += f"×{pitch}"
        label += f" {ttype}"
        if label not in seen:
            seen.add(label)
            out.append({"label": label, "size": size, "nominal_mm": _nominal(size),
                        "pitch": pitch, "count": count, "type": ttype})

    # Pass 1 — explicit TAP/THREAD keyword
    for m in _RE_TAPPED.finditer(text):
        _add(int(m.group(1)) if m.group(1) else 1, m.group(2), m.group(3), "TAPPED")

    # Pass 2 — bare count×Msize
    for m in _RE_BARE_COUNT.finditer(text):
        _add(int(m.group(1)), m.group(2), m.group(3), bare_type)

    # Pass 3 — "2 M4x0.7" (space-separated count)
    for m in _RE_SPACE_COUNT.finditer(text):
        _add(int(m.group(1)), m.group(2), m.group(3), bare_type)

    # Pass 4 — single bare M-thread (no count)
    for m in _RE_BARE_SINGLE.finditer(text):
        size = m.group(1).upper()
        pitch = m.group(2)
        # skip if already captured with a count prefix
        base = size + (f"×{pitch}" if pitch else "")
        if any(base in s for s in seen):
            continue
        _add(1, size, pitch, bare_type)

    return out


def _extract_holes(text: str) -> List[Dict]:
    text = _augment_mirrored(text)
    seen: set = set()
    out: List[Dict] = []

    def _add(count, dia):
        if dia < 1.5 or dia > 120:
            return
        key = (round(dia, 2), count)
        if key in seen:
            return
        seen.add(key)
        label = (f"{count}×" if count > 1 else "") + f"Ø{dia}"
        out.append({"count": count, "diameter": dia, "label": label, "type": "PLAIN"})

    # Explicit Ø symbol
    for m in _RE_HOLE.finditer(text):
        try:
            _add(int(m.group(1) or 1), float(m.group(2)))
        except (TypeError, ValueError):
            pass

    # Bare NxD — only accept diameters in a known ISO clearance range
    for m in _RE_HOLE_BARE.finditer(text):
        try:
            count = int(m.group(1))
            dia   = float(m.group(2))
        except (TypeError, ValueError):
            continue
        if not 1 <= count <= 16:
            continue
        in_range = any(lo <= dia <= hi for lo, hi in _CLEARANCE_MAP.values())
        if not in_range:
            continue
        _add(count, dia)

    return out


# ---------------------------------------------------------------------------
# Gender classification
# ---------------------------------------------------------------------------
_MALE_KW   = {"BOLT", "SCREW", "PIN", "STUD", "SHAFT", "DOWEL", "PLUG", "RIVET"}
_FEMALE_KW = {"ARM", "BODY", "BRACKET", "PLATE", "HOUSING", "BLOCK",
              "BASE", "FLANGE", "COVER", "FRAME", "NUT", "INSERT",
              "BUSHING", "SLEEVE", "TIP", "CLAMP"}

def _gender(desc: str) -> str:
    up = desc.upper()
    for kw in _MALE_KW:
        if kw in up:
            return "MALE"
    for kw in _FEMALE_KW:
        if kw in up:
            return "FEMALE"
    return "NEUTRAL"


# ---------------------------------------------------------------------------
# Page parser — separator-aware
# ---------------------------------------------------------------------------

def _parse_page(page_idx: int, text: str, bom_lookup: Dict) -> Dict[str, Dict]:
    """
    Split a page by PART NUMBER declarations (the separators).
    The drawing-area text (before any PART NUMBER line) is shared and given
    to ALL parts found on the page.
    """
    pn_matches = list(_RE_PN.finditer(text))
    if not pn_matches:
        return {}

    # Drawing-area text = everything before the first PART NUMBER declaration
    drawing_text = text[:pn_matches[0].start()]

    results: Dict[str, Dict] = {}

    for i, pm in enumerate(pn_matches):
        # Raw PN cleanup
        raw = pm.group(1).strip()
        raw = re.split(r'\b(?:NOTE|MATERIAL|FINISH|HARDENED|DESCRIPTION|DRAWING)\b',
                       raw)[0].strip()
        m2 = re.match(r'^([A-Z]+\d+[-/][A-Z0-9]+)', raw)
        if m2:
            raw = m2.group(1)
        pn = normalize_part_number(raw)
        if not pn or not any(c.isdigit() for c in pn):
            continue

        # Title-block text = from this PN to next PN
        block_end = pn_matches[i + 1].start() if i + 1 < len(pn_matches) else len(text)
        title_text = text[pm.start(): block_end]

        # Description
        desc_m = re.search(
            r'DESCRIPTION\s*[:\-]?\s*(.+?)(?:\n|MATERIAL|FINISH|$)',
            title_text, re.IGNORECASE
        )
        desc = normalize_text(desc_m.group(1)) if desc_m else ""
        bad = {"DRWN", "DATE", "SCALE", "SIZE", "FINISH", "MATERIAL", "APPR'D"}
        if desc.upper() in bad:
            desc = ""
        desc = desc or bom_lookup.get(pn, {}).get("description", "")

        # Feature extraction: drawing_area + title_block combined
        combined = drawing_text + "\n" + title_text
        g = _gender(desc)
        threads       = _extract_threads(combined, gender=g)
        hole_patterns = _extract_holes(combined)

        # For MALE parts with a specific M-size in their description
        # (e.g. 'M8 THUMB SCREW'), filter out threads of other sizes.
        # This prevents shared page callouts (e.g. M12 for TIP) from
        # contaminating an M8-only screw part.
        if g == "MALE" and threads:
            desc_m_hint = re.search(r'\bM(\d+)', desc, re.IGNORECASE)
            if desc_m_hint:
                hint_nm = float(desc_m_hint.group(1))
                filtered = [t for t in threads if t.get("nominal_mm") == hint_nm]
                if filtered:          # only apply filter if it keeps at least one thread
                    threads = filtered

        print(f"[EXTRACT] Page {page_idx+1} PN={pn}  threads={len(threads)}  holes={len(hole_patterns)}  desc='{desc}'")
        for t in threads:
            print(f"  THREAD: {t['label']}")
        for h in hole_patterns:
            print(f"  HOLE:   {h['label']}")

        results[pn] = {
            "description":   desc,
            "gender":        g,
            "threads":       threads,
            "hole_patterns": hole_patterns,
            "bores":         [],
            "source":        f"PAGE_{page_idx + 1}",
            "qty":           bom_lookup.get(pn, {}).get("qty", 1),
        }

    return results


# ---------------------------------------------------------------------------
# Public: extract_fitment_data
# ---------------------------------------------------------------------------

def extract_fitment_data(pdf_path: str, bom_rows: List[Dict]) -> Dict[str, Any]:
    profiles: Dict[str, Dict] = {}
    bom_lookup: Dict[str, Dict] = {
        normalize_part_number(r.get("part_number", "")): r
        for r in (bom_rows or [])
        if r.get("part_number")
    }

    # Standard purchased parts from BOM
    for pn, row in bom_lookup.items():
        if is_standard_part(pn):
            desc = normalize_text(row.get("description", ""))
            qty  = int(row.get("qty", 1) or 1)
            # Extract bolt size from description e.g. "M8X30 SOC HD CAP SCREW"
            m = re.search(r'\b(M\d+)', desc, re.IGNORECASE)
            threads = []
            if m:
                size = m.group(1).upper()
                threads = [{"label": f"{size} BOLT", "size": size,
                            "nominal_mm": _nominal(size), "pitch": None,
                            "count": qty, "type": "BOLT"}]
            profiles[pn] = {
                "description":   desc,
                "gender":        "MALE",
                "threads":       threads,
                "hole_patterns": [],
                "bores":         [],
                "source":        "BOM_STD",
                "qty":           qty,
            }

    # Drawing parts from PDF pages 2+
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page_idx in range(1, len(pdf.pages)):
                page = pdf.pages[page_idx]
                try:
                    text = page.extract_text() or ""
                except Exception as e:
                    logger.warning(f"Page {page_idx+1}: extraction failed: {e}")
                    continue
                if not text:
                    continue

                page_profiles = _parse_page(page_idx, text, bom_lookup)
                for pn, prof in page_profiles.items():
                    if pn not in profiles:
                        profiles[pn] = prof
                    else:
                        ex = profiles[pn]
                        if not ex.get("threads")       and prof.get("threads"):
                            ex["threads"] = prof["threads"]
                        if not ex.get("hole_patterns") and prof.get("hole_patterns"):
                            ex["hole_patterns"] = prof["hole_patterns"]
                        if not ex.get("description")   and prof.get("description"):
                            ex["description"] = prof["description"]

    except Exception as e:
        logger.error(f"extract_fitment_data error: {e}")
        raise

    # Stub / description-based features for any BOM part still missing from PDF
    for pn, row in bom_lookup.items():
        if pn not in profiles:
            desc = normalize_text(row.get("description", ""))
            g    = _gender(desc)
            # Try to extract a thread from the description (e.g. 'SCREW M4 X 20 ...')
            threads = []
            m = re.search(r'\b(M\d+)', desc, re.IGNORECASE)
            if m:
                size = m.group(1).upper()
                qty  = int(row.get("qty", 1) or 1)
                ttype = "BOLT" if g == "MALE" else "TAPPED"
                threads = [{"label": f"{size} {ttype}", "size": size,
                            "nominal_mm": _nominal(size), "pitch": None,
                            "count": qty, "type": ttype}]
            profiles[pn] = {
                "description":   desc,
                "gender":        g,
                "threads":       threads,
                "hole_patterns": [],
                "bores":         [],
                "source":        "BOM_DESC",
                "qty":           row.get("qty", 1),
            }

    return profiles


# ---------------------------------------------------------------------------
# Fitment rules
# ---------------------------------------------------------------------------

def _rule_thread_match(pa: Dict, pb: Dict) -> List[Dict]:
    """Tapped hole in A matches bolt in B (or vice versa)."""
    results = []

    def _check(tapped_part, bolt_part, bolt_qty_mult):
        tapped = [t for t in tapped_part.get("threads", []) if t["type"] == "TAPPED"]
        bolts  = [t for t in bolt_part.get("threads", [])  if t["type"] in ("BOLT", "SCREW")]
        for tap in tapped:
            nm = tap.get("nominal_mm")
            if nm is None:
                continue
            match = [b for b in bolts if b.get("nominal_mm") == nm]
            if match:
                bolt = match[0]
                t_cnt = tap.get("count", 1)
                b_cnt = bolt.get("count", 1) * int(bolt_qty_mult or 1)
                status = "PASS" if b_cnt >= t_cnt else "WARNING"
                msg = (f"{tap['size']} tapped hole matches {bolt['size']} bolt. "
                       f"({t_cnt} hole(s) ↔ {b_cnt} fastener(s))")
                if status == "WARNING":
                    msg += " — count mismatch."
                results.append({"interface_type": "THREAD_MATCH",
                                "feature_a": tap["label"], "feature_b": bolt["label"],
                                "status": status, "message": msg})
    _check(pa, pb, pb.get("qty", 1))
    _check(pb, pa, pa.get("qty", 1))
    return results


def _rule_clearance_fit(pa: Dict, pb: Dict) -> List[Dict]:
    """Plain hole in A sized for bolt B (ISO 286 clearance range)."""
    results = []

    def _check(hole_part, bolt_part, bolt_qty_mult):
        holes = hole_part.get("hole_patterns", [])
        bolts = [t for t in bolt_part.get("threads", []) if t["type"] in ("BOLT", "SCREW")]
        for bolt in bolts:
            nm  = bolt.get("nominal_mm")
            tol = _CLEARANCE_MAP.get(nm)
            if not tol:
                continue
            lo, hi = tol
            matching = [h for h in holes if lo <= h["diameter"] <= hi]
            if matching:
                h     = matching[0]
                b_cnt = bolt.get("count", 1) * int(bolt_qty_mult or 1)
                status = "PASS" if h["count"] >= b_cnt else "WARNING"
                msg = (f"Ø{h['diameter']} clearance hole fits {bolt['size']} bolt "
                       f"(ISO 286: Ø{lo}–Ø{hi}). "
                       f"({h['count']} hole(s) ↔ {b_cnt} bolt(s))")
                if status == "WARNING":
                    msg += " — count mismatch."
                results.append({"interface_type": "CLEARANCE_FIT",
                                "feature_a": h["label"], "feature_b": bolt["label"],
                                "status": status, "message": msg})

    _check(pa, pb, pb.get("qty", 1))
    _check(pb, pa, pa.get("qty", 1))
    return results


def _rule_clearance_to_tapped(pa: Dict, pb: Dict) -> List[Dict]:
    """Plain/clearance hole in A → bolt passes through → threads into tapped hole in B."""
    results = []

    def _check(clearance_part, tapped_part):
        holes  = clearance_part.get("hole_patterns", [])
        tapped = [t for t in tapped_part.get("threads", []) if t["type"] == "TAPPED"]
        for hole in holes:
            dia = hole["diameter"]
            bolt_nm = next(
                (nm for nm, (lo, hi) in _CLEARANCE_MAP.items() if lo <= dia <= hi),
                None
            )
            if bolt_nm is None:
                continue
            matching = [t for t in tapped if t.get("nominal_mm") == bolt_nm]
            if matching:
                tap = matching[0]
                h_cnt = hole["count"]
                t_cnt = tap.get("count", 1)
                status = "PASS" if h_cnt >= t_cnt else "WARNING"
                msg = (f"Ø{dia} clearance hole → M{bolt_nm} bolt → "
                       f"{tap['size']} tapped hole. "
                       f"({h_cnt} hole(s) ↔ {t_cnt} tapped hole(s))")
                if status == "WARNING":
                    msg += " — count mismatch."
                results.append({"interface_type": "CLEARANCE_TO_TAPPED",
                                "feature_a": hole["label"], "feature_b": tap["label"],
                                "status": status, "message": msg})

    _check(pa, pb)
    _check(pb, pa)
    return results


# ---------------------------------------------------------------------------
# Public: check_fitment_between_parts
# ---------------------------------------------------------------------------

def check_fitment_between_parts(
    part_a: str,
    part_b: str,
    profiles: Dict[str, Any],
) -> Dict[str, Any]:
    pn_a = normalize_part_number(part_a)
    pn_b = normalize_part_number(part_b)

    stub = lambda pn: {"description": pn, "gender": "UNKNOWN",
                       "threads": [], "hole_patterns": [], "bores": [], "qty": 1}
    pa = profiles.get(pn_a) or stub(pn_a)
    pb = profiles.get(pn_b) or stub(pn_b)

    results: List[Dict] = []
    results += _rule_thread_match(pa, pb)
    results += _rule_clearance_fit(pa, pb)
    results += _rule_clearance_to_tapped(pa, pb)

    if not results:
        pa_has = bool(pa.get("threads") or pa.get("hole_patterns"))
        pb_has = bool(pb.get("threads") or pb.get("hole_patterns"))
        if not pa_has and not pb_has:
            msg = "No mechanical features found for either part."
        elif not pa_has:
            msg = f"No features extracted for {pn_a}."
        elif not pb_has:
            msg = f"No features extracted for {pn_b}."
        else:
            msg = "Features found but no matching interface between these parts."
        results.append({"interface_type": "GENERAL",
                        "feature_a": pa.get("description", pn_a),
                        "feature_b": pb.get("description", pn_b),
                        "status": "WARNING", "message": msg})

    total = len(results)
    return {
        "results": results,
        "summary": {
            "total":   total,
            "pass":    sum(1 for r in results if r["status"] == "PASS"),
            "fail":    sum(1 for r in results if r["status"] == "FAIL"),
            "warning": sum(1 for r in results if r["status"] == "WARNING"),
        },
        "part_a_profile": pa,
        "part_b_profile": pb,
    }


# ---------------------------------------------------------------------------
# Public: check_fitment_for_upload
# ---------------------------------------------------------------------------

def check_fitment_for_upload(pdf_path: str, bom_rows: List[Dict]) -> Dict[str, Any]:
    profiles = extract_fitment_data(pdf_path, bom_rows)
    return {
        "profiles":       profiles,
        "results":        [],
        "summary":        {"total": 0, "pass": 0, "fail": 0, "warning": 0},
        "assembly_graph": {},
    }
