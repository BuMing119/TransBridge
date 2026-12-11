# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Interpret dialogue and actor subrecords using the source plugin's form-ID resolver."""

from __future__ import annotations

from collections.abc import Callable

from sse_plugin_interface.datatypes import RawString
from sse_plugin_interface.record import Record
from sse_plugin_interface.subrecord import TRDT, StringSubrecord

from .item import DialContext, InfoContext, NPCContext

EMOTION_MAP = {
    0: "Neutral",
    1: "Anger",
    2: "Disgust",
    3: "Fear",
    4: "Sad",
    5: "Happy",
    6: "Surprise",
    7: "Puzzled",
}


def _emotion_int_to_str(emotion_type: int | None) -> str | None:
    """Convert emotion type integer to readable string."""
    if emotion_type is None:
        return None
    return EMOTION_MAP.get(emotion_type, f"Unknown({emotion_type})")


# NPC Context extraction methods


def extract_npc_context(
    record: Record,
    resolve_form_id: Callable[[bytes], str],
) -> NPCContext:
    """
    Extracts NPC context (sex, race, class) from an NPC_ record.

    Args:
        record (Record): The NPC_ record to extract context from.

    Returns:
        NPCContext: The extracted NPC context with complete FormIDs.
    """
    npc_sex: str | None = None
    npc_race: str | None = None
    npc_class: str | None = None

    for subrecord in record.subrecords:
        # ACBS - Actor Base Configuration, contains sex in flags
        if subrecord.type == "ACBS" and len(subrecord.data) >= 4:
            # Flags are in the first 4 bytes (uint32)
            flags = int.from_bytes(subrecord.data[:4], byteorder="little")
            # Bit 0 = Female flag
            npc_sex = "Female" if (flags & 0x01) else "Male"

        # RNAM - Race reference (FormID)
        elif subrecord.type == "RNAM" and len(subrecord.data) >= 4:
            npc_race = resolve_form_id(subrecord.data)

        # CNAM - Class reference (FormID)
        elif subrecord.type == "CNAM" and len(subrecord.data) >= 4:
            npc_class = resolve_form_id(subrecord.data)

    return NPCContext(npc_sex=npc_sex, npc_race=npc_race, npc_class=npc_class)


def extract_info_context(
    record: Record,
    resolve_form_id: Callable[[bytes], str],
    dial_context: DialContext | None = None,
    parent_dial_id: str | None = None,
) -> InfoContext:
    """
    Extracts INFO dialogue context.

    Args:
        record (Record): The INFO record to extract context from.
        dial_context (DialContext, optional): Parent DIAL context.
        parent_dial_id (str, optional): Parent DIAL FormID (hex only, not complete).

    Returns:
        InfoContext: The extracted INFO context with complete FormIDs.
    """
    speaker_formid: str | None = None
    emotion_type: int | None = None
    response_note: str | None = None

    # Function indices for speaker detection
    # GetIsID = 72, GetInFaction = 71, GetIsRace = 68
    GETISID_FUNCTION = 72

    for subrecord in record.subrecords:
        # ANAM - Direct Speaker NPC FormID (fallback, not always present)
        if subrecord.type == "ANAM" and len(subrecord.data) >= 4:
            speaker_formid = resolve_form_id(subrecord.data)

        # CTDA - Condition data, may contain GetIsID with speaker NPC
        elif subrecord.type == "CTDA" and len(subrecord.data) >= 20:
            # CTDA structure (32 bytes):
            # [0-3]: Flags/Type
            # [4-7]: Comparison value (float or int)
            # [8-9]: Function index (UInt16)
            # [10-11]: Padding
            # [12-15]: Param1 (FormID for GetIsID)
            # [16-19]: Param2
            # [20-23]: Run On type
            # [24-27]: Reference (if Run On = Target)
            # [28-31]: Unknown

            function_index = int.from_bytes(subrecord.data[8:10], byteorder="little")

            # GetIsID function - param1 is NPC FormID
            if function_index == GETISID_FUNCTION and speaker_formid is None:
                param1_int = int.from_bytes(subrecord.data[12:16], byteorder="little")
                if param1_int != 0:
                    speaker_formid = resolve_form_id(subrecord.data[12:16])

        # TRDT - Response data containing emotion type
        elif isinstance(subrecord, TRDT):
            emotion_type = subrecord.emotion_type

        # NAM2 - Response note (if it's a StringSubrecord)
        elif subrecord.type == "NAM2" and isinstance(subrecord, StringSubrecord):
            if isinstance(subrecord.string, RawString):
                response_note = str(subrecord.string)

    return InfoContext(
        quest=dial_context.quest if dial_context else None,
        dialogue_topic=parent_dial_id,
        speaker=speaker_formid,
        emotion=_emotion_int_to_str(emotion_type),
        response_note=response_note,
    )


def extract_dial_context(
    record: Record, resolve_form_id: Callable[[bytes], str], dlbr_map: dict[str, tuple[str, str]] | None = None
) -> DialContext:
    """
    Extracts DIAL dialogue topic context.

    Args:
        record (Record): The DIAL record to extract context from.
        dlbr_map (dict, optional): Map of DIAL hex ID -> (Quest complete FormID, DLBR complete FormID).

    Returns:
        DialContext: The extracted DIAL context with complete FormIDs.
    """

    quest_formid: str | None = None

    # Check DLBR map for Quest ID first (most reliable for DIAL)
    if dlbr_map and record.formid in dlbr_map:
        quest_formid, dialogue_branch = dlbr_map[record.formid]
    else:
        dialogue_branch = None

    for subrecord in record.subrecords:
        # QNAM - Quest FormID reference (fallback if present)
        if subrecord.type == "QNAM" and len(subrecord.data) >= 4 and quest_formid is None:
            quest_formid = resolve_form_id(subrecord.data)

    return DialContext(
        quest=quest_formid,
        dialogue_branch=dialogue_branch,
    )
