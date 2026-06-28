import re
import pdfplumber
from typing import Any, Dict, List, Optional, Tuple

from .common import normalize_part_number, normalize_text, parse_int, parse_qty


def _safe_cell_str(cell: Any) -> str:
    if cell is None:
        return ""
    return str(cell)


def _find_header_indexes(header_row: List[str]) -> Tuple[int, int, int, int]:
    """
    Try to locate BOM columns in a header row.
    Fallback to common layout:
    - item: 0
    - part_number: 1
    - description: 2
    - qty: last
    """
    normalized = [normalize_text(c) for c in header_row]
    item_col = 0
    part_col = 1
    desc_col = 2
    qty_col = len(header_row) - 1

    for i, h in enumerate(normalized):
        if not h:
            continue
        if "ITEM" in h or ("EM" in h and "PA" in h):  # Handle split "ITEM PART" -> "EM PA"
            item_col = i
        if ("PART" in h and "NUMBER" in h) or h == "PARTNUMBER" or "PART#" in h:
            part_col = i
        # Handle split "PART NUMBER" across two cells (e.g., "EM PA" + "RT NUMBER")
        if "NUMBER" in h and i > 0:
            prev_cell = normalized[i-1] if i-1 < len(normalized) else ""
            if "PA" in prev_cell or "PART" in prev_cell:
                part_col = i
        if "DESCRIPTION" in h or h == "DESC":
            desc_col = i
        if "QTY" in h or h == "QUANTITY":
            qty_col = i
    return item_col, part_col, desc_col, qty_col


def _part_number_plausible(part_number: str) -> bool:
    pn = normalize_part_number(part_number)
    if not pn:
        return False
    if "COPYRIGHT" in pn or "CONFIDENTIAL" in pn:
        return False
    # A standalone short number like "14" is just a grid reference, not a part number
    if pn.isdigit() and len(pn) < 4:
        return False
    # Short mixed alphanumeric codes without separators (e.g. "06T", "B0") are
    # annotations or grid labels, not real part numbers. Real part numbers either
    # are long OR contain a separator (-, /, .) OR are purely numeric (standards).
    has_separator = any(ch in pn for ch in "-/.")  
    if len(pn) < 4 and not has_separator:
        return False
    # Part numbers must contain at least one digit and be at least 4 chars long,
    # OR be a proper hyphenated/structured code.
    return any(ch.isdigit() for ch in pn) and (len(pn) >= 4 or has_separator)


def _table_score(extracted_rows: List[List[Any]]) -> int:
    """
    Score a table candidate by how much it looks like a BOM.
    """
    if not extracted_rows:
        return 0

    score = 0

    # Consider up to first 8 rows for header/body hints.
    for row in extracted_rows[:8]:
        joined = normalize_text(" ".join(_safe_cell_str(c) for c in row))
        if "ITEM" in joined:
            score += 2
        if (("PART" in joined and "NUMBER" in joined) or "PART#" in joined
                or "PARTNUMBER" in joined or "MATERIAL LIST" in joined):
            score += 3
        if "DESCRIPTION" in joined:
            score += 3
        if "QTY" in joined or "QUANTITY" in joined:
            score += 2

    # Additional plausibility for part number-like cells.
    plausible_cells = 0
    for row in extracted_rows[:15]:
        for cell in row[:8]:
            pn = normalize_part_number(_safe_cell_str(cell))
            if _part_number_plausible(pn):
                plausible_cells += 1
    score += min(plausible_cells, 12)

    return score


def _parse_bom_from_text_lines(page_text: str) -> List[Dict[str, Any]]:
    """
    Fallback BOM parsing from raw page text.

    Handles multiple common layouts:
      A) Standard ascending:  "<item> <part_number> <description...> <qty>"
      B) With grid border letters: "H 11 TDQ300123-09 DIN 912 M8X22 16 H"
      C) Descending order (European format): items 9, 8, 7, ... 1 (e.g. Edwards drawings)
    """
    lines = [ln.strip() for ln in (page_text or "").splitlines() if ln.strip()]
    bom_rows: List[Dict[str, Any]] = []

    for ln in lines:
        toks = ln.split()
        if len(toks) < 3:
            continue

        # Strip single leading/trailing alpha grid tokens (e.g. "H ... H")
        start = 0
        end = len(toks)
        if toks[0].isalpha() and len(toks[0]) == 1 and len(toks) > 3:
            start = 1
        if end > start and toks[end - 1].isalpha() and len(toks[end - 1]) == 1:
            end -= 1
        toks = toks[start:end]

        if len(toks) < 3:
            continue

        # First token must be a small integer (item number 1-999)
        item_str = toks[0]
        if not (item_str.isdigit() and 1 <= len(item_str) <= 3):
            continue
        item = int(item_str)
        if item > 999:
            continue

        # Second token should be a plausible part number
        part_number_raw = toks[1]

        # ── Fix: Letter bleeding from description to part number ──
        # e.g., "TDQ300265-01B" "ASE" -> letter B belongs to "BASE"
        if len(toks) > 2:
            m = re.match(r'^(.*?\d)([A-Za-z])$', part_number_raw)
            if m:
                base_pn = m.group(1)
                bleeding_letter = m.group(2)
                if _part_number_plausible(normalize_part_number(base_pn)):
                    part_number_raw = base_pn
                    toks[1] = base_pn
                    toks[2] = bleeding_letter + toks[2]

        pn = normalize_part_number(part_number_raw)
        if not _part_number_plausible(pn):
            continue

        # Last token should be a quantity (integer/float)
        qty_raw = toks[-1]
        qty_val = parse_qty(qty_raw)

        if qty_val is None:
            # Some lines have trailing noise; try second-to-last
            if len(toks) >= 4 and parse_qty(toks[-2]) is not None:
                qty_val = parse_qty(toks[-2])
                description = normalize_text(" ".join(toks[2:-2]))
            else:
                # No valid qty found — skip this line
                continue
        else:
            description = normalize_text(" ".join(toks[2:-1]))

        bom_rows.append(
            {
                "item": item,
                "part_number": pn,
                "description": description,
                "qty": qty_val,
            }
        )

    # Deduplicate by (item, part_number).
    dedup: Dict[Tuple[Any, str], Dict[str, Any]] = {}
    for r in bom_rows:
        dedup[(r.get("item"), r.get("part_number"))] = r
    out = list(dedup.values())
    # Sort by item number (handles both ascending and descending source order)
    out.sort(key=lambda r: r.get("item") if isinstance(r.get("item"), int) else 99999)
    return out


# Pattern to find "BILL OF MATERIAL OF <PN>" in raw page text
_BOM_OF_RE = re.compile(
    r"BILL\s+OF\s+MATERIAL\s+OF\s+([A-Z0-9][A-Z0-9\-/\.]+)",
    re.IGNORECASE,
)


def _parse_table_to_bom_rows(
    table: Any, page_width: float, page_height: float, extracted: List[List[Any]]
) -> List[Dict[str, Any]]:
    table_bbox = getattr(table, "bbox", None) or (0, 0, page_width, page_height)
    table_top = float(table_bbox[1])
    table_bottom = float(table_bbox[3])

    bom_rows: List[Dict[str, Any]] = []
    if not extracted:
        return bom_rows

    header_idx = None
    for i, row in enumerate(extracted):
        joined = normalize_text(" ".join(_safe_cell_str(c) for c in row))
        has_part_or_item = "PART" in joined or ("PA" in joined and "RT" in joined) or "ITEM" in joined
        has_number = "NUMBER" in joined
        has_description = "DESCRIPTION" in joined or "DESC" in joined
        has_qty = "QTY" in joined or "QUANTITY" in joined

        if (has_part_or_item and has_number and has_description) or (
            has_part_or_item and has_number and has_qty
        ):
            header_idx = i
            break
    header_idx = header_idx if header_idx is not None else 0

    header_row = [normalize_text(_safe_cell_str(c)) for c in extracted[header_idx]]
    max_cols = max(len(r) for r in extracted) if extracted else 0
    header_row = header_row + [""] * (max_cols - len(header_row))
    item_col, part_col, desc_col, qty_col = _find_header_indexes(header_row)

    data_rows_after = extracted[header_idx + 1 :]
    data_rows_before = extracted[:header_idx] if header_idx > 0 else []

    # ── Fix: Header columns merged by pdfplumber ──
    # If the header lacked vertical lines between ITEM and PART NUMBER, they may get
    # grouped into the same cell, making item_col == part_col (e.g. both are 1).
    # But in the data rows, they are typically in separate columns.
    if item_col == part_col and part_col > 0:
        valid_ints_left = 0
        valid_parts_here = 0
        test_rows = data_rows_after[:8] if len(data_rows_after) >= len(data_rows_before) else data_rows_before[-8:]
        for r in test_rows:
            if len(r) > part_col:
                left_val = normalize_text(_safe_cell_str(r[part_col - 1]))
                here_val = normalize_text(_safe_cell_str(r[part_col]))
                if parse_int(left_val) is not None:
                    valid_ints_left += 1
                if _part_number_plausible(here_val):
                    valid_parts_here += 1
        # If the left column reliably has item numbers, shift item_col to the left
        if valid_ints_left >= 2 and valid_parts_here >= 2:
            item_col = part_col - 1

    def count_plausible_rows(rows):
        count = 0
        for row in rows:
            if len(row) > part_col:
                pn_raw = normalize_text(_safe_cell_str(row[part_col]))
                if pn_raw and len(pn_raw) > 3:
                    count += 1
        return count

    plausible_after = count_plausible_rows(data_rows_after[:15])
    plausible_before = count_plausible_rows(data_rows_before[-15:])

    if plausible_before > plausible_after and plausible_before > 0:
        data_rows = data_rows_before
    else:
        data_rows = data_rows_after

    row_count = len(data_rows)
    row_height_guess = (table_bottom - table_top) / max(row_count, 1)

    row_bboxes: List[Tuple[float, float]] = []
    for r in getattr(table, "rows", []):
        bbox = getattr(r, "bbox", None)
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            row_bboxes.append((float(bbox[1]), float(bbox[3])))
    for i, row in enumerate(data_rows):
        row = list(row) + [""] * (max_cols - len(row))

        item_cell = normalize_text(_safe_cell_str(row[item_col])) if item_col < len(row) else ""
        item_val = None
        part_number_raw = None
        if item_col == part_col and ' ' in item_cell:
            parts_split = item_cell.split(None, 1)
            if (len(parts_split) >= 2 and
                    parts_split[0].isdigit() and
                    len(parts_split[0]) <= 3):   # item numbers are at most 3 digits
                item_val = int(parts_split[0])
                part_number_raw = parts_split[1]
            else:
                item_val = parse_int(item_cell)
        else:
            item_val = parse_int(item_cell)

        if part_number_raw is None:
            part_number_raw = normalize_text(_safe_cell_str(row[part_col])) if part_col < len(row) else ""

        # ── Fix 3: Reconstruct part number split across item/part columns ──
        # Case A: item_col cell contains "N PARTIAL_PN" and part_col has remainder
        if part_col > 0 and part_number_raw and item_val is not None:
            prev_cell = normalize_text(_safe_cell_str(row[part_col - 1]))
            if prev_cell and ' ' in prev_cell:
                parts = prev_cell.split()
                if len(parts) == 2:
                    potential_item = parse_int(parts[0])
                    partial_digits = parts[1]
                    if (potential_item == item_val and
                            partial_digits.isdigit() and
                            len(partial_digits) > 0):
                        reconstructed = partial_digits + part_number_raw
                        if _part_number_plausible(reconstructed):
                            part_number_raw = reconstructed

        part_number = normalize_part_number(part_number_raw)
        description = normalize_text(_safe_cell_str(row[desc_col])) if desc_col < len(row) else ""

        # ── Fix 3 (cont.): Digit at start of description belongs to part number ──
        # e.g. part_number ends with "A0" and description starts with "5 MIDDLE BASE..."
        # CONSERVATIVE: only apply when suffix is 1-4 digits (not a whole part number).
        if description and part_number and description[0].isdigit():
            m = re.match(r'^(\d{1,4})\s*(.*)', description)
            if m:
                suffix_digits = m.group(1)
                remainder_desc = m.group(2).strip()
                candidate_pn = part_number + suffix_digits
                # Only apply if suffix is short (≤4 digits), result is plausible,
                # and the resulting PN is not excessively long (avoids merging qty cols)
                if (len(suffix_digits) <= 4 and
                        _part_number_plausible(candidate_pn) and
                        len(candidate_pn) <= 20 and
                        len(candidate_pn) > len(part_number)):
                    part_number = candidate_pn
                    description = remainder_desc

        # ── Fix: Single trailing letter of part number belongs to description ──
        # e.g. pdfplumber bleeds the first letter of the description column into
        # the part number cell: "TDQ300123-B01M" + "OTOR HOLDING JAW RH"
        # → should be "TDQ300123-B01" + "MOTOR HOLDING JAW RH"
        # Condition: part number ends in one alpha char preceded by a digit,
        # AND stripping that letter still leaves a plausible part number.
        m_bleed = re.match(r'^(.*\d)([A-Za-z])$', part_number)
        if m_bleed:
            base_pn = m_bleed.group(1)
            bleeding_letter = m_bleed.group(2)
            if _part_number_plausible(base_pn):
                part_number = base_pn
                description = bleeding_letter + description

        qty = parse_qty(_safe_cell_str(row[qty_col])) if qty_col < len(row) else None

        if not part_number or not _part_number_plausible(part_number):
            continue

        # ── Skip orphaned continuation rows ──
        # A row with no item number AND no description is a cell that was split
        # from its preceding row by PDFplumber. The meaningful data was already
        # captured in the previous row via the digit-bleeding fix.
        if item_val is None and not description:
            continue

        extracted_row_index = header_idx + 1 + i
        y_top = None
        y_bottom = None
        if extracted_row_index < len(row_bboxes) and row_bboxes:
            y_top, y_bottom = row_bboxes[extracted_row_index]
        if y_top is None or y_bottom is None:
            y_top = table_top + i * row_height_guess
            y_bottom = y_top + row_height_guess

        bom_rows.append(
            {
                "item": item_val if item_val is not None else len(bom_rows) + 1,
                "part_number": part_number,
                "description": description,
                "qty": qty if qty is not None else 1,
                "_row_y": (float(y_top) + float(y_bottom)) / 2.0,
                "_has_real_item": item_val is not None and item_val < 1000,
            }
        )

    # Reorder bottom-to-top if necessary
    items_with_y = [(r.get("item"), r.get("_row_y")) for r in bom_rows if isinstance(r.get("item"), int)]
    if items_with_y:
        min_y_item, _ = min(items_with_y, key=lambda t: t[1] if t[1] is not None else float("inf"))
        max_y_item, _ = max(items_with_y, key=lambda t: t[1] if t[1] is not None else float("-inf"))
        if isinstance(min_y_item, int) and isinstance(max_y_item, int) and min_y_item < max_y_item:
            for r in bom_rows:
                r["_row_y"] = (table_top + table_bottom) - float(r["_row_y"])

    bom_rows.sort(key=lambda r: r.get("item") if isinstance(r.get("item"), int) else 99999)
    return bom_rows


# ── Parent-part detection ────────────────────────────────────────────────────
_PARENT_RE = re.compile(
    r"(?:BILL\s+OF\s+MATERIAL\s+OF|PART\s+NUMBER\s*[:]?)\s*([A-Z0-9][A-Z0-9\-/\.]+)",
    re.IGNORECASE,
)

# Looks for a standalone part number like 1950830513-12 without any keyword prefix.
# Used as a last-resort scan inside the table's last rows.
_STANDALONE_PN_RE = re.compile(r"\b([A-Z0-9]{4,}(?:[-/\.][A-Z0-9]+){1,})\b", re.IGNORECASE)


def _detect_parent_part(
    above_text: str,
    below_text: str,
    table_last_rows_text: str,
) -> Optional[str]:
    """
    Detect the parent part number of a sub-BOM table.

    Search order:
    1. Text immediately above the table (most reliable)
    2. Text immediately below the table
    3. Last 2 rows of the table itself (e.g. "BILL OF MATERIAL OF 1950830513-12")
    """
    for text in [above_text, below_text, table_last_rows_text]:
        m = _PARENT_RE.search(text)
        if m:
            pn = normalize_part_number(m.group(1))
            if _part_number_plausible(pn):
                return pn
    return None


def _table_last_rows_text(extracted: List[List[Any]], n: int = 2) -> str:
    """Join the last n rows of a table into a single string for parent detection."""
    if not extracted:
        return ""
    last_rows = extracted[-n:]
    parts = []
    for row in last_rows:
        for cell in row:
            s = _safe_cell_str(cell).strip()
            if s:
                parts.append(s)
    return " ".join(parts)


def extract_all_boms(pdf_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, float], set]:
    """
    Extract BOM rows from ALL pages of the drawing PDF.

    - Main BOM: highest-scoring table (usually the first-page assembly BOM).
    - Sub-BOMs: all other BOM-like tables, linked to their parent part number.

    Hierarchical numbering:
      - Main BOM items keep their integer item numbers (1, 2, 3, …).
      - Sub-BOM items are re-numbered sequentially as parent.1, parent.2, …
        (e.g. if parent is item 4, its sub-items become 4.1, 4.2, …).
      - If a sub-item itself has a sub-BOM, its children become parent.child.1, …

    Returns:
      - final_rows: list of dicts with keys {item, part_number, description, qty, _row_y}
      - annotation_context: dict for PDF annotation overlay
      - parts_with_sub_bom: set of part numbers that own a sub-BOM table (their
        diagram page is confirmed present even if text extraction missed them)
    """
    # (score, bom_rows, parent_part, table_info, page_index)
    all_boms: List[Tuple[int, List[Dict], Optional[str], Dict, int]] = []

    with pdfplumber.open(pdf_path) as pdf:
        for p_idx, page in enumerate(pdf.pages):
            page_height = float(page.height)
            page_width = float(page.width)

            words = page.extract_words()

            # ── Multi-strategy table detection ───────────────────────────────
            # Strategy 1: default (line-based) — works for most Atlas Copco PDFs
            # Strategy 2: text-based — works for narrow/borderless tables (e.g. Edwards format)
            tables = page.find_tables()
            if not tables:
                try:
                    tables = page.find_tables(table_settings={
                        "vertical_strategy": "text",
                        "horizontal_strategy": "lines",
                        "snap_tolerance": 5,
                        "join_tolerance": 5,
                    })
                except Exception:
                    tables = []
            if not tables:
                try:
                    tables = page.find_tables(table_settings={
                        "vertical_strategy": "text",
                        "horizontal_strategy": "text",
                        "snap_tolerance": 5,
                        "join_tolerance": 5,
                    })
                except Exception:
                    tables = []

            for t in tables:
                try:
                    extracted = t.extract() or []
                except Exception:
                    extracted = []

                sc = _table_score(extracted)

                table_bbox = getattr(t, "bbox", None) or (0, 0, page_width, page_height)
                table_top = float(table_bbox[1])
                table_bottom = float(table_bbox[3])
                table_left = float(table_bbox[0])
                table_right = float(table_bbox[2])

                bom_rows = _parse_table_to_bom_rows(t, page_width, page_height, extracted)

                plausible_count = sum(
                    1 for r in bom_rows if _part_number_plausible(r.get("part_number", ""))
                )

                # ── Fix 1 + 4: Parent detection using above, below, AND last rows ──
                # Restrict spatial word extraction to the table's horizontal column (+- 50px margin).
                # This prevents text from neighboring columns (like other sub-BOM headers) from leaking in.
                above_words = [
                    w for w in words
                    if table_top - 200 <= w["bottom"] <= table_top + 20
                    and w["x1"] >= table_left - 50
                    and w["x0"] <= table_right + 50
                ]
                above_words.sort(key=lambda w: (w["top"], w["x0"]))
                above_text = " ".join(w["text"] for w in above_words)

                below_words = [
                    w for w in words
                    if table_bottom - 20 <= w["top"] <= table_bottom + 200
                    and w["x1"] >= table_left - 50
                    and w["x0"] <= table_right + 50
                ]
                below_words.sort(key=lambda w: (w["top"], w["x0"]))
                below_text = " ".join(w["text"] for w in below_words)

                # Last 2 rows of the table (Fix 4: parent PN sometimes in last row)
                last_rows_text = _table_last_rows_text(extracted, n=2)

                parent_part = _detect_parent_part(above_text, below_text, last_rows_text)

                # ── Filter out very-low-scoring tiny tables ──
                # A table with score < 2 and only 1 plausible row is almost certainly
                # a spurious diagram label or annotation table, not a real BOM.
                is_likely_spurious = sc < 2 and plausible_count <= 1 and len(bom_rows) <= 1

                if bom_rows and plausible_count >= 1 and not is_likely_spurious:
                    row_height_guess = (table_bottom - table_top) / max(len(bom_rows), 1)
                    table_info = {
                        "table_x0": table_left,
                        "table_x1": table_right,
                        "table_y0": table_top,
                        "table_y1": table_bottom,
                        "page_width": page_width,
                        "page_height": page_height,
                        "row_height_guess": float(row_height_guess),
                    }
                    all_boms.append((sc, bom_rows, parent_part, table_info, p_idx))

        # ── Text-line fallback: only for pages where table parsing got < 2 good rows ──
        # Running text-line on every page blends rows from multiple BOM tables on the
        # same page. Only use it when table parsing found nothing (or near-nothing)
        # or when table parsing failed to extract valid item numbers (e.g. they were
        # misparsed as part numbers because of missing table borders).
        pages_with_good_table_bom = {
            p_idx
            for _, bom_rows, _, _, p_idx in all_boms
            if sum(1 for r in bom_rows if _part_number_plausible(r.get("part_number", ""))) >= 2
            and sum(1 for r in bom_rows if r.get("_has_real_item")) >= 2
        }
        for page_text_idx, page in enumerate(pdf.pages):
            if page_text_idx in pages_with_good_table_bom:
                continue  # reliable table BOM already found for this page
            try:
                page_text = page.extract_text() or ""
            except Exception:
                page_text = ""
            if not page_text:
                continue

            parsed_rows = _parse_bom_from_text_lines(page_text)
            if not parsed_rows:
                continue

            # Detect parent from "BILL OF MATERIAL OF <PN>" in the page text
            bom_of_match = _BOM_OF_RE.search(page_text)
            text_parent = None
            if bom_of_match:
                candidate = normalize_part_number(bom_of_match.group(1))
                if _part_number_plausible(candidate):
                    text_parent = candidate

            # Score: many rows = high confidence
            text_score = len(parsed_rows) * 5 + 10
            table_info = {
                "table_x0": 0,
                "table_x1": float(page.width),
                "table_y0": 0,
                "table_y1": float(page.height),
                "page_width": float(page.width),
                "page_height": float(page.height),
                "row_height_guess": 20.0,
            }
            all_boms.append((text_score, parsed_rows, text_parent, table_info, page_text_idx))

    if not all_boms:
        raise ValueError("No BOM rows found on any page.")

    # ── Determine the drawing number (top-level assembly PN) ─────────────────
    # The drawing number appears in "BILL OF MATERIAL OF <PN>" on the main page.
    # If a BOM's parent IS the drawing number, it IS the main BOM (root assembly).
    # Collect all candidate drawing numbers: part numbers that appear as parents
    # but do NOT themselves appear as a row in any other BOM.
    all_parent_pns = {parent for _, _, parent, _, _ in all_boms if parent}
    all_row_pns: set = set()
    for _, rows, _, _, _ in all_boms:
        for r in rows:
            all_row_pns.add(r.get("part_number", ""))
    # Top-level PN: is referenced as parent but not listed as a child anywhere
    top_level_pns = all_parent_pns - all_row_pns

    # ── Determine main BOM (best score overall) ────────────────────────────────
    # Scoring factors:
    #   +row_count*3  — many rows strongly indicates a BOM table
    #   +20           — no parent (or parent is the top-level drawing number)
    #   +10           — appears on page 0
    #   +table_score  — table keyword density bonus
    main_bom_idx = 0
    best_main_score = -1
    for i, (sc, rows, parent, tinfo, p_idx) in enumerate(all_boms):
        is_root = (not parent) or (parent in top_level_pns)
        score_adj = (
            sc
            + len(rows) * 3           # row count is the strongest signal
            + (20 if is_root else 0)  # root assembly BOM preference
            + (10 if p_idx == 0 else 0)
        )
        if score_adj > best_main_score:
            best_main_score = score_adj
            main_bom_idx = i

    _, main_rows, main_parent, main_annotation_context, _ = all_boms[main_bom_idx]

    # If main BOM's parent was a top-level PN, clear it so it isn't treated as a sub-BOM
    # (the "parent" in that case means "this BOM belongs to the top-level assembly")



    # Build a lookup: part_number -> item number (from main BOM)
    main_pn_to_item: Dict[str, int] = {}
    for r in main_rows:
        if isinstance(r.get("item"), int):
            main_pn_to_item[r["part_number"]] = r["item"]

    # ── Build parent → child-BOM mapping ────────────────────────────────────
    # For each non-main BOM, record it under its detected parent PN.
    # When multiple BOMs claim the same parent (e.g. a table-parsed AND a
    # text-line-parsed BOM for the same page), keep only the highest-scoring
    # one to avoid duplicate sub-items in the output.
    parent_to_boms: Dict[str, Tuple[int, List[Dict]]] = {}  # parent -> (score, rows)

    for i, (sc, rows, parent, _, _) in enumerate(all_boms):
        if i == main_bom_idx:
            continue
        if parent:
            existing = parent_to_boms.get(parent)
            if existing is None or sc > existing[0]:
                parent_to_boms[parent] = (sc, rows)
        # Unparented sub-BOMs are silently dropped

    def build_rows_recursive(sorted_rows, current_prefix=""):
        result = []
        for r in sorted_rows:
            r_copy = dict(r)
            raw_item = r_copy["item"]
            # Compose the display item string
            display_item = f"{current_prefix}{raw_item}" if current_prefix else str(raw_item)
            r_copy["item"] = display_item

            result.append(r_copy)

            # If this part has a sub-BOM, insert its items immediately after
            pn = r["part_number"]
            if pn in parent_to_boms:
                _, sub_rows = parent_to_boms[pn]  # unpack (score, rows)
                # ── Re-number sub rows sequentially from 1 ──
                sub_sorted = sorted(
                    sub_rows,
                    key=lambda x: x.get("item") if isinstance(x.get("item"), int) else 99999,
                )
                re_indexed = []
                for seq_num, sr in enumerate(sub_sorted, start=1):
                    sr2 = dict(sr)
                    sr2["item"] = seq_num   # Force 1, 2, 3, … before prefix
                    re_indexed.append(sr2)

                result.extend(
                    build_rows_recursive(re_indexed, f"{display_item}.")
                )
        return result

    # Sort main rows ascending by item number before recursion
    main_rows_sorted = sorted(
        main_rows,
        key=lambda r: r.get("item") if isinstance(r.get("item"), int) else 99999,
    )
    final_rows = build_rows_recursive(main_rows_sorted)
    # The keys of parent_to_boms are exactly the part numbers confirmed to have
    # their own drawing page (sub-BOM table found).
    parts_with_sub_bom: set = set(parent_to_boms.keys())
    return final_rows, main_annotation_context, parts_with_sub_bom


def extract_bom_from_page1(pdf_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, float], set]:
    return extract_all_boms(pdf_path)
