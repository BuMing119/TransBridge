# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
Skyrim strings file reader.

Reads .strings / .dlstrings / .ilstrings files from the Skyrim game data
directory and provides a lookup table from string ID to text.

File format (all integers little-endian):
  [Count:    UInt32]  — number of entries in directory
  [DataSize: UInt32]  — byte size of string data section
  [StringID: UInt32, Offset: UInt32] × Count  — directory
  <string data>  — Count null-terminated strings (.strings)
                   or Count length-prefixed strings (.dlstrings/.ilstrings)

Numeric string IDs can overlap across the three file types. Typed lookups
retain that scope; the merged dictionary remains a legacy read facade.
"""

from .plugin_lookup import PluginStringsLookup
from .plugin_writer import PluginStringsWriter
from .strings_file import SkyrimStringsFile
from .strings_writer import SkyrimStringsWriter

__all__ = ["SkyrimStringsFile", "PluginStringsLookup", "SkyrimStringsWriter", "PluginStringsWriter"]
