"""使用本地原始样例验证配置导入，不把账号配置复制进仓库。"""

import codecs
import http.client
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import quote, urlencode


ROOT = Path(__file__).resolve().parents[2] / 'android/app/src/main/python'
sys.path.insert(0, str(ROOT))

from module.config.desktop_compat import IMPORT_MARKER
from module.config.config_model import ConfigModel
from oas_mobile.config_import import MAX_CONFIG_BYTES
from oas_mobile import server, task_runner


@contextmanager
def local_server(workspace):
    with (patch.object(server, '_workspace', return_value=workspace),
          patch.object(task_runner, 'prepare_workspace', return_value=workspace)):
        with ThreadingHTTPServer(('127.0.0.1', 0), server._Handler) as httpd:
            worker = Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                yield httpd.server_port
            finally:
                httpd.shutdown()
                worker.join()


def request(port, path, *, method='GET', body=None, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def upload(port, name, raw):
    status, data = request(port, '/config/import?' + urlencode({'file_name': name}),
                           method='POST', body=raw,
                           headers={'Content-Type': 'application/octet-stream'})
    return status, json.loads(data)


class ConfigImportTests(unittest.TestCase):
    def setUp(self):
        self._temp = TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.workspace = self._temp.name
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.workspace)
        self._server = local_server(self.workspace)
        self.port = self._server.__enter__()
        self.addCleanup(self._server.__exit__, None, None, None)

    def read_document(self, name):
        path = Path(self.workspace) / 'config' / f'{name}.json'
        return json.loads(path.read_text(encoding='utf-8'))

    def test_original_desktop_file_and_real_config_edit(self):
        fixture = os.environ.get('OAS_DESKTOP_CONFIG_FIXTURE')
        if not fixture:
            self.skipTest('请设置 OAS_DESKTOP_CONFIG_FIXTURE 指向原始大号.json')
        path = Path(fixture)
        source = path.read_bytes()
        expected = json.loads(source.decode('utf-8-sig'))
        code, result = upload(self.port, path.name, source)
        self.assertEqual(code, 200)
        self.assertTrue(result['ok'])
        self.assertEqual(result['config_name'], '大号')
        self.assertEqual(result['configs'], ['大号'])
        self.assertEqual(len(result['enabled_tasks']), 21)
        self.assertIn('RyouToppa', result['enabled_tasks'])

        expected[IMPORT_MARKER] = True
        expected['script']['device'].update(
            serial='auto', handle='', screenshot_method='auto', control_method='adb',
            adb_restart=False, emulatorinfo_type='auto', emulatorinfo_name='',
            emulatorinfo_path='', emulator_window_minimize=False, run_background_only=False,
        )
        dashboard = [key for key, value in expected.items()
                     if isinstance(value, dict) and 'scheduler' in value]
        self.assertEqual(len(dashboard), 75)
        # 布尔断言避免失败时由 unittest 回显完整账号配置。
        self.assertTrue(self.read_document('大号') == expected, '导入后的原始任务数据不一致')
        model = ConfigModel('大号')
        self.assertEqual(model.script.device.control_method.value, 'adb')
        self.assertEqual(model.sougenbi.sougenbi_config.sougenbi_class.value, '痴')
        self.assertEqual(model.hero_test.herotest.layer.value, '鬼兵演武')
        self.assertEqual(model.ryou_toppa.scheduler.priority, expected['ryou_toppa']['scheduler']['priority'])
        self.assertEqual(model.kekkai_utilize.scheduler.success_interval.total_seconds(), 6 * 3600)

        name = quote('大号')
        code, _ = request(self.port, f'/config_tasks?config={name}')
        self.assertEqual(code, 200)
        code, data = request(self.port, f'/{name}/RyouToppa/RaidConfig/LimitCount/value?value=55&types=integer',
                             method='PUT')
        self.assertEqual((code, data), (200, b'true'))
        expected['ryou_toppa']['raid_config']['limit_count'] = 55
        self.assertTrue(self.read_document('大号') == expected, '参数保存改动了其他字段')
        self.assertEqual(ConfigModel('大号').ryou_toppa.raid_config.limit_count, 55)

    def test_bom_and_file_name_fallback_case_insensitive(self):
        code, result = upload(self.port, '测试配置.JSON', codecs.BOM_UTF8 + b'{"config_name":" "}')
        self.assertEqual(code, 200)
        self.assertEqual(result['config_name'], '测试配置')
        self.assertFalse(result['renamed'])
        self.assertEqual(self.read_document('测试配置')['config_name'], '测试配置')
        model = ConfigModel('测试配置')
        self.assertTrue(model.desktop_imported)
        self.assertNotIn('_desktop_imported', model.model_dump())
        self.assertFalse(ConfigModel().desktop_imported)

    def test_import_succeeds_on_filesystem_without_hard_links(self):
        with patch('module.config.atomicwrites._move_atomic',
                   side_effect=PermissionError('hard links unavailable')):
            code, result = upload(self.port, '配置.json', b'{"version_marker":"original"}')
            self.assertEqual(code, 200)
            self.assertEqual(result['config_name'], '配置')
            code, result = upload(self.port, '配置.json', b'{"version_marker":"new"}')
            self.assertEqual(code, 200)
            self.assertEqual(result['config_name'], '配置_import')
        self.assertEqual(self.read_document('配置')['version_marker'], 'original')
        self.assertEqual(self.read_document('配置_import')['version_marker'], 'new')

    def test_concurrent_imports_keep_original_and_allocate_suffixes(self):
        code, _ = upload(self.port, '同名.json', b'{"version_marker":"original"}')
        self.assertEqual(code, 200)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: upload(self.port, '同名.json', b'{"version_marker":"new"}'),
                                    range(3)))
        self.assertTrue(all(code == 200 and data['renamed'] for code, data in results))
        names = {data['config_name'] for _, data in results}
        self.assertEqual(names, {'同名_import', '同名_import_2', '同名_import_3'})
        self.assertEqual(self.read_document('同名')['version_marker'], 'original')
        for name in names:
            self.assertEqual(self.read_document(name)['config_name'], name)
        code, data = request(self.port, '/config_list')
        self.assertEqual(code, 200)
        self.assertEqual(set(json.loads(data)), names | {'同名'})

    def test_invalid_config_never_publishes_file_or_logs_payload(self):
        secret = 'PRIVATE_TEST_SENTINEL'
        bad_values = (
            b'[]', b'{', b'\xff', b'{"config_name":"../bad"}', b'{"config_name":".hidden"}',
            b'{"weight":NaN}', b'{"unknown":"\\ud800"}',
            json.dumps({'bondling_fairyland': {'scheduler': {'next_run': secret}},
                        'disciple_account_list': [{'account': secret, 'password': secret}]}).encode(),
        )
        with self.assertLogs(server.logger, level='INFO') as logs:
            for raw in bad_values:
                code, result = upload(self.port, '失败.json', raw)
                self.assertEqual(code, 400)
                self.assertNotIn(secret, result['error'])
        self.assertNotIn(secret, '\n'.join(logs.output))
        self.assertFalse(list((Path(self.workspace) / 'config').glob('*.json')))

    def test_request_size_limit_before_reading(self):
        code, data = request(self.port, '/config/import?file_name=large.json', method='POST', body=b'',
                             headers={'Content-Length': str(MAX_CONFIG_BYTES + 1)})
        self.assertEqual(code, 413)
        self.assertFalse(json.loads(data)['ok'])


if __name__ == '__main__':
    unittest.main()
