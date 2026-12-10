"""Verify Skyrim world indexes against actual bytes from the publication pipeline."""

from io import BytesIO
import struct
import zlib

import pytest

from tests.integration.publish.test_bsa_localized_write import _strings
from tests.integration.publish.test_plugin_fidelity import _publish, _request
from tests.plugin_fixtures import _field, _record
from transbridge.application.contracts import OperationOutcome
from transbridge.application.io import SsePluginAdapter
from transbridge.application.io.publish import FormatRoundTripValidator, OsPublishFilesystem
from transbridge.parser.plugin.binary_io import PluginBinaryIO
from transbridge.parser.strings_file import PluginStringsLookup


def _group(label, kind, body):
    return struct.pack("<4sI4siHHI", b"GRUP", 24 + len(body), label, kind, 0, 0, 0) + body


def _binary_field(kind, data):
    if len(data) > 65535:
        return b"XXXX" + struct.pack("<HI4sH", 4, len(data), kind, 0) + data
    return kind + struct.pack("<H", len(data)) + data


def _compressed(kind, fid, body):
    data = struct.pack("<I", len(body)) + zlib.compress(body, level=0)
    record = bytearray(_record(kind, fid, data))
    struct.pack_into("<I", record, 8, 0x40000)
    return bytes(record)


def _world(fid, *, extended=False, compress=False, indexed=True, localized=False):
    columns = 16385 if extended else 3
    bounds = _binary_field(b"NAM0", struct.pack("<ff", -4096, 0)) + _binary_field(
        b"NAM9", struct.pack("<ff", (columns - 2) * 4096, 0)
    )

    def full(text, string_id):
        return _binary_field(b"FULL", struct.pack("<I", string_id)) if localized else _field(b"FULL", text)

    fields = _field(b"EDID", f"World{fid}") + full(f"Name{fid}", fid) + bounds
    make_record = _compressed if compress else _record
    table = bytearray(columns * 4)

    def wrld():
        return make_record(b"WRLD", fid, fields + (_binary_field(b"OFST", table) if indexed else b""))

    def cell(index, x):
        body = full(f"Cell{fid + index}", fid + index) + _binary_field(b"XCLC", struct.pack("<iiI", x, 0, 0))
        return _compressed(b"CELL", fid + index, body)

    first = cell(1, -1)
    second = cell(2, 1)
    # Stored compression gives the source WRLD a fixed extent when we fill its table.
    offset = len(wrld()) + 3 * 24
    struct.pack_into("<III", table, 0, offset, 0, offset + len(first))
    children = _group(struct.pack("<I", fid), 1, _group(bytes(4), 4, _group(bytes(4), 5, first + second)))
    return wrld() + children


def _plugin(*worlds):
    return _record(b"TES4", 0, b"") + _group(b"WRLD", 0, b"".join(worlds))


def _check_world(data, pos, fid, slots, compressed):
    # Independent byte checks. Follow every occupied slot from its WRLD header
    # and verify both CELL identities without invoking the production scanner.
    assert data[pos : pos + 4] == b"WRLD"
    size, flags, form_id = struct.unpack_from("<III", data, pos + 4)
    assert form_id == fid
    assert bool(flags & 0x40000) == compressed
    body = data[pos + 24 : pos + 24 + size]
    if compressed:
        body = zlib.decompress(body[4:])
    start = body.index(b"OFST") + 6
    if slots > 16383:
        assert body[start - 16 : start - 12] == b"XXXX"
    offsets = struct.unpack_from(f"<{slots}I", body, start)
    assert [i for i, value in enumerate(offsets) if value] == [0, 2]
    for slot, expected in ((0, fid + 1), (2, fid + 2)):
        target = pos + offsets[slot]
        assert data[target : target + 4] == b"CELL"
        assert struct.unpack_from("<I", data, target + 12)[0] == expected
    children = pos + 24 + size
    return children + struct.unpack_from("<I", data, children + 4)[0]


@pytest.mark.parametrize("extended,compress", [(False, False), (True, False), (False, True), (True, True)])
def test_publish_relocates_each_slot_and_preserves_other_worlds(tmp_path, extended, compress):
    source, target = tmp_path / "source.esp", tmp_path / "output.esp"
    original = _plugin(_world(2048, extended=extended, compress=compress), _world(3000), _world(4000, indexed=False))
    source.write_bytes(original)
    result = _publish(_request(source, target, {"Name2048": "变长的世界名称", "Cell2049": "A longer cell name"}))
    assert result.outcome is OperationOutcome.COMPLETED, result.message
    output = target.read_bytes()
    pos = _check_world(output, 48, 2048, 16385 if extended else 3, compress)
    pos = _check_world(output, pos, 3000, 3, False)
    assert b"OFST" not in output[pos:]
    assert source.read_bytes() == original
    plugin = PluginBinaryIO.from_stream(BytesIO(output), "output.esp")
    repeated = plugin.dump()
    assert repeated == plugin.dump()
    _check_world(repeated, 48, 2048, 16385 if extended else 3, compress)


@pytest.mark.parametrize("damage", ["mid_record", "swapped", "other_world", "size"])
def test_bad_source_index_prevents_publication(tmp_path, damage):
    source, target = tmp_path / "bad.esp", tmp_path / "output.esp"
    data = bytearray(_plugin(_world(2048), _world(3000)))
    start = data.index(b"OFST") + 6
    first, _, second = struct.unpack_from("<III", data, start)
    if damage == "mid_record":
        struct.pack_into("<I", data, start, first + 1)
    elif damage == "swapped":
        struct.pack_into("<III", data, start, second, 0, first)
    elif damage == "other_world":
        struct.pack_into("<I", data, start, first + len(_world(2048)))
    else:
        # A valid extra subrecord leaves OFST with a non-integer byte length.
        data[start - 2 : start] = struct.pack("<H", 6)
        data[start + 6 : start + 12] = b"DATA\x00\x00"
    source.write_bytes(data)
    result = _publish(_request(source, target, {"Name2048": "Changed"}))
    assert result.outcome is OperationOutcome.FAILED
    assert "00000800" in str(result) and "OFST" in str(result)
    assert not target.exists()
    assert source.read_bytes() == data


@pytest.mark.parametrize("damage", ["erase_slot", "drop_table", "wrong_offset"])
def test_independent_publication_validation_rejects_stale_or_missing_index(tmp_path, damage):
    source, target = tmp_path / "source.esp", tmp_path / "output.esp"
    source.write_bytes(_plugin(_world(2048)))
    req = _request(source, target, {"Name2048": "Translated world"})
    assert SsePluginAdapter().write(req).outcome is OperationOutcome.COMPLETED
    staged = bytearray(target.read_bytes())
    field = staged.index(b"OFST")
    if damage == "drop_table":
        staged[field : field + 4] = b"TEST"
    else:
        struct.pack_into("<I", staged, field + 6, 0 if damage == "erase_slot" else 7)
    target.write_bytes(staged)
    report = FormatRoundTripValidator(SsePluginAdapter(), OsPublishFilesystem()).validate(req, str(target))
    assert not report.valid
    assert report.code == "WORLD_INDEX_MISMATCH"


def test_external_strings_write_preserves_indexed_plugin_byte_for_byte(tmp_path):
    source, target = tmp_path / "source.esp", tmp_path / "localized.esp"
    original = bytearray(_plugin(_world(2048, localized=True)))
    struct.pack_into("<I", original, 8, 0x80)
    source.write_bytes(original)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "source_English.strings").write_bytes(
        _strings({2048: b"World name", 2049: b"West cell", 2050: b"East cell"}, "strings")
    )
    request = _request(source, target, {"World name": "世界名称"})
    assert len(request.entries) == 1
    result = SsePluginAdapter().write(request)
    assert result.outcome is OperationOutcome.COMPLETED, result.diagnostics
    assert target.read_bytes() == original
    assert PluginStringsLookup.from_plugin(target).get(2048) == "世界名称"


def test_invalid_inline_index_preserves_existing_companion_on_direct_write(tmp_path):
    source, target = tmp_path / "source.esp", tmp_path / "output.esp"
    original = bytearray(_plugin(_world(2048)))
    struct.pack_into("<I", original, original.index(b"OFST") + 6, 1)
    source.write_bytes(original)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "source_English.strings").write_bytes(_strings({10: b"Auxiliary source"}, "strings"))
    companion = strings / "output_English.strings"
    companion.write_bytes(b"existing companion")
    target.write_bytes(b"existing plugin")
    request = _request(source, target, {"Name2048": "Changed world"})
    result = SsePluginAdapter().write(request)
    assert result.outcome is OperationOutcome.FAILED
    assert "OFST" in str(result.diagnostics)
    assert target.read_bytes() == b"existing plugin"
    assert companion.read_bytes() == b"existing companion"
