# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Verify paired-text checks against a disposable main library populated with synthetic data only."""

from pathlib import Path
from tempfile import TemporaryDirectory

from transbridge.config.text_encoding import TextReadOptions
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.parser.text_reader import decode_game_text
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.translation_memory.library_matching import LibraryRecord

MOD = "Synthetic.esp"
SOURCE = TextReadOptions("cp932", "japanese")
TARGET = TextReadOptions("utf-8", "french")
ORIGINAL = "喫茶店".encode("cp932")
TRANSLATION = b"Caf\xc3\xa9"
PAIRS = {(MOD, key): (ORIGINAL, TRANSLATION) for key in ("correct", "misdecoded", "changed-source", "edited")}


def classify(record: LibraryRecord) -> str:
    pair = PAIRS.get((record.source_mod, record.source_key))
    if pair is None:
        return "missing pair"
    original, translation = pair
    if record.original != decode_game_text(original, SOURCE)[0]:
        return "source differs"
    if record.translation == decode_game_text(translation, TARGET)[0]:
        return "matches"
    if record.translation == decode_game_text(translation, SOURCE)[0]:
        return "possible encoding error"
    return "other translation difference"


def snapshot(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def main() -> None:
    # Construct the historical error directly, independently of the current import implementation.
    misdecoded = TRANSLATION.decode("cp932")
    cases = {
        "correct": ("喫茶店", "Café", "matches"),
        "misdecoded": ("喫茶店", misdecoded, "possible encoding error"),
        "unpaired": ("喫茶店", misdecoded, "missing pair"),
        "changed-source": ("古い店", misdecoded, "source differs"),
        "edited": ("喫茶店", "Bistro", "other translation difference"),
    }
    entries = [
        TranslationEntry(key, key, original, translation, stage=1, context="CELL:FULL")
        for key, (original, translation, _) in cases.items()
    ]
    with TemporaryDirectory(prefix="transbridge-synthetic-main-") as directory:
        folder = Path(directory)
        library = DictionaryLibrary(base_dir=folder, source_locale="ja", target_locale="fr")
        library.save(entries, MOD, main="Synthetic", create_main=True, activate_main=True)
        before = snapshot(folder)
        _, records, name = library.active_records()
        results = {record.source_key: classify(record) for record in records}
        if not before or snapshot(folder) != before:
            raise AssertionError("The temporary database files were missing or changed during inspection")
        if name != "Synthetic" or results != {key: expected for key, (_, _, expected) in cases.items()}:
            raise AssertionError(f"Unexpected synthetic library results: {name!r} {results!r}")
        for key, result in results.items():
            print(f"{key}: {result}")
    print("Temporary library files unchanged and cleaned up.")


if __name__ == "__main__":
    main()
