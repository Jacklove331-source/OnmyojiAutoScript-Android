import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PY_ROOT = Path(__file__).resolve().parents[2] / 'android' / 'app' / 'src' / 'main' / 'python'
if str(PY_ROOT) not in sys.path:
    sys.path.insert(0, str(PY_ROOT))

from tasks.WantedQuests.mystery_db import (
    MYSTERY_DATABASE,
    VALID_EXPLORE_CHAPTERS,
    VALID_OROCHI_LAYERS,
    calc_runs,
    choose_best_route,
    extract_clue_text,
    lookup_mystery_clues,
)


class MysteryDbIntegrityTests(unittest.TestCase):
    def test_database_schema_and_validity(self):
        self.assertGreaterEqual(len(MYSTERY_DATABASE), 60)
        seen_names = set()
        for entry in MYSTERY_DATABASE:
            self.assertTrue(entry.name and entry.name.strip())
            self.assertNotIn(entry.name, seen_names, f'Duplicate entry: {entry.name}')
            seen_names.add(entry.name)
            self.assertGreaterEqual(len(entry.clue_sets), 1, entry.name)
            self.assertGreaterEqual(len(entry.routes), 1, entry.name)
            for clue_set in entry.clue_sets:
                self.assertGreaterEqual(len(clue_set), 1, entry.name)
                for kw in clue_set:
                    self.assertTrue(kw.strip(), f'Empty keyword in {entry.name}')
            for route in entry.routes:
                self.assertIn(route.mode, ('orochi', 'explore'), entry.name)
                if route.mode == 'orochi':
                    self.assertIn(route.stage, VALID_OROCHI_LAYERS, f'{entry.name}: {route.stage}')
                else:
                    self.assertIn(route.stage, VALID_EXPLORE_CHAPTERS, f'{entry.name}: {route.stage}')
                self.assertGreaterEqual(route.per_run, 1, entry.name)


class MysteryLookupAndDisambiguationTests(unittest.TestCase):
    def test_classic_and_confusing_clues(self):
        cases = [
            ('翅膀/羽衣/幼女', '童女'),
            ('翅膀/羽衣/献祭', '童男'),
            ('单眼/鼓', '天邪鬼黄'),
            ('单眼/石菩萨/金刚经', '独眼小僧'),
            ('单眼/石锤/怪力', '山童'),
            ('扇子/水/贝壳/尾巴', '椒图'),
            ('纸扇/书生/面具', '妖狐'),
            ('大翅膀/风/扇', '大天狗'),
            ('羽毛/笛子/扇', '大天狗'),
            ('水球/河流/荷叶', '河童'),
            ('水池/尾巴', '鲤鱼精'),
            ('海/胡须/杖', '海坊主'),
            ('黑镰/短刀', '鬼使黑'),
            ('冥界/白/夺命', '鬼使白'),
            ('黑镰/少年', '黑童子'),
            ('蜡烛/棺材', '跳跳哥哥'),
            ('棺材/挖土', '盗墓小鬼'),
            ('樱花树/红色', '三尾狐'),
            ('剑/雀/屋/守护', '犬神'),
            ('汤碗/琴/牙牙', '孟婆'),
            ('蒲公英/叮/治愈', '萤草'),
            ('稻草人/咒锥', '丑时之女'),
            ('二筒/瓷/出千', '青蛙瓷器'),
            ('鬼火/角/财富/幸运', '座敷童子'),
            ('锤/钉耙/剑', '镰鼬'),
            ('血/蝙蝠', '吸血姬'),
            ('骷髅/剑/怨恨', '骨女'),
            ('剑/坚甲/石化', '兵俑'),
            ('人偶/操纵', '傀儡师'),
            ('云/鬼面/冥界', '阎魔'),
            ('铃铛/噩梦', '食梦貘'),
            ('泪珠/雨/伞', '雨女'),
            ('眼罩/乌鸦', '鸦天狗'),
            ('风筝/青皮肤', '天邪鬼青'),
            ('石/青苔', '涂壁'),
            ('黑豹', '黑豹'),
            ('手鼓/小妖精/可爱', '蝴蝶精'),
            ('花/舞', '桃花妖'),
            ('红鬼/拍屁股', '天邪鬼赤'),
            ('扫帚/扫地', '帚神'),
            ('笔/墨/生死簿', '判官'),
            ('弓/箭/冥想', '白狼'),
            ('鬼手/断臂', '茨木童子'),
            ('鬼葫芦/酒', '酒吞童子'),
        ]
        for clue, expected_name in cases:
            with self.subTest(clue=clue, expected=expected_name):
                match = lookup_mystery_clues(clue)
                self.assertIsNotNone(match, f'Should match {clue!r} -> {expected_name}')
                self.assertEqual(match.entry.name, expected_name)

    def test_traditional_chinese_and_ocr_typos(self):
        self.assertEqual(lookup_mystery_clues('線索：獨眼小僧').entry.name, '独眼小僧')
        self.assertEqual(lookup_mystery_clues('线素：石苦萨 金刚轻').entry.name, '独眼小僧')
        self.assertEqual(lookup_mystery_clues('线索: 櫻花樹紅色').entry.name, '三尾狐')
        self.assertEqual(lookup_mystery_clues('线索：蒲公莫/叮/治癒').entry.name, '萤草')
        self.assertEqual(lookup_mystery_clues('线索：稻草入/咒推').entry.name, '丑时之女')
        self.assertEqual(lookup_mystery_clues('线索：翅脆/羽表/幼女').entry.name, '童女')
        self.assertEqual(lookup_mystery_clues('线索：二简/出干').entry.name, '青蛙瓷器')

    def test_extract_clue_text_from_detail_ocr_lines(self):
        lines = ['悬赏目标', '神秘妖怪', '0/3', '线索：', '汤碗 / 琴 / 牙牙', '取消', '追踪']
        clue = extract_clue_text(lines)
        match = lookup_mystery_clues(clue)
        self.assertIsNotNone(match)
        self.assertEqual(match.entry.name, '孟婆')

        lines_inline = ['自己击败神秘妖怪', '0/1', '线索：风争 青皮肤', '追踪']
        clue2 = extract_clue_text(lines_inline)
        match2 = lookup_mystery_clues(clue2)
        self.assertIsNotNone(match2)
        self.assertEqual(match2.entry.name, '天邪鬼青')

        # 实机诊断日志 2026-12-03 22:10 真实 OCR 输出（鬼使白 0/6 卷轴弹窗）
        real_phone_lines = [
            '悬赏目标：击败6个神秘妖怪',
            '0/6',
            '神秘妖怪线索',
            '线索1:冥界/白',
            '|线索2:夺命',
            '咨询助手',
            '(击败1次神秘妖怪后显示该妖怪的发现地点)',
        ]
        clue3 = extract_clue_text(real_phone_lines)
        self.assertEqual(clue3, '冥界/白/夺命')
        match3 = lookup_mystery_clues(clue3)
        self.assertIsNotNone(match3)
        self.assertEqual(match3.entry.name, '鬼使白')
        route3 = choose_best_route(match3.entry, num_want=6)
        self.assertEqual(route3.mode, 'explore')
        self.assertEqual(route3.stage, '第二十四章')
        self.assertEqual(calc_runs(6, route3.per_run), 2)

    def test_rejects_generic_single_word_or_noise(self):
        for noisy in ('', '   ', '剑', '水', '风', '红', '0/3', '悬赏目标', '前往', '取消 追踪'):
            with self.subTest(noisy=noisy):
                self.assertIsNone(lookup_mystery_clues(noisy))


class MysteryRoutingPolicyTests(unittest.TestCase):
    def test_prefers_orochi_for_small_count_and_high_yield_explore_for_large_count(self):
        tubi = lookup_mystery_clues('石/青苔').entry
        route_small = choose_best_route(tubi, num_want=2)
        self.assertEqual(route_small.mode, 'orochi')
        self.assertEqual(route_small.stage, '壹层')
        self.assertEqual(calc_runs(2, route_small.per_run), 2)

        route_large = choose_best_route(tubi, num_want=10)
        self.assertEqual(route_large.mode, 'explore')
        self.assertEqual(route_large.stage, '第十四章')
        self.assertEqual(calc_runs(10, route_large.per_run), 2)

    def test_multi_drop_orochi_and_explore_only_entries(self):
        tongnv = lookup_mystery_clues('翅膀/羽衣/幼女').entry
        route_tn = choose_best_route(tongnv, num_want=5)
        self.assertEqual(route_tn.mode, 'orochi')
        self.assertEqual(route_tn.stage, '贰层')
        self.assertEqual(calc_runs(5, route_tn.per_run), 2)

        gsh = lookup_mystery_clues('黑镰/短刀').entry
        route_gsh = choose_best_route(gsh, num_want=2)
        self.assertEqual(route_gsh.mode, 'explore')
        self.assertEqual(route_gsh.stage, '第二十四章')
        self.assertEqual(calc_runs(2, route_gsh.per_run), 1)


class WantedQuestsMysteryIntegrationTests(unittest.TestCase):
    def test_solve_mystery_quest_routes_orochi_explore_and_blacklist(self):
        from tasks.WantedQuests.script_task import ScriptTask

        task = object.__new__(ScriptTask)
        task.unwanted_boss_name_list = ['萤草']
        task.wq2_close_detail = mock.MagicMock()
        task._run_mystery_orochi = mock.MagicMock(return_value=True)
        task._run_mystery_explore = mock.MagicMock(return_value=True)

        # 1) 孟婆 -> 御魂伍层 (per_run=2), 需求 3 -> 刷 2 局
        handled, unwanted = task._solve_mystery_quest('线索：汤碗/琴/牙牙', 3, close_detail=True)
        self.assertTrue(handled)
        self.assertFalse(unwanted)
        task.wq2_close_detail.assert_called_once()
        task._run_mystery_orochi.assert_called_once_with('伍层', 2)

        # 2) 天邪鬼青 -> 探索第六章 (per_run=3), 需求 4 -> 刷 2 轮
        task.wq2_close_detail.reset_mock()
        handled, unwanted = task._solve_mystery_quest('线索：风筝/青皮肤', 4, close_detail=True)
        self.assertTrue(handled)
        self.assertFalse(unwanted)
        task.wq2_close_detail.assert_called_once()
        task._run_mystery_explore.assert_called_once_with('第六章', 2)

        # 3) 黑名单萤草 -> 跳过且不刷关
        task._run_mystery_orochi.reset_mock()
        handled, unwanted = task._solve_mystery_quest('线索：蒲公英/叮/治愈', 2, close_detail=True)
        self.assertFalse(handled)
        self.assertTrue(unwanted)
        task._run_mystery_orochi.assert_not_called()

        # 4) 未知噪音线索 -> 不误打
        handled, unwanted = task._solve_mystery_quest('看不懂的乱码', 2, close_detail=True)
        self.assertFalse(handled)
        self.assertFalse(unwanted)

    def test_wq2_detail_visible_and_clue_extraction_for_mystery_popup(self):
        from tasks.WantedQuests import ui_wq_v2

        class _DummyUi(ui_wq_v2.WantedQuestsUiV2):
            def __init__(self):
                self.device = SimpleNamespace(image=None)

        ui = _DummyUi()
        fake_items = [
            SimpleNamespace(ocr_text='神秘妖怪', box=[[600, 150], [720, 150], [720, 180], [600, 180]]),
            SimpleNamespace(ocr_text='0/3', box=[[830, 195], [880, 195], [880, 220], [830, 220]]),
            SimpleNamespace(ocr_text='线索：稻草人/咒锥', box=[[620, 300], [900, 300], [900, 330], [620, 330]]),
        ]
        with mock.patch.object(ui_wq_v2.O_WQ_DETAIL_TITLE, 'ocr', return_value=''), \
             mock.patch.object(ui_wq_v2.O_WQ_DETAIL_SCAN, 'detect_and_ocr', return_value=fake_items):
            self.assertTrue(ui.wq2_detail_visible())
            clue = ui.wq2_detail_clue_text()
            self.assertIn('稻草人', clue)
            self.assertEqual(lookup_mystery_clues(clue).entry.name, '丑时之女')

    def test_run_v2_dispatches_mystery_card_when_no_goto_rows(self):
        from module.exception import TaskEnd
        from tasks.WantedQuests.script_task import ScriptTask

        task = object.__new__(ScriptTask)
        task.unwanted_boss_name_list = []
        task.get_config = mock.MagicMock(return_value=SimpleNamespace(
            battle_priority='挑战>秘闻>探索',
            cooperation_only=False,
            invite_friend_name='',
        ))
        task._cooperation_invites_enabled = mock.MagicMock(return_value=False)
        task.wq2_ensure_panel = mock.MagicMock(return_value=True)
        task.wq2_panel_visible = mock.MagicMock(return_value=True)
        task.wq2_open_card = mock.MagicMock(return_value=True)
        task.wq2_close_detail = mock.MagicMock()
        task.wq2_rows = mock.MagicMock(return_value=[])
        task.wq2_detail_clue_text = mock.MagicMock(return_value='线索：樱花树/红色')
        task._run_mystery_orochi = mock.MagicMock(return_value=True)
        task._run_mystery_explore = mock.MagicMock(return_value=True)
        task.next_run = mock.MagicMock()
        task.set_next_run = mock.MagicMock()

        # 第一轮返回一张神秘妖怪卡（0/2），刷完后第二轮返回空列表（任务全部完成）
        task.wq2_unfinished_cards = mock.MagicMock(side_effect=[
            [{'index': 1, 'text': '自己击败神秘妖怪', 'progress_text': '0/2',
              'current': 0, 'total': 2, 'center': (272, 470)}],
            [],
        ])

        with self.assertRaises(TaskEnd):
            task.run_v2(max_rounds=3)

        task._run_mystery_orochi.assert_called_once_with('壹层', 2)
        task.next_run.assert_called_once()

    def test_execute_mission_detects_red_close_mystery_scroll_without_trace_true(self):
        """复现 2026-12-03 22:06 真机场景：旧版悬赏点开神秘妖怪弹窗没有 I_TRACE_TRUE，只有红叉 I_UI_BACK_RED。"""
        from tasks.WantedQuests.script_task import ScriptTask

        task = object.__new__(ScriptTask)
        task.unwanted_boss_name_list = []
        task.want_strategy_excluding = []
        task.screenshot = mock.MagicMock()
        task.click = mock.MagicMock(return_value=True)
        task.goto_page = mock.MagicMock()
        task._close_old_wq_detail = mock.MagicMock()
        task._run_mystery_explore = mock.MagicMock(return_value=True)
        task._run_mystery_orochi = mock.MagicMock(return_value=True)
        task.wq2_detail_clue_text = mock.MagicMock(return_value='冥界/白/夺命')

        def fake_appear(target):
            if target is task.I_UI_BACK_RED:
                return True
            return False

        task.appear = mock.MagicMock(side_effect=fake_appear)

        res = task.execute_mission(ocr=object(), num_want=6, num_challenge=0)
        self.assertTrue(res)
        task._close_old_wq_detail.assert_called_once_with(opened_mystery_popup=True)
        task._run_mystery_explore.assert_called_once_with('第二十四章', 2)


if __name__ == '__main__':
    unittest.main()
