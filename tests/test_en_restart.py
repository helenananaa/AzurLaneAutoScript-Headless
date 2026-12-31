from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from alas_headless.adapter.en_restart import (
    COMPONENT, PACKAGE, ROOT, SERVER_PATH, EnRestart, current_profile,
    home_ready, login_surface, restart_only_config,
)
from alas_headless.adapter.flows.login import LoginFlow
from alas_headless.oracle.errors import SemanticGateClosed
from alas_headless.oracle.transport import AdbObserverBridge


def settings():
    serial = "127.0.0.1:8091"
    runtime = NS(package=PACKAGE, component=COMPONENT, serial=serial, config=NS(
        project_instance="en-local", container_id="alas-redroid-wsl-en-local",
        image_manifest_digest="sha256:" + "1" * 64))
    profile = dict(instance="en-local", server="Washington", serial=serial,
                   image=runtime.config.image_manifest_digest, driver_revision="a" * 40,
                   hashes=dict.fromkeys(("apk", "il2cpp", "angle", "guest_egl", "bridge"), "0"*64))
    config = {"Alas": {"Emulator": dict(PackageName=PACKAGE, Serial=serial, AdbRestart=False),
                       "Optimization": {"WhenTaskQueueEmpty": "stay_there"}},
              "Restart": {"Scheduler": dict(Command="Restart", Enable=True)}}
    return profile, runtime, config, profile["driver_revision"]


def test_verify_home_needs_three_consecutive_unblocked_frames(monkeypatch):
    p = EnRestart.from_config(*settings())
    bridge = p.bridge = Mock(pid=9)
    p.events.append(dict(surface="server", pid=9))
    bridge._run.return_value = "vendor=Google Inc. (NULL) renderer=ANGLE (NULL, NULL, )"
    monkeypatch.setattr("alas_headless.adapter.en_restart.time.sleep", lambda _: None)

    def frame(generation, blocked):
        oracle = Mock()
        oracle._blocking_rules.return_value = ["loading"] if blocked else []
        return oracle, NS(generation=generation, buttons=[]), NS(images=[], snapshot={"age_ms": 10})

    bridge.frame.side_effect = [frame(g, g == 2) for g in range(1, 6)]
    assert [v["generation"] for v in p.verify_home()["frames"]] == [3, 4, 5]
    bridge.frame.side_effect = [frame(6, True), frame(6, False)]
    with pytest.raises(SemanticGateClosed, match="frozen"):
        p.verify_home()
    bridge.frame.side_effect = [frame(g, True) for g in range(7, 25)]
    with pytest.raises(SemanticGateClosed, match="blocked"):
        p.verify_home()


def views(server="Washington"):
    names = ["LoginUI2(Clone)", "repair_button", "background"]
    names += ["opBtn", "current_server"] if server else ["yostar_logout", "yostar_trans", "airi_login"]
    state = NS(generation=8, buttons=[NS(name=x, path=ROOT+"/"+x) for x in names])
    ui = NS(generation=8, texts=[], images=[NS(
        path=ROOT+"/background/press_to_login/press_to_login_bg", active_in_hierarchy=True)])
    if server:
        ui.texts.append(NS(path=SERVER_PATH, active_in_hierarchy=True, active_and_enabled=True,
                           text=server, truncated=False))
    return state, ui


@pytest.mark.parametrize("wrong", ["other_instance", "serial", "package", "server", "driver",
                                   "restart_adb", "extra_task", "image"])
def test_refuse_wrong_bundle(wrong):
    profile, runtime, config, revision = settings()
    if wrong == "other_instance":
        runtime.config.project_instance = "different"
    elif wrong == "serial":
        runtime.serial = "127.0.0.1:1234"
    elif wrong == "package":
        runtime.package = "com.bilibili.azurlane"
    elif wrong == "server":
        profile["server"] = "Amagi"
    elif wrong == "driver":
        revision = "f"*40
    elif wrong == "restart_adb":
        config["Alas"]["Emulator"]["AdbRestart"] = True
    elif wrong == "extra_task":
        config["Commission"] = {"Scheduler": {"Enable": True}}
    elif wrong == "image":
        profile["image"] = "sha256:" + "f"*64
    with pytest.raises(ValueError):
        EnRestart.from_config(profile, runtime, config, revision)


def test_profile_only_in_scope_and_separate_forward():
    p = EnRestart.from_config(*settings())
    with p.bind():
        assert current_profile.get() is p
        args = p.session_arguments(p.serial, {"driver_revision": p.revision})
        assert args["package"] == PACKAGE and args["required_primary_abi"] == "arm64-v8a"
        bridge = args["bridge_factory"](p.serial, PACKAGE)
        bridge._run = Mock(side_effect=["device", "123", "34567"])
        bridge.open()
        assert bridge._run.call_args.args[0][-1] == "localabstract:alas.g3.arm64.123"
        with pytest.raises(SemanticGateClosed):
            bridge.swipe(0, 0, 0, 0, 0)
        with pytest.raises(SemanticGateClosed):
            bridge.request("GET /v1/globe-port-input 1\n")
    assert current_profile.get() is None
    assert AdbObserverBridge._SOCKET_PREFIX == "localabstract:alas.g3."


def test_schema_forced_enables_only_suppressed_in_phase_one():
    class Config:
        data = {k: {"Scheduler": {"Enable": True}} for k in ("Restart", "Reward", "Commission", "Research")}
        modified = {"Restart.Scheduler.NextRun": "tomorrow"}

        def config_override(self):
            self.modified["Commission.Scheduler.Enable"] = True

    saved = Config.config_override
    config = Config()
    with restart_only_config(Config):
        config.config_override()
        assert config.modified == {"Restart.Scheduler.NextRun": "tomorrow"}
        assert [k for k,v in config.data.items() if v["Scheduler"]["Enable"]] == ["Restart"]
    assert Config.config_override is saved


@pytest.mark.parametrize("bad", ["Amagi", "truncated", "duplicate", "inactive", "mixed", "overlay"])
def test_server_gate(bad):
    state, ui = views()
    assert login_surface(state, ui, "Washington") == "server"
    assert login_surface(*views(None), "Washington") == "sdk"
    if bad == "truncated":
        ui.texts[0].truncated = True
    elif bad == "duplicate":
        ui.texts *= 2
    elif bad == "inactive":
        ui.texts[0].active_and_enabled = False
    elif bad == "mixed":
        ui.generation += 1
    elif bad == "overlay":
        state.buttons.append(NS(name="background", path="other"))
    else:
        ui.texts[0].text = bad
    with pytest.raises(SemanticGateClosed):
        login_surface(state, ui, "Washington")


def test_once_per_process_and_final_target_recheck():
    profile = EnRestart.from_config(*settings())
    bridge = profile.make_bridge(profile.serial, PACKAGE)
    bridge.pid = 311
    bridge.package_pid = lambda: 311
    bridge.foreground_component = lambda: COMPONENT
    reader = Mock()
    reader.main_page_visible.return_value = False
    reader._matches.return_value = ()
    reader._blocking_rules.return_value = ()
    reader._unique.return_value = NS(point=NS(x=11,y=13), actionable=True, path=ROOT)
    bridge.frame = lambda: (reader, *views())
    with patch.object(AdbObserverBridge, "tap") as send:
        with pytest.raises(SemanticGateClosed):
            bridge.tap(12,13)
        send.assert_not_called()
        bridge.tap(11,13)
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11,13)
        send.assert_called_once_with(11,13)


@pytest.mark.parametrize("tag", ["overlay/bulletin/close", "reward/award-info/close"])
def test_login_modal_needs_verified_server_and_unique_actionable_close(tag):
    from alas_headless.adapter.en_restart import BULLETIN_CLOSE
    profile = EnRestart.from_config(*settings())
    bridge = profile.make_bridge(profile.serial, PACKAGE)
    bridge.pid = 311
    bridge.package_pid = lambda: 311
    bridge.foreground_component = lambda: COMPONENT
    reader = Mock()
    reader._matches.side_effect = lambda state, key: key == tag
    reader._blocking_rules.return_value = ()
    target = NS(point=NS(x=11,y=13), actionable=False,
                path=BULLETIN_CLOSE if tag.startswith("overlay") else "award")
    reader._unique.return_value = target
    bridge.frame = lambda: (reader, *views())
    with patch.object(AdbObserverBridge, "tap") as send:
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        profile.events.append(dict(surface="server", pid=311))
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        target.actionable = True
        bridge.tap(11, 13)
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        send.assert_called_once_with(11, 13)


def test_post_login_event_back_only_on_uncovered_activity_page():
    from alas_headless.adapter.en_restart import ACTIVITY_BACK
    profile = EnRestart.from_config(*settings())
    bridge = profile.make_bridge(profile.serial, PACKAGE)
    bridge.pid = 311
    bridge.package_pid = lambda: 311
    bridge.foreground_component = lambda: COMPONENT
    reader = Mock()
    reader._matches.return_value = ()
    reader._blocking_rules.return_value = ()
    target = NS(point=NS(x=11, y=13), path=ACTIVITY_BACK)
    reader._unique.return_value = target
    state = NS(generation=9, buttons=[target])
    bridge.frame = lambda: (reader, state, NS(generation=9))
    with patch.object(AdbObserverBridge, "tap") as send:
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        profile.events.append(dict(surface="server", pid=311))
        state.buttons.append(NS(path="OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close"))
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        state.buttons.pop()
        reader.enabled.return_value = False
        with pytest.raises(SemanticGateClosed):
            bridge.tap(11, 13)
        reader.enabled.side_effect = lambda key: key == "event-list/page/back"
        with pytest.raises(SemanticGateClosed):
            bridge.tap(10, 13)
        send.assert_not_called()
        bridge.tap(11, 13)
        send.assert_called_once_with(11, 13)
        assert profile.events[-1]["surface"] == "activity_back"
        with pytest.raises(SemanticGateClosed, match="duplicate login input"):
            bridge.tap(11, 13)
        from alas_headless.adapter.en_restart import ACTIVITY_ROOT
        page = NS(path=ACTIVITY_ROOT + "adapt/pages/MonthSignPage(Clone)/items", active_in_hierarchy=True)
        state.buttons.append(page)
        state.generation = 10
        bridge.frame = lambda: (reader, state, NS(generation=state.generation))
        with pytest.raises(SemanticGateClosed, match="duplicate login input"):
            bridge.tap(11, 13)
        profile.events[-1]["page"] = "OtherPage(Clone)"
        bridge.tap(11, 13)
        assert profile.events[-1]["page"] == "MonthSignPage(Clone)"
        state.generation += 1
        with pytest.raises(SemanticGateClosed, match="duplicate login input"):
            bridge.tap(11, 13)
        state.buttons.append(NS(path=ACTIVITY_ROOT + "adapt/pages/OtherPage(Clone)/go", active_in_hierarchy=True))
        with pytest.raises(SemanticGateClosed, match="ambiguous activity pages"):
            bridge.tap(11, 13)
        assert send.call_count == 2


def test_ignore_home_beneath_loading_or_guild_notice():
    oracle = Mock()
    oracle.main_page_visible.return_value = True
    oracle.enabled.return_value = True
    for rule in ("loading", "guild-message"):
        oracle._blocking_rules.return_value = [rule]
        assert not home_ready(oracle, object())
    oracle._blocking_rules.return_value = []
    assert home_ready(oracle, object())


def test_login_observation_waits_for_complete_sdk_before_first_input():
    p = EnRestart.from_config(*settings())
    reader = Mock()
    state, ui = views(None)
    reader.read_state.return_value = state
    reader.read_ui_state.return_value = ui
    flow = LoginFlow(lambda: None, observation_oracle=lambda: reader, entry_observer=lambda: True)
    flow.begin(conflicting_flow_active=False)
    with p.bind():
        prompt = ui.images.pop()
        assert not flow.observe("LOGIN_CHECK")
        with pytest.raises(SemanticGateClosed, match="unreviewed SDK"):
            login_surface(state, ui, p.server)
        ui.images.append(prompt)
        button = state.buttons.pop()
        assert not flow.observe("LOGIN_CHECK")
        state.buttons.append(button)
        assert flow.observe("LOGIN_CHECK")
        assert not p.events


def test_login_handler_rechecks_server_after_sdk():
    p = EnRestart.from_config(*settings())
    reader = Mock()
    flow = LoginFlow(lambda:None, observation_oracle=lambda:reader, entry_observer=lambda:True)
    flow.begin(conflicting_flow_active=False)
    flow.click("LOGIN_CHECK")
    assert not flow.observe("LOGIN_CHECK")
    with p.bind():
        p.events.append(dict(surface="sdk"))
        reader.read_ui_state.return_value = views(None)[1]
        assert not flow.observe("LOGIN_CHECK")
        reader.read_ui_state.return_value = views("Sandy")[1]
        with pytest.raises(SemanticGateClosed):
            flow.observe("LOGIN_CHECK")
        reader.read_ui_state.return_value = views()[1]
        assert flow.observe("LOGIN_CHECK")
        p.events.append(dict(surface="server"))
        assert not flow.observe("LOGIN_CHECK")


def test_current_server_is_pinned_after_sdk_and_cannot_change():
    p = EnRestart.from_config(*settings())
    p.native_schedule, p.server = True, ""
    reader = Mock()
    flow = LoginFlow(lambda: None, observation_oracle=lambda: reader, entry_observer=lambda: True)
    flow.begin(conflicting_flow_active=False)
    flow.click("LOGIN_CHECK")
    with p.bind():
        p.events.append(dict(surface="sdk"))
        reader.read_ui_state.return_value = views(" ")[1]
        assert not flow.observe("LOGIN_CHECK") and not p.server
        ambiguous = views()[1]
        ambiguous.texts *= 2
        reader.read_ui_state.return_value = ambiguous
        with pytest.raises(SemanticGateClosed):
            flow.observe("LOGIN_CHECK")
        assert not p.server
        reader.read_ui_state.return_value = views()[1]
        assert flow.observe("LOGIN_CHECK") and p.server == "Washington"
        reader.read_ui_state.return_value = views("Sandy")[1]
        with pytest.raises(SemanticGateClosed):
            flow.observe("LOGIN_CHECK")


def test_native_en_schedule_uses_own_settings_and_still_requires_the_verified_device():
    profile, runtime, config, revision = settings()
    profile["daily_tasks"] = ["Exercise"]
    config["Alas"]["Optimization"]["WhenTaskQueueEmpty"] = "close_game"
    config["ShopFrequent"] = {"Scheduler": {"Enable": True, "Command": "ShopFrequent"}}
    config["Research"] = {"Scheduler": {"Enable": True, "Command": "Research"},
                          "Research": {"UseCube": "always"}}
    owner = EnRestart.from_config(profile, runtime, config, revision, native_schedule=True)
    with pytest.raises(SemanticGateClosed), owner.daily_command("Research", "research", config["Research"]):
        pytest.fail("unverified session")
    owner.bridge = NS(pid=91)
    owner.verified_pid = 91
    with owner.daily_command("Research", "research", config["Research"]):
        assert owner.active_command == "research"
    assert owner.active_command is None
    runtime.serial = "another-device"
    with pytest.raises(ValueError):
        EnRestart.from_config(profile, runtime, config, revision, native_schedule=True)


@pytest.mark.parametrize('case', ['duplicate', 'before-ready', 'interrupted', 'frozen', 'rewind',
                                  'different-state', 'different-time', 'changed-pid', 'changed-bridge'])
def test_home_wait_counts_only_distinct_consistent_generations(monkeypatch, case):
    p = EnRestart.from_config(*settings())
    bridge = p.bridge = Mock(pid=17)
    p.events.append(dict(surface='server', pid=17))
    p.verified_pid = 13
    bridge._run.return_value = 'vendor=Google Inc. (NULL) renderer=ANGLE (NULL, NULL, )'
    sleep = Mock()
    monkeypatch.setattr('alas_headless.adapter.en_restart.time.sleep', sleep)
    readings = [(50, True), (50, True), (51, True), (52, True)]
    if case == 'before-ready':
        readings = [(50, False), (50, False), (51, True), (52, True), (53, True)]
    if case == 'interrupted':
        readings = [(48, True), (49, False), *readings]
    if case == 'frozen':
        readings = [(50, True)] * 18
    if case == 'rewind':
        readings[1] = (49, True)
    if case == 'different-state':
        readings[1] = (50, False)
    pending = iter(enumerate(readings))

    def frame():
        i, (generation, ready) = next(pending)
        if i == 1 and case == 'changed-pid':
            bridge.pid = 18
        if i == 1 and case == 'changed-bridge':
            p.bridge = Mock(pid=17)
        stamp = generation * 20000000 + int(i == 1 and case == 'different-time')
        reader = Mock()
        reader._blocking_rules.return_value = [] if ready else ['loading']
        reader.enabled.return_value = reader.main_page_visible.return_value = True
        return (reader, NS(generation=generation, buttons=[]),
                NS(images=[], snapshot={'age_ms': i * 5, 'snapshot_monotonic_ns': stamp}))
    bridge.frame.side_effect = frame
    if case in ('duplicate', 'before-ready', 'interrupted'):
        result = p.verify_home()
        start = 51 if case == 'before-ready' else 50
        assert [entry['generation'] for entry in result['frames']] == [start, start+1, start+2]
        assert result['repeated_samples'] == 1 and p.verified_pid == 17
        assert sleep.call_count == len(readings) - 1
    else:
        with pytest.raises(SemanticGateClosed, match='process changed|frozen home'):
            p.verify_home()
        assert p.verified_pid is None
    bridge.tap.assert_not_called()
