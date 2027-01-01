# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Identify the active workbench without printing translation text or connection details."""

import json

from transbridge import sdk as tb

with tb.connect() as app:
    state = app.context.snapshot()
    print(json.dumps({key: state[key] for key in ("project", "variant", "source", "selected_count", "editable")}))
