"""Adapt the installed beacon task's resume point for a retained dossier list."""

from contextlib import contextmanager
from functools import wraps

from ..oracle.errors import SemanticGateClosed
from .task_lifecycle import current_semantic_task


@contextmanager
def installed_dossier_resume(beacon, session, reward_page):
    """Preserve ALAS' own reward queue and re-enter with its normal page graph."""
    original = vars(beacon).get('_begin_beacon')
    run = getattr(beacon, 'run', None)
    if (not callable(original) or not {'_meta_receive', '_begin_beacon', 'meta_page_visible'}
            <= set(getattr(getattr(run, '__code__', None), 'co_names', ()))):
        yield
        return

    @wraps(original)
    def begin(owner):
        if (session is None or getattr(owner.device, 'semantic_adapter', None) is not session
                or current_semantic_task() != 'opsi_ash_beacon'):
            return original(owner)
        adapter = session.open()
        if not adapter.meta_beacon_active():
            raise SemanticGateClosed('META beacon task was not started')
        reader = adapter._fresh_input_oracle()
        if reader.observation_target_present('meta/dossier/sync/back'):
            # A reward list belongs to WorldBossUI, but is not an attack
            # entrance. Preserve only the category, never a previous input.
            if not reader.meta_dossier_sync_page_visible():
                raise SemanticGateClosed('META dossier synchronization list is incomplete')
            if reader.meta_dossier_sync_reward_available():
                queued = owner._meta_receive
                if not isinstance(queued, list) or any(k not in ('beacon', 'dossier') for k in queued):
                    raise SemanticGateClosed('META reward queue changed')
                if 'dossier' not in queued:
                    owner._meta_receive = [*queued, 'dossier']
            # Use the same ensure as OpsiAshBeacon.run(). After normal combat
            # ALAS rechecks the notice in DossierReward.run() before claiming.
            owner.ui_ensure(reward_page)
        return original(owner)

    beacon._begin_beacon = begin
    try:
        yield
    finally:
        if vars(beacon).get('_begin_beacon') is begin:
            beacon._begin_beacon = original
