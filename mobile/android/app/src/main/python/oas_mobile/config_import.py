"""校验桌面配置并以新名称原子写入应用私有目录。"""

import json
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from .task_runner import _valid_config
from module.config.config_model import ConfigModel
from module.config.desktop_compat import IMPORT_MARKER, adapt_imported_device
from module.config.utils import write_file


MAX_CONFIG_BYTES = 4 * 1024 * 1024


class ConfigImportError(ValueError):
    pass


def _reject_constant(_value):
    raise ValueError('non-JSON number')


def import_config(workspace: str, file_name: str, raw: bytes) -> dict:
    if not raw or len(raw) > MAX_CONFIG_BYTES:
        raise ConfigImportError('请选择大小不超过 4 MiB 的非空 JSON 文件')
    try:
        document = json.loads(raw.decode('utf-8-sig'), parse_constant=_reject_constant)
        # 确保未知字段也能用标准 UTF-8 JSON 落盘，例如拒绝未配对的代理码点。
        json.dumps(document, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, RecursionError):
        raise ConfigImportError('文件不是有效的 UTF-8 JSON') from None
    if not isinstance(document, dict):
        raise ConfigImportError('配置文件的顶层必须是 JSON 对象')

    requested_name = document.get('config_name')
    if requested_name is not None and not isinstance(requested_name, str):
        raise ConfigImportError('配置名称必须是文本')
    base_name = (requested_name or '').strip()
    if not base_name:
        base_name = file_name[:-5].strip() if file_name.lower().endswith('.json') else ''
    # 配置列表忽略隐藏文件，名称还须为 .json.lock 留出空间。
    max_name_bytes = 255 - len('.json.lock')
    if (not _valid_config(base_name) or base_name.startswith('.')
            or len(base_name.encode('utf-8')) > max_name_bytes):
        raise ConfigImportError('配置名称无效，请检查配置名称或文件名')

    document['config_name'] = base_name
    document[IMPORT_MARKER] = True
    adapt_imported_device(document)
    try:
        model = ConfigModel(document=document)
        enabled_tasks = []
        for key, field in ConfigModel.__fields__.items():
            if 'scheduler' not in getattr(field.type_, '__fields__', {}):
                continue
            scheduler = getattr(model, key).scheduler
            if not isinstance(scheduler.next_run, datetime) or scheduler.next_run.utcoffset() is not None:
                raise ValueError('scheduler next_run must be local time')
            if scheduler.enable:
                enabled_tasks.append(ConfigModel.type(key))
    except (ValidationError, TypeError, ValueError, OverflowError):
        # 验证异常可能包含账号和密码，响应和日志只使用固定文本。
        raise ConfigImportError('配置中的设备或任务参数无效，请检查配置文件') from None

    folder = Path(workspace) / 'config'
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(1000):
        suffix = '' if index == 0 else '_import' if index == 1 else f'_import_{index}'
        stem = base_name[:80 - len(suffix)]
        stem = stem.encode('utf-8')[:max_name_bytes - len(suffix)].decode('utf-8', errors='ignore')
        name = f'{stem}{suffix}'
        document['config_name'] = name
        try:
            write_file(folder / f'{name}.json', document, overwrite=False)
        except FileExistsError:
            continue
        return {'config_name': name, 'enabled_tasks': enabled_tasks, 'renamed': index > 0}
    raise ConfigImportError('同名配置过多，请更换配置名称后重试')
