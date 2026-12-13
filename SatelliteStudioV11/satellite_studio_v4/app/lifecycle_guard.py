"""Keep queued V3 research-label callbacks safe after their Qt owner closes.

The original methods still run unchanged for every live QObject.  In
particular, this guard must not hide errors from active label updates.
"""
from functools import wraps

from shiboken6 import isValid


def apply():
    """Install once, before creating research or multi-geometry panels."""
    from satellite_studio_v4.analysis.research_hub import ResearchLabels

    for name in ('bind_language', 'refresh'):
        original = getattr(ResearchLabels, name)
        if getattr(original, '_v4_deleted_qobject_guard', False):
            continue

        def guard(method):
            @wraps(method)
            def guarded(self, *args, **kwargs):
                if not isValid(self):
                    return None
                return method(self, *args, **kwargs)

            guarded._v4_deleted_qobject_guard = True
            return guarded

        setattr(ResearchLabels, name, guard(original))
