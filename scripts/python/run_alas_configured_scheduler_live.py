"""Run the original ALAS scheduler with copied or persistent semantic state."""

from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack, nullcontext
import copy
import dataclasses
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import traceback
import uuid

from run_alas_configured_task_live import parse_action_budgets, encode_receipt_value, storage_disassembly_evidence

ROOT = Path(__file__).resolve().parents[2]


def scheduler_receipt_payload(value):
    """Encode retained Guild diagnostics at publication, outside live reads."""
    published = dict(value)
    tasks = []
    for task in value.get('tasks', []):
        observation = task.get('guild_node_post_input_observation')
        if observation is not None:
            task = dict(task)
            task['guild_node_post_input_observation'] = encode_receipt_value(observation)
        tasks.append(task)
    published['tasks'] = tasks
    return published


def write_scheduler_receipt(path: Path, value) -> None:
    """Publish a complete receipt without truncating the currently readable one."""
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Reuse the existing live-trace Windows sharing-violation policy. Each
    # task owns one output; no build lock, run handshake or fsync is needed.
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 19:
                # Preserve both the last published receipt and the new full
                # temporary receipt for diagnosis instead of a partial JSON.
                raise
            time.sleep(.025)


def commission_start_ui_record(observed):
    """Retain relevant fields from a read ALAS already performed."""
    root = 'Overlay/UIMain/blur_panel/scrollItem/'
    return {
        'generation': observed.generation,
        'method_mask': observed.method_mask,
        'image_truncated': observed.image_truncated,
        'texts': [dict(path=t.path, text=t.text, truncated=t.truncated)
                  for t in observed.texts if t.active_in_hierarchy and t.active_and_enabled
                  and (root in t.path or '/UIOverlay/TipPanel' in t.path)],
        'images': [dict(path=i.path, sprite=i.sprite, color=i.color, truncated=i.truncated)
                   for i in observed.images if i.active_in_hierarchy and i.active_and_enabled
                   and root in i.path and any(part in i.path for part in
                       ('/iconState$', '/iconType$', '/btn/start', '/conditions/'))],
    }


def prepare_config(seed, campaign_run_limit, *, native=False):
    config = copy.deepcopy(seed)
    # HandleError owns native restart/recovery and must retain the seed policy.
    if native:
        from alas_headless.headless_settings import adapt_for_headless
        adapt_for_headless(config)
    else:
        config['Alas']['Error'].update(SaveError=False, OnePushConfig='')
    overrides = {}
    if campaign_run_limit is not None:
        # ALAS campaign variants expose the same native RunCount contract.
        # Hard has a separate daily quota and no StopCondition group.
        for task, panel in config.items():
            if not isinstance(panel, dict) or not panel.get('Scheduler', {}).get('Enable'):
                continue
            stop_condition = panel.get('StopCondition')
            if isinstance(stop_condition, dict) and 'RunCount' in stop_condition:
                previous = stop_condition['RunCount']
                if type(previous) is not int or previous < 0:
                    continue  # Preserve malformed input for its native contract.
                bounded = min(previous, campaign_run_limit) if previous else campaign_run_limit
                stop_condition['RunCount'] = bounded
                overrides[task] = {'original': previous, 'qualification': bounded}
    return config, overrides


def config_path(alas_root, name):
    if Path(name).name != name or name in ('.', '..') or '/' in name or '\\' in name:
        raise ValueError('config name must be a name within the ALAS config directory')
    return alas_root / 'config' / (name + '.json')


def prepare_run_config(alas_root, seed, campaign_run_limit, persistent_name=None, *, runtime=None, native=False):
    """Keep native timers and progress when resuming a named ALAS config."""
    name = persistent_name or '_codex_scheduler_' + uuid.uuid4().hex
    path = config_path(alas_root, name)
    resumed = bool(persistent_name and path.exists())
    if runtime is not None and not resumed:
        raise ValueError('managed scheduler needs its existing persistent config; check the bundle before recovery')
    source = json.loads(path.read_text(encoding='utf-8-sig')) if resumed else seed
    if runtime is not None:
        emulator = source['Alas']['Emulator']
        if emulator.get('Serial') != runtime.serial or emulator.get('PackageName') != runtime.package:
            raise ValueError('persistent ALAS device or package differs from the Project runtime')
    config, overrides = prepare_config(source, campaign_run_limit, native=native)
    if not resumed or config != source:
        write_scheduler_receipt(path, config)
    return name, path, config, overrides, resumed


@contextmanager
def scheduler_owner(alas_root, serial):
    """Two schedulers on one local ADB endpoint would interleave inputs."""
    match = re.fullmatch(r'(?:127\.0\.0\.1:|emulator-)(\d+)', serial)
    if sys.platform not in ('win32', 'linux') or not match:
        yield
        return
    # The standalone Core bridge loads this helper before the adapter import path.
    if sys.platform == "win32":
        import msvcrt
    else:
        import fcntl
    # OS ownership ends on process exit, including a crash. File existence
    # never decides whether a previous session is still alive.
    path = alas_root / ('.scheduler-' + match[1] + '.owner')
    with path.open('a+b') as owner:
        owner.seek(0)
        try:
            if sys.platform == "win32":
                msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(f'another scheduler already owns {serial} in this ALAS installation') from exc
        try:
            yield
        finally:
            owner.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(owner.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(owner.fileno(), fcntl.LOCK_UN)


def project_backend(path):
    from alas_headless.runtime_backends import backend_from_config, WslRedroidBackend
    from alas_headless.runtime_command import RuntimeCommandExecutor, RuntimeExecutionPolicy
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    backend = backend_from_config(config, RuntimeCommandExecutor(RuntimeExecutionPolicy(True, True)))
    if not isinstance(backend, WslRedroidBackend):
        from alas_headless.instances.device import backend_for
        backend = backend_for(config)
        if config.get('backend') != 'external-adb' or not backend.config.allow_game_restart:
            raise ValueError('managed launch requires a local Redroid or a compatible ADB runtime')
    manifest_path = path.parent / 'manifest.json'
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
        if manifest.get('schema') == 'alas-headless.task-profile/v2':
            backend.desktop_machine = dict(manifest['machine'], runtime=config)
        if (manifest.get('schema') in ('alas-headless.local-profile/v1', 'alas-headless.task-profile/v2')
                or config['backend'] == 'external-adb'):
            if manifest.get('create_project'):
                raise ValueError('initialize the new Redroid instance in WebUI before starting ALAS')
            backend.local_profile = manifest
    if config['backend'] == 'external-adb' and not hasattr(backend, 'local_profile'):
        raise ValueError('a local ADB profile needs the observer identity from manifest.json')
    return backend


@contextmanager
def managed_project(backend, record, *, disconnect_owned=False):
    """Own only the host we start. Native Restart/LoginHandler owns the client."""
    machine = getattr(backend, 'desktop_machine', None)
    with ExitStack() as cleanup:
        if isinstance(machine, dict) and machine["kind"] in ("avd", "kvm", "mumu"):
            from alas_headless.instances import emulators
            if not emulators.running(machine):
                if not backend.local_profile.get("auto_start", True):
                    raise ValueError('Android emulator is stopped and automatic startup is disabled')
                address = emulators.start(machine)
                if address != backend.serial:
                    raise ValueError('Android endpoint changed. Refresh the device in WebUI')
                record['started_emulator'] = True
                if backend.local_profile.get("auto_stop"):
                    cleanup.callback(emulators.stop, machine)
        existing = backend.existing_project() if hasattr(backend, "existing_project") else {}
        if (isinstance(machine, dict) and machine['kind'] == 'redroid'
                and not backend.local_profile.get('auto_start', True) and not existing['initially_running']):
            raise ValueError('Redroid is stopped and automatic startup is disabled')
        instance = backend.start(existing)
        try:
            record.update(instance)
            backend.wait_adb(instance, 90 if isinstance(machine, dict) else 45)
            record.update(backend.wait_android_ready(instance, 60))
            if isinstance(machine, dict):
                from alas_headless.instances.operations import check_target
                check_target(machine)
            if isinstance(getattr(backend, 'local_profile', None), dict):
                from alas_headless.instances.device import check_ready_for_launch
                check_ready_for_launch(backend, backend.local_profile)
            yield
        finally:
            try:
                if disconnect_owned and instance.get('owned') and record.get('boot_completed'):
                    # ADB's server is shared with CN. Release only this loopback
                    # transport, after session.close() has removed its forward.
                    if instance['serial'] != backend.serial or not re.fullmatch(r'127\.0\.0\.1:\d+', backend.serial):
                        raise RuntimeError('unverified managed ADB endpoint')
                    spec = backend._adb_server_spec('en-disconnect', ('disconnect', backend.serial),
                                                    timeout_seconds=10, mutating=True)
                    backend._require_success(backend.executor.run(spec), 'en-disconnect-failed')
                    record['transport_disconnected'] = True
            finally:
                backend.stop(instance)
            cleanup.close()
            record['cleanup_completed'] = True


def native_idle_navigation(native, command, config):
    # ALAS leaves the next scheduled task bound during an idle return to port.
    return (native and command == 'goto_main'
            and config.Optimization_WhenTaskQueueEmpty == 'goto_main')


def should_stop(returned, task_count, max_tasks, continue_after_failure=False):
    return ((max_tasks is not None and task_count >= max_tasks)
            or (returned is False and not continue_after_failure))


def run_native_loop(app, config_class=None):
    """Share the WebUI stop signal with native tasks, including rebuilt configs."""
    stop_event = getattr(app, 'stop_event', None)
    # Main checks config.task_switched() between sorties. Binding one instance
    # would miss config reloads and put a non-copyable Event in campaign copies.
    bind_tasks = stop_event is not None and hasattr(config_class, 'stop_event')
    if bind_tasks:
        previous = config_class.stop_event
        config_class.stop_event = stop_event
    try:
        app.loop()
    except SystemExit as exc:
        if exc.code not in (None, 0) or stop_event is None or not stop_event.is_set():
            raise
        return True
    finally:
        if bind_tasks:
            config_class.stop_event = previous
    # Native loop() normally breaks and returns after a running task yields.
    # Idle waits instead use SystemExit above. Neither changes ALAS decisions.
    return stop_event is not None and stop_event.is_set()


def managed_startup_poll(stop_event, get_task):
    """During a cold restart there can be no Unity frame until the operator signs in."""
    from alas_headless.instances.device import AGREEMENT, SDK
    from alas_headless.oracle.errors import ObserverTransportError
    recheck = 0.
    sdk_since = None

    def poll(bridge):
        nonlocal recheck, sdk_since
        task = get_task()
        if not task or task.get("command") != "restart":
            return
        if stop_event.is_set():
            task.setdefault("startup_interrupted", "stop")
            raise SystemExit(0)
        now = time.monotonic()
        if now < recheck:
            return
        recheck = now + 2
        try:
            component = bridge.foreground_component()
        except ObserverTransportError:
            sdk_since = None
            return
        if component == SDK:
            if sdk_since is None:
                sdk_since = now
            if now - sdk_since < 12:
                return
        else:
            sdk_since = None
            if component != AGREEMENT:
                return
        if bridge.pid is None or bridge.package_pid() != bridge.pid:
            raise ObserverTransportError("game PID changed during login")
        task["startup_interrupted"] = "agreement" if component == AGREEMENT else "login"
        print("请在实例管理中打开临时登录，完成官方协议或账号授权后重新启动 ALAS。", flush=True)
        stop_event.set()
        raise SystemExit(0)

    return poll


def watch_stop_file(path, stop_event, finished, stop_at=None, request_record=None):
    """Translate an operator request into ALAS' existing cooperative stop."""
    while not finished.is_set() and not stop_event.is_set():
        reason = None
        if path is not None and path.is_file():
            reason = 'stop-file'
        elif stop_at is not None and time.time() >= stop_at.timestamp():
            reason = 'deadline'
        if reason is not None:
            if request_record is not None:
                request_record.update(reason=reason, requested_at=time.time())
            stop_event.set()
            return
        finished.wait(0.5)


def parse_stop_at(value):
    """Require an explicit timezone for the operator's wall-clock deadline."""
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise argparse.ArgumentTypeError('stop-at requires an ISO timestamp') from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError('stop-at requires an explicit timezone')
    return parsed


def request_startup_restart(app, requested):
    """Explicit recovery uses native Restart selection and LoginHandler."""
    if requested:
        app.config.task_call('Restart')
        # Native loop normally skips its first scheduled Restart because it
        # assumes the client is ready. Explicit startup recovery needs it.
        app.is_first_task = False


def resume_startup_login(app, requested):
    """Let native LoginHandler resume an already-running updating client."""
    if requested:
        from module.handler.login import LoginHandler
        LoginHandler(app.config, device=app.device).handle_app_login()


def renew_native_task_grants(session, *, opsi_purchase=None, opsi_coordinates=None):
    """Start one bounded native task allowance without widening its grants.

    Continuous service authorizes recurring ordinary task runs. Qualification
    keeps its original run-wide allowance. This is called only between native
    scheduled runs, never from a retry or observation/input handler.
    """
    from alas_headless.adapter.ledger import ActionLedger
    previous = session.action_ledger
    profile, grants, digest = previous.profile, previous.initial_grants, previous.policy_sha256
    if opsi_purchase is not None:
        from alas_headless.adapter.capabilities import compatibility_profile
        from alas_headless.adapter.ledger import compatibility_policy_sha256
        if profile.profile_id != 'legacy-session' or opsi_purchase not in (0, 1):
            raise ValueError('managed OpSi limits require a legacy session and a single grant')
        grants = {**grants, 'shop.purchase': opsi_purchase}
        if opsi_coordinates is not None:
            if type(opsi_coordinates) is not int or opsi_coordinates not in (0, 1, 2):
                raise ValueError('invalid managed OpSi coordinate allowance')
            grants['operation_siren.coordinate_checkout'] = opsi_coordinates
        profile = compatibility_profile(profile.profile_id, grants, previous.recovery_policy)
        digest = compatibility_policy_sha256(profile.profile_id, grants, previous.recovery_policy)
    replacement = ActionLedger(profile=profile, inventory=previous.inventory,
        grants=grants, recovery_policy=previous.recovery_policy, policy_sha256=digest)
    report = replacement.require_preflight()
    adapter = session.open()
    previous.close()
    session.action_ledger = replacement
    session.capability_report = report
    adapter._action_ledger = replacement


def maybe_renew_native_task_grants(session, continuous, command, selected_command, *, allowance_dir=None):
    if not continuous or command != selected_command:
        return False
    purchase = None
    coordinates = None
    if allowance_dir is not None:
        day = datetime.now().date()
        purchase = session.opsi_limits.reserve_purchase(allowance_dir, command, day)
        if session.opsi_limits.abyssal_cycles or session.opsi_limits.obscure_cycles:
            coordinates = (session.opsi_limits.reserve_obscure(allowance_dir, command, day)
                           if command == 'opsi_obscure'
                           else session.opsi_limits.reserve_abyssal(allowance_dir, command, day))
        if session.opsi_limits.stronghold_cycles:
            session.opsi_stronghold_granted = session.opsi_limits.reserve_stronghold(allowance_dir, command, day)
        if session.opsi_limits.month_boss_cycles:
            session.opsi_month_boss_granted = session.opsi_limits.reserve_month_boss(allowance_dir, command, day)
    renew_native_task_grants(session, opsi_purchase=purchase, opsi_coordinates=coordinates)
    return True


def bind_opsi_limits(session, limits, current_record, *, en_exchange_dir=None):
    """Limit only managed daily service. Original ALAS selects and verifies the item."""
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    from alas_headless.adapter.task_lifecycle import current_semantic_task

    session.opsi_limits = limits
    session.opsi_current_record = current_record
    # Bounded verification and unselected tasks never acquire a new daily entry.
    session.opsi_stronghold_granted = False
    session.opsi_month_boss_granted = False
    read_ap = session.operation_siren_action_point_state

    def observed_ap(*args, **kwargs):
        # Reuse the immutable state that ALAS requested. An observation never
        # opens the resource panel or moves the task onto a newer frame.
        state = read_ap(*args, **kwargs)
        record = current_record()
        if record and record['command'] == current_semantic_task():
            rows = record.setdefault('opsi_action_points', [])
            if not rows or rows[-1]['generation'] != state.generation:
                rows.append({'generation': state.generation, 'current': state.current,
                             'boxes': list(state.item_counts[1:])})
        return state

    session.operation_siren_action_point_state = observed_ap

    if en_exchange_dir is not None:
        from alas_headless.adapter.en_opsi import exchange_grant

        def exchange_available():
            record = current_record()
            task = current_semantic_task()
            return bool(record and task == record['command'] and task in limits.daily_purchases
                        and all(a['verified'] for a in record.get('opsi_purchases', ()))
                        and not (en_exchange_dir / (task + '.pending.json')).exists())

        session.shop_purchase_allowed = exchange_available

    def guarded(call, store):
        def purchase(index, expected_name, expected_price, expected_currency='Voucher'):
            currency = 'SpecialExchangeTicket' if store else expected_currency
            task = current_semantic_task()
            record = current_record()
            if (not record or task != record['command'] or task not in ('opsi_shop', 'opsi_archive', 'opsi_voucher')
                    or (not exchange_available() if en_exchange_dir is not None else record.get('opsi_purchases'))
                    or store != (task == 'opsi_shop')
                    or not limits.accepts(task, expected_name, expected_price, currency,
                                          en=en_exchange_dir is not None)):
                raise AlasSemanticActionDeferred('OpSi item or quote outside daily purchase limits')
            attempt = {'item': expected_name, 'price': expected_price, 'currency': currency,
                       'index': index, 'verified': False}
            record.setdefault('opsi_purchases', []).append(attempt)
            args = (index, expected_name, expected_price)
            grant = (exchange_grant(session, en_exchange_dir, task, attempt)
                     if en_exchange_dir is not None else nullcontext())
            with grant:
                receipt = call(*args) if store else call(*args, expected_currency)
            attempt.update(verified=True, generation=receipt.generation,
                           capability=receipt.capability_id)
            return receipt
        return purchase

    session.purchase_operation_siren_shop_item_once = guarded(
        session.purchase_operation_siren_shop_item_once, True)
    session.purchase_operation_siren_voucher_item_once = guarded(
        session.purchase_operation_siren_voucher_item_once, False)


@contextmanager
def native_task(session, record, directory):
    """Scope accounting to the original scheduler call, including its native subflows."""
    from alas_headless.adapter.semantic.dorm_food_purchase import commission_food
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    from alas_headless.adapter.task_lifecycle import current_semantic_task

    command = record['command']
    ledger = session.action_ledger
    with ExitStack() as stack:
        record['action_units'] = stack.enter_context(ledger.native_task())
        if command == 'commission':
            stack.enter_context(commission_food(directory, record))
        if command.startswith('opsi_'):
            if hasattr(session, 'opsi_current_record'):
                stack.callback(setattr, session, 'opsi_current_record', session.opsi_current_record)
            else:
                stack.callback(delattr, session, 'opsi_current_record')
            session.opsi_current_record = lambda: record
        if command in ('opsi_shop', 'opsi_archive', 'opsi_voucher'):
            # A pending receipt prevents an uncertain exchange being submitted
            # again after a crash. ALAS owns the item, currency and quantity.
            store = command == 'opsi_shop'
            method = ('purchase_operation_siren_shop_item_once' if store
                      else 'purchase_operation_siren_voucher_item_once')
            original = getattr(session, method)
            pending = directory / (command + '.pending.json')

            def purchase(index, expected_name, expected_price, expected_currency='Voucher'):
                if (current_semantic_task() != command or not expected_name or expected_name == 'DefaultItem'
                        or type(expected_price) is not int or expected_price <= 0):
                    raise AlasSemanticActionDeferred('OpSi selection or quote is not proven')
                attempt = dict(item=expected_name, price=expected_price, index=index, verified=False,
                               currency='SpecialExchangeTicket' if store else expected_currency)
                directory.mkdir(exist_ok=True, parents=True)
                try:
                    with pending.open('x', encoding='utf-8') as handle:
                        json.dump(attempt, handle)
                except FileExistsError:
                    raise AlasSemanticActionDeferred('Unverified exchange: reconcile stock and balance') from None
                record.setdefault('opsi_purchases', []).append(attempt)
                args = (index, expected_name, expected_price)
                receipt = original(*args) if store else original(*args, expected_currency)
                attempt.update(generation=receipt.generation, capability=receipt.capability_id, verified=True)
                pending.unlink()
                return receipt

            if method in vars(session):
                stack.callback(setattr, session, method, original)
            else:
                stack.callback(delattr, session, method)
            setattr(session, method, purchase)
        yield


class _RecordedAction:
    def __init__(self, receipt, input_count, action_index):
        self.receipt = receipt
        self.input_count = input_count
        self.action_index = action_index


def record_action_receipt(current, receipt, seen):
    """Record returned authority once; cached acknowledgement is not new input."""
    if current is None or receipt is None or any(
            getattr(previous, 'receipt', previous) is receipt for previous in seen):
        return
    try:
        from alas_headless.semantic_oracle import ActionReceipt
        if not isinstance(receipt, ActionReceipt):
            raise TypeError('click returned no typed ActionReceipt')
        encoded = dataclasses.asdict(receipt)
    except Exception as error:
        # A diagnostic cannot change the outcome of an already accepted input.
        current.setdefault('action_recording_errors', []).append(str(error))
        return
    input_count = len(current['native_taps']) if 'native_taps' in current else None
    if input_count is not None and receipt.policy_sha256 and receipt.capability_id:
        # ActionLedger adds authorization metadata with dataclasses.replace.
        # That copy describes the same dispatch only if no native input was
        # added and every input field is unchanged. Two real inputs, including
        # two at the same generation/target, remain separate records.
        for previous in reversed(seen):
            if (not isinstance(previous, _RecordedAction)
                    or previous.input_count != input_count
                    or previous.receipt.policy_sha256 is not None
                    or previous.receipt.capability_id is not None):
                continue
            raw = current['actions'][previous.action_index]
            if all(raw.get(key) == value for key, value in encoded.items()
                   if key not in ('policy_sha256', 'capability_id')):
                current['actions'][previous.action_index] = encoded
                seen.append(_RecordedAction(receipt, input_count, previous.action_index))
                return
    seen.append(_RecordedAction(receipt, input_count, len(current['actions'])))
    current['actions'].append(encoded)


def recorded_retirement(call, receipt_reader, current_record):
    """Retain each native dock transaction without attributing cached history."""
    def invoke(*values, **options):
        before = None
        baseline_known = False
        try:
            before = receipt_reader()
            baseline_known = True
        except Exception as exc:
            record = current_record()
            if record is not None:
                record.setdefault('retirement_recording_errors', []).append(str(exc))
        try:
            return call(*values, **options)
        finally:
            record = current_record()
            if record is not None:
                try:
                    after = receipt_reader()
                    if baseline_known and after is not None and after is not before:
                        record.setdefault('retirement_receipts', []).append(encode_receipt_value(after))
                except Exception as exc:
                    record.setdefault('retirement_recording_errors', []).append(str(exc))
    return invoke


def record_session_retirements(session, current_record):
    """Observe each finished transaction, including native legacy batches."""
    reader = getattr(session, 'retirement_receipt', None)
    if not callable(reader):
        return
    for name in ('retire_ships_one_click', 'finish_old_retirement_confirmation'):
        port = getattr(session, name, None)
        if callable(port):
            setattr(session, name, recorded_retirement(port, reader, current_record))


def record_session_enhancements(session, current_record):
    """Capture each selection before the next dock visit resets its receipts."""
    choose = getattr(session, 'enhancement_choose', None)
    receipts = getattr(session, 'enhancement_receipts', None)
    if not callable(choose) or not callable(receipts):
        return

    def invoke(*values, **options):
        record = current_record()
        if record is None:
            return choose(*values, **options)
        try:
            offset = len(receipts())
        except Exception as exc:
            record.setdefault('enhancement_recording_errors', []).append(str(exc))
            return choose(*values, **options)
        try:
            return choose(*values, **options)
        finally:
            # One selection can skip several candidates before succeeding
            # or failing. Keep the receipts already issued in either case.
            try:
                for receipt in receipts()[offset:]:
                    record['enhancement_receipts'].append(encode_receipt_value(receipt))
            except Exception as exc:
                record.setdefault('enhancement_recording_errors', []).append(str(exc))

    session.enhancement_choose = invoke


def record_research_queue_selection(record, receipt, seen, session):
    """Link a queue confirmation to the checked card without another observer read."""
    if not record or record.get('command') != 'research':
        return
    try:
        if getattr(receipt, 'semantic_id', None) != 'research/queue/confirm':
            return
        # The oracle may have recorded the raw input before the session
        # attached its capability. Both receipts then share one action index.
        index = next((item.action_index for item in reversed(seen)
                      if isinstance(item, _RecordedAction) and item.receipt is receipt), None)
        if index is None or any(item['action_index'] == index
                                for item in record.get('research_queue_confirmations', ())):
            return
        context = session.adapter._research_context
        if (context is None or context.queue_confirm_receipt is not receipt
                or context.queue_add_receipt is None
                or context.queue_add_receipt.semantic_id != 'research/detail/queue'
                or context.queue_add_receipt.generation >= receipt.generation
                or type(context.selected_slot) is not int or not 1 <= context.selected_slot <= 5
                or type(context.selected_series) is not int or context.selected_series < 1
                or not isinstance(context.selected_code, str) or not context.selected_code.strip()):
            raise ValueError('research queue confirmation lacks a matching selected card')
        record.setdefault('research_queue_confirmations', []).append({
            'action_index': index, 'generation': receipt.generation,
            'queue_add_generation': context.queue_add_receipt.generation,
            'series': context.selected_series, 'code': context.selected_code,
            'slot': context.selected_slot,
        })
    except Exception as exc:
        # A recording failure must not turn a committed action into a retry.
        record.setdefault('research_queue_recording_errors', []).append(str(exc))


def recorded_click(call, current_record, seen, *, session=None):
    """Observe the session click boundary, including frame-bound operations."""
    def click(*values, **options):
        try:
            record = current_record()
            button = values[0] if values else None
            resource = button if isinstance(button, str) else getattr(button, 'name', None)
            if resource == 'LOGIN_CHECK' and record is not None and 'login_observations' in record:
                try:
                    ui = session.open()._frame_or_live_observation_oracle().read_ui_state()
                    names = [t.text.strip() for t in ui.texts if t.active_in_hierarchy
                             and t.active_and_enabled and not t.truncated and t.text.strip()
                             and t.path.endswith('LoginUI2(Clone)/adapt/current_server/server_name')]
                    record['login_observations'].append({'generation': ui.generation, 'servers': names})
                except Exception as exc:
                    record['login_recording_error'] = str(exc)
            receipt = call(*values, **options)
        except Exception as exc:
            # ALAS' error handler can take another screenshot before run()
            # returns. Retain this immutable frame before that diagnostic IO.
            # It may still precede a live fallback, so do not call it the exact
            # failed input frame or use it to authorize another action.
            record = current_record()
            if session is not None and record is not None:
                try:
                    button = values[0] if values else None
                    record['failed_click'] = {
                        'resource': button if isinstance(button, str) else getattr(button, 'name', None),
                        'error_type': type(exc).__name__,
                        'error': str(exc),
                        'retained_screenshot_before_error_handler': presence_failure_frame(session),
                    }
                except Exception as diagnostic_error:
                    record['failed_click_recording_error'] = str(diagnostic_error)
            raise
        record = current_record()
        record_action_receipt(record, receipt, seen)
        record_research_queue_selection(record, receipt, seen, session)
        return receipt
    return click


def presence_screenshot_record(frame, *, scope):
    """Encode a retained immutable frame only when a diagnostic needs it."""
    if frame is None:
        return None
    return {'scope': scope, 'frame': encode_receipt_value(frame)}


def presence_failure_frame(session):
    """Copy the retained screenshot for diagnostics without acquiring state.

    This historical frame is not proof of current input readiness, or proof
    that a live fallback used it. Keep it separate from later diagnostic reads.
    """
    clock = getattr(session, '_frame_clock', None)
    frame = getattr(clock, '_current', None)
    return presence_screenshot_record(frame,
        scope='last immutable ALAS screenshot at failure; diagnostic only')


def map_swipe_attempts(oracle, offset=0):
    """Copy already recorded inputs, including failed postconditions, without IO."""
    return encode_receipt_value(getattr(oracle, '_operation_siren_map_swipe_attempts', [])[offset:])


def presence_failure_owners(session):
    """Record only scalar owner metadata, before diagnostic frame reads."""
    adapter = getattr(session, 'adapter', None)
    if adapter is None:
        return None
    contexts = {}
    for name in ('_campaign_context', '_mission_context', '_commission_context',
                 '_dorm_context', '_research_context', '_build_context'):
        context = getattr(adapter, name, None)
        contexts[name] = None if context is None else {
            'type': type(context).__name__,
            'flow_kind': getattr(context, 'flow_kind', None),
        }
    return {
        'recorded_monotonic': time.monotonic(),
        'contexts': contexts,
        'flags': {name: getattr(adapter, name, None) for name in (
            '_operation_siren_combat_active', '_meta_beacon_active', '_meta_assist_active')},
        'login_active': getattr(getattr(adapter, '_login_flow', None), 'active', None),
        'deadlines': {name: getattr(adapter, name, None) for name in (
            '_main_guild_entry_until', '_guild_return_transition_until',
            '_commission_return_transition_until', '_main_dock_transition_until')},
    }


def request_startup_task(app, task):
    """Let native selection recover one owner, then restore normal priority."""
    if not task:
        return
    startup_priority = app.config.SCHEDULER_PRIORITY
    if not app.config.task_call(task, force_call=False):
        raise ValueError('startup recovery task is disabled')
    app.config.override(SCHEDULER_PRIORITY=task + ' > ' + startup_priority)
    native_run = app.run

    def resume_run(command, *values, **options):
        app.config.override(SCHEDULER_PRIORITY=startup_priority)
        app.run = native_run
        return native_run(command, *values, **options)

    app.run = resume_run


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--alas-root', required=True, type=Path)
    parser.add_argument('--seed-config', required=True)
    parser.add_argument('--driver-revision', required=True)
    duration = parser.add_mutually_exclusive_group(required=True)
    duration.add_argument('--max-tasks', type=int)
    duration.add_argument('--continuous', action='store_true',
        help='Keep ALAS.loop running; explicit budgets apply to each native scheduled task run')
    parser.add_argument('--campaign-run-limit', type=int)
    parser.add_argument('--persistent-config',
                        help='Named config initialized once from the seed; retained for native resume')
    parser.add_argument('--runtime-config', type=Path,
                        help='Start/attach the retained WSL Project and clean up only our own start')
    parser.add_argument('--en-restart-profile', type=Path,
                        help='Bind the isolated translated EN profile')
    parser.add_argument('--verify-en-dock', action='store_true',
                        help='Exercise the original ALAS dock and home navigation after EN login')
    parser.add_argument('--verify-en-storage', action='store_true',
                        help='Read the equipment capacity from the EN storage page after login')
    parser.add_argument('--verify-en-restart', action='store_true',
                        help='Request a second native Restart from the verified EN home page')
    parser.add_argument('--continue-after-failure', action='store_true',
                        help='Let ALAS apply its native failure delay and select the next task')
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument('--restart-before-loop', action='store_true',
                        help='Request native Restart/login before resuming scheduled tasks')
    recovery.add_argument('--login-before-loop', action='store_true',
                         help='Resume native login on the running client before scheduled tasks')
    recovery.add_argument('--resume-task',
                         help='Prioritize one enabled native popup owner for startup recovery only')
    parser.add_argument('--native-task-settings', action='store_true',
                        help='Use native ALAS task settings without qualification budgets')
    parser.add_argument('--budget', action='append', default=[])
    parser.add_argument('--opsi-limits', help='Managed native OpSi task limits as JSON')
    parser.add_argument('--cn-login-server', help='Require this exact server before entering the managed CN client')
    parser.add_argument('--dock-equipment-policy', choices=('preserve', 'disassemble'),
                        help='Override equipment handling after enhancement or retirement')
    parser.add_argument('--stop-file', type=Path,
                        help='Request native cooperative stop when this file exists; never deletes the file')
    parser.add_argument('--stop-at', type=parse_stop_at,
                        help='Request native cooperative stop at this timezone-qualified ISO timestamp')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    args.continue_after_failure = args.continuous or args.continue_after_failure
    if (args.runtime_config and args.continuous and not args.budget
            and args.opsi_limits is None and args.campaign_run_limit is None):
        args.native_task_settings = True
    # Retirement._retirement_confirm and Enhancement._enhance_confirm
    # both confirm the equipment dialog as part of the ship transaction.
    if args.dock_equipment_policy is None:
        args.dock_equipment_policy = 'disassemble' if args.native_task_settings else 'preserve'
    if ((args.max_tasks is not None and args.max_tasks < 1)
            or (args.campaign_run_limit is not None and args.campaign_run_limit < 1)):
        parser.error('task and optional campaign limits must be positive')
    return parser, args


def main():
    with ExitStack() as owner:
        return run_scheduler(owner)


def run_scheduler(owner):
    parser, args = parse_args()
    # A late invocation must not launch startup login before the watcher runs.
    if args.stop_at is not None and args.stop_at.timestamp() <= time.time():
        parser.error('stop-at has already elapsed')
    sys.path.insert(0, str(ROOT / 'python'))
    try:
        budgets = parse_action_budgets(args.budget)
    except ValueError as exc:
        parser.error(str(exc))
    alas_root, output = args.alas_root.resolve(), args.output.resolve()
    stop_file = args.stop_file.resolve() if args.stop_file is not None else None
    if stop_file is not None and (stop_file.exists() or stop_file == output):
        parser.error('stop-file must be a fresh path separate from the receipt')
    if output.exists():
        parser.error(f'output already exists: {output}')
    runtime_path = args.runtime_config.resolve() if args.runtime_config else None
    en_profile = None
    if (args.verify_en_restart or args.verify_en_dock or args.verify_en_storage) and not args.en_restart_profile:
        parser.error('restart verification needs the EN profile')
    if args.en_restart_profile:
        if not runtime_path or (not args.native_task_settings and args.dock_equipment_policy != 'preserve'):
            parser.error('EN requires managed launch and preserved equipment')
        # No automatic retry after an unverified login or an unexpected screen.
        if not args.native_task_settings:
            args.continue_after_failure = False
    if runtime_path and not (args.persistent_config and args.restart_before_loop and stop_file):
        parser.error('managed launch requires --persistent-config, --restart-before-loop and --stop-file')
    try:
        runtime = project_backend(runtime_path) if runtime_path else None
        persistent = config_path(alas_root, args.persistent_config) if args.persistent_config else None
        if runtime and not persistent.is_file():
            parser.error(f'missing managed configuration: {persistent}; refusing to reset timers from seed')
        source_path = (persistent if persistent and persistent.is_file()
                       else config_path(alas_root, args.seed_config))
        source_raw = source_path.read_bytes()
        source = json.loads(source_raw)
        if args.en_restart_profile:
            from alas_headless.adapter.en_restart import EnRestart
            profile = json.loads(args.en_restart_profile.read_text(encoding='utf-8-sig'))
            desktop = getattr(runtime, 'local_profile', {})
            shared = (args.native_task_settings and desktop.get('schema') == 'alas-headless.task-profile/v2'
                      and Path(desktop['alas_root']).resolve() == alas_root
                      and desktop['scheduler_config'] == args.persistent_config)
            if ((not shared and alas_root != runtime_path.parent / 'alas')
                    or args.persistent_config != profile['config']
                    or args.en_restart_profile.resolve().parent != runtime_path.parent):
                parser.error('EN Restart requires its own colocated ALAS runtime and config')
            en_profile = EnRestart.from_config(profile, runtime, source, args.driver_revision, budgets,
                                               native_schedule=args.native_task_settings)
            if args.verify_en_restart and (args.max_tasks != 2 or en_profile.daily_tasks
                                           or args.verify_en_dock or args.verify_en_storage):
                parser.error('double Restart requires the isolated login profile')
            if not args.verify_en_restart and args.max_tasks and args.max_tasks > 1 + len(en_profile.daily_tasks):
                parser.error('bounded EN run exceeds the selected task count')
            en_profile.verify_dock = args.verify_en_dock
            en_profile.verify_storage = args.verify_en_storage
            if en_profile.capacity_recovery and (args.verify_en_storage or args.verify_en_dock):
                parser.error('EN inventory diagnostics must run without capacity grants')
            if not shared and runtime.existing_project()['initially_running']:
                parser.error('EN instance already in use')
            owner.enter_context(en_profile.bind())
        elif runtime and runtime.package == 'com.YoStarEN.AzurLane':
            parser.error('translated EN runtime requires its reviewed Restart profile')
        if args.cn_login_server is not None:
            if (en_profile or not runtime or runtime.package != 'com.bilibili.azurlane'
                    or source['Alas']['Emulator']['PackageName'] != runtime.package):
                parser.error('CN login server requires a matching managed CN client')
            from alas_headless.adapter.flows.login import require_cn_login_server
            owner.enter_context(require_cn_login_server(args.cn_login_server))
        opsi_limits = None
        if args.native_task_settings:
            if not runtime or not args.continuous or args.campaign_run_limit is not None:
                parser.error('native task settings require a managed ALAS schedule')
            if args.budget or args.opsi_limits is not None:
                parser.error('qualification options cannot be mixed with native task settings')
        elif args.opsi_limits is not None:
            if not runtime:
                raise ValueError('daily OpSi limits require a managed persistent config')
            from alas_headless.opsi_daily_limits import OpsiDailyLimits
            opsi_limits = OpsiDailyLimits.parse(args.opsi_limits)
            opsi_limits.validate_native(alas_root, source, budgets)
        if en_profile and not args.native_task_settings:
            from alas_headless.adapter.en_opsi import validate_limits
            validate_limits(en_profile.daily_tasks, opsi_limits)
        from alas_headless.config_sync import endpoint_lock
        owner.enter_context(endpoint_lock(source['Alas']['Emulator']['Serial']))
        owner.enter_context(scheduler_owner(alas_root, source['Alas']['Emulator']['Serial']))
        name, temporary, config, overrides, resumed = prepare_run_config(
            alas_root, source, args.campaign_run_limit, args.persistent_config, runtime=runtime,
            native=args.native_task_settings)
    except ValueError as exc:
        parser.error(str(exc))
    if runtime:
        # Never inherit qualification settings from the shell.
        from alas_headless.adapter.legacy_environment import LEGACY_BOOLEAN_GRANTS, LEGACY_BUDGET_GRANTS
        for key in (*LEGACY_BUDGET_GRANTS, *LEGACY_BOOLEAN_GRANTS):
            os.environ.pop(key, None)
        if args.native_task_settings:
            os.environ.pop('ALAS_SEMANTIC_DORM_FOOD_PURCHASE_AUTHORIZATION', None)
        os.environ['ALAS_SEMANTIC_ADB_SERVER_PORT'] = str(runtime.adb_server_port)
        os.environ['ANDROID_ADB_SERVER_PORT'] = str(runtime.adb_server_port)
    os.environ.update(ALAS_SEMANTIC_MODE='1', ALAS_SEMANTIC_DRIVER_REVISION=args.driver_revision,
                      ALAS_SEMANTIC_ADB=runtime.adb if runtime else 'adb',
                      ALAS_SEMANTIC_DOCK_EQUIPMENT_POLICY=args.dock_equipment_policy, **budgets)
    sys.path[:0] = [str(ROOT / 'python'), str(alas_root)]
    os.chdir(alas_root)
    result = {'schema': 'alas-headless.original-scheduler-live/v1',
              'scope': 'original ALAS.loop selection, execution and scheduling',
              'seed_config': args.seed_config,
              'seed_sha256': None if resumed else hashlib.sha256(source_raw).hexdigest(),
              'source_config': source_path.stem, 'source_sha256': hashlib.sha256(source_raw).hexdigest(),
              'serial': config['Alas']['Emulator']['Serial'], 'budgets': args.budget,
              'campaign_run_overrides': overrides, 'max_tasks': args.max_tasks,
              'continuous': args.continuous,
              'opsi_limits': dataclasses.asdict(opsi_limits) if opsi_limits else None,
              'dock_equipment_policy': args.dock_equipment_policy,
              'stop_file': str(stop_file) if stop_file is not None else None,
              'stop_at': args.stop_at.isoformat() if args.stop_at is not None else None,
              'cooperative_stop_request': {},
              'startup_restart_requested': args.restart_before_loop,
              'startup_login_requested': args.login_before_loop,
              'startup_resume_task': args.resume_task,
              'native_task_settings': args.native_task_settings,
              'action_grant_scope': ('native' if args.native_task_settings else
                                     'native_scheduled_task' if args.continuous else 'run'),
              'run_config': name, 'persistent_config': bool(args.persistent_config),
              'resumed_config': resumed, 'continue_after_failure': args.continue_after_failure,
              'tasks': [], 'terminal': False, 'passed': False}
    started = time.monotonic()
    session = None
    stop_watcher_finished = threading.Event()
    stop_watcher = None
    host = ExitStack()

    def save():
        write_scheduler_receipt(output, scheduler_receipt_payload(result))

    try:
        if runtime:
            result['project'] = {}
            if en_profile:
                result['en_events'] = en_profile.events
            save()
            from alas_headless.config_sync import PROTOCOL
            write_scheduler_receipt(runtime_path.parent / 'operator-current.json', {
                'pid': os.getpid(), 'output': str(output), 'stop_file': str(stop_file),
                'run_config': name, 'serial': runtime.serial,
                'config_sync': PROTOCOL if args.native_task_settings else None,
            })
            host.enter_context(managed_project(runtime, result['project'], disconnect_owned=en_profile is not None))
            if en_profile and not shared and not result['project']['owned']:
                raise RuntimeError('EN ownership changed during startup')
            save()
        if en_profile:
            from module.config import server
            server.set_server(runtime.package)
        from alas import AzurLaneAutoScript
        from alas import inflection
        from module.config.config import AzurLaneConfig
        isolation = None
        if args.native_task_settings:
            from alas_headless.config_sync import sync_native_config
            from alas_headless.task_isolation import FailureIsolation
            from module.logger import logger
            isolation = FailureIsolation(runtime_path, temporary, logger)
            owner.enter_context(sync_native_config(AzurLaneConfig, name, temporary,
                                                   suspended=isolation.suspended))
        if en_profile and not args.native_task_settings:
            from alas_headless.adapter.en_restart import restart_only_config
            owner.enter_context(restart_only_config(AzurLaneConfig, en_profile.daily_tasks))
        app = AzurLaneAutoScript(name)
        app.stop_event = threading.Event()
        if stop_file is not None or args.stop_at is not None:
            stop_watcher = threading.Thread(
                target=watch_stop_file,
                args=(stop_file, app.stop_event, stop_watcher_finished,
                      args.stop_at, result['cooperative_stop_request']),
                name='alas-operator-stop', daemon=True,
            )
            stop_watcher.start()
        original_run = app.run
        current = None
        oracle = None
        last_observed_state = None
        instrumented = []
        instrumented_sessions = []
        action_receipts_seen = []
        monitor = None
        if runtime and args.native_task_settings:
            from alas_headless.game_monitor import GameMonitor
            monitor = GameMonitor(output, name)

        if args.native_task_settings:
            # Upstream normally serializes its screenshot deque on error.
            # Preserve the user's switch while substituting a text-only report.
            from alas_headless.headless_settings import save_error_summary

            def save_headless_error():
                try:
                    if app.config.Error_SaveError:
                        save_error_summary(alas_root, name, session, (current or {}).get('command', ''))
                except (OSError, ValueError, AttributeError):
                    result['diagnostic_write_failed'] = True

            app.save_error_log = save_headless_error

        def bind_runtime(*, before_cold_start=False):
            nonlocal session, oracle
            session = app.device.semantic_adapter
            if runtime and args.native_task_settings and (factory := getattr(session, "_runtime_handle_factory", None)):
                factory.startup_poll = managed_startup_poll(app.stop_event, lambda: current)
            if not any(existing is session for existing in instrumented_sessions):
                if opsi_limits:
                    bind_opsi_limits(session, opsi_limits, lambda: current,
                                     en_exchange_dir=(runtime_path.parent / 'en-exchanges'
                                                      if en_profile else None))
                instrumented_sessions.append(session)
                if monitor is not None:
                    monitor.bind(session)
                session.click = recorded_click(session.click, lambda: current, action_receipts_seen, session=session)
                record_session_retirements(session, lambda: current)
                record_session_enhancements(session, lambda: current)
                port_repair = getattr(session, 'click_operation_siren_port_repair', None)
                if callable(port_repair):
                    session.click_operation_siren_port_repair = recorded_click(
                        port_repair, lambda: current, action_receipts_seen, session=session)
                original_appear = session.appear
                def appear(button):
                    # LoginHandler can keep polling a modal without reaching
                    # ALAS' next task boundary. Honour a managed EN stop here.
                    if (en_profile and current and current['command'] == 'restart'
                            and app.stop_event.is_set()):
                        raise SystemExit(0)
                    # Holding this immutable object has no device-read or encoding
                    # cost. The session may refresh internally before it raises;
                    # preserve both points only on that failure path.
                    entry_frame = getattr(getattr(session, '_frame_clock', None), '_current', None)
                    try:
                        return original_appear(button)
                    except Exception as error:
                        if current is not None:
                            current['failed_presence'] = {
                                'name': getattr(button, 'name', str(button)),
                                'error_type': type(error).__name__,
                                'error_message': str(error),
                            }
                            try:
                                current['failed_presence']['retained_screenshot_at_session_entry'] = presence_screenshot_record(
                                    entry_frame, scope='frame at session.appear entry; may precede internal refresh; diagnostic only')
                            except Exception as exc:
                                current['failed_presence']['entry_screenshot_recording_error'] = str(exc)
                            try:
                                current['failed_presence']['retained_screenshot_before_diagnostic_reads'] = presence_failure_frame(session)
                            except Exception as exc:
                                current['failed_presence']['screenshot_recording_error'] = str(exc)
                            try:
                                current['failed_presence']['owners_before_diagnostic_reads'] = presence_failure_owners(session)
                            except Exception as exc:
                                current['failed_presence']['owner_recording_error'] = str(exc)
                            try:
                                frame_oracle = session.open()._frame_or_live_observation_oracle()
                                current['failed_presence']['state'] = encode_receipt_value(frame_oracle.read_state())
                                current['failed_presence']['ui'] = encode_receipt_value(frame_oracle.read_ui_state())
                            except Exception as exc:
                                current['failed_presence_record_error'] = str(exc)
                        raise
                session.appear = appear
                original_combat_presence = session.combat_is_executing

                def combat_presence():
                    entry_frame = getattr(getattr(session, '_frame_clock', None), '_current', None)
                    try:
                        return original_combat_presence()
                    except Exception as error:
                        if current is not None:
                            current['failed_combat_observation'] = {
                                'method': 'combat_is_executing',
                                'error_type': type(error).__name__,
                                'error_message': str(error),
                            }
                            try:
                                current['failed_combat_observation']['retained_screenshot_at_session_entry'] = presence_screenshot_record(
                                    entry_frame, scope='immutable combat probe entry before native error recovery; diagnostic only')
                            except Exception as exc:
                                current['failed_combat_observation']['recording_error'] = str(exc)
                        raise

                session.combat_is_executing = combat_presence
            if before_cold_start:
                # Restart owns the first game launch. The session click hook
                # is usable now, but there is no process or oracle to inspect.
                return
            oracle = session.open().oracle
            if any(existing is oracle for existing in instrumented):
                return
            instrumented.append(oracle)
            original_state, original_tap, original_click = oracle.read_state, oracle._tap, oracle.click
            original_ui = oracle.read_ui_state
            input_semantic_target = None
            guild_node_probe = False
            last_guild_ui = None
            commission_probe_owner = None

            def record_guild_node_observation(kind, observed):
                if guild_node_probe and current is not None and current['command'] == 'guild':
                    try:
                        current.setdefault('guild_node_post_input_observation', {
                            'scope': 'Existing native post-node reads; no additional observer request'
                        # The transport gives each read its own snapshot. Keep
                        # its reference here; recursive encoding between state
                        # and UI reads can itself break their coherence window.
                        })[kind] = observed
                    except Exception as exc:
                        current['guild_node_post_input_recording_error'] = str(exc)

            def state(*values, **options):
                nonlocal last_observed_state
                observed = original_state(*values, **options)
                last_observed_state = observed
                record_guild_node_observation('state', observed)
                return observed

            def ui(*values, **options):
                nonlocal last_guild_ui
                observed = original_ui(*values, **options)
                last_guild_ui = observed
                record_guild_node_observation('ui', observed)
                if current is not None and commission_probe_owner is current:
                    try:
                        recorded = commission_start_ui_record(observed)
                        probe = current['commission_start_observation']
                        probe.setdefault('first_post_input_ui', recorded)
                        probe['latest_post_input_ui'] = recorded
                        tips = probe.setdefault('observed_tips', [])
                        for text in recorded['texts']:
                            if '/UIOverlay/TipPanel' in text['path'] and text['text'] not in tips:
                                tips.append(text['text'])
                    except Exception as exc:
                        current['commission_start_recording_error'] = str(exc)
                return observed

            def tap(*values, **options):
                nonlocal guild_node_probe, commission_probe_owner
                # Preserve the already-read input frame for the observed
                # Commission reward-page drift. Encoding happens after input;
                # this diagnostic adds no observer read or admission gate.
                reward_frame = (last_observed_state
                                if current is not None
                                and current['command'] == 'commission'
                                and input_semantic_target in (
                                    'reward/commission/finish',
                                    'reward/ship-exp/close',
                                    'reward/award-info/close',
                                    'reward/award-info1/close') else None)
                guild_frame = (last_observed_state
                               if current is not None and current['command'] == 'guild'
                               and last_observed_state is not None
                               and any('/GuildEventPage(Clone)/missionlist/path/' in b.path
                                       and b.point is not None
                                       and b.bounds is not None
                                       and [int(round((b.bounds.left + b.bounds.right) / 2)),
                                            int(round((b.bounds.top + b.bounds.bottom) / 2))] == list(values)
                                       for b in last_observed_state.buttons) else None)
                value = original_tap(*values, **options)
                guild_node_probe = guild_frame is not None
                if current is not None and current['command'] == 'commission' and last_observed_state is not None:
                    starts = [b for b in last_observed_state.buttons
                              if b.path.endswith('Overlay/UIMain/blur_panel/scrollItem/maskDetail/detailPanel/btn')
                              and b.point is not None
                              and [int(round(b.point.x)), int(round(b.point.y))] == list(values)]
                    if len(starts) == 1:
                        try:
                            current['commission_start_observation'] = {
                                'scope': 'Existing pre-start and native post-start reads only; no extra request or input',
                                'input_generation': last_observed_state.generation,
                                'input_path': starts[0].path,
                                'pre_input_ui': commission_start_ui_record(last_guild_ui),
                            }
                            commission_probe_owner = current
                        except Exception as exc:
                            current['commission_start_recording_error'] = str(exc)
                if current is not None:
                    recorded = {'point': list(values), 'returned': True}
                    if reward_frame is not None or guild_frame is not None:
                        recorded['semantic_target'] = input_semantic_target
                        recorded['pre_input_state_scope'] = 'Existing final oracle read before tap; no additional observer request'
                        try:
                            recorded['pre_input_state'] = encode_receipt_value(
                                reward_frame if reward_frame is not None else guild_frame)
                        except Exception as exc:
                            # Diagnostic serialization cannot turn an accepted
                            # native input into a failed game operation.
                            recorded['pre_input_state_recording_error'] = str(exc)
                    current['native_taps'].append(recorded)
                return value

            def click(target):
                nonlocal input_semantic_target
                previous_target = input_semantic_target
                input_semantic_target = target
                try:
                    receipt = original_click(target)
                finally:
                    input_semantic_target = previous_target
                record_action_receipt(current, receipt, action_receipts_seen)
                return receipt

            oracle.read_state, oracle._tap, oracle.click = state, tap, click
            oracle.read_ui_state = ui
            original_guild_operations = oracle.guild_operations_state
            def guild_operations(*values, **options):
                observed = original_guild_operations(*values, **options)
                if current is not None and current['command'] == 'guild':
                    try:
                        current['guild_operations_observation'] = {
                            'scope': 'Existing Guild admission read; no extra observer request',
                            'operations': encode_receipt_value(observed),
                            'state': encode_receipt_value(last_observed_state),
                            'ui': encode_receipt_value(last_guild_ui),
                        }
                    except Exception as exc:
                        current['guild_operations_recording_error'] = str(exc)
                return observed
            oracle.guild_operations_state = guild_operations
            original_swipe = oracle._swipe
            if original_swipe is not None:
                def swipe(*values, **options):
                    frame = (last_observed_state if current is not None
                             and current['command'] == 'guild' else None)
                    value = original_swipe(*values, **options)
                    if frame is not None:
                        recorded = dict(points=list(values), returned=True,
                                        scope='Existing Guild input frame; no extra observer request')
                        try:
                            recorded['pre_input_state'] = encode_receipt_value(frame)
                        except Exception as exc:
                            recorded['recording_error'] = str(exc)
                        current.setdefault('native_swipes', []).append(recorded)
                    return value
                oracle._swipe = swipe

        def run(command, *values, **options):
            nonlocal current, last_observed_state
            # ALAS can call goto_main during an idle wait; retain that native
            # navigation separately from its selected scheduled tasks.
            scheduled = app.config.task.command
            idle_navigation = native_idle_navigation(args.native_task_settings, command, app.config)
            if en_profile and (app.config.SERVER != 'en'
                               or (not args.native_task_settings and scheduled not in en_profile.daily_tasks | {'Restart'})
                               or (command != inflection.underscore(scheduled) and not idle_navigation)
                               or (args.max_tasks and len(result['tasks']) >= args.max_tasks)):
                raise RuntimeError('EN task is outside the active profile')
            current = {'selected_task': scheduled, 'command': command, 'actions': [],
                       'enhancement_receipts': [],
                       'native_taps': [],
                       'return': None, 'started_at': time.time(), 'terminal': False}
            if runtime and command == 'restart':
                current['login_observations'] = []
            result['tasks'].append(current)
            task_started = time.monotonic()
            receipt_offsets = {}
            map_swipe_offset = 0
            last_observed_state = None
            action_receipts_seen.clear()
            save()
            try:
                try:
                    cold_start = bool(runtime and command == 'restart' and len(result['tasks']) == 1)
                    bind_runtime(before_cold_start=cold_start)
                    if not cold_start:
                        map_swipe_offset = len(getattr(oracle, '_operation_siren_map_swipe_attempts', []))
                        current['runtime_bound'] = True
                    if not args.native_task_settings and not cold_start and maybe_renew_native_task_grants(
                            session, args.continuous, command, inflection.underscore(scheduled),
                            allowance_dir=(runtime_path.parent / 'opsi-allowances' / name
                                           if opsi_limits and not en_profile else None)):
                        current['native_task_grants_renewed'] = True
                    ledger = getattr(session, 'action_ledger', None)
                    if ledger is not None and not args.native_task_settings:
                        current['starting_action_grants'] = {
                            key: ledger.remaining(key) for key in ledger.initial_grants}
                    if not cold_start:
                        for key in ('awaken_receipts', 'awaken_cost_observations',
                                    'daily_execution_receipts',
                                    'storage_equipment_disassembly_receipts'):
                            reader = getattr(session, key, None)
                            if callable(reader):
                                receipt_offsets[key] = len(reader())
                except Exception as exc:
                    # Observation recording must not prevent original restart
                    # from restoring a runtime that cannot yet be observed.
                    current['recording_error'] = str(exc)
                    if (args.native_task_settings and not cold_start) or opsi_limits and (command.startswith('opsi_') or
                                        getattr(session, 'opsi_limits', None) is not opsi_limits):
                        # A failed safety binding is not optional instrumentation.
                        raise
                if args.native_task_settings and not cold_start and command == inflection.underscore(scheduled):
                    journal = 'en-exchanges' if en_profile else 'cn-exchanges'
                    with ExitStack() as task:
                        if en_profile and command != 'restart':
                            task.enter_context(en_profile.daily_command(scheduled, command, app.config.data[scheduled]))
                        task.enter_context(native_task(session, current, runtime_path.parent / journal / name))
                        current['return'] = original_run(command, *values, **options)
                elif en_profile and command != 'restart':
                    if en_profile.capacity_recovery:
                        from alas_headless.adapter.en_capacity import validate_recovery
                        validate_recovery(app.config.data)
                    if command.startswith('opsi_'):
                        from alas_headless.adapter.en_opsi import validate_shared
                        validate_shared(app.config.data)
                    with en_profile.daily_command(scheduled, command, app.config.data[scheduled]):
                        current['return'] = original_run(command, *values, **options)
                else:
                    current['return'] = original_run(command, *values, **options)
                if en_profile and command == 'restart' and current['return'] is True:
                    current['en_home'] = en_profile.verify_home()
                    if args.verify_en_restart and len(result['tasks']) > 1:
                        prior = result['tasks'][-2]['en_home']['pid']
                        if prior == current['en_home']['pid']:
                            raise RuntimeError('EN Restart retained the previous game process')
                if runtime and command == 'restart' and current['return'] is True:
                    try:
                        bind_runtime()
                        current['runtime_bound'] = True
                        state = oracle.read_state()
                        current['after_login'] = {
                            'pid': state.snapshot['pid'], 'generation': state.generation,
                            'foreground': session.runtime_handle.foreground_component(),
                            'main_visible': oracle.main_page_visible(),
                        }
                    except Exception as exc:
                        current['login_recording_error'] = str(exc)
                if en_profile and en_profile.capacity_recovery and command == 'restart' and current.get('en_home'):
                    from alas_headless.adapter.en_capacity import storage_round_trip
                    with en_profile.daily_command('StorageCapacity', 'storage_capacity'):
                        current['en_storage'] = storage_round_trip(app, en_profile, recover=True)
                if en_profile and en_profile.verify_dock and len(result['tasks']) == 1 and current.get('en_home'):
                    from alas_headless.adapter.en_daily import dock_round_trip
                    with en_profile.daily_command('DockProbe', 'dock_probe'):
                        current['en_dock'] = dock_round_trip(app, en_profile)
                if en_profile and en_profile.verify_storage and len(result['tasks']) == 1 and current.get('en_home'):
                    from alas_headless.adapter.en_capacity import storage_round_trip
                    with en_profile.daily_command('StorageProbe', 'storage_probe'):
                        current['en_storage'] = storage_round_trip(app, en_profile)
                if isolation is not None and not cold_start and command == inflection.underscore(scheduled):
                    outcome = isolation.finish(app, session, current)
                    if current.get('failure_isolation', {}).get('action') == 'stop_all':
                        result['cooperative_stop_request'].update(reason='task-failures', requested_at=time.time())
                    return outcome
                return current['return']
            except BaseException as exc:
                if isinstance(exc, SystemExit) and exc.code == 0 and current.get("startup_interrupted"):
                    raise
                current['exception'] = {'type': type(exc).__name__, 'message': str(exc),
                                        'traceback': traceback.format_exc()}
                app.stop_event.set()
                raise
            finally:
                current['terminal'] = True
                current['elapsed_seconds'] = round(time.monotonic() - task_started, 3)
                current['native_error'] = getattr(session, 'last_task_error', None)
                current['task_outcome'] = dict(getattr(session, 'last_task_outcome', {}))
                if en_profile and command == 'hard' and session is not None:
                    try:
                        proof = session.last_campaign_auto_search_completion()
                        if proof is not None:
                            current['en_hard_last_result'] = encode_receipt_value(proof)
                        reader, state, ui = en_profile.bridge.frame()
                        if reader.enabled('reward/campaign-total/exit'):
                            current['en_hard_result_labels'] = [
                                (t.path.rsplit('/', 2)[-2], t.text) for t in ui.texts
                                if '/LevelStageTotalRewardPanel(Clone)/Window/Fixed/Button' in t.path
                                and t.path.endswith('/pic') and t.active_in_hierarchy and not t.truncated]
                        else:
                            current['en_hard_remaining'] = reader.campaign_hard_remain()
                    except Exception as exc:
                        current['en_hard_observation_error'] = str(exc)
                try:
                    current['opsi_map_swipe_attempts'] = map_swipe_attempts(oracle, map_swipe_offset)
                except Exception as exc:
                    current['map_swipe_recording_error'] = str(exc)
                try:
                    ledger = getattr(session, 'action_ledger', None)
                    if command == 'dorm':
                        current['dorm_feed_consumption_proofs'] = encode_receipt_value(
                            getattr(getattr(session, 'adapter', None), '_dorm_feed_consumption_proofs', []))
                    if ledger is not None and not args.native_task_settings:
                        current['remaining_action_grants'] = {
                            key: ledger.remaining(key) for key in ledger.initial_grants}
                    for key, offset in receipt_offsets.items():
                        current[key] = encode_receipt_value(getattr(session, key)()[offset:])
                except Exception as exc:
                    current['resource_recording_error'] = str(exc)
                try:
                    current.update(storage_disassembly_evidence(
                        session, receipt_offsets.get('storage_equipment_disassembly_receipts')))
                except Exception as exc:
                    current['storage_equipment_disassembly_recording_error'] = str(exc)
                saved = json.loads(temporary.read_text(encoding='utf-8'))
                current['final_task_config'] = saved.get(scheduled)
                if args.verify_en_restart and len(result['tasks']) == 1 and current.get('en_home') and not app.stop_event.is_set():
                    # Native loop still selects and executes both tasks.
                    app.config.task_call('Restart')
                if current['return'] is not True and not en_profile:
                    try:
                        frame_oracle = session.open()._frame_or_live_observation_oracle()
                        current['failure_leased_frame'] = encode_receipt_value(frame_oracle.read_state())
                    except Exception as exc:
                        current['failure_leased_frame_error'] = str(exc)
                    if last_observed_state is not None:
                        current['last_observed_state'] = dataclasses.asdict(last_observed_state)
                    try:
                        current['failure_observation'] = {
                            'scope': 'later read-only observation; not the failed input frame',
                            'state': dataclasses.asdict(oracle.read_state()),
                            'ui': dataclasses.asdict(oracle.read_ui_state()),
                            'foreground': oracle._foreground_component()}
                    except Exception as exc:
                        current['failure_observation_error'] = str(exc)
                if should_stop(current['return'], len(result['tasks']), args.max_tasks,
                               args.continue_after_failure):
                    app.stop_event.set()
                save()
                current = None

        app.run = run
        if ((stop_file and stop_file.is_file()) or
                (args.stop_at is not None and time.time() >= args.stop_at.timestamp())):
            result['cooperative_stop_request'].setdefault(
                'reason', 'stop-file' if stop_file and stop_file.is_file() else 'deadline')
            result['stopped_before_loop'] = True
            return 1
        request_startup_task(app, args.resume_task)
        request_startup_restart(app, args.restart_before_loop)
        if args.login_before_loop:
            bind_runtime()
            resume_startup_login(app, True)
            result['startup_login_completed'] = True
        save()
        result['native_stop_exit'] = run_native_loop(app, AzurLaneConfig)
        result['passed'] = bool(result['tasks']) and all(
            task['terminal'] and task['return'] is True for task in result['tasks'])
        if en_profile:
            result['passed'] = (result['passed'] and (args.continuous or len(result['tasks']) == args.max_tasks)
                                and all(task.get('en_home') for task in result['tasks']
                                        if task['command'] == 'restart'))
    except BaseException as exc:
        result['error'] = {'type': type(exc).__name__, 'message': str(exc),
                           'traceback': traceback.format_exc()}
    finally:
        stop_watcher_finished.set()
        if stop_watcher is not None:
            stop_watcher.join(timeout=1)
        result['stop_file_requested'] = stop_file is not None and stop_file.is_file()
        if session is not None:
            try:
                session.close()
            except Exception as exc:
                result['cleanup_error'] = str(exc)
                result['passed'] = False
        try:
            host.close()
        except Exception as exc:
            result['project_cleanup_error'] = str(exc)
            result['passed'] = False
        result['terminal'] = True
        result['elapsed_seconds'] = round(time.monotonic() - started, 3)
        result['final_config'] = json.loads(temporary.read_text(encoding='utf-8'))
        if not args.persistent_config:
            temporary.unlink()
        result['temporary_config_removed'] = not bool(args.persistent_config)
        save()
    print(json.dumps({key: result[key] for key in ('terminal', 'passed', 'elapsed_seconds')}, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
