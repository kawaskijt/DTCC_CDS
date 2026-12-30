"""Build data/ice_reference_entities.json from ICE Clear Credit Clearing Eligible Products (.xls).

Uses a zero-dependency pure-Python OLE2/BIFF8 reader so it runs identically on Windows
and Linux CI without requiring xlrd.

Usage:
    python scripts/build_ice_reference_map.py
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import struct
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ICE_XLS_PATH = REPO_ROOT / "data" / "res" / "ICE_Clear_Credit_Clearing_Eligible_Products.xls"
DEFAULT_ICE_REF_PATH = REPO_ROOT / "data" / "ice_reference_entities.json"

SINGLE_NAME_SHEETS = (
    "US Corporate Single Names",
    "EUR Corporate Single Names",
    "AUS Corporate Single Names",
    "Asia_EM Corporate Single Names",
    "Sovereign Single Names",
)
ISIN_SHEET_NAME = "Clearing Eligible ISINs"

PLACEHOLDER_ISIN_RE = re.compile(r"^XS(?:(?:SNR|SUB|NO|LAC)REFOBL|NOSRO|UNKNOWN)", re.I)

_ENTITY_TYPO_FIXES: dict[str, str] = {
    "Cooeperatieve Rabobank U.A.": "Cooperatieve Rabobank U.A.",
    "Calpine LC": "Calpine LLC",
}

_REF_MAP_CACHE: dict[Path, dict[str, dict[str, str]]] = {}


def _normalize_entity_name(raw: str) -> str:
    s = raw.replace("\u2019", "'").replace("\u2018", "'")
    s = re.sub(r"\s*\(SNRLAC\)\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return _ENTITY_TYPO_FIXES.get(s, s)


def _extract_workbook_stream(data: bytes) -> bytes:
    """Extract the BIFF8 Workbook/Book stream from an OLE2 CFBF binary (.xls)."""
    if len(data) < 512 or data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("Input file is not a valid OLE2/BIFF8 .xls workbook.")

    sector_shift = struct.unpack_from("<H", data, 30)[0]
    sector_size = 1 << sector_shift
    dir_first = struct.unpack_from("<I", data, 48)[0]
    difat_first = struct.unpack_from("<I", data, 68)[0]
    num_difat = struct.unpack_from("<I", data, 72)[0]

    def read_sector(sec_id: int) -> bytes:
        off = (sec_id + 1) * sector_size
        return data[off : off + sector_size]

    fat_secs = list(struct.unpack_from("<109I", data, 76))
    cur_difat = difat_first
    for _ in range(num_difat):
        if cur_difat >= 0xFFFFFFFE:
            break
        sec = read_sector(cur_difat)
        entries = struct.unpack(f"<{sector_size // 4}I", sec)
        fat_secs.extend(entries[:-1])
        cur_difat = entries[-1]

    fat: list[int] = []
    for fs in fat_secs:
        if fs >= 0xFFFFFFFE:
            continue
        sec = read_sector(fs)
        fat.extend(struct.unpack(f"<{sector_size // 4}I", sec))

    def read_stream(start_sec: int, length: int | None = None) -> bytes:
        chunks: list[bytes] = []
        cur = start_sec
        seen: set[int] = set()
        while cur < 0xFFFFFFFE and cur not in seen:
            seen.add(cur)
            chunks.append(read_sector(cur))
            cur = fat[cur]
        raw = b"".join(chunks)
        return raw[:length] if length is not None else raw

    dir_stream = read_stream(dir_first)
    for i in range(0, len(dir_stream), 128):
        entry = dir_stream[i : i + 128]
        if len(entry) < 128:
            break
        name_len = struct.unpack_from("<H", entry, 64)[0]
        if name_len < 2:
            continue
        name = entry[: name_len - 2].decode("utf-16-le", errors="ignore")
        etype = entry[66]
        if name.lower() in ("workbook", "book") and etype == 2:
            start_sec = struct.unpack_from("<I", entry, 116)[0]
            size = struct.unpack_from("<Q", entry, 120)[0] & 0xFFFFFFFF
            return read_stream(start_sec, size)

    raise ValueError("Could not locate Workbook stream inside OLE2 .xls file.")


def _iter_biff_records(buf: bytes, pos: int = 0):
    n = len(buf)
    while pos + 4 <= n:
        rtype, rlen = struct.unpack_from("<HH", buf, pos)
        yield pos, rtype, buf[pos + 4 : pos + 4 + rlen]
        pos += 4 + rlen


def _decode_sst(blocks: list[bytes]) -> list[str]:
    """Decode BIFF8 Shared String Table (SST) across CONTINUE records."""
    _total_cnt, unique_cnt = struct.unpack_from("<II", blocks[0], 0)
    bi, bo = 0, 8

    def read_bytes(nbytes: int) -> bytes:
        nonlocal bi, bo
        out = bytearray()
        while len(out) < nbytes:
            avail = len(blocks[bi]) - bo
            if avail == 0:
                bi += 1
                bo = 0
                avail = len(blocks[bi])
            take = min(nbytes - len(out), avail)
            out.extend(blocks[bi][bo : bo + take])
            bo += take
        return bytes(out)

    def read_str() -> str:
        nonlocal bi, bo
        cch = struct.unpack("<H", read_bytes(2))[0]
        flags = read_bytes(1)[0]
        is_uni = bool(flags & 0x01)
        has_ext = bool(flags & 0x04)
        has_rich = bool(flags & 0x08)
        rt_runs = struct.unpack("<H", read_bytes(2))[0] if has_rich else 0
        ext_len = struct.unpack("<I", read_bytes(4))[0] if has_ext else 0
        chars: list[str] = []
        rem = cch
        while rem > 0:
            if bo >= len(blocks[bi]):
                bi += 1
                cflag = blocks[bi][0]
                bo = 1
                is_uni = bool(cflag & 0x01)
            step = 2 if is_uni else 1
            take_chars = min(rem, (len(blocks[bi]) - bo) // step)
            chunk = blocks[bi][bo : bo + take_chars * step]
            bo += take_chars * step
            chars.append(chunk.decode("utf-16-le" if is_uni else "latin-1", errors="replace"))
            rem -= take_chars
        if rt_runs:
            read_bytes(rt_runs * 4)
        if ext_len:
            read_bytes(ext_len)
        return "".join(chars)

    return [read_str() for _ in range(unique_cnt)]


def _parse_sheet_rows(wb_bytes: bytes, sst: list[str], sh_off: int) -> dict[int, dict[int, str]]:
    rows: dict[int, dict[int, str]] = {}
    for _off, rtype, payload in _iter_biff_records(wb_bytes, sh_off):
        if rtype == 0x000A:  # EOF
            break
        if rtype == 0x00FD:  # LABELSST
            r, c, _xf, sidx = struct.unpack_from("<HHHI", payload, 0)
            rows.setdefault(r, {})[c] = sst[sidx] if sidx < len(sst) else ""
        elif rtype == 0x0204:  # LABEL
            r, c, _xf, slen = struct.unpack_from("<HHHH", payload, 0)
            flags = payload[8]
            val = (
                payload[9 : 9 + slen * 2].decode("utf-16-le", errors="replace")
                if (flags & 1)
                else payload[9 : 9 + slen].decode("latin-1", errors="replace")
            )
            rows.setdefault(r, {})[c] = val
    return rows


def parse_ice_clearing_eligible_xls(xls_path: Path) -> dict[str, Any]:
    """Parse ICE Clear Credit single-name and eligible-ISIN tabs into normalized lookup maps."""
    data = xls_path.read_bytes()
    wb_bytes = _extract_workbook_stream(data)
    recs = list(_iter_biff_records(wb_bytes, 0))

    sheets: list[tuple[str, int]] = []
    sst: list[str] = []
    idx = 0
    while idx < len(recs):
        _off, rtype, payload = recs[idx]
        if rtype == 0x000A:  # EOF of workbook globals
            break
        if rtype == 0x0085:  # BOUNDSHEET
            sh_off = struct.unpack_from("<I", payload, 0)[0]
            slen, flags = payload[6], payload[7]
            if flags & 1:
                sname = payload[8 : 8 + slen * 2].decode("utf-16-le", errors="replace")
            else:
                sname = payload[8 : 8 + slen].decode("latin-1", errors="replace")
            sheets.append((sname, sh_off))
        elif rtype == 0x00FC:  # SST
            blocks = [payload]
            j = idx + 1
            while j < len(recs) and recs[j][1] == 0x003C:  # CONTINUE
                blocks.append(recs[j][2])
                j += 1
            idx = j - 1
            sst = _decode_sst(blocks)
        idx += 1

    sheet_map = dict(sheets)
    red6_map: dict[str, str] = {}
    entity_sector: dict[str, str] = {}
    isin_sets: dict[str, dict[str, str]] = defaultdict(dict)
    cusip6_sets: dict[str, dict[str, str]] = defaultdict(dict)
    ticker_sets: dict[str, dict[str, str]] = defaultdict(dict)

    # Process the 5 single-name sheets first so their capitalization wins over Clearing Eligible ISINs
    for sname in SINGLE_NAME_SHEETS:
        if sname not in sheet_map:
            continue
        rows = _parse_sheet_rows(wb_bytes, sst, sheet_map[sname])
        for r, cols in sorted(rows.items()):
            if r < 3:
                continue
            ent = _normalize_entity_name(cols.get(0, ""))
            if not ent:
                continue
            sec = cols.get(1, "").strip()
            tkr = cols.get(6, "").strip().upper()
            red = cols.get(11, "").strip().upper()
            cro = cols.get(12, "").strip().upper()
            if sec:
                entity_sector.setdefault(ent, sec)
            if len(red) == 6:
                red6_map.setdefault(red, ent)
            if len(cro) == 12 and not PLACEHOLDER_ISIN_RE.match(cro):
                isin_sets[cro].setdefault(ent.lower(), ent)
                if cro[:2] in ("US", "CA"):
                    cusip6_sets[cro[2:8]].setdefault(ent.lower(), ent)
            if tkr:
                ticker_sets[tkr].setdefault(ent.lower(), ent)

    if ISIN_SHEET_NAME in sheet_map:
        rows = _parse_sheet_rows(wb_bytes, sst, sheet_map[ISIN_SHEET_NAME])
        for r, cols in sorted(rows.items()):
            if r < 3:
                continue
            ent = _normalize_entity_name(cols.get(0, ""))
            if not ent:
                continue
            isin = cols.get(1, "").strip().upper()
            tkr = cols.get(2, "").strip().upper()
            if len(isin) == 12 and not PLACEHOLDER_ISIN_RE.match(isin):
                isin_sets[isin].setdefault(ent.lower(), ent)
                if isin[:2] in ("US", "CA"):
                    cusip6_sets[isin[2:8]].setdefault(ent.lower(), ent)
            if tkr:
                ticker_sets[tkr].setdefault(ent.lower(), ent)

    isin_map = {k: next(iter(v.values())) for k, v in isin_sets.items() if len(v) == 1}
    cusip6_map = {k: next(iter(v.values())) for k, v in cusip6_sets.items() if len(v) == 1}
    ticker_map = {k: next(iter(v.values())) for k, v in ticker_sets.items() if len(v) == 1}

    return {
        "source": xls_path.name,
        "red6": dict(sorted(red6_map.items())),
        "isin": dict(sorted(isin_map.items())),
        "cusip6": dict(sorted(cusip6_map.items())),
        "ticker": dict(sorted(ticker_map.items())),
        "entity_sector": dict(sorted(entity_sector.items())),
    }


def load_ice_reference_map(path: Path = DEFAULT_ICE_REF_PATH) -> dict[str, dict[str, str]]:
    """Load cached ICE reference entity lookup maps, returning empty dicts if file is missing."""
    resolved = path.resolve()
    if resolved in _REF_MAP_CACHE:
        return _REF_MAP_CACHE[resolved]
    empty: dict[str, dict[str, str]] = {
        "red6": {},
        "isin": {},
        "cusip6": {},
        "ticker": {},
        "entity_sector": {},
    }
    if not resolved.exists():
        return empty
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
        out = {
            "red6": dict(payload.get("red6") or {}),
            "isin": dict(payload.get("isin") or {}),
            "cusip6": dict(payload.get("cusip6") or {}),
            "ticker": dict(payload.get("ticker") or {}),
            "entity_sector": dict(payload.get("entity_sector") or {}),
        }
        _REF_MAP_CACHE[resolved] = out
        return out
    except Exception:
        return empty


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build data/ice_reference_entities.json from ICE Clear Credit .xls.")
    parser.add_argument("--xls", type=Path, default=DEFAULT_ICE_XLS_PATH, help="Path to ICE Clearing Eligible Products .xls")
    parser.add_argument("--out", type=Path, default=DEFAULT_ICE_REF_PATH, help="Output JSON path")
    args = parser.parse_args(argv)

    result = parse_ice_clearing_eligible_xls(args.xls)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    os.replace(tmp, args.out)
    size_kb = args.out.stat().st_size / 1024.0
    print(
        f"Wrote {args.out} ({size_kb:.1f} KB): "
        f"red6={len(result['red6'])}, isin={len(result['isin'])}, "
        f"cusip6={len(result['cusip6'])}, ticker={len(result['ticker'])}, "
        f"entities={len(result['entity_sector'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
