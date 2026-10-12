"""Idempotent V3 teardown, including the legacy cleanup used by project relocation.

Install once on an InSAR workspace. This preserves an existing shutdown method;
if the baseline has no shutdown method, it retains the renderer/browser cleanup
that the V2 project relocation code performs in its fallback branch.
"""
from types import MethodType


def install_shutdown(workspace):
    """Add workspace.shutdown() without bypassing the V2 cleanup contract."""
    if getattr(workspace, "_v3_shutdown_installed", False):
        return
    previous = getattr(workspace, "shutdown", None)
    completed = set()

    def shutdown(current):
        if getattr(current, "_v3_shutdown_complete", False):
            return
        multi = getattr(current, "v3_multi", None)
        plates = getattr(current, "v3_plates", None)
        research = getattr(current, "v3_terrain_research", None)
        if ((multi is not None and getattr(multi, "task", None) is not None)
                or (plates is not None and getattr(plates, "worker", None) is not None)
                or (research is not None and research.busy())):
            raise RuntimeError("Wait for V3 processing and downloads before closing this project.")

        actions = []
        if multi is not None:
            actions.append(("V3 terrain", multi.shutdown))
        if research is not None:
            actions.append(("V3 Earthdata browser", research.shutdown))
        viewer = getattr(current, "viewer", None)
        # A queued preview timer must not call a renderer after it was finalized.
        for attr in ("animation", "date_dispatch"):
            timer = getattr(viewer, attr, None)
            if timer is not None:
                actions.append(("Legacy viewer " + attr, timer.stop))
        if callable(previous):
            actions.append(("Original workspace shutdown", previous))
        else:
            terrain = getattr(viewer, "terrain", None)
            legacy_research = getattr(current, "research", None)
            if terrain is not None:
                actions.append(("Legacy terrain", terrain.shutdown))
            if legacy_research is not None:
                actions.append(("Legacy ASF browser", legacy_research.shutdown))

        failures = []
        for name, action in actions:
            if name in completed:
                continue
            try:
                action()
                completed.add(name)
            except Exception as exc:
                failures.append(f"{name}: {exc}")
        if failures:
            # Keep trying the other renderers even if one browser failed, but do
            # not mark a partly closed workspace complete or discard the error.
            raise RuntimeError("Project cleanup did not finish: " + "; ".join(failures))
        current._v3_shutdown_complete = True

    workspace.shutdown = MethodType(shutdown, workspace)
    workspace._v3_shutdown_installed = True


def shutdown_workspace(workspace):
    """Call from close-project, application-close or relocation cleanup paths."""
    install_shutdown(workspace)
    workspace.shutdown()
