# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Relocate existing Skyrim WRLD.OFST grids against physical exterior CELL boundaries."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import zip_longest
import struct
import zlib

_HEADER = 24
_U32 = struct.Struct("<I")
_COMPRESSED = 0x40000
_MAX_FLOAT32 = float.fromhex("0x1.fffffep127")


class WorldOffsetError(ValueError):
    """The source or staged world's cell lookup cannot be preserved."""


def _members(data: memoryview, start: int, end: int) -> Iterator[tuple[int, int, bytes]]:
    while start < end:
        if start + _HEADER > end:
            raise WorldOffsetError(f"Truncated plugin header at {start}")
        kind = bytes(data[start : start + 4])
        size = _U32.unpack_from(data, start + 4)[0]
        stop = start + size if kind == b"GRUP" else start + _HEADER + size
        if not start + _HEADER <= stop <= end:
            raise WorldOffsetError(f"Invalid {kind!r} extent at {start}")
        yield start, stop, kind
        start = stop


def _payload(data: memoryview, start: int, end: int) -> memoryview:
    body = data[start + _HEADER : end]
    if not (_U32.unpack_from(data, start + 8)[0] & _COMPRESSED):
        return body
    try:
        expected = _U32.unpack_from(body)[0]
        decoded = zlib.decompress(body[4:])
    except (struct.error, zlib.error) as exc:
        raise WorldOffsetError(f"Unreadable compressed record at {start}") from exc
    if len(decoded) != expected:
        raise WorldOffsetError(f"Incorrect decompressed record size at {start}")
    return memoryview(decoded)


def _fields(body: memoryview) -> Iterator[tuple[bytes, int, int]]:
    pos = 0
    while pos < len(body):
        if pos + 6 > len(body):
            raise WorldOffsetError("Truncated subrecord header")
        kind, size = struct.unpack_from("<4sH", body, pos)
        pos += 6
        if kind == b"XXXX":
            if size != 4 or pos + 10 > len(body):
                raise WorldOffsetError("Invalid extended subrecord header")
            size, kind = struct.unpack_from("<I4s", body, pos)
            pos += 10
        if pos + size > len(body):
            raise WorldOffsetError(f"Truncated {kind!r} payload")
        yield kind, pos, pos + size
        pos += size


def _cell_coordinates(data: memoryview, pos: int, fid: int) -> tuple[int, int]:
    size = _U32.unpack_from(data, pos + 4)[0]
    body = _payload(data, pos, pos + _HEADER + size)
    for kind, start, end in _fields(body):
        if kind == b"XCLC":
            if end - start < 8:
                raise WorldOffsetError(f"Truncated CELL {fid:08X} XCLC")
            return struct.unpack_from("<ii", body, start)
    return 0, 0  # SSE permits an omitted XCLC for the origin.


@dataclass
class _World:
    form_id: int
    start: int
    end: int
    body: memoryview
    table: slice
    # Absolute positions in this top-level group's payload.
    cells: dict[int, int] = field(default_factory=dict)
    grid: tuple[int, int, int] | None = None

    def targets(self, data: memoryview) -> dict[int, int]:
        by_offset = {pos - self.start: fid for fid, pos in self.cells.items()}
        targets = {}
        used = set()
        for slot, (offset,) in enumerate(_U32.iter_unpack(self.body[self.table])):
            if not offset:
                continue
            fid = by_offset.get(offset)
            if fid is None or fid in used:
                raise WorldOffsetError(f"WRLD {self.form_id:08X} OFST[{slot}]={offset} has no unique exterior CELL")
            if self.grid is not None:
                x, y = _cell_coordinates(data, self.cells[fid], fid)
                min_x, min_y, columns = self.grid
                if (x - min_x, y - min_y) != (slot % columns, slot // columns):
                    raise WorldOffsetError(f"WRLD {self.form_id:08X} OFST[{slot}] points to wrong CELL {fid:08X}")
            targets[slot] = fid
            used.add(fid)
        return targets

    def offsets(self, targets: dict[int, int]) -> bytes:
        result = bytearray(self.table.stop - self.table.start)
        for slot, fid in targets.items():
            pos = self.cells.get(fid)
            if pos is None or not 0 < pos - self.start <= 0xFFFFFFFF:
                raise WorldOffsetError(f"WRLD {self.form_id:08X} OFST[{slot}] cannot locate CELL {fid:08X}")
            _U32.pack_into(result, slot * 4, pos - self.start)
        return bytes(result)


def _world(data: memoryview, start: int, end: int) -> _World | None:
    fid = _U32.unpack_from(data, start + 12)[0]
    body = _payload(data, start, end)
    table = None
    bounds = {}
    for kind, a, b in _fields(body):
        if kind == b"OFST":
            if table is not None or (b - a) % 4:
                raise WorldOffsetError(f"WRLD {fid:08X} has a duplicate or misaligned OFST")
            table = slice(a, b)
        elif kind in (b"NAM0", b"NAM9") and b - a == 8:
            bounds[kind] = struct.unpack_from("<ff", body, a)
    if table is None:
        return None
    world = _World(fid, start, end, body, table)
    if bounds.keys() == {b"NAM0", b"NAM9"}:
        try:
            # Creation Kit's unset-bound sentinel is a single-precision extremum.
            min_x, min_y, max_x, max_y = (
                0 if abs(v) == _MAX_FLOAT32 else round(v / 4096) for k in (b"NAM0", b"NAM9") for v in bounds[k]
            )
        except (OverflowError, ValueError) as exc:
            raise WorldOffsetError(f"WRLD {fid:08X} has invalid OFST grid bounds") from exc
        columns, rows = max_x - min_x + 1, max_y - min_y + 1
        if columns <= 0 or rows <= 0 or columns * rows * 4 != table.stop - table.start:
            raise WorldOffsetError(f"WRLD {fid:08X} OFST size disagrees with its grid bounds")
        world.grid = min_x, min_y, columns
    return world


def _collect_cells(world: _World, data: memoryview, start: int, end: int, group_type: int) -> None:
    for pos, stop, kind in _members(data, start, end):
        if kind == b"GRUP":
            child_type = _U32.unpack_from(data, pos + 12)[0]
            if (group_type, child_type) in ((1, 4), (4, 5)):
                _collect_cells(world, data, pos + _HEADER, stop, child_type)
        elif kind == b"CELL" and group_type == 5:
            fid = _U32.unpack_from(data, pos + 12)[0]
            if fid in world.cells:
                raise WorldOffsetError(f"WRLD {world.form_id:08X} has duplicate CELL {fid:08X}")
            world.cells[fid] = pos


def _layout(data: memoryview) -> dict[int, _World]:
    worlds = {}
    children = []
    for start, end, kind in _members(data, 0, len(data)):
        if kind == b"WRLD":
            world = _world(data, start, end)
            if world is not None:
                if world.form_id in worlds:
                    raise WorldOffsetError(f"Duplicate indexed WRLD {world.form_id:08X}")
                worlds[world.form_id] = world
        elif kind == b"GRUP" and _U32.unpack_from(data, start + 12)[0] == 1:
            children.append((_U32.unpack_from(data, start + 8)[0], start + _HEADER, end))
    for fid, start, end in children:
        if fid in worlds:
            _collect_cells(worlds[fid], data, start, end, 1)
    return worlds


def _signature(data: memoryview) -> dict[int, tuple[int, dict[int, int]]]:
    return {fid: (len(w.body[w.table]), w.targets(data)) for fid, w in _layout(data).items()}


def _record_bytes(data: memoryview, world: _World, table: bytes, *, level: int = -1) -> bytes:
    body = bytearray(world.body)
    body[world.table] = table
    header = bytearray(data[world.start : world.start + _HEADER])
    if _U32.unpack_from(header, 8)[0] & _COMPRESSED:
        body = _U32.pack(len(body)) + zlib.compress(body, level=level)
    _U32.pack_into(header, 4, len(body))
    return b"".join((header, body))


def _replace_records(data: memoryview, replacements: Iterable[tuple[_World, bytes]], *, header: bytes = b"") -> bytes:
    parts = [header]
    pos = 0
    for world, record in replacements:
        parts.extend((data[pos : world.start], record))
        pos = world.end
    parts.append(data[pos:])
    return b"".join(parts)


def relocate_world_group(original: bytes, rendered: bytes) -> bytes:
    """Return one rendered top-level WRLD group, including its 24-byte header."""
    expected = _signature(memoryview(original))
    if not expected:
        return rendered
    data = memoryview(rendered)[_HEADER:]
    fixed_extent = set()
    while True:
        worlds = _layout(data)
        if worlds.keys() != expected.keys():
            raise WorldOffsetError("Indexed WRLD records changed during serialization")
        replacements = []
        resized = False
        for fid, world in worlds.items():
            size, targets = expected[fid]
            if len(world.body[world.table]) != size:
                raise WorldOffsetError(f"WRLD {fid:08X} OFST changed size during serialization")
            table = world.offsets(targets)
            if table == world.body[world.table]:
                continue
            record = _record_bytes(data, world, table, level=0 if fid in fixed_extent else -1)
            if len(record) != world.end - world.start:
                # The compressed table itself can move its CELLs. Reserve stored
                # DEFLATE blocks once; all subsequent values fit that exact extent.
                fixed_extent.add(fid)
                record = _record_bytes(data, world, table, level=0)
                resized = True
            replacements.append((world, record))
        if resized:
            data = memoryview(_replace_records(data, replacements))
            continue
        if not replacements and not fixed_extent:
            return rendered
        header = rendered[:4] + _U32.pack(len(data) + _HEADER) + rendered[8:_HEADER]
        return _replace_records(data, replacements, header=header)


def validate_world_indexes(source: bytes, staged_groups: Iterable[bytes]) -> None:
    """Compare sparse slot-to-FormID mappings decoded from source and staged bytes."""
    data = memoryview(source)
    originals = (
        data[start + _HEADER : end]
        for start, end, kind in _members(data, 0, len(data))
        if kind == b"GRUP" and data[start + 8 : start + 16] == b"WRLD\x00\x00\x00\x00"
    )
    for original, staged in zip_longest(originals, staged_groups):
        if original is None or staged is None:
            raise WorldOffsetError("Staged plugin has a different number of WRLD groups")
        if original == staged:
            continue
        expected = _signature(original)
        actual = _signature(memoryview(staged))
        for fid in expected.keys() | actual.keys():
            if expected.get(fid) != actual.get(fid):
                raise WorldOffsetError(f"WRLD {fid:08X} OFST grid slots no longer identify the source CELLs")
