# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Only business operations explicitly exposed to the desktop SDK."""

from functools import cache

from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.types import TaskError

from . import project

NAVIGATION_ACTIONS = project.NAVIGATION_ACTIONS


@cache
def handlers():
    from . import (
        dictionary,
        export,
        paratranz,
        reports,
        sources,
        term_sync,
        transfer,
        translation,
        translation_config,
    )

    return catalog.handlers_for(
        project, translation_config, translation, reports, sources, dictionary, export, paratranz, transfer, term_sync
    )


def describe():
    return catalog.describe(handlers=handlers())


def validate(name, params):
    catalog.validate(name, params, handlers=handlers())
    if "scope" in params and "refs" in params:
        raise TaskError("INVALID_ARGUMENT", "范围和词条引用不能同时指定。")


def execute(run, action, params):
    return catalog.execute(run, action, params, handlers=handlers())
