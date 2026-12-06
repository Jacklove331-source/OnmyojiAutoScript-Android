"""回归单测：Kotlin ShellResult getOutput() 兼容 + 悬赏封印误触与退出修复。"""
from __future__ import annotations

import unittest
from unittest import mock

from oas_mobile import asset_monitor, bridge, scheduler


class _JavaOnlyShellResult:
    """模拟 Chaquopy 暴露 Kotlin data class：只提供 getOutput()/getCode()，无 .output/.code 属性。"""

    def __init__(self, code: int, output: str):
        self._code = code
        self._output = output

    def getCode(self) -> int:
        return self._code

    def getOutput(self) -> str:
        return self._output


class WantedPanelAndBridgeTests(unittest.TestCase):
    def test_task_package_uses_only_unambiguous_launcher(self) -> None:
        official = "com.netease.onmyoji"
        cps = official + ".wyzymnqsd_cps"
        fake_shizuku = mock.Mock()
        available = {official, cps}
        fake_shizuku.resolveLauncherActivity.side_effect = (
            lambda package: f"{package}/.Client" if package in available else ""
        )
        with (
            mock.patch.object(bridge, "_SHIZUKU", fake_shizuku),
            mock.patch.object(bridge, "_TARGET_PACKAGE", official),
            mock.patch.object(bridge, "_PREFERRED_TARGET_PACKAGE", ""),
        ):
            self.assertEqual(bridge.resolve_task_package(cps, desktop_imported=True), cps)
            bridge.set_target_package(cps, remember=False)
            with self.assertRaisesRegex(RuntimeError, "多个"):
                bridge.resolve_task_package("auto")
            bridge.set_target_package(official)
            self.assertEqual(bridge.resolve_task_package("auto"), official)

            available.remove(cps)
            self.assertEqual(bridge.resolve_task_package(cps, desktop_imported=True), official)
            with self.assertRaisesRegex(RuntimeError, "指定的客户端不可启动"):
                bridge.resolve_task_package(cps)
            available.add(official + ".mi")
            with self.assertRaisesRegex(RuntimeError, "多个"):
                bridge.resolve_task_package(cps, desktop_imported=True)
            available.clear()
            with self.assertRaisesRegex(RuntimeError, "未找到"):
                bridge.resolve_task_package("auto")

    def test_rejected_main_launch_does_not_wait_for_process(self) -> None:
        package = "com.netease.onmyoji.wyzymnqsd_cps"
        fake_shizuku = mock.Mock()
        fake_shizuku.launchOnDisplay.return_value = False
        with (
            mock.patch.object(bridge, "_SHIZUKU", fake_shizuku),
            mock.patch.object(bridge, "game_running", return_value=False) as running,
            mock.patch.object(bridge.time, "sleep") as sleep,
        ):
            self.assertFalse(bridge.ensure_game_started(package))
        fake_shizuku.launchOnDisplay.assert_called_once_with(package, -1)
        running.assert_called_once_with(package)
        sleep.assert_not_called()

    def test_game_running_reads_kotlin_get_output(self) -> None:
        fake_shizuku = mock.Mock()
        fake_shizuku.exec.side_effect = lambda cmd, timeout=5000: (
            _JavaOnlyShellResult(0, "14823\n") if cmd.startswith("pidof") else _JavaOnlyShellResult(0, "")
        )
        with mock.patch.object(bridge, "_SHIZUKU", fake_shizuku):
            self.assertTrue(bridge.game_running("com.netease.onmyoji"))

    def test_game_running_does_not_treat_shell_errors_as_process_ids(self) -> None:
        fake_shizuku = mock.Mock()
        fake_shizuku.exec.return_value = _JavaOnlyShellResult(-1, "shizuku permission not granted")
        with mock.patch.object(bridge, "_SHIZUKU", fake_shizuku):
            self.assertFalse(bridge.game_running("com.netease.onmyoji"))

    def test_game_running_falls_back_to_ps_when_pidof_empty(self) -> None:
        fake_shizuku = mock.Mock()
        fake_shizuku.exec.side_effect = lambda cmd, timeout=5000: (
            _JavaOnlyShellResult(1, "")
            if cmd.startswith("pidof")
            else _JavaOnlyShellResult(0, "com.netease.onmyoji\n")
        )
        with mock.patch.object(bridge, "_SHIZUKU", fake_shizuku):
            self.assertTrue(bridge.game_running("com.netease.onmyoji"))

    def test_try_return_to_courtyard_closes_wanted_panel_top_right_x(self) -> None:
        taps: list[tuple[int, int]] = []
        fake_bridge = mock.Mock()
        fake_bridge.display_tap.side_effect = lambda disp, x, y: taps.append((x, y))

        wanted_rows = [
            {"text": "悬赏封印", "x": 580, "y": 40, "w": 120, "h": 30},
            {"text": "一键追踪", "x": 1140, "y": 600, "w": 90, "h": 40},
        ]
        courtyard_rows = [
            {"text": "探索", "x": 500, "y": 300, "w": 50, "h": 20},
            {"text": "商店", "x": 700, "y": 640, "w": 50, "h": 20},
        ]

        with (
            mock.patch.object(asset_monitor, "_capture_rgb", return_value=(object(), (1600, 900))),
            mock.patch.object(asset_monitor, "_ocr_rows_1280", return_value=courtyard_rows),
            mock.patch.object(asset_monitor, "_is_courtyard_frame", side_effect=[False, True, True]),
            mock.patch.object(asset_monitor.time, "sleep"),
        ):
            _, _, _, ok = asset_monitor._try_return_to_courtyard(
                fake_bridge, 11, object(), (1600, 900), wanted_rows, max_taps=2
            )
        self.assertTrue(ok)
        # 1215/1280 * 1600 = 1519, 108/720 * 900 = 135
        self.assertEqual(taps, [(1519, 135)])

    def test_idle_close_force_stops_even_if_game_running_false_when_vd_running(self) -> None:
        shell_cmds: list[str] = []
        idle_state = {"closed": False}
        with (
            mock.patch.object(scheduler, "_idle_close_policy", return_value=(True, 60)),
            mock.patch.object(bridge, "target_package", return_value="com.netease.onmyoji"),
            mock.patch.object(bridge, "game_running", return_value=False),
            mock.patch.object(bridge, "vdstream_running", return_value=True),
            mock.patch.object(bridge, "vdstream_stop", return_value=True) as stop_vd,
            mock.patch("oas_mobile.shizuku_exec.exec_shell", side_effect=lambda cmd: shell_cmds.append(cmd)),
        ):
            closed = scheduler._close_game_for_idle("oas1", 300.0, idle_state)
        self.assertTrue(closed)
        self.assertEqual(shell_cmds, ["am force-stop com.netease.onmyoji"])
        stop_vd.assert_called_once()

    def test_game_running_uses_vdstream_target_on_display_fallback(self) -> None:
        with (
            mock.patch.object(bridge, "_SHIZUKU", None),
            mock.patch.object(bridge, "vdstream_running", return_value=True),
            mock.patch.object(
                bridge,
                "vdstream_info",
                return_value={"target_on_display": True, "target_package": "com.netease.onmyoji"},
            ),
        ):
            self.assertTrue(bridge.game_running("com.netease.onmyoji"))

    def test_collective_modal_is_not_misidentified_as_android_exit_prompt(self) -> None:
        from tasks.GameUi.navigator import GameUi

        nav = object.__new__(GameUi)
        text = "战、阴界之门、道馆、狭间暗域、首领退治、宴会今日已完成0次进行中"
        self.assertTrue(nav._is_false_positive_exit_prompt(text))
        self.assertTrue(nav._is_collective_missions_modal(text))
        self.assertFalse(nav._is_false_positive_exit_prompt("确认退出游戏吗？"))
        self.assertFalse(nav._is_collective_missions_modal("确认退出游戏吗？"))

    def test_device_auto_recovers_background_display_when_shizuku_alive(self) -> None:
        from module.device.device import Device

        dev = object.__new__(Device)
        dev._target_package = "com.netease.onmyoji"
        dev._display_id = -1
        dev._native_frame_id = 99
        dev._last_vd_recover_at = 0.0

        with (
            mock.patch("module.device.device.bridge.shizuku_available", return_value=True),
            mock.patch("module.device.device.bridge.vdstream_running", side_effect=[False, True]),
            mock.patch("module.device.device.bridge.vdstream_start", return_value=True) as start_vd,
            mock.patch("module.device.device.bridge.display_ensure_app", return_value=31),
        ):
            disp = dev._try_recover_background_display()
        self.assertEqual(disp, 31)
        self.assertEqual(dev._display_id, 31)
        self.assertEqual(dev._native_frame_id, -1)
        start_vd.assert_called_once()

    def test_evozone_and_collective_imports_and_ap_supply_close(self) -> None:
        import numpy as np
        from tasks.EvoZone import script_task as evozone_mod
        from tasks.CollectiveMissions import script_task as cm_mod
        from tasks.KekkaiUtilize import script_task as ku_mod
        from tasks.GameUi.navigator import GameUi

        self.assertTrue(hasattr(evozone_mod, "Timer"))
        self.assertTrue(hasattr(cm_mod, "ScriptTask"))
        self.assertTrue(hasattr(ku_mod, "ScriptTask"))
        self.assertTrue(hasattr(GameUi, "O_IN_GAME_EXIT_OK"))
        self.assertTrue(hasattr(GameUi, "O_AP_SUPPLY_TITLE"))

        # 验证无红叉像素预筛时跳过重型 OCR（省电降发热），有红叉时才 OCR 并点右上角 X (1188, 82)
        clicks: list[tuple[int, int]] = []
        nav = object.__new__(GameUi)
        nav.device = mock.Mock()
        nav.device.is_desktop = False
        black_img = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertFalse(GameUi._has_ap_supply_close_red_badge(black_img))
        red_badge_img = black_img.copy()
        red_badge_img[68:96, 1174:1202] = (200, 55, 50)
        self.assertTrue(GameUi._has_ap_supply_close_red_badge(red_badge_img))

        nav.device.image = red_badge_img
        nav.device.app_lost_login.return_value = False
        nav.device.click.side_effect = lambda x, y, **kw: clicks.append((x, y))
        nav.maybe_screenshot = mock.Mock()
        nav.ocr_appear = mock.Mock(return_value=False)
        nav._record_unknown_close_event = mock.Mock()
        with (
            mock.patch.object(GameUi.O_AP_SUPPLY_TITLE, "ocr", return_value="体力补给推荐"),
            mock.patch("tasks.GameUi.navigator.time.sleep"),
        ):
            ok = GameUi.close_unknown_pages(nav, skip_first_screenshot=True)
        self.assertTrue(ok)
        self.assertEqual(clicks, [(1188, 82)])

    def test_wanted_invite_ocr_fallback_and_ai_exit_template_filter(self) -> None:
        import types
        import numpy as np
        from tasks.GameUi.navigator import GameUi
        from module.ai_recovery.templates import TemplateLibrary

        # 1. OCR 识别到悬赏封印协作邀请时，按配置策略 accept -> (874, 494) 并预约 WantedQuests
        clicks: list[tuple[int, int]] = []
        scheduled: list[str] = []
        nav = object.__new__(GameUi)
        nav.device = mock.Mock()
        nav.device.is_desktop = False
        nav.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        nav.device.click.side_effect = lambda x, y, **kw: clicks.append((x, y))
        nav.config = types.SimpleNamespace(
            global_game=types.SimpleNamespace(
                emergency=types.SimpleNamespace(friend_invitation="accept")
            )
        )
        nav.set_next_run = lambda task, target=None: scheduled.append(task)
        nav._record_unknown_close_event = mock.Mock()

        fake_lines = [
            types.SimpleNamespace(ocr_text="悬赏封印"),
            types.SimpleNamespace(ocr_text="好友邀请你共同完成协作任务"),
        ]
        with (
            mock.patch.object(GameUi.O_WANTED_INVITE_PROMPT, "detect_and_ocr", return_value=fake_lines),
            mock.patch("tasks.GameUi.navigator.time.sleep"),
        ):
            ok = GameUi._dismiss_wanted_invite_popup(nav)
        self.assertTrue(ok)
        self.assertEqual(clicks, [(874, 494)])
        self.assertEqual(scheduled, ["WantedQuests"])

        # 2. reject 策略点拒绝 (872, 586)
        clicks.clear()
        nav.config.global_game.emergency.friend_invitation = "reject"
        with (
            mock.patch.object(GameUi.O_WANTED_INVITE_PROMPT, "detect_and_ocr", return_value=fake_lines),
            mock.patch("tasks.GameUi.navigator.time.sleep"),
        ):
            ok2 = GameUi._dismiss_wanted_invite_popup(nav)
        self.assertTrue(ok2)
        self.assertEqual(clicks, [(872, 586)])

        # 3. TemplateLibrary.match_active 跳过纯白底 exit_game_dialog 模板
        store = object.__new__(TemplateLibrary)
        store.cfg = types.SimpleNamespace(min_match_score=0.8)
        store.list_active = lambda: [{"name": "exit_game_dialog_cancel", "path": "nonexistent.png"}]
        self.assertIsNone(store.match_active(np.zeros((720, 1280, 3), dtype=np.uint8)))

    def test_new_server_reserve_guard_and_gold_youkai_ocr_typo(self) -> None:
        from oas_mobile import login as login_mod
        from tasks.Component.GeneralRoom.general_room import GeneralRoom

        # 1. 新区预约页（含「预约必做/暂未创建昵称/萌新宝典/阴阳寮」）必须识别为预约页，严禁误判为已进游戏
        reserve_text = "暂未创建昵称开服时间12月9日预约必做添加福利官萌新宝典前辈预约组队商店阴阳寮式神预览"
        self.assertTrue(login_mod._is_new_server_reserve_page(reserve_text))
        self.assertFalse(login_mod._is_new_server_reserve_page("探索町中阴阳寮式神录"))

        # 2. 标题页即使 OCR 漏读花体「进入游戏」，但读出「永远的平安京✿切換」+「适龄提示」仍判定标题页
        title_text = "16+CADPA适龄提示永远的平安京✿切換,用戶协议与隐私政策扫码观看动画"
        self.assertTrue(login_mod._is_title_page_by_text(title_text))
        self.assertTrue(login_mod._is_title_page_by_text("通入游戏"))

        # 3. 金币妖怪 OCR 误识为「金市妖怪」/「金中妖修」/「金巾妖修」必须命中
        self.assertTrue(GeneralRoom._match_zone_title("金币妖怪", "金市妖怪"))
        self.assertTrue(GeneralRoom._match_zone_title("金币妖怪", "金中妖修"))
        self.assertTrue(GeneralRoom._match_zone_title("金币妖怪", "金巾妖修"))
        self.assertFalse(GeneralRoom._match_zone_title("金币妖怪", "经验妖怪"))
        self.assertFalse(GeneralRoom._match_zone_title("金币妖怪", "石距"))

    def test_batch_20261204_diag_fixes(self) -> None:
        from datetime import timedelta
        import types
        import numpy as np
        from module.ocr.sub_ocr import Duration
        from tasks.GameUi.game_ui import GameUi
        from tasks.KekkaiUtilize.script_task import ScriptTask as KekkaiTask

        # 1. 结界寄养倒计时 03:59-31 -> 03:59:31
        dur = object.__new__(Duration)
        cleaned = dur.after_process("03:59-31")
        self.assertEqual(cleaned, "03:59:31")
        self.assertEqual(Duration.parse_time(cleaned), timedelta(hours=3, minutes=59, seconds=31))

        # 2. 结界卡文字误识为 "hh +126" 时按图标名兜底识别为斗鱼 126
        kt = object.__new__(KekkaiTask)
        kt.screenshot = lambda: None
        kt.device = types.SimpleNamespace(image=None)
        kt.O_CARD_NUM = types.SimpleNamespace(ocr=lambda img: "hh +126")
        kt.push_notify = lambda **kwargs: None
        self.assertEqual(kt.check_card_num(expected_target="UTILIZE_U_FISH_5"), ("斗鱼", 126))

        # 3. check_max_lv 在 _mobile_realm_controls_shifted()=True 时直接返回，不因 I_REALM_SHIN=False 死等
        kt2 = object.__new__(KekkaiTask)
        kt2.realm_goto_grown = lambda: None
        kt2.detect_no_shikigami = lambda: False
        kt2.screenshot = lambda: None
        kt2._mobile_realm_controls_shifted = lambda: True
        kt2.appear = lambda target: False
        kt2.appear_multi_scale = lambda target: False
        kt2.appear_then_click = lambda *a, **kw: False
        kt2.check_max_lv()  # 不应死循环

        # 4. 网易内置 WebView 极速像素检测（红顶 + 右黑栏 + 白正文）
        webview = np.zeros((720, 1280, 3), dtype=np.uint8)
        webview[0:100, 0:1220] = (180, 50, 50)
        webview[120:700, 0:1220] = (250, 250, 250)
        webview[:, 1225:1280] = (5, 5, 5)
        self.assertTrue(GameUi._is_netease_webview_overlay(webview))
        self.assertFalse(GameUi._is_netease_webview_overlay(np.zeros((720, 1280, 3), dtype=np.uint8)))

        # 5. 登录守卫识别阴界之门/觉醒之塔等副本页面为已进游戏状态
        from oas_mobile import login as login_mod
        self.assertIn("阴界之门", login_mod.INGAME_MARKERS)
        self.assertIn("觉醒之塔", login_mod.INGAME_MARKERS)


if __name__ == "__main__":
    unittest.main()
