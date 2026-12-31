"""Return incomplete passive OS grid observations to the original Camera.update."""

from contextlib import contextmanager
from functools import wraps

from ..oracle.opsi_map import OffscreenCellBoundsPending
from ..runtime import current_semantic_session
from .task_lifecycle import current_semantic_task


@contextmanager
def installed_opsi_camera(camera, session, detection_error, record=None):
    # Translate at the outer view boundary. Raising inside the view loader
    # would run the popup and outside-map recovery paths on an incomplete map.
    # The native Camera.update owns its timeout and every screenshot refresh.
    original = vars(camera).get('_update_view')
    if not callable(original) or not callable(getattr(camera, '_load_semantic_os_view', None)):
        yield
        return

    @wraps(original)
    def observe(owner, *args, **kwargs):
        task = current_semantic_task()
        if (session is None or current_semantic_session() is not session
                or getattr(owner.device, 'semantic_adapter', None) is not session
                or not (task or '').startswith('opsi_')
                or (record is not None and record.get('command') != task)):
            return original(owner, *args, **kwargs)
        adapter = session.open()
        oracle = adapter.oracle
        inputs = oracle.input_dispatch_count
        try:
            return original(owner, *args, **kwargs)
        except OffscreenCellBoundsPending as exc:
            # A gesture failure or changed owner is never a passive read.
            if (current_semantic_task() != task or current_semantic_session() is not session
                    or session.adapter is not adapter
                    or getattr(owner.device, 'semantic_adapter', None) is not session
                    or adapter.oracle is not oracle or oracle.input_dispatch_count != inputs
                    or adapter._operation_siren_map_swipe_intent is not None
                    or adapter._operation_siren_camera_geometry is not None):
                raise
            if record is not None:
                record.setdefault('opsi_camera_refreshes', []).append(
                    dict(generation=exc.generation, cells=list(exc.nodes)))
            raise detection_error(str(exc)) from exc

    camera._update_view = observe
    try:
        yield
    finally:
        if vars(camera).get('_update_view') is observe:
            camera._update_view = original
