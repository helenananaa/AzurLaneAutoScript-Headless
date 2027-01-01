"""Login regression cases for the oracle."""

import unittest
from unittest.mock import Mock
from alas_headless.semantic_oracle import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend,
    make_button,
    make_buttons,
    make_oracle,
    make_text,
    make_ui,
)
from tests.semantic_support.oracle_cases import SemanticOracleTestsSupport


class SemanticOracleTests(SemanticOracleTestsSupport, unittest.TestCase):
    def test_maintenance_probe_does_not_bind_absent_modal_to_previous_scene(self):
        backend = FakeBackend([])
        oracle = make_oracle(backend)
        oracle._stable_msgbox_ui_state = Mock(side_effect=SemanticGateClosed('Msgbox snapshots are not coherent'))
        self.assertFalse(oracle.server_maintenance_visible())
        oracle._stable_msgbox_ui_state.assert_not_called()
        self.assertEqual(backend.taps, [])

    def test_present_maintenance_control_still_requires_coherent_modal(self):
        backend = FakeBackend([make_button('custom_button_1(Clone)',
            'root/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)')])
        oracle = make_oracle(backend)
        oracle._stable_msgbox_ui_state = Mock(side_effect=SemanticGateClosed('Msgbox snapshots are not coherent'))
        with self.assertRaises(SemanticGateClosed):
            oracle.server_maintenance_visible()
        self.assertEqual(backend.taps, [])

    def test_login_data_expired_confirm_requires_exact_single_button_prompt(self):
        popup = "root/Overlay/UIMain/Msgbox(Clone)/window/"
        backend = FakeBackend(
            [
                make_button(
                    "custom_button_1(Clone)",
                    popup + "button_container/custom_button_1(Clone)",
                )
            ]
        )
        backend.ui = make_ui(
            [
                make_text("登录数据失效", popup + "msg_panel/content"),
                make_text(
                    "确 定",
                    popup + "button_container/custom_button_1(Clone)/pic",
                ),
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.enabled("overlay/login-data-expired/confirm"))
        receipt = oracle.click("overlay/login-data-expired/confirm")
        self.assertEqual(receipt.semantic_id, "overlay/login-data-expired/confirm")

        backend.ui["texts"][0]["text"] = "您在别处登录"
        self.assertTrue(oracle.enabled("overlay/login-data-expired/confirm"))

        backend.ui["texts"][0]["text"] = "是否购买资源？"
        self.assertFalse(oracle.enabled("overlay/login-data-expired/confirm"))

    def test_server_maintenance_accepts_exact_prompt_with_optional_cancel(self):
        popup = "root/Overlay/UIMain/Msgbox(Clone)/window/"
        backend = FakeBackend(
            [
                make_button(
                    "custom_button_1(Clone)",
                    popup + "button_container/custom_button_1(Clone)",
                )
            ]
        )
        backend.ui = make_ui(
            [
                make_text("服务器维护", popup + "msg_panel/content"),
                make_text(
                    "确 定",
                    popup + "button_container/custom_button_1(Clone)/pic",
                ),
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.server_maintenance_visible())
        self.assertEqual(backend.taps, [])

        backend.buttons['buttons'].append(make_button('custom_button_2(Clone)', popup+'button_container/custom_button_2(Clone)'))
        backend.buttons['button_count'] += 1
        backend.ui['texts'].append(make_text('取 消', popup+'button_container/custom_button_2(Clone)/pic'))
        backend.ui['text_count'] += 1
        self.assertTrue(oracle.server_maintenance_visible())
        self.assertEqual(backend.taps, [])

        backend.ui["texts"][0]["text"] = "是否购买资源？"
        self.assertFalse(oracle.server_maintenance_visible())

    def test_login_update_download_requires_exact_dialog(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
                make_button(
                    "action_button", dialog + "action_button", raycast_top=None
                ),
            ]
        )
        backend.ui = make_ui(
            [
                make_text(
                    "本次更新需要下载796.8MB的文件，是否继续更新？",
                    dialog + "content/Text",
                )
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.enabled("login/update/download"))
        receipt = oracle.click("login/update/download")
        self.assertEqual(receipt.semantic_id, "login/update/download")
        self.assertEqual(backend.taps, [(640, 360)])
        self.assertTrue(oracle._login_update_seen)

        backend.ui["texts"][0]["text"] = "是否购买资源？"
        self.assertFalse(oracle.enabled("login/update/download"))

    def test_login_update_download_accepts_top_raycast_and_rejects_obscured(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
                make_button(
                    "action_button", dialog + "action_button", raycast_top=True
                ),
            ]
        )
        backend.ui = make_ui(
            [
                make_text(
                    "本次更新需要下载215.6MB的文件，是否继续更新？",
                    dialog + "content/Text",
                )
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_download_available())
        self.assertEqual(
            oracle.click("login/update/download").semantic_id,
            "login/update/download",
        )

        backend.buttons["buttons"][1]["raycast_top"] = False
        self.assertFalse(oracle.login_update_download_available())
        backend.buttons["buttons"][1]["raycast_top"] = True
        backend.buttons["buttons"][0]["raycast_top"] = False
        self.assertFalse(oracle.login_update_download_available())

    def test_login_update_failed_files_allows_one_exact_typed_retry(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
                make_button("action_button", dialog + "action_button", raycast_top=True),
            ]
        )
        backend.ui = make_ui(
            [make_text("部分文件下载失败，是否重试？", dialog + "content/Text")]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_download_available())
        self.assertTrue(oracle.enabled("login/update/download"))
        self.assertEqual(oracle.click("login/update/download").path, dialog + "action_button")
        self.assertEqual(backend.taps, [(640, 360)])
        self.assertFalse(oracle.login_update_download_available())
        self.assertFalse(oracle.enabled("login/update/download"))

        fresh = make_oracle(backend)
        backend.ui["texts"][0]["text"] = "是否购买资源？"
        self.assertFalse(fresh.login_update_download_available())
        backend.ui["texts"][0]["text"] = "部分文件下载失败，是否重试？"
        backend.buttons["buttons"][1]["raycast_top"] = False
        self.assertFalse(fresh.login_update_download_available())

    def test_login_update_download_accepts_reviewed_maintenance_variants(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
                make_button(
                    "action_button", dialog + "action_button", raycast_top=None
                ),
            ]
        )
        backend.ui = make_ui([make_text("placeholder", dialog + "content/Text")])
        oracle = make_oracle(backend)

        accepted = (
            "您当前处于Wi-Fi下载环境下\n本次更新需要下载24GB的文件，是否继续更新？",
            "本次更新共需要下载982个文件，是否继续更新？",
            "本次更新共需要下载982的文件，是否继续更新？",
            "本次更新需要下载982文件（其中已选文件12，"
            "本地文件更新970），是否继续更新？",
            "本次更新需要下载796.8MB的文件，是否继续更新？\n（本次更新可以后台下载）",
            "本次更新需要下载的资源大小约为796.8MB（建议在WIFI环境下下载）",
        )
        for content in accepted:
            with self.subTest(content=content):
                backend.ui["texts"][0]["text"] = content
                self.assertTrue(oracle.login_update_download_available())

        rejected = (
            "您当前处于移动网络下载环境下\n本次更新需要下载24GB的文件，是否继续更新？",
            "您当前处于Wi-Fi下载环境下\n是否购买资源？",
            "检测到版本更新，需要手动下载更新包，是否前往下载？",
            "是否下载Live2D资源，资源大小约为796.8MB",
            "下载完整资源 (796.8MB)",
        )
        for content in rejected:
            with self.subTest(content=content):
                backend.ui["texts"][0]["text"] = content
                self.assertFalse(oracle.login_update_download_available())

    def test_wifi_download_confirmation_preserves_typed_input_boundary(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend([
            make_button("exit_button", dialog + "exit_button", raycast_top=None),
            make_button("action_button", dialog + "action_button", raycast_top=True),
        ])
        backend.ui = make_ui([
            make_text("您当前处于Wi-Fi下载环境下\n本次更新需要下载24GB的文件，是否继续更新？",
                      dialog + "content/Text"),
            make_text("正在检查更新...", "root/Overlay/UIMain/UpdatePanel/progressInfo"),
        ])
        oracle = make_oracle(backend)
        self.assertFalse(oracle.login_update_in_progress())
        self.assertEqual(oracle.click("login/update/download").path, dialog + "action_button")
        self.assertEqual(backend.taps, [(640, 360)])
        backend.ui["texts"][0]["text"] = "您当前处于Wi-Fi下载环境下\n是否购买资源？"
        with self.assertRaises(SemanticGateClosed):
            oracle.click("login/update/download")
        self.assertEqual(backend.taps, [(640, 360)])

    def test_minimum_resource_download_requires_complete_wifi_prompt(self):
        dialog = "OverlayCamera/Overlay/UIMain/DialogPanel/dialog/"
        prompt = (
            "您当前处于Wi-Fi下载环境下\n最小资源包需要下载88MB的文件，是否继续下载？\r\n"
            "下载完成后，剩余基础资源213.1KB将在游玩过程中自动下载，可前往设置-资源-资源管理界面查看下载进度"
        )
        backend = FakeBackend([
            make_button("exit_button", dialog + "exit_button", raycast_top=None),
            make_button("action_button", dialog + "action_button", raycast_top=True),
        ])
        backend.ui = make_ui([
            make_text(prompt, dialog + "content/Text"),
            make_text("正在下载资源配置文件:splitpack/group_default_res",
                      "OverlayCamera/Overlay/UIMain/UpdatePanel/progressInfo"),
        ])
        oracle = make_oracle(backend)
        for invalid in (
            prompt.replace("Wi-Fi", "移动网络"),
            prompt.replace("最小资源包", "完整资源包"),
            prompt.replace("88MB", "0MB"),
            prompt.replace("213.1KB", "未知"),
            prompt.split("\r")[0],
            prompt + "是否购买资源？",
        ):
            with self.subTest(invalid=invalid):
                backend.ui["texts"][0]["text"] = invalid
                self.assertFalse(oracle.login_update_download_available())
                self.assertFalse(oracle.login_update_in_progress())
                self.assertFalse(oracle._login_update_seen)
                with self.assertRaises(SemanticGateClosed):
                    oracle.click("login/update/download")
        backend.ui["texts"][0]["text"] = prompt
        backend.buttons["buttons"][1]["raycast_top"] = False
        self.assertFalse(oracle.login_update_download_available())
        backend.buttons["buttons"][1]["raycast_top"] = True
        self.assertFalse(backend.taps)
        self.assertTrue(oracle.login_update_download_available())
        self.assertFalse(oracle.login_update_in_progress())
        self.assertEqual(oracle.click("login/update/download").path, dialog + "action_button")
        self.assertEqual(len(backend.taps), 1)

    def test_login_update_progress_uses_exact_typed_status(self):
        backend = FakeBackend([])
        backend.ui = make_ui(
            [
                make_text(
                    "正在下载更新:进度103.2MB/796.8MB  总共982个  "
                    "已完成426个  失败0个  速度3.63MB/S",
                    "root/Overlay/UIMain/UpdatePanel/progressInfo",
                )
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_in_progress())
        backend.ui["texts"][0]["text"] = "正在下载未知文件"
        self.assertFalse(oracle.login_update_in_progress())

    def test_stale_login_update_panel_is_passive_and_path_exact(self):
        backend = FakeBackend([])
        backend.ui = make_ui(
            [
                make_text(
                    "正在检查更新...",
                    "root/Overlay/UIMain/UpdatePanel/progressInfo",
                )
            ],
            age_ms=3_000,
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.stale_login_update_in_progress())
        self.assertEqual(backend.taps, [])
        self.assertFalse(oracle._login_update_seen)

        backend.ui["texts"][0]["text"] = "decode-lost-status"
        self.assertTrue(oracle.stale_login_update_in_progress())
        backend.ui["texts"][0]["text"] = ""
        self.assertFalse(oracle.stale_login_update_in_progress())
        backend.ui["texts"][0]["text"] = "正在检查更新..."
        backend.ui["age_ms"] = 20
        # A fresh UpdatePanel cannot make passive waiting unsafe when the
        # separately published state frame is stale. It admits no input.
        self.assertTrue(oracle.stale_login_update_in_progress())
        self.assertFalse(oracle._login_update_seen)
        self.assertEqual(backend.taps, [])

    def test_login_update_download_prompt_wins_over_background_check_status(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
                make_button(
                    "action_button", dialog + "action_button", raycast_top=None
                ),
            ]
        )
        backend.ui = make_ui(
            [
                make_text(
                    "本次更新需要下载115.5MB的文件，是否继续更新？",
                    dialog + "content/Text",
                ),
                make_text(
                    "正在检查更新...",
                    "root/Overlay/UIMain/UpdatePanel/progressInfo",
                ),
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_download_available())
        self.assertFalse(oracle.login_update_restart_prompt_available())
        self.assertFalse(oracle.login_update_in_progress())

    def test_login_update_lifecycle_accepts_exact_check_and_completion_states(self):
        backend = FakeBackend([])
        backend.ui = make_ui(
            [
                make_text(
                    "正在检查更新...", "root/Overlay/UIMain/UpdatePanel/progressInfo"
                )
            ]
        )
        oracle = make_oracle(backend)

        accepted = (
            "正在检查更新...",
            "正在获取最新版本...",
            "正在检查资源配置文件",
            "正在下载资源配置文件:hashes.csv",
            "校验中：100%",
            "正在下载hashes.csv(12/982)",
        )
        for content in accepted:
            with self.subTest(content=content):
                backend.ui["texts"][0]["text"] = content
                self.assertTrue(oracle.login_update_in_progress())

        backend.ui["texts"][0]["text"] = "正在进入游戏..."
        self.assertFalse(oracle.login_update_in_progress())

    def test_update_completion_waits_for_client_transition_without_cold_restart(self):
        backend = FakeBackend([])
        backend.ui = make_ui(
            [
                make_text(
                    "更新完成，正在进入游戏...",
                    "root/Overlay/UIMain/UpdatePanel/progressInfo",
                )
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_in_progress())
        self.assertFalse(oracle.login_update_restart_required())
        self.assertEqual(backend.taps, [])

    def test_explicit_update_restart_msgbox_clicks_only_exact_prompt(self):
        popup = "root/Overlay/UIMain/Msgbox(Clone)/window/"
        backend = FakeBackend(
            [
                make_button(
                    "custom_button_1(Clone)",
                    popup + "button_container/custom_button_1(Clone)",
                    raycast_top=None,
                )
            ]
        )
        backend.ui = make_ui(
            [
                make_text("更新完成，请重启游戏", popup + "msg_panel/content"),
                make_text(
                    "重启游戏",
                    popup + "button_container/custom_button_1(Clone)/pic",
                ),
            ]
        )
        oracle = make_oracle(backend)

        self.assertTrue(oracle.login_update_restart_prompt_available())
        receipt = oracle.click_login_update_restart_prompt()
        self.assertEqual(receipt.semantic_id, "login/update/restart-msgbox")
        self.assertEqual(backend.taps, [(640, 360)])

        backend.ui["texts"][0]["text"] = "是否购买资源？"
        with self.assertRaisesRegex(SemanticGateClosed, "incomplete"):
            oracle.login_update_restart_prompt_available()

    def test_explicit_update_restart_dialog_rejects_cancelable_surface(self):
        dialog = "root/Overlay/UIMain/DialogPanel/dialog/"
        backend = FakeBackend(
            [
                make_button(
                    "action_button", dialog + "action_button", raycast_top=None
                ),
                make_button("exit_button", dialog + "exit_button", raycast_top=None),
            ]
        )
        backend.ui = make_ui(
            [
                make_text("热更新完成，需要重启游戏", dialog + "content/Text"),
                make_text("确定", dialog + "action_button/Text"),
            ]
        )
        oracle = make_oracle(backend)

        with self.assertRaisesRegex(SemanticGateClosed, "incomplete"):
            oracle.login_update_restart_prompt_available()

    def test_completed_login_update_requires_one_exact_cold_restart(self):
        backend = FakeBackend([])
        backend.ui = make_ui(
            [
                make_text(
                    "正在下载更新:进度796.8MB/796.8MB  总共982个  "
                    "已完成982个  失败0个  速度3.63MB/S",
                    "root/Overlay/UIMain/UpdatePanel/progressInfo",
                )
            ]
        )
        oracle = make_oracle(backend)
        self.assertTrue(oracle.login_update_in_progress())

        backend.buttons = make_buttons(
            [
                make_button(
                    "opening(Clone)",
                    "root/OverlayCamera/Overlay/UIMain/opening(Clone)",
                    bounds={"left": 0, "top": 0, "right": 1280, "bottom": 720},
                    raycast_top=None,
                ),
                make_button(
                    "LoginUI2(Clone)",
                    "root/UICamera/Canvas/UIMain/LoginUI2(Clone)",
                    bounds={"left": 0, "top": 0, "right": 1280, "bottom": 720},
                    raycast_top=False,
                ),
            ]
        )
        backend.ui = make_ui(
            [
                make_text(
                    "点击更换",
                    "root/UICamera/Canvas/UIMain/LoginUI2(Clone)/adapt/"
                    "current_server/Text",
                ),
                make_text(
                    "ver 9.7.324",
                    "root/UICamera/Canvas/UIMain/LoginUI2(Clone)/adapt/version",
                ),
            ]
        )

        login_texts = backend.ui['texts']
        server_path = 'root/UICamera/Canvas/UIMain/LoginUI2(Clone)/adapt/current_server/server_name'
        cases = (
            ('absent', [], True),
            ('empty', [make_text('', server_path)], True),
            ('whitespace', [make_text('  ', server_path)], True),
            ('selected-server', [make_text('海域二区', server_path)], False),
            ('duplicate-empty', [make_text('', server_path), make_text('', server_path)], False),
            ('truncated-empty', [dict(make_text('', server_path), flags=271 | 0x10)], False),
        )
        for name, labels, expected in cases:
            with self.subTest(name=name):
                backend.ui = make_ui([make_text('正在检查更新...', 'root/Overlay/UIMain/UpdatePanel/progressInfo')])
                oracle = make_oracle(backend)
                self.assertTrue(oracle.login_update_in_progress())
                backend.ui = make_ui(login_texts + labels)
                self.assertEqual(oracle.login_update_restart_required(), expected, name)
                self.assertFalse(oracle.login_update_restart_required())
                # The same opening surface during ordinary startup has no
                # observed update and must not request a cold restart.
                self.assertFalse(make_oracle(backend).login_update_restart_required())
