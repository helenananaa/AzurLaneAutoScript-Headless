"""Run the original ALAS scheduler with copied or persistent semantic state."""

from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack, nullcontext
import copy
import dataclasses
from datetime import datetime
from functools import wraps
import hashlib
import inspect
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


def task_receipt_offset(previous, current):
    """Awakening resets its evidence per run, while other readers usually append."""
    count = len(previous)
    if count and len(current) >= count and current[count - 1] is previous[-1]:
        return count
    return 0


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
    root = '/blur_panel/scrollItem/'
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
            if path.parent.parent.name == 'config' and path.parent.name == manifest.get('scheduler_config', '')[5:]:
                backend.desktop_home = path.parent.parent.parent
        if (manifest.get('schema') in ('alas-headless.local-profile/v1', 'alas-headless.task-profile/v2')
                or config['backend'] == 'external-adb'):
            if manifest.get('create_project'):
                raise ValueError('initialize the new Redroid instance in WebUI before starting ALAS')
            backend.local_profile = manifest
    if config['backend'] == 'external-adb' and not hasattr(backend, 'local_profile'):
        raise ValueError('a local ADB profile needs the observer identity from manifest.json')
    return backend


@contextmanager
def managed_project(backend, record, *, disconnect_owned=False, require_running=False):
    """Own only the host we start. Native Restart/LoginHandler owns the client."""
    machine = getattr(backend, 'desktop_machine', None)
    with ExitStack() as cleanup:
        if isinstance(machine, dict) and machine["kind"] in ("avd", "kvm", "mumu"):
            from alas_headless.instances import emulators
            if not emulators.running(machine):
                if require_running:
                    # The prior worker never owned this emulator. No host or
                    # device resource has been acquired by the replacement
                    # either, so a later explicit launch remains possible.
                    record.update(not_acquired='emulator-stopped', owned=False, cleanup_completed=True)
                    raise ValueError('等待期间模拟器已退出，未自动启动')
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
                if (machine and machine.get('kind') == 'mumu' and not require_running
                        and getattr(backend, "desktop_home", None)):
                    from alas_headless.instances.mumu_update import reconcile
                    from module.logger import logger
                    def progress(message):
                        logger.info(message)
                        record.setdefault("component_updates", []).append(message)
                    reconcile(backend, backend.desktop_home, progress)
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


def poll_reward_stop(stop_event, task, button):
    """Yield before another ALAS sidebar poll, never midway through a claim."""
    if not task or not stop_event.is_set():
        return
    command = task.get('command')
    probes = {'commission': ('REWARD_1', 'REWARD_1_WHITE'), 'tactical': ('REWARD_2', 'REWARD_2_WHITE')}
    resource = getattr(button, 'name', button)
    if resource not in probes.get(command, ()):
        # A login notice can keep ui_goto polling before it ever reaches a
        # sidebar. Yield only before this task has submitted any claim or
        # assignment. Unrecorded/uncertain inputs must not look like navigation.
        if command not in probes or resource != 'GET_MISSION':
            return
        actions, taps = task.get('actions'), task.get('native_taps')
        navigation = {'event-list/page/back', 'overlay/bulletin/close',
                      'reward/award-info/close', 'main/item-expiry/ack', 'main/more'}
        if (not isinstance(actions, list) or not isinstance(taps, list)
                or len(taps) != len(actions) or task.get('failed_click')
                or any(not isinstance(a, dict) or a.get('semantic_id') not in navigation for a in actions)
                or any(not isinstance(t, dict) or t.get('returned') is not True for t in taps)):
            return
    task['operator_interrupted'] = command + '-reward'
    raise SystemExit(0)


@contextmanager
def exercise_stop_boundary(session, record, stop_event, logger):
    """Yield at ALAS' next opponent check, never inside a fight or result flow."""
    allowed = session.exercise_execute_allowed

    def before_opponent():
        if not stop_event.is_set():
            return allowed()
        session.exercise_wait_overview()
        record['operator_interrupted'] = 'exercise-overview'
        logger.info('收到停止请求，已回到演习列表，不再挑战下一位对手')
        raise SystemExit(0)

    session.exercise_execute_allowed = before_opponent
    try:
        yield
    finally:
        session.exercise_execute_allowed = allowed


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


def startup_restart_reason(reason):
    """Describe a Restart already chosen by the startup checks, without issuing input."""
    return {
        'inherited-meta-repeat': 'META 同步奖励已领取，未重复领取或操作遗留获得页',
        'inherited-meta-award': '上次 META 支援已到奖励页，未重发支援',
        'inherited-mission-award': '上次任务停在奖励展示页，未重复提交领取',
        'inherited-mission-overflow': '上次领取遗留奖励溢出弹窗，未点击弹窗',
        'inherited-temporary-enhancement': '上次强化遗留临时角色确认框，未消耗材料',
        'inherited-empty-enhancement': '进入时强化素材栏已空，未重复提交',
        'inherited-enhancement-preview': '上次强化停在素材预览，重登后由 ALAS 重新检查，未沿用旧选择',
        'inherited-minigame-ticket-limit': '上次游戏屋遗留奖券上限提示，未继续旧游戏',
        'inherited-fushun-lobby': '上次抚顺大冒险停在零选币准备页，未投币或开局',
        'inherited-selected-mail': '上次任务遗留邮件领取确认框，未提交旧操作',
        'inherited-collected-mail': '上次任务遗留邮件清理确认框，未提交旧操作',
        'inherited-meta-preparation': '上次任务停在 META 支援准备页，未发起战斗',
        'inherited-meta-auto': '上次任务遗留 META 自动作战报价，未确认旧报价',
        'inherited-shop-exchange': '上次商店遗留兑换弹窗，未提交交易',
        'inherited-opsi-order': '大世界指令确认框来自上次任务，未提交旧指令',
        'inherited-archive-exit': '大世界档案退出提示来自上次任务，未确认旧提示',
        'inherited-archive-overview': '已核实上次档案退出总览，重新登录核对区服，未重复退出',
        'inherited-logging-result': '已核实记录仪适应性提升，未再次提交能源或点击结果页',
        'inherited-build-order': '上次建造遗留确认弹窗，未提交订单',
        'inherited-dock-filter': '上次任务遗留船坞筛选页，未选择舰船',
        'inherited-rival-detail': '上次演习停在对手详情，未重复点返回或出击',
        'inherited-login-return-summary': '上次登录停在回归手册，需重新核对区服',
        'inherited-guild-contribution': '上次任务遗留公会后勤提交弹窗，未提交旧操作',
        'inherited-meta-sync-complete': 'META 同步页面可领奖励均已领取，未重复领取',
        'inherited-shipyard': '开发船坞页面已核实，重新登录核对指定区服',
        'verify-selected-server': '需重新核对指定区服',
    }.get(reason, '启动检查要求重新登录')


def verify_running_client(runtime, session, pid, *, en_profile=None, cn_server=None, main_stage=None,
                          cancelled=None, waiting=None):
    """Attach read-only first. A failed observation never authorizes killing a live game."""
    from alas_headless.instances.device import current_pid
    from alas_headless.game_monitor import STARTUP_SURFACES
    handle = session.runtime_handle
    oracle = session.open().oracle
    if handle.pid != pid or handle.foreground_component() != runtime.component:
        raise RuntimeError('游戏进程已变化或不在前台，请切回所选游戏后重试。')
    if en_profile:
        bridge = en_profile.bridge
        if not en_profile.native_schedule or not bridge or bridge.pid != pid:
            raise RuntimeError('美服游戏进程与当前实例不一致。')
        bridge.verify_environment()

    en_frame = None

    def sample():
        nonlocal en_frame
        en_frame = getattr(bridge, 'startup_frame', bridge.frame)() if en_profile else None
        state = en_frame[1] if en_profile else oracle.read_state()
        if (state.snapshot['package'] != runtime.package or state.snapshot['pid'] != pid
                or state.snapshot['generation'] != state.generation):
            raise RuntimeError('游戏进程或语义帧不一致，未接管。')
        return state

    def inherited_en_order():
        if not en_profile:
            return None
        reader, state, ui = en_frame
        if not any('/SVOrderPanel(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons):
            return None
        if not any('/Msgbox/' in b.path and b.active_in_hierarchy for b in state.buttons):
            return None
        from alas_headless.oracle.opsi_order import en_order_prompt
        return en_order_prompt(reader, state, ui, inherited=True)

    def inherited_en_map():
        if not en_profile or not en_frame or not getattr(en_frame[2], 'image_truncated', False):
            return None
        reader, state, ui = en_frame
        if not any('/WorldResPanel(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons):
            return None
        from alas_headless.oracle.opsi_order import inherited_idle_map
        return inherited_idle_map(reader, state, ui)

    def repeat_result(state):
        if not any('/NewShipUI(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons):
            return None
        if not any(b.active_in_hierarchy and ('/MetaCharacterSynUI(Clone)/' in b.path
                   or '/ArchivesWorldBossListUI(Clone)/' in b.path) for b in state.buttons):
            return None
        reader, _, ui = en_frame if en_profile else (oracle, state, oracle.read_ui_state(check_foreground=False))
        return reader.completed_meta_repeat(state, ui) if reader and ui else None

    first = sample()
    ticket = None
    if not en_profile and any('/world_reset_panel/' in b.path and b.active_in_hierarchy for b in first.buttons):
        from alas_headless.opsi_monthstart import inherited_ticket
        ticket = inherited_ticket(oracle, first)
    repeat = repeat_result(first)
    fushun = None
    if not en_profile and any('/GameRoomFushun2UI(Clone)/' in b.path and b.active_in_hierarchy
                              for b in first.buttons):
        fushun = oracle.unstarted_fushun_key(first)
    first_en_frame = en_frame
    first_order = inherited_en_order()
    first_map = None if first_order is not None else inherited_en_map()
    # A freshly opened MuMu client can publish empty/loading Unity frames
    # throughout a resource update. Wait read-only, never promote a blank
    # frame to a login surface or restart an unrecognized live client.
    started = last_advance = time.monotonic()
    slow_boot = (getattr(runtime, 'desktop_machine', None) or {}).get('kind') == 'mumu'
    next_check = started + 12
    previous = first.generation
    pages = []
    while True:
        if cancelled and cancelled():
            return dict(mode='stopped', pid=pid)
        time.sleep(.35 if last_advance - started >= 12 else .15)
        frame = sample()
        if frame.generation < previous:
            raise RuntimeError('游戏语义帧倒退，未接管。')
        advanced = frame.generation > previous
        if advanced:
            previous = frame.generation
            roots = {part for button in frame.buttons if button.active_in_hierarchy
                     for part in button.path.split('/')}
            pages = [page for page, markers in STARTUP_SURFACES if roots.intersection(markers)]
            if (en_profile and en_profile.server and not pages and 'ShipDetailView(Clone)' in roots
                    and 'AwakenCompleteWindows(Clone)' in roots):
                from alas_headless.oracle import en_awaken
                prior = en_awaken.completion(*first_en_frame)
                current = en_awaken.completion(*en_frame)
                if not prior or not current or prior[0] != current[0]:
                    raise RuntimeError('美服觉醒结果未稳定，未关闭或重新提交。')
                pages.append('awaken-complete')
            if (en_profile and en_profile.server and not pages and 'ShipCustomMsgBox(Clone)' in roots
                    and 'ShipDetailView(Clone)' in roots):
                from alas_headless.oracle import en_awaken
                if en_awaken.quote(*first_en_frame) == en_awaken.quote(*en_frame):
                    pages.append('awaken-offer')
            if (en_profile and en_profile.server and not pages and 'ShipDetailView(Clone)' in roots
                    and 'ShipMainScene(Clone)' in roots and 'ShipCustomMsgBox(Clone)' not in roots):
                from alas_headless.oracle import en_awaken
                prior = en_awaken.inherited_entry(*first_en_frame)
                if prior and prior == en_awaken.inherited_entry(*en_frame):
                    pages.append('awaken-detail')
            if (en_profile and pages == ['meta']
                    and {'NewShipUI(Clone)', 'ArchivesWorldBossListUI(Clone)'}.issubset(roots)):
                if not repeat or repeat_result(frame) != repeat:
                    raise RuntimeError('美服档案同步奖励或重复获得页未核实，未操作或重新领取。')
                pages = ['meta-repeat']
            if not pages and {'NewShipUI(Clone)', 'MetaCharacterSynUI(Clone)'}.issubset(roots):
                if not repeat or repeat_result(frame) != repeat:
                    raise RuntimeError('META 重复获得页或已领取数量尚未核实，未操作或重新领取。')
                pages.append('meta-repeat')
            if (fushun and not pages and 'GameRoomFushun2UI(Clone)' in roots
                    and oracle.unstarted_fushun_key(frame) == fushun):
                pages.append('unstarted-fushun')
            if en_profile and en_profile.server and not pages and 'GameRoomSnackUI(Clone)' in roots:
                from alas_headless.adapter.en_restart import inherited_snack_lobby
                old = inherited_snack_lobby(first_en_frame)
                if old is not None and old == inherited_snack_lobby(en_frame):
                    pages.append('unstarted-snack')
            if en_profile and not pages and 'ShipBluePrintUI(Clone)' in roots and en_profile.server:
                reader, state, ui = en_frame
                if (reader is not None and ui is not None and state.generation == ui.generation
                        and not ui.skipped_count and not ui.image_truncated
                        and ui.snapshot.get('text_truncated') is False
                        and ui.snapshot.get('toggle_truncated') is False
                        and reader.shipyard_page_visible() and not reader.shipyard_series_choices_visible()
                        and reader.enabled('shipyard/page/back') and reader.enabled('shipyard/series/open')
                        and not reader._blocking_rules(state, 'shipyard/page/back')
                        and reader.shipyard_selected_state().generation == state.generation):
                    pages.append('shipyard-selection')
            if (not en_profile and not pages and 'MetaCharacterSynUI(Clone)' in roots
                    and runtime.package == 'com.bilibili.azurlane'):
                # Candidate only. Verify two complete page snapshots below.
                pages.append('meta-sync-complete')
            if en_profile and not pages and 'MetaCharacterSynUI(Clone)' in roots:
                reader, state, ui = en_frame
                if (reader is not None and ui is not None and state.generation == ui.generation
                        and not ui.skipped_count and not ui.image_truncated
                        and ui.snapshot.get('text_truncated') is False
                        and reader.meta_character_sync_page_visible()
                        and reader.enabled('meta/character/back')
                        and not reader.award_info_page_visible()):
                    _, eligible, claimed = reader.meta_character_sync_rewards()
                    if eligible == claimed:
                        pages.append('meta-sync-complete')
            if (not pages and 'ManualsUI(Clone)' in roots and 'RefluxSummaryUI(Clone)' in roots):
                # Read the same page as the advancing sample. A new worker
                # cannot inherit a previous worker's selected-server proof.
                if en_profile:
                    reader, state, ui = en_frame
                else:
                    reader, state, ui = oracle, frame, oracle.read_ui_state(check_foreground=False)
                if reader is not None and reader.return_summary_ready(state, ui):
                    pages.append('return-summary')
            if (not pages and en_profile and 'ShipMainScene(Clone)' in roots
                    and 'AwardInfoUI(Clone)' in roots):
                old, before, old_ui = first_en_frame
                reader, state, ui = en_frame
                prior = old.inherited_en_enhancement_reward(before, old_ui)
                if prior is None or reader.inherited_en_enhancement_reward(state, ui) != prior:
                    raise RuntimeError('美服强化奖励或素材栏未稳定，未重放强化或装备分解。')
                pages.append('enhancement-reward')
            if not pages and 'ShipMainScene(Clone)' in roots:
                preview = oracle.enhancement_preview()
                if (not preview.materials and preview.rejection_text is None and not preview.image_snapshot_truncated
                        and not oracle._blocking_rules(oracle.read_state(), 'enhancement/dock/back')):
                    pages.append('enhancement')
                elif preview.materials and preview.material_protection_proven and not preview.rejection_text:
                    pages.append('enhancement-preview')
            if (pages == ['dialog'] and 'ShipMainScene(Clone)' in roots
                    and oracle.temporary_ship_warning_visible()):
                pages.append('enhancement')
            if (en_profile and 'WorldFleetSelect(Clone)' in roots and 'NewStoryUI(Clone)' in roots
                    and not pages):
                from alas_headless.opsi_monthstart import en_reset_story
                previous_story = en_reset_story(*first_en_frame)
                if previous_story and previous_story[0] == pid and previous_story == en_reset_story(*en_frame):
                    if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                        raise RuntimeError('大型作战剧情所属进程已改变，未接管。')
                    return dict(mode='restart', reason='verify-selected-server', inherited='monthly-reset-story',
                                pid=pid, foreground=runtime.component, pages=['opsi'],
                                generations=[first.generation, frame.generation])
            if ticket and pages == ['dialog'] and ticket[0] == pid and ticket == inherited_ticket(oracle, frame):
                if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                    raise RuntimeError('大型作战结算页所属进程已改变，未接管。')
                return dict(mode='restart', reason='verify-selected-server', inherited='monthly-reset-ticket',
                            pid=pid, foreground=runtime.component, pages=pages,
                            generations=[first.generation, frame.generation])
            if pages and pages[0] != 'loading' and pages != ['dialog']:
                break
        now = time.monotonic()
        if advanced:
            last_advance = now
        if now >= next_check:
            if now - last_advance >= 12 or previous == first.generation:
                raise RuntimeError('游戏语义帧未更新，请在实例管理中检测连接。')
            if not slow_boot or now - started >= 150 or (pages and pages[0] != 'loading'):
                raise RuntimeError('当前游戏界面尚未识别，请回到母港后重试。')
            if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                raise RuntimeError('等待加载期间游戏进程或前台已变化，未接管。')
            if waiting:
                waiting(f'游戏仍在加载，已等待 {int(now - started)} 秒，语义帧 {previous}，继续只读检查')
            next_check = now + 3
    if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
        raise RuntimeError('验证期间游戏进程或前台已变化，未接管。')
    login = 'login' in pages
    evidence = dict(pid=pid, foreground=runtime.component, pages=pages,
                    generations=[first.generation, frame.generation])
    if pages == ['exercise'] and 'RivalInfoUI(Clone)' in roots:
        from alas_headless.oracle.exercise_rival import panel
        from alas_headless.oracle.errors import SemanticOracleError

        # The lobby is mounted behind the panel. A new operator cannot
        # infer that a previous Back took effect from the lobby alone.
        try:
            if en_profile:
                old, new = panel(*first_en_frame), panel(*en_frame)
                generations = [first.generation, frame.generation]
            else:
                pair = []
                generations = []
                for sample_index in range(2):
                    if sample_index:
                        time.sleep(.2)
                    session.refresh_frame()
                    reader = session.open()._require_frame_observation_oracle()
                    state = reader.read_state()
                    pair.append(panel(reader, state, reader.read_ui_state()))
                    generations.append(state.generation)
                old, new = pair
            if (old == new and new.pid == pid and new.scene == frame.scene_handle
                    and generations[0] >= (first.generation if en_profile else frame.generation)
                    and generations[1] > generations[0] and current_pid(runtime) == pid
                    and handle.foreground_component() == runtime.component):
                return dict(evidence, mode='restart', reason='inherited-rival-detail',
                            detail_generations=generations)
        except SemanticOracleError as exc:
            raise RuntimeError('演习对手详情尚未核实，未接管或重复出击。') from exc
        raise RuntimeError('演习对手详情仍在变化，未接管或重复出击。')
    if not en_profile and pages == ['opsi'] and 'SVGlobalBuff(Clone)' in roots:
        from alas_headless.oracle.opsi_logging import logging_tower_result

        # This completed overlay has no verified hit target. A new session
        # can ask native ALAS for Restart, never dismiss it or repeat the event.
        prior = None
        for step in range(6):
            if step:
                time.sleep(.15)
            session.refresh_frame()
            reader = session.open()._require_frame_observation_oracle()
            state = reader.read_state()
            key = logging_tower_result(reader, state, reader.read_ui_state())
            if (not key or key[0] != pid or key[1] != frame.scene_handle
                    or state.generation < previous or prior is not None and key != prior):
                break
            if prior is not None and state.generation > previous:
                if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                    break
                return dict(evidence, mode='restart', reason='inherited-logging-result',
                            result_generations=[previous, state.generation])
            prior, previous = key, state.generation
        raise RuntimeError('大世界适应性结果未能连续核实，未操作或重启。')
    if (en_profile and pages == ['opsi'] and 'WorldOverviewUI(Clone)' in roots
            and en_profile.server):
        keys = []
        for reader, state, ui in (first_en_frame, en_frame):
            if reader is None or ui is None or state.generation != ui.generation:
                break
            keys.append(reader.archive_overview_key())
        if len(keys) == 2 and keys[0] and keys[0] == keys[1] and keys[0][0] == pid:
            return dict(evidence, mode='restart', reason='inherited-archive-overview')
        raise RuntimeError('档案退出总览尚未稳定，未接管或退出。')
    if pages == ['dialog', 'opsi'] and 'Msgbox(Clone)' in roots:
        # Never inherit a previous task's authority to reset archive progress.
        # Validate two frozen observations and let ALAS log in afresh.
        previous_key = None
        generation = None
        for attempt in range(6):
            if en_profile:
                if attempt > 1:
                    break
                reader, state, ui = (first_en_frame, en_frame)[attempt]
                if reader is None or ui is None:
                    break
            else:
                if attempt:
                    time.sleep(.15)
                session.refresh_frame()
                reader = session.open()._require_frame_observation_oracle()
                state, ui = reader.read_state(), reader.read_ui_state()
            key = reader.archive_reset_key(state, ui)
            if key is None and previous_key is None:
                break
            if (not key or key[0] != pid or state.scene_handle != frame.scene_handle
                    or (previous_key is not None and (key != previous_key or state.generation < generation))):
                raise RuntimeError('档案海域退出提示已变化，未接管或确认。')
            if previous_key is not None and state.generation > generation:
                return dict(evidence, mode='restart', reason='inherited-archive-exit',
                            prompt_generations=[generation, state.generation])
            previous_key, generation = key, state.generation
        if previous_key is not None:
            raise RuntimeError('档案海域退出提示没有更新，未接管或确认。')
    if first_order is not None or (en_profile and 'SVOrderPanel(Clone)' in roots and 'Msgbox' in roots):
        # No command authority or server verification survives the old worker.
        order = inherited_en_order()
        if pages == ['opsi'] and first_order is not None and order and order.follows(first_order):
            return dict(evidence, mode='restart', reason='inherited-opsi-order')
        raise RuntimeError('美服大世界指令弹窗不一致，未接管或提交。')
    idle_map = inherited_en_map()
    if first_map is not None or idle_map is not None:
        if (pages == ['opsi'] and first_map and idle_map and idle_map[0] > first_map[0]
                and idle_map[1] == first_map[1]):
            return dict(evidence, mode='restart', reason='verify-selected-server', inherited='opsi-idle-map')
        raise RuntimeError('美服大世界地图状态变化，未中断游戏。')
    if (en_profile and en_profile.server and pages == ['dialog', 'commission']
            and 'Msgbox(Clone)' in roots and 'EventUI(Clone)' in roots):
        observations = []
        for reader, state, ui in (first_en_frame, en_frame):
            if reader is None or ui is None or state.generation != ui.generation:
                break
            detail, buttons = reader.en_commission_oil_prompt()
            observations.append((detail, tuple(b.raw['instance_id'] for b in buttons)))
        if len(observations) == 2 and observations[0] == observations[1]:
            return dict(evidence, mode='restart', reason='verify-selected-server', inherited='commission-oil')
        raise RuntimeError('美服委托石油确认页已变化，未接管或确认。')
    if (en_profile and en_profile.server and pages == ['opsi'] and 'WorldShopUI(Clone)' in roots):
        keys = []
        for reader, state, ui in (first_en_frame, en_frame):
            if (reader is None or ui is None or state.generation != ui.generation
                    or state.snapshot['pid'] != pid or reader.read_state().generation != state.generation):
                break
            keys.append(reader.inherited_voucher_key())
        if len(keys) != 2 or keys[0] != keys[1]:
            raise RuntimeError('美服凭证商店的库存或余额尚未稳定，未接管或提交。')
        return dict(evidence, mode='restart', reason='verify-selected-server', inherited='opsi-vouchers')
    if pages in (['awaken-offer'], ['awaken-detail'], ['awaken-complete']):
        return dict(evidence, mode='restart', reason='verify-selected-server', inherited=pages[0])
    if pages == ['meta-repeat']:
        return dict(evidence, mode='restart', reason='inherited-meta-repeat')
    if pages == ['unstarted-fushun']:
        return dict(evidence, mode='restart', reason='inherited-fushun-lobby')
    if pages == ['unstarted-snack']:
        return dict(evidence, mode='restart', reason='verify-selected-server', inherited='unstarted-snack')
    if pages == ['shipyard-selection']:
        # A fresh worker cannot inherit the previous selection or a purchase.
        return dict(evidence, mode='restart', reason='inherited-shipyard')
    if pages == ['meta-sync-complete']:
        if not en_profile:
            prior = None
            for _ in range(6):
                session.refresh_frame()
                reader = session.open()._require_frame_observation_oracle()
                state = reader.read_state()
                key = reader.completed_meta_sync_key()
                if (not key or key[:2] != (pid, frame.scene_handle) or state.generation < previous
                        or (prior and key != prior)):
                    break
                if prior and state.generation > previous:
                    if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                        break
                    evidence['result_generations'] = [previous, state.generation]
                    if not cn_server:
                        return dict(evidence, mode='attach')
                    return dict(evidence, mode='restart', reason='inherited-meta-sync-complete')
                prior, previous = key, state.generation
                time.sleep(.15)
            raise RuntimeError('国服 META 同步页或奖励状态未核实，未操作或重新领取。')
        return dict(evidence, mode='restart', reason='inherited-meta-sync-complete')
    if pages == ['return-summary']:
        if not en_profile and not cn_server:
            return dict(evidence, mode='attach')
        return dict(evidence, mode='restart', reason='inherited-login-return-summary')
    if en_profile and pages == ['dialog', 'guild'] and 'Msgbox(Clone)' in roots:
        reader, state, ui = en_frame
        if (reader is not None and ui is not None and state.generation == ui.generation
                and reader.en_inherited_guild_contribution_visible()):
            return dict(evidence, mode='restart', reason='inherited-guild-contribution')
        raise RuntimeError('美服公会弹窗未核实，未接管或提交。')
    # A fresh scheduler has no claim receipt for this inherited popup. Do not
    # dispatch either choice on the user's behalf. Let native Restart recover.
    if pages == ['dialog', 'enhancement']:
        return dict(evidence, mode='restart', reason='inherited-temporary-enhancement')
    if pages == ['enhancement-preview']:
        # The app was left on a recommendation. Never inherit an order or
        # clear its slots: only a stable identity can admit a fresh Restart.
        previous = None
        for step in range(6):
            if step:
                time.sleep(.15)
            if en_profile:
                reader, _, _ = bridge.frame()
            else:
                session.refresh_frame()
                reader = session.open()._require_frame_observation_oracle()
            generation, key = reader.inherited_enhancement_selection()
            if (key[:2] != (pid, frame.scene_handle) or generation < frame.generation
                    or previous and (previous[1] != key or previous[0] > generation)):
                raise RuntimeError('上次强化的角色或素材选择已变化，未接管或提交。')
            if previous and generation > previous[0]:
                if current_pid(runtime) != pid or handle.foreground_component() != runtime.component:
                    raise RuntimeError('检查强化预览时游戏进程或前台已变化，未接管。')
                return dict(evidence, generations=[previous[0], generation],
                            mode='restart', reason='inherited-enhancement-preview')
            previous = generation, key
        raise RuntimeError('遗留强化预览没有取得更新的语义帧，未接管或提交。')
    if pages == ['enhancement']:
        return dict(evidence, mode='restart', reason='inherited-empty-enhancement')
    if pages == ['enhancement-reward']:
        return dict(evidence, mode='restart', reason='verify-selected-server',
                    inherited='enhancement-reward')
    if (pages == ['dialog', 'game_room'] and oracle.minigame_ticket_prompt_visible()
            and not oracle._blocking_rules(oracle.read_state(), 'minigame/tickets/confirm')):
        return dict(evidence, mode='restart', reason='inherited-minigame-ticket-limit')
    if pages == ['mail'] and 'MailConfirmationMsgboxUI(Clone)' in roots:
        pending_mail = oracle.mail_confirmation_kind(inspect_only=True)
        if pending_mail in ('collected-only', 'selected-claim'):
            reason = 'inherited-selected-mail' if pending_mail == 'selected-claim' else 'inherited-collected-mail'
            return dict(evidence, mode='restart', reason=reason)
    if (pages == ['meta'] and 'ArchivesWorldBossAutoBattleTipUI(Clone)' in roots
            and oracle.meta_dossier_auto_prompt() is not None):
        oracle.meta_dossier_detail_state(allow_auto_prompt=True)
        return dict(evidence, mode='restart', reason='inherited-meta-auto')
    if en_profile and set(pages) == {'dialog', 'prepare', 'meta'}:
        # A new scheduler only restarts. Never dismiss another session's message.
        old = first_en_frame[0].meta_assist_automation_info_key()
        if (old and old[0] == pid and first.generation < frame.generation
                and old == en_frame[0].meta_assist_automation_info_key()):
            return dict(evidence, mode='restart', reason='inherited-meta-preparation',
                        inherited='meta-assist-automation-info')
        raise RuntimeError('美服 META 战前提示尚未核实，未关闭提示或出击。')
    if pages == ['prepare', 'meta'] and oracle._daily_precombat_visible(frame):
        # Another due task may not own the META assist back edge. Never use
        # a home button from the WorldBossUI underlay or start a new assist.
        oracle.meta_assist_state()
        blockers = oracle._blocking_rules(frame, 'daily/precombat/back')
        if all(rule.blocker_id == 'meta-assist' for rule in blockers):
            return dict(evidence, mode='restart', reason='inherited-meta-preparation')
        raise RuntimeError('META 支援准备页被遮挡，未接管。')
    if en_profile and pages in (['missions'], ['combat']) and 'AwardInfoUI(Clone)' in roots:
        before, prior, old_ui = first_en_frame
        reader, state, ui = en_frame
        if pages == ['missions']:
            old = before.inherited_mission_award(prior, old_ui)
            new = reader.inherited_mission_award(state, ui)
            reason = 'inherited-mission-award'
        else:
            old = before.inherited_en_meta_award(prior, old_ui)
            new = reader.inherited_en_meta_award(state, ui)
            reason = 'inherited-meta-award'
        if (state.snapshot['pid'] == prior.snapshot['pid'] == pid and old == new
                and state.snapshot['snapshot_monotonic_ns'] > prior.snapshot['snapshot_monotonic_ns']):
            return dict(evidence, mode='restart', reason=reason)
        raise RuntimeError('美服奖励页还在变化，未提交领取或退出。')
    if ('missions' in pages and 'dialog' in pages and not login
            and oracle.mission_overflow_prompt_visible()):
        return dict(evidence, mode='restart', reason='inherited-mission-overflow')
    if ('shop' in pages and 'dialog' in pages and not login
            and oracle.single_exchange_visible()):
        return dict(evidence, mode='restart', reason='inherited-shop-exchange')
    if not en_profile and set(pages) == {'shop', 'dialog'} and 'Msgbox(Clone)' in roots:
        def inherited_fixed_exchange():
            state, ui = oracle._coherent_image_input_states()
            return (state.generation > frame.generation and state.snapshot['pid'] == pid
                    and state.snapshot['package'] == runtime.package
                    and oracle.inherited_guild_exchange_visible(state, ui))
        if oracle._retry_transition_read(inherited_fixed_exchange):
            return dict(evidence, mode='restart', reason='inherited-shop-exchange')
    if en_profile and set(pages) == {'shop', 'dialog'} and 'Msgbox(Clone)' in roots:
        # Never confirm an exchange or refresh left by a different process.
        reader, state, ui = bridge.frame()
        if (state.generation == ui.generation > frame.generation
                and state.snapshot['pid'] == pid and state.snapshot['package'] == runtime.package
                and (reader.inherited_guild_exchange_visible(state, ui)
                     or reader.en_guild_refresh_quote().generation == state.generation)):
            return dict(evidence, mode='restart', reason='inherited-shop-exchange')
    if (pages == ['shop'] and 'GuildShopPurchaseMsgUI(Clone)' in roots
            and oracle.munitions_page_visible()
            and not oracle._blocking_rules(frame, 'shop/guild/choose')):
        # A new scheduler never inherits a selection or its right to confirm.
        return dict(evidence, mode='restart', reason='inherited-shop-exchange')
    if 'build' in pages and 'BuildShipMsgBoxUI(Clone)' in roots and not login:
        oracle.build_submit_state()
        return dict(evidence, mode='restart', reason='inherited-build-order')
    if pages == ['dock'] and 'CustomIndexUI(Clone)' in roots:
        ui = oracle.read_ui_state()
        oracle._enhancement_filter_option(ui, 'sort', '1', '等级')
        oracle._enhancement_filter_option(ui, 'camp', 'tpl', '全阵营')
        return dict(evidence, mode='restart', reason='inherited-dock-filter')
    if not login and (cn_server or (en_profile and en_profile.server)):
        if en_profile and pages == ['exercise'] and 'MilitaryExerciseUI(Clone)' in roots:
            def overview(sample):
                reader, state, ui = sample
                return reader.inherited_exercise_overview(state, ui) if reader and ui else None
            prior = overview(first_en_frame)
            if prior and prior[0] == pid and first.generation < frame.generation and prior == overview(en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='exercise-overview')
            raise RuntimeError('美服演习列表尚未稳定，未选择对手或开始演习。')
        if en_profile and pages == ['dialog', 'opsi', 'map'] and 'WorldResPanel(Clone)' in roots:
            from alas_headless.oracle.opsi_dock import zone_dock_key
            prior = zone_dock_key(*first_en_frame)
            if prior and prior[0] == pid and first.generation < frame.generation and prior == zone_dock_key(*en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server', inherited='opsi-dock-full')
        if en_profile and pages == ['dock'] and 'DockyardUI(Clone)' in roots:
            from alas_headless.oracle.en_dock import full_dock
            prior = full_dock(*first_en_frame)
            if prior and prior[0] == pid and first.generation < frame.generation and prior == full_dock(*en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server', inherited='full-dock')
            raise RuntimeError('美服满船坞筛选列表尚未核实，未选择舰船。')
        if en_profile and pages == ['build'] and 'BuildShipDetailUI1(Clone)' in roots:
            def empty_queue(sample):
                reader, state, ui = sample
                return reader.en_empty_build_queue(state, ui) if reader and ui else None
            prior = empty_queue(first_en_frame)
            if prior and prior[0] == pid and first.generation < frame.generation and prior == empty_queue(en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server', inherited='empty-build-queue')
            def building(sample):
                reader, state, ui = sample
                return reader.en_pending_build_queue(state, ui) if reader and ui else None
            pending = building(first_en_frame)
            if pending and pending[0][0] == pid and first.generation < frame.generation:
                newer = building(en_frame)
                if (newer and newer[:2] == pending[:2] and len(newer[2]) == len(pending[2])
                        and all(0 <= a - b <= 3 for a, b in zip(pending[2], newer[2]))):
                    return dict(evidence, mode='restart', reason='verify-selected-server', inherited='pending-build-queue')
            raise RuntimeError('美服建造队列未核实，未接管或点击批量完成。')
        if en_profile and set(pages) == {'dialog', 'build'} and 'Msgbox(Clone)' in roots:
            def build_cap(sample):
                reader, state, ui = sample
                return reader.en_build_warning_key(state, ui) if reader and ui else None
            prior = build_cap(first_en_frame)
            if prior and prior[0] == pid and first.generation < frame.generation and prior == build_cap(en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server', inherited='build-ur-limit')
            raise RuntimeError('美服建造提示未核实，未确认提示或提交建造。')
        if en_profile and pages == ['event'] and 'NewShipUI(Clone)' in roots:
            from alas_headless.adapter.en_signin import monthly_ship
            previous = monthly_ship(*first_en_frame)
            if (previous and previous[0] == pid and first.generation < frame.generation
                    and previous == monthly_ship(*en_frame)):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='monthly-ship')
            raise RuntimeError('美服签到获得页面尚未核实，未接管或重复领取。')
        if en_profile and pages == ['research'] and 'TechnologyUI(Clone)' in roots:
            from alas_headless.adapter.en_restart import inherited_research_page
            previous = inherited_research_page(first_en_frame)
            if (previous and previous[0] == pid and first.generation < frame.generation
                    and previous == inherited_research_page(en_frame)):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='research-base')
            raise RuntimeError('美服科研列表尚未核实，未接管或重复领取。')
        if en_profile and pages == ['opsi'] and 'WorldInventoryUI(Clone)' in roots:
            from alas_headless.oracle.opsi_storage import inventory_page_key
            initial = inventory_page_key(*first_en_frame)
            if (initial and initial[0] == pid and first.generation < frame.generation
                    and initial == inventory_page_key(*en_frame)):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='opsi-inventory')
            raise RuntimeError('美服大世界仓库页面或选择状态尚未核实，未接管或处理物品。')
        if en_profile and pages == ['storage'] and 'StoreHouseUI(Clone)' in roots:
            if 'ResolveEquipmentUI(Clone)' in roots:
                from alas_headless.oracle.en_tech_pack import inherited_gear
                prior = inherited_gear(*first_en_frame)
                if (prior and prior[0] == pid and first.generation < frame.generation
                        and prior == inherited_gear(*en_frame)):
                    return dict(evidence, mode='restart', reason='verify-selected-server',
                                inherited='storage-gear-selection')
                raise RuntimeError('美服科技箱装备选择页未核实，未确认拆解。')
            if 'ItemInfoUI(Clone)' in roots:
                from alas_headless.oracle.en_tech_pack import inherited
                prior = inherited(*first_en_frame)
                if not prior or first.generation >= frame.generation or prior[1][0] != pid or prior != inherited(*en_frame):
                    raise RuntimeError('美服仓库科技箱详情或用量未核实，未沿用上次选择。')
                return dict(evidence, mode='restart', reason='verify-selected-server', inherited=prior[0])
            from alas_headless.adapter.en_capacity import inherited_material_page
            initial = inherited_material_page(*first_en_frame)
            if (initial and initial[0] == pid and first.generation < frame.generation
                    and initial == inherited_material_page(*en_frame)):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='storage-material')
            raise RuntimeError('美服仓库材料页或选择状态尚未核实，未接管或处理物品。')
        if en_profile and pages == ['campaign'] and 'LevelMainScene(Clone)' in roots:
            from alas_headless.adapter.en_restart import inherited_main_chapter
            chapter = inherited_main_chapter(first_en_frame)
            if chapter is not None and inherited_main_chapter(en_frame) == chapter:
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='campaign-chapter')
            raise RuntimeError('美服主线章节页还未核实，未接管或出击。')
        if en_profile and pages == ['dialog', 'opsi'] and 'Msgbox(Clone)' in roots:
            from alas_headless.opsi_monthstart import inherited_reset_shop
            old_shop = inherited_reset_shop(*first_en_frame)
            if old_shop and old_shop[0] == pid and old_shop == inherited_reset_shop(*en_frame):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='monthly-reset-shop')
            # No new worker owns the input which opened this zone boundary.
            # Only the native restart can re-establish the selected server.
            for reader, state, ui in (first_en_frame, en_frame):
                if (reader is None or ui is None or state.scene_handle != first.scene_handle
                        or not reader.en_file_exit_prompt(state, ui)):
                    raise RuntimeError('美服大世界档案海域离开提示尚未核实，未接管或确认。')
            return dict(evidence, mode='restart', reason='verify-selected-server',
                        inherited='opsi-file-exit')
        if en_profile and pages == ['dialog', 'map'] and 'Msgbox(Clone)' in roots:
            # Never answer an earlier worker's withdrawal prompt. Re-login
            # and let native ALAS handle the remaining map with new receipts.
            for reader, state, ui in (first_en_frame, en_frame):
                if (reader is None or ui is None or state.scene_handle != first.scene_handle
                        or not reader.en_campaign_withdraw_prompt(state, ui)):
                    raise RuntimeError('美服战役撤退弹窗未核实，未接管或撤退。')
            return dict(evidence, mode='restart', reason='verify-selected-server',
                        inherited='campaign-withdraw')
        if en_profile and pages == ['formation', 'campaign'] and 'LevelFleetSelectView(Clone)' in roots:
            from alas_headless.adapter.en_restart import inherited_main_formation
            previous_panel = inherited_main_formation(first_en_frame, main_stage)
            if previous_panel is not None and previous_panel == inherited_main_formation(en_frame, main_stage):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='main-formation')
            raise RuntimeError('美服出击前编队页未核实，未接管或出击。')
        if (en_profile and pages == ['cat']
                and {'CommanderCatDockUI(Clone)', 'CommanderReserveUI(Clone)',
                     'CommanderMsgBoxUI(Clone)'} <= roots):
            # A new worker cannot inherit a Cat Box transaction. Restart
            # without answering it and let ALAS re-read the server quota.
            reader, state, ui = en_frame
            if (reader is not None and ui is not None and ui.generation == state.generation
                    and not ui.image_truncated and not ui.skipped_count
                    and ui.snapshot.get('text_truncated') is False
                    and ui.snapshot.get('toggle_truncated') is False
                    and reader._meowfficer_purchase_prompt_proven(state, ui=ui)):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='meowfficer-purchase')
            raise RuntimeError('美服喵箱购买弹窗未核实，未接管或确认。')
        if en_profile and pages == ['result', 'combat'] and 'NewBattleResultGradePage(Clone)' in roots:
            reader, state, ui = en_frame
            if reader is not None and ui is not None and reader.inherited_exercise_grade(state, ui):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='exercise-result')
            raise RuntimeError('美服演习结算尚未核实，未接管或中断战斗。')
        if en_profile and pages == ['home'] and 'NewBulletinBoardUI(Clone)' in roots:
            from alas_headless.adapter.en_restart import inherited_home_bulletin
            reader, state, ui = en_frame
            if reader is not None and ui is not None and inherited_home_bulletin(reader, state, ui):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='home-bulletin')
            raise RuntimeError('美服公告与母港归属未核实，未接管或点击公告。')
        if en_profile and pages == ['dialog', 'home'] and 'Msgbox(Clone)' in roots:
            # Network loss can leave the home battle button covered. Inspect
            # the same immutable pair as the advancing home sample. A new
            # worker has no server proof, so never click the inherited modal
            # or mark this PID verified. Native Restart must check the server.
            reader, state, ui = en_frame
            choices = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/'
            paths = sorted(b.path for b in state.buttons if b.active_in_hierarchy
                           and '/Msgbox(Clone)/window/button_container/' in b.path)
            if (reader is not None and ui is not None and ui.generation == state.generation
                    and not ui.image_truncated and not ui.skipped_count
                    and ui.snapshot.get('text_truncated') is False
                    and paths == [choices + 'custom_button_1(Clone)', choices + 'custom_button_2(Clone)']
                    and reader.main_page_visible()
                    and reader.enabled('overlay/network-reconnect/confirm')
                    and reader.enabled('overlay/network-reconnect/cancel')):
                return dict(evidence, mode='restart', reason='verify-selected-server',
                            inherited='network-reconnect')
            raise RuntimeError('美服母港弹窗未核实，无法确认指定区服，未接管。')
        if (en_profile and pages in (['dialog', 'tactical'], ['tactical'])
                and 'NewNavalTacticsStudentsPage(Clone)' in roots):
            # Do not answer a prompt inherited from a different worker.
            # Re-login can verify the chosen server without spending a book.
            for _ in range(6):
                reader, state, ui = bridge.frame()
                if (state.generation != ui.generation or state.generation < frame.generation
                        or state.snapshot['pid'] != pid or state.snapshot['package'] != runtime.package):
                    raise RuntimeError('战术学院的游戏进程或语义帧已变化，未接管。')
                if state.generation == frame.generation:
                    time.sleep(.15)
                    continue
                if pages == ['dialog', 'tactical']:
                    ready = (reader.tactical_continue_prompt_text() is not None
                             and not reader._blocking_rules(state, 'tactical/continue/cancel'))
                else:
                    ready = (reader.enabled('tactical/page/back')
                             and not reader._blocking_rules(state, 'tactical/page/back')
                             and not any(b.active_in_hierarchy and '/NewNavalTacticsLessonPage(Clone)/' in b.path
                                         for b in state.buttons)
                             and bool(reader.tactical_slots()))
                if ready:
                    return dict(evidence, mode='restart', reason='verify-selected-server')
                break

        def verified_opsi_surface():
            if oracle.operation_siren_globe_visible():
                return True
            if 'WorldAutoFightRewardUI(Clone)' in roots:
                return oracle._operation_siren_auto_search_reward_control_proven(oracle.read_state())
            if 'blur_panel' in roots:
                from alas_headless.oracle.opsi_merchant import field_merchant_key, shop_covers_map
                if shop_covers_map(frame):
                    # This is a restart-only proof. Do not combine a live
                    # button list and a later UI or tap the obscured map.
                    prior = generation = None
                    for step in range(2 if en_profile else 6):
                        if en_profile:
                            reader, state, ui = (first_en_frame, en_frame)[step]
                            if reader is None or ui is None:
                                return False
                        else:
                            if step:
                                time.sleep(.15)
                            session.refresh_frame()
                            reader = session.open()._require_frame_observation_oracle()
                            state, ui = reader.read_state(), reader.read_ui_state()
                            if state.generation < frame.generation:
                                return False
                        key = field_merchant_key(reader, state, ui)
                        if (not key or key.pid != pid or key.scene != frame.scene_handle
                                or prior and (key != prior or state.generation < generation)):
                            return False
                        if prior and state.generation > generation:
                            return current_pid(runtime) == pid and handle.foreground_component() == runtime.component
                        prior, generation = key, state.generation
                    return False
            return (oracle.operation_siren_local_map_visible()
                    and not oracle._blocking_rules(oracle.read_state(), 'os/map/globe')
                    and bool(oracle.operation_siren_state().zone_name))

        # The reward sidebar keeps the home scene mounted, but blocks its
        # battle button. It has its own verified owner, distinct from EventUI.
        if ((pages in (['commission'], ['commission', 'home'])
             and 'CommissionInfoUI4Mellow(Clone)' in roots
             and oracle.reward_sidebar_entry_ready(frame)
             and not oracle._blocking_rules(frame, 'reward/page/back'))
                or ('home' in pages and 'CommissionInfoUI4Mellow(Clone)' not in roots
                    and oracle.main_page_visible() and oracle.enabled('main/battle'))
                or (pages == ['academy'] and oracle.academy_page_visible() and oracle.academy_munitions_available())
                or (pages == ['game_room'] and oracle.game_room_page_visible()
                    and not oracle._blocking_rules(oracle.read_state(), 'game-room/back'))
                or (pages == ['commission'] and oracle.enabled('commission/page/back')
                    and not oracle._blocking_rules(oracle.read_state(), 'commission/page/back'))
                or (pages == ['shop'] and (oracle.munitions_page_visible() or oracle.gift_pack_page_visible())
                    and not oracle._blocking_rules(oracle.read_state(), 'shop/home'))
                or (pages == ['battle_pass'] and oracle.battle_pass_page_visible()
                    and not oracle._blocking_rules(oracle.read_state(), 'battle-pass/home'))
                or (pages == ['meta'] and oracle.meta_page_visible()
                    and oracle.observation_target_present('meta/home')
                    and not oracle._blocking_rules(oracle.read_state(), 'meta/home'))
                or (pages == ['mail'] and 'MailConfirmationMsgboxUI(Clone)' in roots
                    and oracle.mail_confirmation_kind() == 'empty')
                or (pages == ['opsi'] and verified_opsi_surface())):
            return dict(evidence, mode='restart', reason='verify-selected-server')
        raise RuntimeError('游戏内无法核对指定区服。请选用当前区服，或退出游戏后由 ALAS 登录。')
    if en_profile and not login:
        en_profile.verified_pid = pid
        en_profile.events.append(dict(surface='attach', pid=pid, generation=frame.generation))
    return dict(evidence, mode='login' if login else 'attach')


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
def native_task(session, record, directory, *, config=None):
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
        if command in ('shop_once', 'shop_frequent'):
            from alas_headless.adapter.semantic.shop_journal import shop_receipts
            stack.enter_context(shop_receipts(directory, record))
        if command == 'shop_once' and config is not None:
            from alas_headless.adapter.semantic.guild_shop import guild_shop_scope
            stack.enter_context(guild_shop_scope(config, directory, record))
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
                from alas_headless.oracle.opsi_port_card import PortCardUnavailable
                try:
                    receipt = original(*args) if store else original(*args, expected_currency)
                except PortCardUnavailable:
                    # Only this pre-selection check can prove the exchange was
                    # never submitted. All later/uncertain failures keep the journal.
                    if store and json.loads(pending.read_text(encoding='utf-8')) == attempt:
                        pending.unlink()
                        attempt['not_submitted'] = True
                    raise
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
    from alas_headless.oracle.enhancement import EnhancementDetailMismatch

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
        except EnhancementDetailMismatch as exc:
            record["enhancement_entry_mismatch"] = exc.detail
            raise
        finally:
            # One selection can skip several candidates before succeeding
            # or failing. Keep the receipts already issued in either case.
            try:
                for receipt in receipts()[offset:]:
                    record['enhancement_receipts'].append(encode_receipt_value(receipt))
            except Exception as exc:
                record.setdefault('enhancement_recording_errors', []).append(str(exc))

    session.enhancement_choose = invoke


def record_direct_actions(adapter, current_record, seen):
    """Capture direct native task helpers, including frame-bound clicks."""
    def observe(command, receipt):
        record = current_record()
        if record is not None and record.get('command') == command:
            record_action_receipt(record, receipt, seen)

    adapter._direct_action_sink = observe


def record_session_click_ports(session, current_record, seen):
    """Capture session inputs ALAS calls directly, including Continue and book selection."""
    from typing import Optional
    from alas_headless.oracle.errors import SemanticGlobeSelectionMissed
    from alas_headless.semantic_oracle import ActionReceipt

    def instrument(call):
        @wraps(call)
        def invoke(*args, **kwargs):
            record = current_record()
            taps = record.get('native_taps') if record is not None else None
            before = len(taps) if isinstance(taps, list) else None
            try:
                result = call(*args, **kwargs)
            except SemanticGlobeSelectionMissed as exc:
                # A verified miss explains a tap but is not a successful
                # selection. Native ALAS alone decides whether to refocus.
                if (exc.unselected and before is not None and len(taps) == before + 1
                        and current_record() is record and isinstance(taps[-1], dict)
                        and taps[-1].get('returned') is True):
                    try:
                        target, start, end = exc.unselected
                        if (target in ('os/globe/zone/select', 'os/globe/port/select')
                                and type(start) is int and type(end) is int and 0 < start < end):
                            miss = dict(semantic_id=target, generation=start, proof_generation=end,
                                        tap_ordinal=before + 1)
                            entries = record.setdefault('globe_selection_misses', [])
                            if not entries or entries[-1] != miss:
                                entries.append(miss)
                    except Exception as error:
                        record.setdefault('action_recording_errors', []).append(type(error).__name__)
                raise
            # Some ports return a cached acknowledgment or no action at all.
            # Never turn either into another input, or infer a target from a tap.
            if (before is not None and len(taps) > before and current_record() is record
                    and isinstance(result, ActionReceipt) and not result.semantic_id.endswith('/already')):
                record_action_receipt(record, result, seen)
            return result
        return invoke

    receipt_types = (ActionReceipt, Optional[ActionReceipt], 'ActionReceipt', 'Optional[ActionReceipt]')
    for name, method in inspect.getmembers(type(session), inspect.isfunction):
        if name.startswith('_') or name in ('click', 'click_operation_siren_port_repair'):
            continue
        if name.startswith('click_') or method.__annotations__.get('return') in receipt_types:
            setattr(session, name, instrument(getattr(session, name)))


def record_storage_scrolls(oracle, current_record):
    """Keep verified ALAS scrollbar movement separate from taps and resource actions."""
    from alas_headless.oracle.storage import StorageScrollbarDragReceipt

    drag = getattr(oracle, 'drag_storage_native_scroll_toward', None)
    if not callable(drag):
        return

    @wraps(drag)
    def invoke(*args, **kwargs):
        record = current_record()
        if record is None:
            return drag(*args, **kwargs)
        before = oracle.input_dispatch_count
        result = None
        try:
            result = drag(*args, **kwargs)
            return result
        finally:
            try:
                dispatched = oracle.input_dispatch_count - before
                if current_record() is record and dispatched > 0:
                    if (dispatched == 1 and isinstance(result, StorageScrollbarDragReceipt)
                            and result.post_generation > result.generation):
                        record.setdefault('storage_scrolls', []).append(dataclasses.asdict(result))
                    else:
                        # Preserve the original exception. Do not infer an
                        # accepted destination from the input count alone.
                        record['unverified_storage_scrolls'] = record.get('unverified_storage_scrolls', 0) + dispatched
            except Exception as exc:
                record.setdefault('action_recording_errors', []).append(type(exc).__name__)

    oracle.drag_storage_native_scroll_toward = invoke


def record_direct_oracle_actions(oracle, current_record, seen):
    """Collect existing typed returns from helpers ALAS calls outside session.click."""
    from alas_headless.semantic_oracle import ActionReceipt, AwakenExecutionReceipt

    nested = False

    def actions(value):
        if isinstance(value, ActionReceipt):
            if not value.semantic_id.endswith('/already'):
                yield value
        elif isinstance(value, AwakenExecutionReceipt):
            yield from actions(value.actions)
        elif isinstance(value, tuple):
            for part in value:
                yield from actions(part)

    def instrument(call):
        @wraps(call)
        def invoke(*args, **kwargs):
            nonlocal nested
            # Keep compound helpers as one scope. Exact filter inputs are
            # recorded as they return, even if the final observation fails.
            if nested:
                return call(*args, **kwargs)
            record = current_record()
            taps = (record or {}).get('native_taps')
            before = len(taps) if isinstance(taps, list) else None
            nested = True
            try:
                result = call(*args, **kwargs)
            finally:
                nested = False
            if before is not None and current_record() is record and len(taps) > before:
                try:
                    receipts = tuple(actions(result))
                    # Only accept a complete correspondence. The same object
                    # may already be recorded by the live EN callback.
                    if len(receipts) == len(taps) - before:
                        for receipt in receipts:
                            record_action_receipt(record, receipt, seen)
                except Exception as exc:
                    record.setdefault('action_recording_errors', []).append(type(exc).__name__)
            return result
        return invoke

    image_input = getattr(oracle, '_click_exact_image', None)
    if callable(image_input):
        @wraps(image_input)
        def record_filter_input(*args, **kwargs):
            record = current_record() if nested else None
            taps = record.get('native_taps') if record else None
            before = len(taps) if isinstance(taps, list) else None
            result = image_input(*args, **kwargs)
            if (before is not None and current_record() is record and len(taps) == before + 1
                    and isinstance(result, ActionReceipt) and result.semantic_id.startswith((
                        'enhancement/dock/filter/', 'enhancement/dock/favourite/', 'retirement/dock/filter/'))):
                record_action_receipt(record, result, seen)
            return result
        oracle._click_exact_image = record_filter_input

    for name in ('click_guild_exchange_item', 'click_operation_siren_mission_overview',
                 'set_enhancement_dock_favourite', 'set_enhancement_dock_filter',
                 '_click_enhancement_card', '_click_enhancement_tab', '_click_enhancement_control',
                 'return_to_enhancement_dock', '_confirm_temporary_ship', 'set_awaken_dock_filter',
                 'open_awaken_dock_candidate', 'open_awaken_confirmation',
                 'cancel_awaken_confirmation', 'commit_awaken_confirmation',
                 'return_from_awaken_detail_to_dock', 'reset_enhancement_dock',
                 'return_from_awaken_dock_to_main'):
        call = getattr(oracle, name, None)
        if callable(call):
            setattr(oracle, name, instrument(call))


def record_session_shipyard(session, current_record, seen):
    """Preserve each ALAS strengthening attempt before its finally block clears it."""
    def instrument(kind, end):
        def invoke():
            record = current_record()
            if record is not None and record.get('command') == 'shipyard':
                try:
                    context = getattr(session.adapter, '_shipyard_' + kind + '_context', None)
                    if context is not None:
                        for phase in ('submit', 'confirm'):
                            record_action_receipt(record, context.get(phase), seen)
                        after = context.get('after')
                        record.setdefault('shipyard_attempts', []).append({
                            'kind': kind,
                            'before': encode_receipt_value(context['before']),
                            'submitted': context.get('submit') is not None,
                            'confirmed': context.get('confirm') is not None,
                            'verified': bool(context.get('completed') and after is not None),
                            'after': encode_receipt_value(after),
                        })
                except Exception as exc:
                    record.setdefault('shipyard_recording_errors', []).append(str(exc))
            return end()
        return invoke

    for kind in ('purchase', 'blueprint_use'):
        name = 'end_shipyard_' + kind
        end = getattr(session, name, None)
        if callable(end):
            setattr(session, name, instrument(kind, end))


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


def log_shop_purchases(record, logger):
    """Report the actual debit only when the card and the balances were reconciled."""
    currencies = {'Coins': '物资', 'Gems': '钻石', 'Merit': '功勋', 'GuildCoins': '舰队币',
                  'Core': '核心数据', 'Medal': '勋章'}
    for order in record.get('shop_purchases', ()):
        try:
            if order.get('verified') is True:
                label = order['display_name']
                if not re.fullmatch(r'[一-鿿A-Za-z0-9Ⅱ・]{1,40}', label):
                    label = order['item']
                currency = currencies[order['currency']]
                logger.info(f"商店已核实兑换 {label} × {order['amount']}，消耗 {order['total']} {currency}，"
                            f"余额 {order['balance_before']} → {order['balance_after']}")
            elif order.get('pending'):
                logger.warning('商店扣费待核实，已保留回执，请检查商品和余额，未重复提交')
        except Exception as exc:
            # A logging failure cannot justify a second purchase.
            record.setdefault('action_recording_errors', []).append(type(exc).__name__)


def _warn_mission_overflow(message):
    # The standalone runner can be loaded before the ALAS environment.
    from module.logger import logger
    logger.warning(message)


def recorded_click(call, current_record, seen, *, session=None, warn=_warn_mission_overflow):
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
                    from alas_headless.oracle.mission import MissionOverflowUnconfirmed
                    if isinstance(exc, MissionOverflowUnconfirmed):
                        record['unconfirmed_mission_overflow'] = dict(
                            generation=exc.generation, overflow_items=exc.overflow_items, verified=False)
                        if warn is not None:
                            rows = '、'.join(f'{title} × {count}' for title, count in exc.overflow_items)
                            try:
                                warn(f'任务奖励超出上限，游戏提示无法获得 {rows}。确认结果未核实，未重复提交')
                            except Exception as warning_error:
                                record.setdefault('action_recording_errors', []).append(type(warning_error).__name__)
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
        previous_count = len(seen)
        record_action_receipt(record, receipt, seen)
        if (warn is not None and record is not None and len(seen) > previous_count
                and getattr(receipt, 'semantic_id', None) == 'task/overflow/confirm'):
            try:
                rows = '、'.join(f'{title} × {count}' for title, count in receipt.overflow_items)
                warn(f'任务奖励超出上限，游戏提示无法获得 {rows}。ALAS 已确认继续领取')
            except Exception as exc:
                # A logging failure must never repeat a confirmed action.
                record.setdefault('action_recording_errors', []).append(type(exc).__name__)
        if (record is not None and session is not None
                and getattr(receipt, 'semantic_id', None) == 'meta/dossier/auto/confirm'):
            try:
                record.setdefault('meta_dossier_auto_costs', []).append(
                    dict(session.open().oracle.last_meta_dossier_auto_costs))
            except Exception as diagnostic_error:
                record['meta_cost_recording_error'] = str(diagnostic_error)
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
    recovery.add_argument('--restart-before-loop', nargs='?', const='always', choices=('always', 'if-missing'),
                          help='Bare flag forces native Restart. Use if-missing to attach to an active client.')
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
    startup_policy = args.restart_before_loop
    args.restart_before_loop = startup_policy == 'always'
    args.continue_after_failure = args.continuous or args.continue_after_failure
    if (args.runtime_config and args.continuous and not args.budget
            and args.opsi_limits is None and args.campaign_run_limit is None):
        args.native_task_settings = True
    if startup_policy == 'if-missing' and not (args.runtime_config and args.continuous and args.native_task_settings):
        parser.error('if-missing requires a managed native schedule')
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
    import alas_headless.idle_recovery as idle_recovery
    resume_token = os.environ.pop(idle_recovery.ENV, None)
    launch_id = os.environ.pop(idle_recovery.LAUNCH_ENV, "")
    resume_marker = None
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
    if runtime_path and not (args.persistent_config and stop_file and
                             (args.restart_before_loop or (args.native_task_settings and
                              not args.login_before_loop and not args.resume_task))):
        parser.error('managed launch requires persistent config, stop file and native scheduling or explicit restart')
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
        if resume_token is not None:
            if (not runtime or not args.continuous or not args.native_task_settings
                    or args.restart_before_loop or args.login_before_loop or args.resume_task):
                raise ValueError('仅允许接续等待中的原生调度')
            resume_marker = idle_recovery.consume_request(
                resume_token, runtime_path.parent, output, args.persistent_config,
                hashlib.sha256(source_raw).hexdigest())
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

    def cancelled():
        if stop_file and stop_file.is_file():
            reason = 'stop-file'
        elif args.stop_at is not None and time.time() >= args.stop_at.timestamp():
            reason = 'deadline'
        else:
            return False
        result['cooperative_stop_request'].setdefault('reason', reason)
        result['stopped_before_loop'] = True
        return True

    try:
        if runtime:
            result['project'] = {}
            if en_profile:
                result['en_events'] = en_profile.events
            save()
            from alas_headless.config_sync import PROTOCOL
            write_scheduler_receipt(runtime_path.parent / 'operator-current.json', {
                'pid': os.getpid(), 'output': str(output), 'stop_file': str(stop_file),
                **({'launch_id': launch_id, 'parent_pid': os.getppid()} if launch_id else {}),
                'run_config': name, 'serial': runtime.serial,
                'config_sync': PROTOCOL if args.native_task_settings else None,
            })
            if resume_marker is not None:
                result['worker_recovery'] = {'status': 'checking'}
            host.enter_context(managed_project(runtime, result['project'], disconnect_owned=en_profile is not None,
                                               require_running=resume_marker is not None))
            if cancelled():
                return 1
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
        if args.native_task_settings and runtime and runtime.package == 'com.bilibili.azurlane':
            from module.handler.info_handler import InfoHandler
            from alas_headless.adapter.item_expiry import installed_item_expiry
            owner.enter_context(installed_item_expiry(InfoHandler, lambda: session))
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
        # Mark each reader in place. A registry of readers keeps every old
        # client, its bound methods and its last UI alive across Restart.
        instrumented = object()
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
            if getattr(session, '_scheduler_recording_owner', None) is not instrumented:
                if runtime and args.native_task_settings and (factory := getattr(session, "_runtime_handle_factory", None)):
                    factory.startup_poll = managed_startup_poll(app.stop_event, lambda: current)
                    if getattr(runtime, 'desktop_machine', {}).get('kind') == 'mumu':
                        factory.prefer_top_resumed()
                if opsi_limits:
                    bind_opsi_limits(session, opsi_limits, lambda: current,
                                     en_exchange_dir=(runtime_path.parent / 'en-exchanges'
                                                      if en_profile else None))
                session._scheduler_recording_owner = instrumented
                if monitor is not None:
                    monitor.bind(session)
                session.click = recorded_click(session.click, lambda: current, action_receipts_seen, session=session)
                record_session_click_ports(session, lambda: current, action_receipts_seen)
                record_session_retirements(session, lambda: current)
                record_session_enhancements(session, lambda: current)
                record_session_shipyard(session, lambda: current, action_receipts_seen)
                port_repair = getattr(session, 'click_operation_siren_port_repair', None)
                if callable(port_repair):
                    session.click_operation_siren_port_repair = recorded_click(
                        port_repair, lambda: current, action_receipts_seen, session=session)
                original_appear = session.appear
                def appear(button):
                    if runtime and args.native_task_settings:
                        poll_reward_stop(app.stop_event, current, button)
                    # LoginHandler can keep polling a modal without reaching
                    # ALAS' next task boundary. Honour a managed EN stop here.
                    if (en_profile and current and current['command'] == 'restart'
                            and app.stop_event.is_set()):
                        current.setdefault('startup_interrupted', 'stop')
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
            adapter = session.open()
            oracle = adapter.oracle
            if getattr(oracle, '_scheduler_recording_owner', None) is instrumented:
                return
            oracle._scheduler_recording_owner = instrumented
            record_direct_actions(adapter, lambda: current, action_receipts_seen)
            record_direct_oracle_actions(oracle, lambda: current, action_receipts_seen)
            record_storage_scrolls(oracle, lambda: current)
            original_state, original_tap, original_click = oracle.read_state, oracle._tap, oracle.click
            original_ui = oracle.read_ui_state
            input_semantic_target = None
            guild_node_probe = False
            last_guild_ui = None
            commission_probe_owner = None

            def release_observations():
                nonlocal commission_probe_owner, guild_node_probe, last_guild_ui
                commission_probe_owner = last_guild_ui = None
                guild_node_probe = False

            oracle._release_scheduler_observations = release_observations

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
                            frame_ui = getattr(getattr(adapter, '_commission_context', None), 'start_input_ui', None)
                            if frame_ui is None:
                                frame_ui = last_guild_ui
                            current['commission_start_observation'] = {
                                'scope': 'Existing pre-start and native post-start reads only; no extra request or input',
                                'input_generation': last_observed_state.generation,
                                'input_path': starts[0].path,
                                'pre_input_ui': (commission_start_ui_record(frame_ui) if frame_ui is not None
                                                 and frame_ui.generation == last_observed_state.generation else None),
                            }
                            current.setdefault('commission_start_observations', []).append(
                                current['commission_start_observation'])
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
            # ALAS calls the mission list oracle directly for checkout. Keep
            # the drag even if its postcondition later rules out a row tap.
            oracle._mission_action_sink = lambda receipt: record_action_receipt(
                current, receipt, action_receipts_seen)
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
            prior_receipts = {}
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
                                prior_receipts[key] = tuple(reader())
                                receipt_offsets[key] = len(prior_receipts[key])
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
                        if command == 'opsi_ash_beacon':
                            from module.os_ash.meta import OpsiAshBeacon
                            from module.ui.page import page_reward
                            from alas_headless.adapter.dossier_resume import installed_dossier_resume
                            task.enter_context(installed_dossier_resume(OpsiAshBeacon, session, page_reward))
                        if command == 'freebies':
                            from module.freebies import mail_white
                            from alas_headless.adapter.mail_selection import installed_mail_selection
                            setting_type = getattr(mail_white, 'MailSelectSetting', None)
                            task.enter_context(installed_mail_selection(setting_type, session))
                        if command == 'shop_once':
                            from module.shop.shop_guild import GuildShop_250814
                            from alas_headless.adapter.guild_clerk import installed_guild_clerk
                            task.enter_context(installed_guild_clerk(GuildShop_250814, session))
                        if command.startswith('opsi_'):
                            from module.os.camera import OSCamera
                            from module.exception import MapDetectionError
                            from alas_headless.adapter.opsi_camera import installed_opsi_camera
                            task.enter_context(installed_opsi_camera(OSCamera, session, MapDetectionError, current))
                        if command == 'opsi_shop':
                            from module.os_shop.port_shop import PortShop
                            from alas_headless.adapter.opsi_port_items import installed_port_shop
                            task.enter_context(installed_port_shop(PortShop, session))
                        if en_profile and command != 'restart':
                            task.enter_context(en_profile.daily_command(scheduled, command, app.config.data[scheduled]))
                        task.enter_context(native_task(session, current, runtime_path.parent / journal / name,
                                                       config=app.config))
                        if args.continuous and runtime and command == 'exercise':
                            task.enter_context(exercise_stop_boundary(session, current, app.stop_event, logger))
                        if args.continuous and runtime and command != 'restart':
                            from alas_headless.adapter.managed_recovery import managed_recovery
                            from module.exception import GamePageUnknownError, ScriptError
                            task.enter_context(managed_recovery(
                                app, session, runtime, current, runtime_path.parent / journal / name,
                                logger, GamePageUnknownError, script_error=ScriptError))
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
                if (isinstance(exc, SystemExit) and exc.code == 0 and app.stop_event.is_set()
                        and (current.get('startup_interrupted') or current.get('operator_interrupted'))):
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
                if args.native_task_settings and current.get('shop_purchases'):
                    log_shop_purchases(current, logger)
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
                    for key, previous in prior_receipts.items():
                        observed = getattr(session, key)()
                        offset = task_receipt_offset(previous, observed)
                        receipt_offsets[key] = offset
                        current[key] = encode_receipt_value(observed[offset:])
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
                if args.native_task_settings and args.continuous and args.persistent_config:
                    from alas_headless.recovery_evidence import compact_task
                    detail = scheduler_receipt_payload({'tasks': [current]})['tasks'][0]
                    result['tasks'][-1] = compact_task(output, len(result['tasks']), detail)
                    if result['tasks'][-1].get('archive_error'):
                        logger.warning('任务证据归档失败，完整内容仍保留在调度收据内')
                save()
                if args.native_task_settings and args.continuous:
                    # Drop only evidence that is now durably represented by
                    # this task. Keep unmatched camera attempts on any error.
                    if release := getattr(oracle, '_release_scheduler_observations', None):
                        release()
                    attempts = getattr(oracle, '_operation_siren_map_swipe_attempts', None)
                    if (isinstance(attempts, list) and 'opsi_map_swipe_attempts' in current
                            and len(attempts) == map_swipe_offset + len(current['opsi_map_swipe_attempts'])):
                        del attempts[map_swipe_offset:]
                    action_receipts_seen.clear()
                    last_observed_state = None
                current = None

        app.run = run
        if (args.native_task_settings and args.continuous and runtime
                and getattr(runtime, 'desktop_machine', {}).get('kind') == 'mumu'):
            idle_recovery.install_idle_checkpoint(app, result, lambda: session, runtime, output, isolation,
                                                  save, logger)
        if cancelled():
            return 1
        request_startup_task(app, args.resume_task)
        restart = args.restart_before_loop
        if runtime and args.native_task_settings and not restart:
            from alas_headless.instances.device import current_pid
            pid = current_pid(runtime)
            if resume_marker is not None and pid != resume_marker['game_pid']:
                raise RuntimeError('等待期间游戏进程已变化，未自动接续或重启')
            if pid is None:
                result['startup'] = {'mode': 'cold'}
                restart = True
                logger.info('游戏尚未启动，交给 ALAS Restart 登录')
            else:
                bind_runtime()
                main_campaign = source.get('Main', {}).get('Campaign', {})
                result['startup'] = verify_running_client(
                    runtime, session, pid, en_profile=en_profile, cn_server=args.cn_login_server,
                    cancelled=cancelled, waiting=logger.info,
                    main_stage=(main_campaign.get('Name') if main_campaign.get('Event') == 'campaign_main'
                                and main_campaign.get('Mode') == 'normal' else None))
                if cancelled():
                    return 1
                if resume_marker is not None:
                    idle_recovery.verify_reentry(session, runtime, resume_marker, result['startup'], app.stop_event)
                    if cancelled():
                        return 1
                    idle_recovery.restore_retry_state(resume_marker, isolation, result['worker_recovery'], logger)
                    result['worker_recovery']['status'] = 'verified'
                    logger.warning('等待期间调度进程意外退出，已核实原设备和母港，自动接续 ALAS 调度')
                restart = result['startup']['mode'] == 'restart'
                if restart:
                    reason = startup_restart_reason(result['startup']['reason'])
                    logger.info(f'{reason}，交给 ALAS Restart 登录')
                else:
                    logger.info(f'热启动：接管当前游戏进程 PID {pid}，保留原生调度顺序')
        result['startup_restart_requested'] = restart
        request_startup_restart(app, restart)
        if args.login_before_loop or result.get('startup', {}).get('mode') == 'login':
            result['startup_login_requested'] = True
            bind_runtime()
            resume_startup_login(app, True)
            if en_profile:
                result['startup']['en_home'] = en_profile.verify_home()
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
