# This Python file uses the following encoding: utf-8
"""阴阳师悬赏封印「神秘妖怪」内置线索数据库与智能刷关选路器。

设计目标：
1. 纯本地内置数据，不依赖联网，热更新可直接随 Python 包下发；
2. 覆盖阴阳师悬赏封印全部经典与常见神秘妖怪线索（65+ 式神），内置繁简与 OCR 形近字容错；
3. 精准消歧（如 童女 vs 童男、天邪鬼黄 vs 独眼小僧 vs 山童、椒图 vs 妖狐 vs 大天狗、
   鲤鱼精 vs 河童、鬼使黑 vs 鬼使白、跳跳哥哥 vs 盗墓小鬼）；
4. 为每条妖怪提供可直接自动执行的刷关路线：
   - 首选：八岐大蛇御魂 1~10 层单人速刷（极快、稳定、100% 解锁、无找怪翻车风险）；
   - 次选 / 高产大数量切换：探索第 1~28 章单人刷怪（覆盖御魂 1~10 层没有的式神）。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Iterable, Optional, Sequence


VALID_OROCHI_LAYERS = frozenset({
    '壹层', '贰层', '叁层', '肆层', '伍层',
    '陆层', '柒层', '捌层', '玖层', '拾层',
})

VALID_EXPLORE_CHAPTERS = frozenset({
    '第一章', '第二章', '第三章', '第四章', '第五章', '第六章', '第七章',
    '第八章', '第九章', '第十章', '第十一章', '第十二章', '第十三章', '第十四章',
    '第十五章', '第十六章', '第十七章', '第十八章', '第十九章', '第二十章',
    '第二十一章', '第二十二章', '第二十三章', '第二十四章', '第二十五章',
    '第二十六章', '第二十七章', '第二十八章',
})


@dataclass(frozen=True)
class MysteryRoute:
    """单条可自动执行的神秘妖怪刷关路线。"""
    mode: str       # 'orochi' | 'explore'
    stage: str      # 御魂: '壹层'~'拾层'；探索: '第一章'~'第二十八章'
    per_run: int    # 单局保底击杀数量（>=1）
    note: str = ''  # 人类可读说明（仅用于日志）


@dataclass(frozen=True)
class MysteryEntry:
    """单个神秘妖怪的线索与路线条目。"""
    name: str
    clue_sets: tuple[tuple[str, ...], ...]
    routes: tuple[MysteryRoute, ...]
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class MysteryMatch:
    """线索匹配结果。"""
    entry: MysteryEntry
    matched_clues: tuple[str, ...]
    score: float
    raw_clue: str


# 常见繁体字 & 手机端 PaddleOCR 形近错字归一表
_OCR_NORMALIZE_MAP: tuple[tuple[str, str], ...] = (
    ('線索', '线索'), ('线素', '线索'), ('练索', '线索'), ('线系', '线索'),
    ('神秘妖惟', '神秘妖怪'), ('神秘妖性', '神秘妖怪'),
    ('陰陽師', '阴阳师'),
    ('癒', '愈'), ('鐮', '镰'), ('傘', '伞'), ('燈', '灯'), ('塗', '涂'),
    ('獨', '独'), ('櫻', '樱'), ('蠱', '蛊'), ('骷髏', '骷髅'), ('餓', '饿'),
    ('鯉', '鲤'), ('鶴', '鹤'), ('鳳', '凤'), ('龜', '龟'), ('風箏', '风筝'),
    ('蠟燭', '蜡烛'), ('紙', '纸'), ('劍', '剑'), ('貝殼', '贝壳'), ('鈴鐺', '铃铛'),
    ('噩夢', '噩梦'), ('錘', '锤'), ('釘耙', '钉耙'), ('鬍鬚', '胡须'), ('胡須', '胡须'),
    ('堅甲', '坚甲'), ('美麗', '美丽'), ('紅顏', '红颜'), ('獻祭', '献祭'),
    ('財富', '财富'), ('幸運', '幸运'), ('烏鴉', '乌鸦'), ('葉', '叶'),
    ('經', '经'), ('薩', '萨'), ('奪', '夺'), ('操縱', '操纵'), ('紅', '红'),
    ('綠', '绿'), ('黃', '黄'), ('藍', '蓝'), ('黑鐮', '黑镰'), ('短刀', '短刀'),
    ('樹', '树'), ('鳥', '鸟'), ('馬', '马'), ('魚', '鱼'), ('龍', '龙'),
    ('頭', '头'), ('臉', '脸'), ('腳', '脚'), ('齒', '齿'), ('髮', '发'),
    ('瑩草', '萤草'), ('莹草', '萤草'), ('兵勇', '兵俑'), ('鬼使里', '鬼使黑'),
    ('石苦萨', '石菩萨'), ('金刚轻', '金刚经'), ('蒲公莫', '蒲公英'),
    ('稻草入', '稻草人'), ('咒推', '咒锥'), ('贝売', '贝壳'), ('羽表', '羽衣'),
    ('翅脆', '翅膀'), ('大翅脆', '大翅膀'), ('眼軍', '眼罩'), ('乌鹤', '乌鸦'),
    ('蜡独', '蜡烛'), ('棺才', '棺材'), ('汤院', '汤碗'), ('铃档', '铃铛'),
    ('二简', '二筒'), ('出干', '出千'), ('青台', '青苔'), ('风争', '风筝'),
    ('蝙幅', '蝙蝠'), ('人偶', '人偶'), ('骷楼', '骷髅'), ('怨根', '怨恨'),
    ('坚申', '坚甲'), ('荷时', '荷叶'), ('水求', '水球'), ('纸属', '纸扇'),
    ('手古', '手鼓'), ('石锤', '石锤'), ('怪カ', '怪力'), ('泪妹', '泪珠'),
)

# 过泛的线索词：如果仅命中这些泛词之一且无其他佐证，不得误判
_GENERIC_SINGLE_CLUES = frozenset({
    '水', '火', '风', '雷', '云', '花', '舞', '剑', '扇', '伞', '鼓',
    '石', '红', '绿', '黄', '蓝', '白', '黑', '青', '紫', '血', '毒',
    '海', '川', '角', '球', '魔', '杖', '琴', '弓', '箭', '笔', '冰',
    '雪', '猫', '狗', '狼', '狐', '蛇', '鱼', '蛙', '鸟', '树', '虫',
    '鬼', '僧', '女', '男', '童', '酒', '壶', '竹', '烟', '书', '单眼',
    '翅膀', '面具', '尾巴', '红色', '扇子', '灯笼', '鬼火', '冥界',
    '僵尸', '少年', '少女', '可爱', '乐器', '羽毛', '河流', '乌云',
    '羽毛', '守护', '财富', '幸运', '治愈', '怪力', '怨恨', '美丽',
    '娃娃', '铃铛', '棺材', '黑镰', '竹林', '独眼',
})

# 从详情页文本流里提取线索时要忽略的界面固定噪音词
_UI_NOISE_PATTERNS = (
    re.compile(r'悬赏目标[:：]?.*'),
    re.compile(r'自己击败.*'),
    re.compile(r'好友协作.*'),
    re.compile(r'与好友一起.*'),
    re.compile(r'神秘妖怪线索'),
    re.compile(r'神秘妖怪'),
    re.compile(r'咨询助手'),
    re.compile(r'[（(]?击败\d*次神秘妖怪.*[)）]?'),
    re.compile(r'显示该妖怪的发现地点'),
    re.compile(r'奖励[:：]?'),
    re.compile(r'追踪'),
    re.compile(r'取消'),
    re.compile(r'前往'),
    re.compile(r'邀[请清情]好友'),
    re.compile(r'下次刷新.*'),
    re.compile(r'剩余时间.*'),
    re.compile(r'\d+\s*/\s*\d+'),
)

_NUMBERED_CLUE_RE = re.compile(r'线索\s*\d*\s*[:：]\s*(.+)')
_SPLIT_RE = re.compile(r'[\s/、,，;；|·•・:：()（）\[\]【】《》“”"\'~～\-—]+')


# ==============================================================================
# 内置阴阳师神秘妖怪线索数据库（66 个常驻式神）
# 路线数据均严格核对自国服八岐大蛇御魂 1~10 层及探索第 1~28 章配置
# ==============================================================================
MYSTERY_DATABASE: tuple[MysteryEntry, ...] = (
    # ---------------- 御魂 1 层覆盖 ----------------
    MysteryEntry(
        name='三尾狐',
        clue_sets=(
            ('樱花树', '红色'),
            ('妖艳', '红尾'),
            ('樱花树', '红'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R1(1只)'),
            MysteryRoute('explore', '第十八章', 3, '探索第十八章 三尾狐小怪'),
        ),
    ),
    MysteryEntry(
        name='天邪鬼黄',
        clue_sets=(
            ('单眼', '鼓'),
            ('独眼', '鼓'),
            ('鼓', '单眼'),
            ('黄皮肤', '鼓'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R1(1只)'),
            MysteryRoute('explore', '第三章', 2, '探索第三章'),
        ),
    ),
    MysteryEntry(
        name='天邪鬼绿',
        clue_sets=(
            ('绿皮肤', '树叶'),
            ('绿鬼', '大锤'),
            ('树叶', '绿'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R1(1只)'),
            MysteryRoute('explore', '第一章', 3, '探索第一章 天邪鬼绿'),
        ),
    ),
    MysteryEntry(
        name='天邪鬼红',
        clue_sets=(
            ('红皮肤', '拍屁股'),
            ('红鬼', '打鼓'),
            ('红鬼', '屁股'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 2, '御魂一层 R3(2只)'),
            MysteryRoute('explore', '第十五章', 2, '探索第十五章'),
        ),
    ),
    MysteryEntry(
        name='山童',
        clue_sets=(
            ('单眼', '石锤', '怪力'),
            ('单眼', '石锤'),
            ('石锤', '怪力'),
            ('锤子', '石', '单眼'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R2(1只)'),
            MysteryRoute('explore', '第十六章', 3, '探索第十六章'),
        ),
    ),
    MysteryEntry(
        name='涂壁',
        clue_sets=(
            ('石', '青苔'),
            ('石头', '青苔'),
            ('石墙', '青苔'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R2(1只)'),
            MysteryRoute('explore', '第十四章', 6, '探索第十四章 大量涂壁'),
        ),
    ),
    MysteryEntry(
        name='独眼小僧',
        clue_sets=(
            ('单眼', '石菩萨', '金刚经'),
            ('石菩萨', '金刚经'),
            ('单眼', '石菩萨'),
            ('单眼', '金刚经'),
        ),
        routes=(
            MysteryRoute('orochi', '壹层', 1, '御魂一层 R2(1只)'),
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R2(1只)'),
            MysteryRoute('explore', '第十一章', 2, '探索第十一章'),
        ),
    ),

    # ---------------- 御魂 2 层覆盖 ----------------
    MysteryEntry(
        name='童女',
        clue_sets=(
            ('翅膀', '羽衣', '幼女'),
            ('羽衣', '幼女'),
            ('翅膀', '幼女'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 3, '御魂二层 R1+R3(共3只)'),
            MysteryRoute('explore', '第十二章', 3, '探索第十二章'),
        ),
    ),
    MysteryEntry(
        name='河童',
        clue_sets=(
            ('水球', '河流', '荷叶'),
            ('水球', '荷叶'),
            ('河流', '荷叶'),
            ('水球', '河流'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 1, '御魂二层 R1(1只)'),
            MysteryRoute('explore', '第七章', 2, '探索第七章'),
        ),
    ),
    MysteryEntry(
        name='狸猫',
        clue_sets=(
            ('酒壶', '火', '狸'),
            ('酒壶', '醉', '火'),
            ('酒', '喷火'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 1, '御魂二层 R1(1只)'),
            MysteryRoute('explore', '第十七章', 3, '探索第十七章'),
        ),
    ),
    MysteryEntry(
        name='吸血姬',
        clue_sets=(
            ('血', '蝙蝠'),
            ('鲜血', '蝙蝠'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 1, '御魂二层 R2(1只)'),
            MysteryRoute('explore', '第二十一章', 2, '探索第二十一章'),
        ),
    ),
    MysteryEntry(
        name='萤草',
        aliases=('莹草',),
        clue_sets=(
            ('蒲公英', '叮', '治愈'),
            ('蒲公英', '叮'),
            ('蒲公英', '治愈'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 1, '御魂二层 R2(1只)'),
            MysteryRoute('orochi', '玖层', 1, '御魂九层 R1(1只)'),
            MysteryRoute('explore', '第十七章', 2, '探索第十七章'),
        ),
    ),
    MysteryEntry(
        name='兵俑',
        aliases=('兵勇',),
        clue_sets=(
            ('剑', '坚甲', '石化'),
            ('坚甲', '石化'),
            ('剑', '石化'),
            ('剑', '坚甲'),
        ),
        routes=(
            MysteryRoute('orochi', '贰层', 1, '御魂二层 R2(1只)'),
            MysteryRoute('explore', '第三章', 2, '探索第三章'),
        ),
    ),

    # ---------------- 御魂 3 层覆盖 ----------------
    MysteryEntry(
        name='桃花妖',
        clue_sets=(
            ('花', '舞'),
            ('桃花', '舞'),
            ('美丽的舞', '花'),
            ('花', '治愈'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R1(1只)'),
            MysteryRoute('explore', '第八章', 2, '探索第八章'),
        ),
    ),
    MysteryEntry(
        name='蝴蝶精',
        clue_sets=(
            ('手鼓', '小妖精', '可爱'),
            ('手鼓', '小妖精'),
            ('手鼓', '可爱'),
            ('蝴蝶', '手鼓'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R1(1只)'),
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R2(1只)'),
            MysteryRoute('explore', '第六章', 2, '探索第六章'),
        ),
    ),
    MysteryEntry(
        name='青蛙瓷器',
        clue_sets=(
            ('二筒', '瓷', '出千'),
            ('二筒', '出千'),
            ('瓷', '出千'),
            ('二筒', '瓷'),
            ('麻将', '出千'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R1(1只)'),
            MysteryRoute('explore', '第四章', 1, '探索第四章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='海坊主',
        clue_sets=(
            ('海', '胡须', '杖'),
            ('渔夫', '海', '胡须', '杖'),
            ('胡须', '杖'),
            ('海', '胡须'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R2(1只)'),
            MysteryRoute('explore', '第十二章', 2, '探索第十二章'),
        ),
    ),
    MysteryEntry(
        name='鲤鱼精',
        clue_sets=(
            ('水池', '尾巴'),
            ('水泡', '尾巴'),
            ('鲤鱼', '尾巴'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R2(1只)'),
            MysteryRoute('orochi', '玖层', 1, '御魂九层 R2(1只)'),
            MysteryRoute('explore', '第七章', 3, '探索第七章'),
        ),
    ),
    MysteryEntry(
        name='座敷童子',
        clue_sets=(
            ('鬼火', '角', '财富', '幸运'),
            ('鬼火', '角', '财富'),
            ('鬼火', '角', '幸运'),
            ('角', '财富', '幸运'),
            ('鬼火', '财富'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 1, '御魂三层 R2(1只)'),
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R1(1只)'),
            MysteryRoute('explore', '第二章', 2, '探索第二章'),
        ),
    ),
    MysteryEntry(
        name='铁鼠',
        clue_sets=(
            ('金币', '老鼠'),
            ('铜钱', '鼠'),
            ('钱', '老鼠'),
            ('金币', '鼠'),
        ),
        routes=(
            MysteryRoute('orochi', '叁层', 2, '御魂三层 R3(2只)'),
            MysteryRoute('explore', '第九章', 3, '探索第九章'),
        ),
    ),

    # ---------------- 御魂 4 层覆盖 ----------------
    MysteryEntry(
        name='帚神',
        clue_sets=(
            ('扫帚', '扫地'),
            ('扫把', '扫地'),
            ('扫帚',),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R1(1只)'),
            MysteryRoute('explore', '第十四章', 6, '探索第十四章 大量帚神'),
        ),
    ),
    MysteryEntry(
        name='犬神',
        clue_sets=(
            ('剑', '雀', '屋', '守护'),
            ('剑', '雀', '守护'),
            ('雀', '屋', '守护'),
            ('柴犬', '剑', '雀'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R1(1只)'),
            MysteryRoute('explore', '第十章', 2, '探索第十章'),
        ),
    ),
    MysteryEntry(
        name='童男',
        clue_sets=(
            ('翅膀', '羽衣', '献祭'),
            ('羽衣', '献祭'),
            ('翅膀', '献祭'),
            ('翅膀', '羽衣', '男孩'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R1(1只)'),
            MysteryRoute('explore', '第十二章', 2, '探索第十二章'),
        ),
    ),
    MysteryEntry(
        name='妖狐',
        clue_sets=(
            ('纸扇', '书生', '面具'),
            ('纸扇', '书生'),
            ('书生', '面具'),
            ('纸扇', '面具'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R2(1只)'),
            MysteryRoute('explore', '第七章', 2, '探索第七章'),
        ),
    ),
    MysteryEntry(
        name='食梦貘',
        clue_sets=(
            ('铃铛', '噩梦'),
            ('噩梦', '吃梦'),
            ('铃铛', '梦'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R2(1只)'),
            MysteryRoute('orochi', '玖层', 1, '御魂九层 R2(1只)'),
            MysteryRoute('explore', '第十四章', 3, '探索第十四章'),
        ),
    ),
    MysteryEntry(
        name='天邪鬼赤',
        clue_sets=(
            ('红鬼', '拍屁股'),
            ('拍屁股',),
            ('赤鬼', '拍屁股'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 1, '御魂四层 R2(1只)'),
            MysteryRoute('explore', '第十四章', 4, '探索第十四章'),
        ),
    ),
    MysteryEntry(
        name='大天狗',
        clue_sets=(
            ('大翅膀', '风', '扇'),
            ('大翅膀', '风', '扇', '羽毛'),
            ('羽毛', '笛子', '扇'),
            ('大翅膀', '风', '羽毛'),
            ('大翅膀', '笛子'),
        ),
        routes=(
            MysteryRoute('orochi', '肆层', 2, '御魂四层 R3(2只)'),
            MysteryRoute('orochi', '拾层', 2, '御魂十层 R3(2只)'),
            MysteryRoute('explore', '第十八章', 1, '探索第十八章 BOSS'),
        ),
    ),

    # ---------------- 御魂 5 层覆盖 ----------------
    MysteryEntry(
        name='镰鼬',
        clue_sets=(
            ('锤', '钉耙', '剑'),
            ('锤子', '钉耙', '剑'),
            ('钉耙', '剑'),
            ('三兄弟', '钉耙'),
        ),
        routes=(
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R1(1只)'),
        ),
    ),
    MysteryEntry(
        name='丑时之女',
        clue_sets=(
            ('稻草人', '咒锥'),
            ('稻草人', '草人'),
            ('咒锥',),
            ('稻草人',),
        ),
        routes=(
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R1(1只)'),
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R1(1只)'),
            MysteryRoute('explore', '第十章', 2, '探索第十章'),
        ),
    ),
    MysteryEntry(
        name='跳跳哥哥',
        clue_sets=(
            ('蜡烛', '棺材'),
            ('棺材', '蜡烛'),
            ('棺材', '僵尸', '蜡烛'),
        ),
        routes=(
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R2(1只)'),
            MysteryRoute('explore', '第十章', 1, '探索第十章'),
        ),
    ),
    MysteryEntry(
        name='傀儡师',
        clue_sets=(
            ('人偶', '操纵'),
            ('人偶', '操控'),
            ('木偶', '操纵'),
        ),
        routes=(
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R2(1只)'),
            MysteryRoute('explore', '第十章', 2, '探索第十章'),
        ),
    ),
    MysteryEntry(
        name='孟婆',
        clue_sets=(
            ('汤碗', '琴', '牙牙'),
            ('汤碗', '牙牙'),
            ('琴', '牙牙'),
            ('汤碗', '琴'),
        ),
        routes=(
            MysteryRoute('orochi', '伍层', 2, '御魂五层 R3(2只)'),
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R1(1只)'),
            MysteryRoute('explore', '第九章', 2, '探索第九章 BOSS'),
        ),
    ),

    # ---------------- 御魂 6 层覆盖 ----------------
    MysteryEntry(
        name='骨女',
        clue_sets=(
            ('骷髅', '剑', '怨恨'),
            ('骷髅', '怨恨'),
            ('骷髅', '剑'),
        ),
        routes=(
            MysteryRoute('orochi', '陆层', 2, '御魂六层 R3(2只)'),
            MysteryRoute('orochi', '伍层', 1, '御魂五层 R1(1只)'),
            MysteryRoute('explore', '第二十三章', 2, '探索第二十三章'),
        ),
    ),
    MysteryEntry(
        name='雨女',
        clue_sets=(
            ('泪珠', '雨', '伞'),
            ('泪珠', '伞'),
            ('泪珠', '雨'),
            ('雨', '伞', '哭'),
        ),
        routes=(
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R1(1只)'),
            MysteryRoute('explore', '第四章', 2, '探索第四章'),
        ),
    ),
    MysteryEntry(
        name='阎魔',
        clue_sets=(
            ('云', '鬼面', '冥界'),
            ('鬼面', '冥界'),
            ('云', '鬼面'),
            ('冥界', '鬼面', '包子'),
        ),
        routes=(
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R2(1只)'),
        ),
    ),
    MysteryEntry(
        name='巫蛊师',
        clue_sets=(
            ('蛊', '虫'),
            ('虫', '斗笠', '蛊'),
            ('巫蛊',),
        ),
        routes=(
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R2(1只)'),
            MysteryRoute('explore', '第六章', 1, '探索第六章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='鸦天狗',
        clue_sets=(
            ('眼罩', '乌鸦'),
            ('翅膀', '乌鸦'),
            ('乌鸦', '刀'),
            ('眼罩', '翅膀', '乌鸦'),
        ),
        routes=(
            MysteryRoute('orochi', '陆层', 1, '御魂六层 R2(1只)'),
            MysteryRoute('explore', '第十二章', 2, '探索第十二章'),
            MysteryRoute('explore', '第十八章', 2, '探索第十八章'),
        ),
    ),

    # ---------------- 御魂 7 层覆盖 ----------------
    MysteryEntry(
        name='凤凰火',
        clue_sets=(
            ('火焰', '凤凰'),
            ('火鸟', '羽毛'),
            ('凤凰', '火'),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R1(1只)'),
            MysteryRoute('explore', '第三章', 1, '探索第三章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='食发鬼',
        clue_sets=(
            ('长发', '梳子'),
            ('美发', '梳子'),
            ('长发', '烟'),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R1(1只)'),
            MysteryRoute('explore', '第五章', 1, '探索第五章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='妖琴师',
        aliases=('琴师',),
        clue_sets=(
            ('古琴', '乐器'),
            ('翅膀', '羽衣', '乐器'),
            ('古琴', '黑衣'),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R2(1只)'),
        ),
    ),
    MysteryEntry(
        name='山兔',
        clue_sets=(
            ('蛙', '兔子'),
            ('魔蛙', '套环'),
            ('兔子', '套环'),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R2(1只)'),
            MysteryRoute('explore', '第九章', 3, '探索第九章'),
        ),
    ),
    MysteryEntry(
        name='酒吞童子',
        clue_sets=(
            ('鬼葫芦', '酒'),
            ('红发', '鬼葫芦'),
            ('鬼葫芦', '狂'),
            ('鬼葫芦',),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 1, '御魂七层 R2(1只)'),
            MysteryRoute('orochi', '拾层', 1, '御魂十层 R2(1只)'),
            MysteryRoute('explore', '第十章', 1, '探索第十章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='荒川之主',
        clue_sets=(
            ('河流', '扇', '霸主'),
            ('川', '霸主'),
            ('鱼', '折扇', '水'),
        ),
        routes=(
            MysteryRoute('orochi', '柒层', 2, '御魂七层 R3(2只)'),
            MysteryRoute('explore', '第十七章', 1, '探索第十七章 BOSS'),
        ),
    ),

    # ---------------- 御魂 8 层覆盖 ----------------
    MysteryEntry(
        name='饿鬼',
        clue_sets=(
            ('馒头', '饿'),
            ('饭团', '饿'),
            ('馒头', '抢食'),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R1(1只)'),
            MysteryRoute('explore', '第十一章', 3, '探索第十一章'),
            MysteryRoute('explore', '第十六章', 3, '探索第十六章'),
        ),
    ),
    MysteryEntry(
        name='管狐',
        clue_sets=(
            ('竹管', '狐'),
            ('竹子', '狐'),
            ('竹筒', '狐'),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R1(1只)'),
            MysteryRoute('explore', '第五章', 2, '探索第五章'),
            MysteryRoute('explore', '第七章', 2, '探索第七章'),
        ),
    ),
    MysteryEntry(
        name='判官',
        clue_sets=(
            ('笔', '墨', '生死簿'),
            ('生死簿',),
            ('毛笔', '墨', '冥界'),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R1(1只)'),
            MysteryRoute('explore', '第十六章', 1, '探索第十六章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='椒图',
        clue_sets=(
            ('扇子', '水', '贝壳', '尾巴'),
            ('扇子', '水', '贝壳'),
            ('水', '贝壳', '尾巴'),
            ('贝壳', '尾巴'),
            ('扇子', '贝壳'),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R2(1只)'),
            MysteryRoute('orochi', '玖层', 1, '御魂九层 R1(1只)'),
            MysteryRoute('orochi', '拾层', 1, '御魂十层 R2(1只)'),
        ),
    ),
    MysteryEntry(
        name='白狼',
        clue_sets=(
            ('弓', '箭', '冥想'),
            ('弓箭', '狼'),
            ('冥想', '弓'),
            ('弓', '箭', '羽毛'),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 1, '御魂八层 R2(1只)'),
        ),
    ),
    MysteryEntry(
        name='茨木童子',
        clue_sets=(
            ('鬼手', '断臂'),
            ('地狱之手',),
            ('断臂', '白发'),
            ('鬼手',),
        ),
        routes=(
            MysteryRoute('orochi', '捌层', 2, '御魂八层 R3(2只)'),
        ),
    ),

    # ---------------- 御魂 9 层覆盖 ----------------
    MysteryEntry(
        name='清姬',
        clue_sets=(
            ('蛇', '毒', '执念'),
            ('红蛇', '毒'),
            ('蛇女', '火'),
        ),
        routes=(
            MysteryRoute('orochi', '玖层', 1, '御魂九层 R2(1只)'),
            MysteryRoute('explore', '第二十章', 2, '探索第二十章'),
        ),
    ),
    MysteryEntry(
        name='两面佛',
        clue_sets=(
            ('风', '雷', '双面'),
            ('雷神', '风神'),
            ('云', '大翅膀', '雷'),
        ),
        routes=(
            MysteryRoute('orochi', '玖层', 2, '御魂九层 R3(2只)'),
        ),
    ),

    # ---------------- 御魂 10 层覆盖 ----------------
    MysteryEntry(
        name='二口女',
        clue_sets=(
            ('头上的嘴', '害怕'),
            ('双口', '对不起'),
            ('头上的嘴',),
        ),
        routes=(
            MysteryRoute('orochi', '拾层', 1, '御魂十层 R1(1只)'),
            MysteryRoute('explore', '第二十章', 2, '探索第二十章'),
        ),
    ),
    MysteryEntry(
        name='觉',
        clue_sets=(
            ('棒球', '狼牙棒'),
            ('狼牙棒', '紫'),
            ('狼牙棒',),
        ),
        routes=(
            MysteryRoute('orochi', '拾层', 1, '御魂十层 R1(1只)'),
            MysteryRoute('explore', '第十章', 2, '探索第十章'),
        ),
    ),
    MysteryEntry(
        name='青行灯',
        clue_sets=(
            ('青灯', '故事'),
            ('灯笼', '怪谈'),
            ('青灯', '怪谈'),
            ('百物语',),
        ),
        routes=(
            MysteryRoute('orochi', '拾层', 1, '御魂十层 R2(1只)'),
        ),
    ),

    # ---------------- 探索章节专属覆盖（御魂 1~10 层未出现） ----------------
    MysteryEntry(
        name='天邪鬼青',
        clue_sets=(
            ('风筝', '青皮肤'),
            ('青皮肤', '风筝'),
            ('风筝',),
        ),
        routes=(
            MysteryRoute('explore', '第六章', 3, '探索第六章 天邪鬼青'),
            MysteryRoute('explore', '第五章', 2, '探索第五章'),
        ),
    ),
    MysteryEntry(
        name='鬼使黑',
        clue_sets=(
            ('黑镰', '短刀'),
            ('冥界', '黑', '镰刀'),
            ('黑镰', '冥界'),
        ),
        routes=(
            MysteryRoute('explore', '第二十四章', 6, '探索第二十四章 清姬×3(共6只)'),
            MysteryRoute('explore', '第二十八章', 3, '探索第二十八章'),
        ),
    ),
    MysteryEntry(
        name='鬼使白',
        clue_sets=(
            ('冥界', '白', '夺命'),
            ('白', '夺命'),
            ('招魂', '冥界', '白'),
        ),
        routes=(
            MysteryRoute('explore', '第二十四章', 4, '探索第二十四章 清姬×3+首领(共4只)'),
            MysteryRoute('explore', '第十六章', 1, '探索第十六章 首领判官(1只)'),
            MysteryRoute('explore', '第二十八章', 1, '探索第二十八章'),
        ),
    ),
    MysteryEntry(
        name='黑豹',
        clue_sets=(
            ('黑豹',),
            ('豹', '黑', '博雅'),
        ),
        routes=(
            MysteryRoute('explore', '第五章', 1, '探索第五章 涂壁带黑豹'),
        ),
    ),
    MysteryEntry(
        name='鬼女红叶',
        clue_sets=(
            ('美丽的舞', '红颜', '绝美'),
            ('红颜', '绝美'),
            ('红枫', '娃娃'),
            ('红叶', '枫叶'),
        ),
        routes=(
            MysteryRoute('explore', '第十一章', 1, '探索第十一章 BOSS'),
        ),
    ),
    MysteryEntry(
        name='提灯小僧',
        clue_sets=(
            ('提灯', '小僧'),
            ('灯笼', '鬼火', '小僧'),
            ('提灯',),
        ),
        routes=(
            MysteryRoute('explore', '第九章', 3, '探索第九章'),
            MysteryRoute('explore', '第一章', 2, '探索第一章'),
        ),
    ),
    MysteryEntry(
        name='灯笼鬼',
        clue_sets=(
            ('灯笼', '大嘴'),
            ('灯笼', '舌头'),
        ),
        routes=(
            MysteryRoute('explore', '第六章', 2, '探索第六章'),
        ),
    ),
    MysteryEntry(
        name='寄生魂',
        clue_sets=(
            ('寄生', '独眼'),
            ('寄生', '小鬼'),
        ),
        routes=(
            MysteryRoute('explore', '第二章', 3, '探索第二章'),
            MysteryRoute('explore', '第十一章', 3, '探索第十一章'),
        ),
    ),
    MysteryEntry(
        name='盗墓小鬼',
        clue_sets=(
            ('棺材', '挖土'),
            ('铁锹', '棺材'),
            ('盗墓',),
        ),
        routes=(
            MysteryRoute('explore', '第二章', 2, '探索第二章'),
            MysteryRoute('explore', '第二十三章', 3, '探索第二十三章'),
        ),
    ),
    MysteryEntry(
        name='唐纸伞妖',
        aliases=('唐伞小妖',),
        clue_sets=(
            ('纸伞', '单脚'),
            ('雨伞', '独眼'),
            ('唐伞',),
        ),
        routes=(
            MysteryRoute('explore', '第四章', 3, '探索第四章'),
            MysteryRoute('explore', '第十三章', 3, '探索第十三章'),
        ),
    ),
    MysteryEntry(
        name='赤舌',
        clue_sets=(
            ('红舌', '乌云', '雷'),
            ('红舌', '雷'),
            ('红舌', '鼓'),
        ),
        routes=(
            MysteryRoute('explore', '第三章', 2, '探索第三章'),
            MysteryRoute('explore', '第十六章', 3, '探索第十六章'),
        ),
    ),
    MysteryEntry(
        name='九命猫',
        clue_sets=(
            ('九条命', '猫'),
            ('利爪', '猫'),
            ('九条命',),
        ),
        routes=(
            MysteryRoute('explore', '第一章', 2, '探索第一章'),
            MysteryRoute('explore', '第十五章', 3, '探索第十五章'),
        ),
    ),
    MysteryEntry(
        name='雪女',
        clue_sets=(
            ('冰', '雪', '霜'),
            ('暴风雪', '冰'),
            ('雪球', '冰'),
        ),
        routes=(
            MysteryRoute('explore', '第十二章', 2, '探索第十二章'),
            MysteryRoute('explore', '第二十八章', 2, '探索第二十八章'),
        ),
    ),
    MysteryEntry(
        name='武士之灵',
        clue_sets=(
            ('武士', '亡灵', '铠甲'),
            ('武士', '亡灵'),
            ('亡灵', '铠甲'),
        ),
        routes=(
            MysteryRoute('explore', '第十一章', 3, '探索第十一章'),
        ),
    ),
    MysteryEntry(
        name='首无',
        clue_sets=(
            ('无头', '鞭子'),
            ('火球', '无头'),
            ('无头',),
        ),
        routes=(
            MysteryRoute('explore', '第十三章', 2, '探索第十三章'),
        ),
    ),
    MysteryEntry(
        name='跳跳妹妹',
        clue_sets=(
            ('番茄', '狗'),
            ('僵尸', '狗', '妹妹'),
            ('僵尸', '番茄'),
        ),
        routes=(
            MysteryRoute('explore', '第十五章', 2, '探索第十五章'),
            MysteryRoute('explore', '第二十六章', 2, '探索第二十六章'),
        ),
    ),
    MysteryEntry(
        name='跳跳弟弟',
        clue_sets=(
            ('毒', '僵尸', '弟弟'),
            ('毒气', '僵尸'),
            ('僵尸', '毒'),
        ),
        routes=(
            MysteryRoute('explore', '第二十六章', 2, '探索第二十六章'),
        ),
    ),
    MysteryEntry(
        name='樱花妖',
        clue_sets=(
            ('樱花', '复苏', '舞'),
            ('樱花', '爱人'),
        ),
        routes=(
            MysteryRoute('explore', '第八章', 2, '探索第八章'),
        ),
    ),
    MysteryEntry(
        name='络新妇',
        clue_sets=(
            ('蜘蛛', '毒', '美女'),
            ('蜘蛛', '毒'),
            ('蜘蛛', '网'),
        ),
        routes=(
            MysteryRoute('explore', '第十九章', 2, '探索第十九章'),
            MysteryRoute('explore', '第二十二章', 2, '探索第二十二章'),
        ),
    ),
    MysteryEntry(
        name='般若',
        clue_sets=(
            ('面具', '嫉妒', '少年'),
            ('嫉妒', '面具'),
            ('双面', '嫉妒'),
        ),
        routes=(
            MysteryRoute('explore', '第二十章', 2, '探索第二十章'),
            MysteryRoute('explore', '第二十六章', 2, '探索第二十六章'),
        ),
    ),
    MysteryEntry(
        name='烟烟罗',
        clue_sets=(
            ('烟', '烟斗', '鬼'),
            ('烟斗', '烟'),
            ('烟斗',),
        ),
        routes=(
            MysteryRoute('explore', '第二十一章', 2, '探索第二十一章'),
            MysteryRoute('explore', '第二十二章', 2, '探索第二十二章'),
        ),
    ),
    MysteryEntry(
        name='古笼火',
        clue_sets=(
            ('红灯笼', '少年'),
            ('灯笼', '沉默', '少年'),
        ),
        routes=(
            MysteryRoute('explore', '第二十四章', 2, '探索第二十四章'),
            MysteryRoute('explore', '第二十五章', 2, '探索第二十五章'),
        ),
    ),
    MysteryEntry(
        name='黑童子',
        clue_sets=(
            ('黑镰', '少年'),
            ('断刃', '黑', '少年'),
        ),
        routes=(
            MysteryRoute('explore', '第二十五章', 2, '探索第二十五章'),
        ),
    ),
    MysteryEntry(
        name='白童子',
        clue_sets=(
            ('招魂幡', '少年'),
            ('白幡', '少年'),
            ('招魂幡',),
        ),
        routes=(
            MysteryRoute('explore', '第二十五章', 2, '探索第二十五章'),
        ),
    ),
    MysteryEntry(
        name='青坊主',
        clue_sets=(
            ('禅杖', '佛珠', '僧'),
            ('禅杖', '佛珠'),
            ('禅杖',),
        ),
        routes=(
            MysteryRoute('explore', '第二十五章', 2, '探索第二十五章'),
        ),
    ),
    MysteryEntry(
        name='夜叉',
        clue_sets=(
            ('三叉戟', '黄发'),
            ('三叉戟',),
        ),
        routes=(
            MysteryRoute('explore', '第二十五章', 2, '探索第二十五章'),
            MysteryRoute('explore', '第二十七章', 2, '探索第二十七章'),
        ),
    ),
    MysteryEntry(
        name='金鱼姬',
        clue_sets=(
            ('金鱼', '折扇', '征服世界'),
            ('金鱼', '征服世界'),
            ('金鱼', '折扇'),
        ),
        routes=(
            MysteryRoute('explore', '第二十四章', 2, '探索第二十四章'),
            MysteryRoute('explore', '第二十七章', 2, '探索第二十七章'),
        ),
    ),
    MysteryEntry(
        name='万年竹',
        clue_sets=(
            ('竹笛', '竹林', '剑'),
            ('竹笛', '剑'),
            ('竹笛',),
        ),
        routes=(
            MysteryRoute('explore', '第二十二章', 2, '探索第二十二章'),
            MysteryRoute('explore', '第二十七章', 2, '探索第二十七章'),
        ),
    ),
    MysteryEntry(
        name='日和坊',
        clue_sets=(
            ('晴天娃娃', '太阳'),
            ('晴天娃娃',),
        ),
        routes=(
            MysteryRoute('explore', '第二十八章', 2, '探索第二十八章'),
        ),
    ),
    MysteryEntry(
        name='匣中少女',
        clue_sets=(
            ('宝匣', '珍宝', '少女'),
            ('宝匣', '少女'),
            ('宝匣',),
        ),
        routes=(
            MysteryRoute('explore', '第二十八章', 2, '探索第二十八章'),
        ),
    ),
)


def normalize_clue_text(text: str) -> str:
    """规范化 OCR 识别出的线索文本（统一繁简、修正高频形近错字、标准化标点）。"""
    out = str(text or '').strip()
    if not out:
        return ''
    out = (out.replace('：', ':').replace('／', '/').replace('｜', '|')
           .replace('（', '(').replace('）', ')').replace('　', ' '))
    for wrong, right in _OCR_NORMALIZE_MAP:
        if wrong in out:
            out = out.replace(wrong, right)
    return out


def extract_clue_text(ocr_texts: Iterable[str]) -> str:
    """从悬赏详情弹窗的多段 OCR 文本中提取神秘妖怪线索文本。

    支持：
    - 实机卷轴弹窗多行格式：「神秘妖怪线索」「线索1：冥界/白」「线索2：夺命」；
    - 单行格式：「线索：汤碗 / 琴 / 牙牙」或「线索：」单独占行后接续行；
    - 未扫到「线索」标签时，过滤掉固定 UI 文案后拼接剩余内容作为兜底线索。
    """
    cleaned_lines: list[str] = []
    for raw in ocr_texts or ():
        line = normalize_clue_text(raw)
        if line:
            cleaned_lines.append(line)
    if not cleaned_lines:
        return ''

    # 1) 优先收集所有带「线索1: / 线索2: / 线索:」前缀的显式线索行
    numbered_parts: list[str] = []
    for line in cleaned_lines:
        m = _NUMBERED_CLUE_RE.search(line)
        if not m:
            continue
        body = _strip_ui_noise(m.group(1))
        if body:
            numbered_parts.append(body)
    if numbered_parts:
        return '/'.join(numbered_parts)

    # 2) 处理「线索：」或「神秘妖怪线索」单独占一行的情况，拼接紧邻有效续行
    for idx, line in enumerate(cleaned_lines):
        if '线索' not in line:
            continue
        parts: list[str] = []
        pos = line.find('线索')
        after = _strip_ui_noise(line[pos + 2:].lstrip(':：/、,， 0123456789'))
        if after:
            parts.append(after)
        for next_line in cleaned_lines[idx + 1: idx + 4]:
            stripped = _strip_ui_noise(next_line)
            if not stripped:
                continue
            parts.append(stripped)
        candidate = '/'.join(p for p in parts if p)
        if candidate:
            return candidate

    # 3) 兜底：去除固定 UI 文案后合并
    fallback_parts = []
    for line in cleaned_lines:
        stripped = _strip_ui_noise(line)
        if stripped:
            fallback_parts.append(stripped)
    return '/'.join(fallback_parts)


def _strip_ui_noise(text: str) -> str:
    out = text
    for pattern in _UI_NOISE_PATTERNS:
        out = pattern.sub(' ', out)
    out = re.sub(r'^[\s:：/、,，\-—]+|[\s:：/、,，\-—]+$', '', out)
    return out.strip()


def _tokenize_clue(text: str) -> list[str]:
    return [tok for tok in _SPLIT_RE.split(text) if tok]


def lookup_mystery_clues(
    clue_text: str,
    database: Sequence[MysteryEntry] = MYSTERY_DATABASE,
) -> Optional[MysteryMatch]:
    """根据神秘妖怪线索文本查询对应式神与推荐路线。

    消歧优先级：
    1. 直接命中式神标准名或别称（如页面已给出明确式神名）；
    2. 某套官方线索词组完整命中（全部词命中时，词数更多、字符更长者优先）；
    3. 部分命中（如 OCR 漏扫其中一个词）：要求命中 >=2 个词，或命中 1 个高辨识度专有词
       （不在 _GENERIC_SINGLE_CLUES 且长度 >= 2），避免单泛词误判。
    """
    norm = normalize_clue_text(clue_text)
    if not norm:
        return None
    # 如果包含「线索」前缀，去掉前缀和前部 UI 干扰
    if '线索' in norm:
        norm = extract_clue_text([norm])
    else:
        norm = _strip_ui_noise(norm)
    if not norm:
        return None

    tokens = _tokenize_clue(norm)
    token_set = set(tokens)
    compact = ''.join(tokens)

    # 1) 式神名称/别称直达（仅当长度 >= 2 且整段里出现）
    for entry in database:
        names = (entry.name,) + entry.aliases
        for nm in names:
            if len(nm) >= 2 and nm in compact:
                return MysteryMatch(
                    entry=entry,
                    matched_clues=(nm,),
                    score=1000.0 + len(nm),
                    raw_clue=norm,
                )

    best: Optional[MysteryMatch] = None
    best_tied_generic = False

    for entry in database:
        for clue_set in entry.clue_sets:
            if not clue_set:
                continue
            matched: list[str] = []
            exact_hits = 0
            distinctive_hits = 0
            char_weight = 0

            for kw in clue_set:
                if kw in token_set:
                    matched.append(kw)
                    exact_hits += 1
                    char_weight += len(kw) * 2
                    if len(kw) >= 2 and kw not in _GENERIC_SINGLE_CLUES:
                        distinctive_hits += 1
                elif kw in compact:
                    matched.append(kw)
                    char_weight += len(kw)
                    if len(kw) >= 2 and kw not in _GENERIC_SINGLE_CLUES:
                        distinctive_hits += 1

            hit_count = len(matched)
            if hit_count == 0:
                continue

            total_kw = len(clue_set)
            full_match = (hit_count == total_kw)

            # 最低置信度门禁：防单泛词瞎猜
            if not full_match:
                if hit_count == 1 and distinctive_hits == 0:
                    continue
                if total_kw >= 2 and hit_count == 1 and len(matched[0]) < 2:
                    continue
            else:
                # 单元素线索集也必须是非泛词且长度 >= 2
                if total_kw == 1 and (len(matched[0]) < 2 or matched[0] in _GENERIC_SINGLE_CLUES):
                    continue

            coverage = hit_count / float(total_kw)
            score = (
                (200.0 if full_match else 0.0)
                + hit_count * 40.0
                + distinctive_hits * 25.0
                + exact_hits * 12.0
                + coverage * 30.0
                + char_weight * 2.0
            )
            # 若输入中多出未匹配的词，轻微惩罚（防止多线索输入误匹配短子集）
            unmatched_tokens = max(0, len(tokens) - hit_count)
            score -= unmatched_tokens * 3.0

            cand = MysteryMatch(
                entry=entry,
                matched_clues=tuple(matched),
                score=score,
                raw_clue=norm,
            )
            if best is None or cand.score > best.score:
                best = cand
                best_tied_generic = False
            elif best is not None and abs(cand.score - best.score) < 1e-6:
                if cand.entry.name != best.entry.name:
                    best_tied_generic = True

    if best is None:
        return None
    # 如果在非完整命中情况下存在两个不同式神同分冲突，宁可不误打
    if best_tied_generic and best.score < 200.0:
        return None
    return best


def choose_best_route(
    entry: MysteryEntry,
    num_want: int = 1,
    preferred_modes: Sequence[str] = ('orochi', 'explore'),
) -> Optional[MysteryRoute]:
    """为命中的神秘妖怪挑选最合适的刷关路线。

    策略：
    - 默认优先御魂 1~10 层（单人极速、无需地图寻怪、极稳）；
    - 当剩余目标数量较大（>= 6）且存在高产探索路线（单轮产出 >= 4 * 御魂单局产出）时，
      切换为探索章节以显著节省体力；
    - 仅选择在 `preferred_modes` 允许范围内的路线。
    """
    allowed = [r for r in entry.routes if r.mode in preferred_modes]
    if not allowed:
        return None

    orochi_routes = sorted(
        (r for r in allowed if r.mode == 'orochi'),
        key=lambda r: (-r.per_run, _orochi_layer_order(r.stage)),
    )
    explore_routes = sorted(
        (r for r in allowed if r.mode == 'explore'),
        key=lambda r: (-r.per_run,),
    )

    if orochi_routes and explore_routes:
        best_o = orochi_routes[0]
        best_e = explore_routes[0]
        if num_want >= 6 and best_e.per_run >= best_o.per_run * 4:
            return best_e
        return best_o

    if orochi_routes:
        return orochi_routes[0]
    if explore_routes:
        return explore_routes[0]
    return allowed[0]


def calc_runs(num_want: int, per_run: int, max_runs: int = 12) -> int:
    """根据剩余击杀数和单局保底产出计算需要刷关的次数（带安全上限）。"""
    want = max(1, int(num_want or 1))
    gain = max(1, int(per_run or 1))
    runs = int(math.ceil(want / float(gain)))
    return max(1, min(runs, max(1, int(max_runs))))


def _orochi_layer_order(stage: str) -> int:
    order = ('壹层', '贰层', '叁层', '肆层', '伍层',
             '陆层', '柒层', '捌层', '玖层', '拾层')
    try:
        return order.index(stage)
    except ValueError:
        return 99
