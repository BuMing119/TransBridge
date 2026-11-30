import json

from scripts.migrate_old_json import migrate_old_json_to_new_format
from tests.dialogue_order_support import dialogue_bytes


def test_migration_reads_native_index_when_an_adjacent_reply_is_blank(tmp_path):
    plugin = tmp_path / "Dialogue.esp"
    plugin.write_bytes(dialogue_bytes().replace(b"Second reply", b" " * len(b"Second reply")))
    previous = tmp_path / "old.json"
    previous.write_text(
        json.dumps([{"id": "None:00000011", "key": "reply", "original": "First reply", "translation": "Answer"}]),
        encoding="utf-8",
    )
    target = tmp_path / "new.json"
    migrate_old_json_to_new_format(previous, plugin, target)
    (row,) = json.loads(target.read_text(encoding="utf-8"))
    assert (row["id"], row["translation"]) == ("None:00000011|2", "Answer")
