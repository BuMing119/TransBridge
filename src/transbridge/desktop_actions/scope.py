# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Target descriptions shared by workbench actions."""

TARGET_PROPERTIES = {
    "scope": {"type": "string", "enum": ["source", "selection", "launch", "filtered"]},
    "refs": {
        "type": "array",
        "items": {"type": "string", "minLength": 1, "maxLength": 128},
        "minItems": 1,
        "uniqueItems": True,
    },
}
