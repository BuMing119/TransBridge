# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from transbridge.config.text_encoding import DEFAULT_TEXT_ENCODING, normalize_text_encoding
from transbridge.parser.localized_string_records import encode_chunk, render


class SkyrimStringsWriter:
    """
    Serialises a mapping of string_id -> text into the binary strings file format.

    The format is identical to what SkyrimStringsFile reads:
      [Count: UInt32][DataSize: UInt32]          ← 8-byte header
      [StringID: UInt32, Offset: UInt32] × Count ← directory
      <string data>                               ← null-terminated (.strings)
                                                    or length-prefixed (.dlstrings/.ilstrings)
    """

    @staticmethod
    def to_bytes(
        strings: dict[int, str], length_prefixed: bool, *, output_encoding: str = DEFAULT_TEXT_ENCODING
    ) -> bytes:
        """
        Serialise *strings* into a strings-file binary blob.

        Args:
            strings: Mapping of string_id -> text.
            length_prefixed: True for .dlstrings / .ilstrings, False for .strings.
            output_encoding: Codec used to encode every string payload.

        Returns:
            Raw bytes ready to be written to disk.
        """
        output_encoding = normalize_text_encoding(output_encoding)
        chunks = []
        for string_id, text in strings.items():
            try:
                chunks.append((string_id, encode_chunk(text, output_encoding, length_prefixed)))
            except ValueError as exc:
                raise ValueError(f"String ID {string_id}: {exc}") from exc
        return render(chunks)
