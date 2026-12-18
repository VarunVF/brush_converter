"""Diff the decoded payloads of two or more ibisPaint brush QR codes.

Usage:
    python ibispaint/diff_qr.py a.png b.png [c.png ...] [options]

Each input is an ibisPaint brush QR image (PNG/JPEG exported by the app), or
an already decoded payload (.bin, as written by --dump). The QR holds:

    "IPBZ" (4 bytes) | 4 unknown bytes | raw DEFLATE stream (wbits=-15)

Every byte offset where the decoded payloads differ is printed, with the
big-endian u32 and f32 read starting at that offset for each file, and the
name of the known field that covers it, if any.

The name string at 0xC4 has a variable length, so every field after it moves
when two brushes have names of different lengths. Offsets after the name are
therefore also shown relative to the end of the name ("name+0x..."), and when
name lengths differ the tail is compared on those relative offsets.

Field names come from ibispaint-qr-format.md (project notes). Most are
tentative: verify them by exporting the same brush with one setting changed.

Requires: zxing-cpp, pillow  (pip install zxing-cpp pillow)
"""
import argparse
import math
import struct
import sys
import zlib
from pathlib import Path

MAGIC = b"IPBZ"
DEFLATE_OFFSET = 8              # magic (4) + unknown header (4)
MAX_DECODED = 16 * 1024 * 1024
NAME_LEN_OFFSET = 0xC4          # u16 byte length, string follows at 0xC6

# (offset, size, name). Offsets below NAME_LEN_OFFSET are absolute; entries in
# TAIL_FIELDS are relative to the end of the name string. "?" = tentative.
HEAD_FIELDS = [
    (0x00, 4, "header magic/version? (01000202)"),
    (0x04, 4, "decoded size - 12"),
    (0x08, 4, "unknown (00020000)"),
    (0x0C, 4, "per-user export counter? (0x2710 = 10000, rises per export)"),
    (0x10, 4, "unknown (1)"),
    (0x14, 4, "thickness px"),
    (0x18, 4, "max thickness px"),
    (0x1C, 4, "initial thickness ratio?"),
    (0x24, 4, "opacity ratio"),
    (0x54, 4, "unknown f32 (1.0, 0.5 in some exports)"),
    (0x98, 4, "min thickness px?"),
    (0x9C, 4, "tip MD5 length (16)"),
    (0xA0, 16, "tip MD5 (RGBA, RGB=255, A=alpha)"),
    (0xB0, 4, "id length (16)"),
    (0xB4, 16, "unknown 16-byte id (same across exports so far)"),
    (0xC4, 2, "name length"),
]
TAIL_FIELDS = [
    (0x24, 4, "id length (16), copy 2"),
    (0x28, 16, "unknown 16-byte id, copy 2"),
    (0x58, 4, "tip server upload ID (global counter)"),
    (0x64, 4, "tip coverage/fill? (0.688 default, 1.0 square)"),
    (0x68, 4, "pressure curve 1 point count?"),
]
TRAILER = (-4, 4, "4 - decoded size")


# ---------------------------------------------------------------- decoding

def unpack_ipbz(payload: bytes) -> bytes:
    if not payload.startswith(MAGIC):
        raise ValueError(f"not an IPBZ brush, starts with {payload[:8]!r}")
    inflater = zlib.decompressobj(wbits=-15)
    try:
        data = inflater.decompress(payload[DEFLATE_OFFSET:], MAX_DECODED)
    except zlib.error as e:
        raise ValueError(f"corrupt DEFLATE stream: {e}") from e
    if not inflater.eof:
        raise ValueError("DEFLATE stream is truncated or too large")
    return data


def read_qr_payload(path: Path) -> bytes:
    try:
        import zxingcpp
        from PIL import Image
    except ImportError as e:
        sys.exit(f"{e}. Install with: pip install zxing-cpp pillow")
    with Image.open(path) as img:
        results = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode)
    if not results:
        raise ValueError("no QR code found (use the uncropped exported image)")
    # .bytes is the raw byte content; .text would be charset-transcoded
    return bytes(results[0].bytes)


def load(path: Path) -> tuple[bytes, str]:
    """Return (decoded payload, short description of the container)."""
    if path.suffix.lower() == ".bin":
        return path.read_bytes(), "decoded .bin"
    payload = read_qr_payload(path)
    data = unpack_ipbz(payload)
    return data, f"QR {len(payload)} B, IPBZ header {payload[4:8].hex()}"


def check_lengths(data: bytes) -> bool:
    if len(data) < 12:
        return False
    return (struct.unpack_from(">I", data, 4)[0] == len(data) - 12
            and struct.unpack_from(">i", data, len(data) - 4)[0] == 4 - len(data))


def name_end(data: bytes) -> int | None:
    if len(data) < NAME_LEN_OFFSET + 2:
        return None
    end = NAME_LEN_OFFSET + 2 + struct.unpack_from(">H", data, NAME_LEN_OFFSET)[0]
    return end if end <= len(data) else None


def name_of(data: bytes) -> str:
    end = name_end(data)
    if end is None:
        return "?"
    return data[NAME_LEN_OFFSET + 2:end].decode("utf-8", "replace")


# ---------------------------------------------------------------- display

def u32(data: bytes, off: int) -> str:
    if off < 0 or off + 4 > len(data):
        return "-"
    return f"{struct.unpack_from('>I', data, off)[0]:#010x}"


def f32(data: bytes, off: int) -> str:
    if off < 0 or off + 4 > len(data):
        return "-"
    v = struct.unpack_from(">f", data, off)[0]
    if math.isnan(v) or math.isinf(v) or (v != 0 and not 1e-6 < abs(v) < 1e9):
        return "-"
    return f"{v:.6g}"


def field_at(data: bytes, off: int) -> tuple[str, int, int] | None:
    """(name, start, size) of the known field covering absolute offset off."""
    end = name_end(data)
    candidates = list(HEAD_FIELDS)
    if end is not None:
        candidates.append((NAME_LEN_OFFSET + 2, end - NAME_LEN_OFFSET - 2, "name"))
        candidates += [(end + rel, size, name) for rel, size, name in TAIL_FIELDS]
    candidates.append((len(data) + TRAILER[0], TRAILER[1], TRAILER[2]))
    for start, size, name in candidates:
        if start <= off < start + size:
            return name, start, size
    return None


def describe_offset(data: bytes, off: int) -> str:
    end = name_end(data)
    if end is not None and off >= end:
        return f"{off:#06x} (name{off - end:+#x})"
    return f"{off:#06x}"


def diff(datas: list[bytes], labels: list[str], aligned_tail: bool) -> int:
    """Print every differing offset. Returns the number of differing bytes."""
    if aligned_tail:
        ends = [name_end(d) for d in datas]
        if None in ends:
            sys.exit("cannot align on the name: a payload has no valid name")
        head = NAME_LEN_OFFSET + 2       # compare up to and incl. name length
        # Positions: ("abs", off) for the head, ("rel", r) after each name.
        positions = [("abs", o) for o in range(min(head, *map(len, datas)))]
        tail_len = max(len(d) - e for d, e in zip(datas, ends))
        positions += [("rel", r) for r in range(tail_len)]
        # The names themselves are shown separately.
        to_abs = lambda d, e, p: p[1] if p[0] == "abs" else e + p[1]
    else:
        ends = [0] * len(datas)
        positions = [("abs", o) for o in range(max(map(len, datas)))]
        to_abs = lambda d, e, p: p[1]

    width = max(len(l) for l in labels)
    count = 0
    prev = None
    for pos in positions:
        offs = [to_abs(d, e, pos) for d, e in zip(datas, ends)]
        vals = [d[o] if o < len(d) else None for d, o in zip(datas, offs)]
        if len(set(vals)) == 1:
            continue
        count += 1
        if prev is not None and (pos[0] != prev[0] or pos[1] != prev[1] + 1):
            print()
        prev = pos
        ref = datas[0]
        where = (f"name+{pos[1]:#06x}" if pos[0] == "rel"
                 else describe_offset(ref, offs[0]))
        field = field_at(ref, offs[0])
        # Inside a known 4-byte field, read the field itself rather than the
        # 4 bytes starting at this byte.
        back = 0
        title = ""
        if field:
            name, start, size = field
            title = name if offs[0] == start else f"{name} [+{offs[0] - start}]"
            if size == 4:
                back = offs[0] - start
                title += " (u32/f32 read at field start)" if back else ""
        print(f"{where}  {title}".rstrip())
        for label, d, o, v in zip(labels, datas, offs, vals):
            byte = "--" if v is None else f"{v:02x}"
            at = f"@{o:#06x}" if aligned_tail else ""
            print(f"    {label:<{width}}  {byte}  u32 {u32(d, o - back)}  "
                  f"f32 {f32(d, o - back):>10}  {at}".rstrip())
    return count


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Diff decoded ibisPaint brush QR payloads byte by byte.")
    ap.add_argument("inputs", nargs="+", type=Path,
                    help="QR images or decoded .bin payloads (2 or more)")
    ap.add_argument("--dump", type=Path, metavar="DIR",
                    help="also write each decoded payload to DIR/<name>.bin")
    ap.add_argument("--absolute", action="store_true",
                    help="compare absolute offsets even if name lengths differ")
    args = ap.parse_args()
    if len(args.inputs) < 2:
        ap.error("give at least two inputs")

    datas, labels = [], []
    for i, path in enumerate(args.inputs):
        try:
            data, info = load(path)
        except (OSError, ValueError) as e:
            sys.exit(f"{path}: {e}")
        label = f"[{i}]"
        print(f"{label} {path.name}: {info}, decoded {len(data)} B, "
              f"length fields ok: {check_lengths(data)}, name {name_of(data)!r}")
        datas.append(data)
        labels.append(label)
        if args.dump:
            args.dump.mkdir(parents=True, exist_ok=True)
            (args.dump / f"{path.stem}.bin").write_bytes(data)
    print()

    name_lens = {name_end(d) for d in datas}
    aligned = len(name_lens) > 1 and not args.absolute
    if aligned:
        print("Name lengths differ: offsets after the name are compared "
              "relative to its end (name+0x...). Use --absolute to disable.\n")
    elif len({len(d) for d in datas}) > 1:
        print("Warning: decoded sizes differ; bytes past the shorter payload "
              "show as --.\n")

    n = diff(datas, labels, aligned)
    print(f"\n{n} differing byte(s)" if n else "Payloads are identical.")


if __name__ == "__main__":
    main()
