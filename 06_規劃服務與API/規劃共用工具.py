"""Small shared helpers: numbers, weeks, time, hashing, atomic file writes."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clean_path_text(value) -> str:
    """Strip whitespace and accidental pasted quotes (straight or curly) around a path."""
    s = str(value or "").strip()
    quote_pairs = (('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u2018", "\u2019"))
    changed = True
    while changed and s:
        changed = False
        s = s.strip()
        for left, right in quote_pairs:
            if len(s) >= 2 and s.startswith(left) and s.endswith(right):
                s = s[1:-1].strip()
                changed = True
        if s[:1] in ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019"):
            s = s[1:].strip()
            changed = True
        if s[-1:] in ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019"):
            s = s[:-1].strip()
            changed = True
    return s


def parse_number(value, allow_text_placeholders=True):
    """Parse a spreadsheet/CSV cell into float, or None when missing.

    - numbers pass through; strings may contain thousands separators and
      currency/percent signs, or a trailing unit word ("170 Cases").
    - "#DIV/0", "#N/A", "-", "" and other placeholders return None when
      allow_text_placeholders is True, otherwise raise ValueError.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("#") or text in {"-", "--", "—", "n/a", "N/A", "NA", "nil"}:
        if allow_text_placeholders:
            return None
        raise ValueError("placeholder")
    cleaned = text.replace(",", "").replace("$", "").replace("%", "").strip()
    # "170 Cases", "11 Pallets", "27 CBM", "15500kg" -> leading number
    token = cleaned.split()[0] if cleaned.split() else ""
    try:
        return float(token)
    except ValueError:
        # fall back: strip trailing letters, e.g. "15500kg"
        i = 0
        while i < len(token) and (token[i].isdigit() or token[i] in ".+-eE"):
            i += 1
        if i:
            try:
                return float(token[:i])
            except ValueError:
                pass
        if allow_text_placeholders:
            return None
        raise


def split_number_unit(value):
    """Split a cell like '170 Cases' into (170.0, 'Cases'); ('-') -> (None, '')."""
    if value is None:
        return None, ""
    if isinstance(value, (int, float)):
        return float(value), ""
    text = str(value).strip()
    if not text or text.startswith("#") or text == "-":
        return None, ""
    number = parse_number(text)
    if number is None:
        return None, text
    rest = text
    # remove the numeric prefix
    idx = 0
    while idx < len(rest) and (rest[idx].isdigit() or rest[idx] in ",.+-"):
        idx += 1
    unit = rest[idx:].strip().lstrip("$").strip()
    return number, unit


def parse_week(value):
    """Return an int week in 1..52 or None if invalid."""
    if value is None:
        return None
    if isinstance(value, float):
        if value != int(value):
            return None
        value = int(value)
    if isinstance(value, int):
        return value if 1 <= value <= 52 else None
    text = str(value).strip()
    if not text:
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    if f != int(f):
        return None
    w = int(f)
    return w if 1 <= w <= 52 else None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: str, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def read_json(path: str, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def write_json(path: str, obj) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True))


def to_float(value, default=0.0):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value, default=0):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- spreadsheet readers

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def read_xlsx(path: str) -> list[tuple[str, list[list[str | None]]]]:
    """Return [(sheet_name, rows)] where rows are lists of cell strings/None."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{NS}t")))

        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            root = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in root:
                rid = rel.get("Id")
                target = rel.get("Target", "")
                if rid:
                    target = target.lstrip("/")
                    if not target.startswith("xl/"):
                        target = "xl/" + target
                    rels[rid] = target

        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheets: list[tuple[str, str]] = []
        for sheet in wb.iter(f"{NS}sheet"):
            rid = sheet.get(f"{REL_NS}id")
            target = rels.get(rid, "")
            if target in names:
                sheets.append((sheet.get("name") or target, target))

        result = []
        for name, target in sheets:
            root = ET.fromstring(z.read(target))
            rows: list[list[str | None]] = []
            for row_el in root.iter(f"{NS}row"):
                cells: dict[int, str | None] = {}
                max_col = -1
                for c in row_el.findall(f"{NS}c"):
                    ref = c.get("r") or ""
                    if not ref:
                        continue
                    col = _col_index(ref)
                    t = c.get("t")
                    v = c.find(f"{NS}v")
                    if t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{NS}t"))
                    elif v is None:
                        val = None
                    elif t == "s":
                        try:
                            val = shared[int(v.text)]
                        except (ValueError, IndexError):
                            val = None
                    elif t == "b":
                        val = "TRUE" if v.text == "1" else "FALSE"
                    else:
                        val = v.text
                    cells[col] = val
                    max_col = max(max_col, col)
                if max_col < 0:
                    continue
                rows.append([cells.get(i) for i in range(max_col + 1)])
            # trim trailing empty rows
            while rows and all(c is None or str(c).strip() == "" for c in rows[-1]):
                rows.pop()
            result.append((name, rows))
        return result


def read_csv(path: str) -> list[tuple[str, list[list[str | None]]]]:
    """Read a CSV file (UTF-8 with optional BOM, fallback cp1252/gbk)."""
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    rows = [list(r) for r in csv.reader(io.StringIO(text))]
    while rows and all(c is None or str(c).strip() == "" for c in rows[-1]):
        rows.pop()
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return [(name, rows)]


def read_workbook(path: str) -> list[tuple[str, list[list[str | None]]]]:
    lower = path.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        return read_xlsx(path)
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        return read_csv(path)
    raise ValueError("unsupported file type (expected .csv or .xlsx)")
