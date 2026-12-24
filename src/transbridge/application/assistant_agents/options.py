# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Safe reasons for refusing optional agent settings at admission."""


class AgentOptionError(ValueError):
    """An unavailable service or template. Never include a path, secret or raw configuration."""
