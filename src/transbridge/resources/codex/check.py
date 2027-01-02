# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Identify the active workbench without printing translation text or connection details."""

import json

from transbridge import sdk as tb

with tb.connect() as app:
    state = app.context.snapshot()
    fields = ("project_id", "project", "variant_id", "variant", "source_id", "source", "selected_count", "editable")
    print(json.dumps({key: state.get(key) for key in fields}))
