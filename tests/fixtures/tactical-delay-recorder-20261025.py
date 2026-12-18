"""Offline snapshot of the qualification hooks, without the live runner or its data.

Only function definitions are extracted from protected_handler_capture_r2.py
and qualify_tactical_complete_native_r2.py. The test injects the ALAS bindings.
"""


def public_value(value):
    if dataclasses.is_dataclass(value):
        return {f.name: public_value(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: public_value(child) for key, child in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        items = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
        return [public_value(child) for child in items]
    if value is None or isinstance(value, (bool, str, int, float)):
        return value
    raise TypeError('Unsupported public evidence value: ' + type(value).__name__)


def delay_evidence_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: delay_evidence_value(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [delay_evidence_value(child) for child in value]
    return encode(value)

def observe_native_delay(*args, **kwargs):
    row = None
    try:
        row = dict(args=delay_evidence_value(args), kwargs=delay_evidence_value(kwargs), returned=False)
        r['native_task_delay_calls'].append(row)
        save()
    except Exception as e:
        r['recording_errors'].append({'field': 'task_delay_before', 'error': repr(e)})
    value = original_delay(*args, **kwargs)
    try:
        if row is not None:
            row.update(returned=True, next_run=str(app.config.Scheduler_NextRun))
        save()
    except Exception as e:
        r['recording_errors'].append({'field': 'task_delay_after', 'error': repr(e)})
    return value
