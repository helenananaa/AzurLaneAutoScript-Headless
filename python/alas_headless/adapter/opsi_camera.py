"""Return incomplete passive OS grid observations to the original Camera.update."""

from contextlib import contextmanager
from functools import wraps

from ..oracle.opsi_map import OffscreenCellBoundsPending
from ..oracle.errors import SemanticGateClosed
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

    # The native daemon compares this value only for change, to reset
    # its own stuck timer. Use a confirmed fleet cell instead of cropping
    # the walk badge. A mid-step or incomplete frame proves no progress.
    walk = vars(camera).get("get_walk_counter")
    last_cell, last_generation = 0, -1

    def movement(owner):
        nonlocal last_cell, last_generation
        task = current_semantic_task()
        if (session is None or current_semantic_session() is not session
                or getattr(owner.device, "semantic_adapter", None) is not session
                or not (task or "").startswith("opsi_")
                or (record is not None and record.get("command") != task)):
            return walk(owner)
        from module.map.map_base import location_ensure
        columns, rows = location_ensure(owner.zone.shape)
        oracle = session.open()._frame_or_live_observation_oracle()
        try:
            geometry = oracle.operation_siren_map_geometry(owner.zone.cn, rows=rows + 1, columns=columns + 1)
        except SemanticGateClosed:
            return last_cell
        cell = dict(geometry.fleet_cells).get(geometry.current_fleet)
        if cell and geometry.generation > last_generation:
            last_generation = geometry.generation
            last_cell = (owner.zone.cn, geometry.current_fleet, cell)
        return last_cell

    camera._update_view = observe
    if callable(walk):
        camera.get_walk_counter = movement
    try:
        yield
    finally:
        if vars(camera).get('_update_view') is observe:
            camera._update_view = original
        if vars(camera).get("get_walk_counter") is movement:
            camera.get_walk_counter = walk
