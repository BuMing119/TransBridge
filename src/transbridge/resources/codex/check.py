# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Check this grant without requesting translation text."""

from transbridge import sdk as tb

with tb.connect() as app:
    print(app.info)
