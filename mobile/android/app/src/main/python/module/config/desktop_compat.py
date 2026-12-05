"""为旧版桌面配置构造 APK 使用的参数视图。"""

from copy import deepcopy

from tasks.Component.Costume.config import SignType
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.HeroTest.config import Layer
from tasks.Sougenbi.config import SougenbiClass
from tasks.Script.config_device import ControlMethod, ScreenshotMethod


IMPORT_MARKER = '_oasx_desktop_import'


def _group(data: dict, task: str, group: str) -> dict:
    task_data = data.get(task)
    value = task_data.get(group) if isinstance(task_data, dict) else None
    return value if isinstance(value, dict) else {}


def adapt_imported_device(data: dict) -> None:
    # APK 截图与控制由本机桥接提供，配置页仍使用现有合法枚举。
    device = _group(data, 'script', 'device')
    defaults = {
        'serial': 'auto',
        'handle': '',
        'screenshot_method': ScreenshotMethod.AUTO.value,
        'control_method': ControlMethod.ADB.value,
        'adb_restart': False,
        'emulatorinfo_type': 'auto',
        'emulatorinfo_name': '',
        'emulatorinfo_path': '',
        'emulator_window_minimize': False,
        'run_background_only': False,
    }
    for key, default in defaults.items():
        if key in device:
            device[key] = default


def desktop_task_view(document: dict) -> dict:
    """旧字段留在文件中，APK 模型使用等价的枚举和未启用阵容的默认位置。"""
    data = deepcopy(document)
    costume = _group(data, 'global_game', 'costume_config')
    if isinstance(costume.get('costume_sign_type'), bool):
        costume['costume_sign_type'] = SignType.COSTUME_SIGN_DEFAULT.value

    sougenbi = _group(data, 'sougenbi', 'sougenbi_config')
    old_class = sougenbi.get('sougenbi_class')
    for option in SougenbiClass:
        if old_class == f'{option.value}之阵':
            sougenbi['sougenbi_class'] = option.value
            break

    hero = _group(data, 'hero_test', 'herotest')
    if hero.get('layer') == '源赖光经验副本':
        hero['layer'] = Layer.YANWU.value

    for task in data.values():
        if not isinstance(task, dict):
            continue
        for group in task.values():
            if not isinstance(group, dict) or group.get('preset_enable') is not False:
                continue
            for key in ('preset_group', 'preset_team'):
                if group.get(key) == -1:
                    group[key] = GeneralBattleConfig.__fields__[key].default
    return data


def merge_config_document(original, before, after):
    """只把模型变更应用到原始文档，保留未建模字段和未编辑的旧值。"""
    if before == after:
        return original
    if isinstance(original, dict) and isinstance(before, dict) and isinstance(after, dict):
        merged = dict(original)
        for key, value in after.items():
            if key in before and before[key] == value:
                continue
            merged[key] = merge_config_document(merged.get(key), before.get(key), value)
        return merged
    if isinstance(original, list) and isinstance(before, list) and isinstance(after, list):
        if len(original) == len(before) == len(after):
            return [merge_config_document(old, prior, new)
                    for old, prior, new in zip(original, before, after)]
    return after
