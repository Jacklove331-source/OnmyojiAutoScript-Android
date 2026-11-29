"""Exercise the mobile AI recovery trigger, storage and virtual display contracts."""
from pathlib import Path
import os
import sys
import tempfile
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PY_ROOT = Path(__file__).resolve().parents[2] / 'android/app/src/main/python'
sys.path.insert(0, str(PY_ROOT))

from module.ai_recovery.config import AiRecoveryConfig
from module.ai_recovery.evidence import EvidenceStore
from module.ai_recovery.integration import TaskAdapter
from module.ai_recovery.kb import KnowledgeBase
from module.ai_recovery.budget import BudgetGuard
from module.ai_recovery.templates import TemplateLibrary
from module.ai_recovery.types import Anomaly, Outcome, RecoveryResult
from module.device.device import Device
from module.exception import GamePageUnknownError, GameStuckError
from oas_mobile import server, task_runner, ota_updater, device_guard
from oas_mobile.ai_recovery_history import build_payload
from tasks.base_task import BaseTask
from tasks.GameUi import navigator


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name) / 'oas'
        self.ai_dir = self.workspace / 'log/ai_recovery'
        self.env = patch.dict(os.environ, {'OAS_AI_LOG_DIR': str(self.ai_dir)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cfg = AiRecoveryConfig()

    def test_prepare_workspace_sets_writable_ai_directory(self):
        java = ModuleType('java')
        java.jclass = Mock()
        java.jclass.return_value.getPlatform.return_value.getApplication.return_value.getFilesDir.return_value.getAbsolutePath.return_value = str(Path(self.temp.name))
        original_cwd = os.getcwd()
        try:
            with patch.dict(sys.modules, {'java': java}):
                self.assertEqual(task_runner.prepare_workspace(), str(self.workspace))
                self.assertEqual(Path(os.environ['OAS_AI_LOG_DIR']), self.ai_dir)
                self.assertTrue(self.ai_dir.is_dir())
        finally:
            os.chdir(original_cwd)

    def test_service_start_sets_ai_directory_before_activating_overlay(self):
        seen = []
        def activate(*args, **kwargs):
            seen.append((Path(os.environ['OAS_AI_LOG_DIR']), self.ai_dir.is_dir()))
        with (
            patch.object(server, '_workspace', return_value=str(self.workspace)),
            patch.object(server, '_HTTPD', None),
            patch.object(server, '_SERVER_THREAD', None),
            patch.object(server, 'ThreadingHTTPServer'),
            patch.object(server.threading, 'Thread'),
            patch.object(ota_updater, 'activate_overlay', side_effect=activate),
            patch.object(device_guard, 'start_guard_loop'),
        ):
            server.start(0)
        self.assertEqual(seen, [(self.ai_dir, True)])

    def test_real_incident_is_visible_in_frontend_history(self):
        store = EvidenceStore(config_name='oas1')
        anomaly = Anomaly(type='device_stuck', task='Probe', incident_id='host-test')
        incident = store.begin(anomaly.incident_id, anomaly)
        store.finish(incident, RecoveryResult(
            Outcome.RECOVERED, anomaly.incident_id, ai_called=True, verified=True))
        history = build_payload(str(self.workspace))
        self.assertEqual(history['total'], 1)
        self.assertEqual(history['summary']['recovered'], 1)
        self.assertEqual(history['summary']['ai_calls'], 1)
        self.assertEqual(history['entries'][0]['id'], anomaly.incident_id)

    def test_knowledge_and_budget_use_the_writable_directory(self):
        kb = KnowledgeBase(self.cfg, config_name='oas1')
        kb.record(Anomaly(type='unknown_page', task='Probe'), None, [], True, '0', (1280, 720))
        self.assertTrue((self.ai_dir / 'knowledge.jsonl').is_file())
        self.assertEqual(kb.seen_path.parent, self.ai_dir)
        self.assertEqual(BudgetGuard(self.cfg, 'oas1').path, self.ai_dir / 'budget_oas1.json')

    def test_relative_templates_are_in_the_writable_directory(self):
        self.assertEqual(TemplateLibrary(self.cfg).root, self.ai_dir / 'templates')

    def test_absolute_and_explicit_storage_paths_are_preserved(self):
        custom = Path(self.temp.name) / 'custom'
        self.cfg.templates.dir = str(custom)
        self.cfg.knowledge.path = str(custom / 'custom.jsonl')
        self.assertEqual(TemplateLibrary(self.cfg).root, custom)
        self.assertEqual(KnowledgeBase(self.cfg).path, custom / 'custom.jsonl')
        self.assertEqual(TemplateLibrary(self.cfg, root=self.workspace).root, self.workspace)
        self.assertEqual(KnowledgeBase(self.cfg, path=self.workspace / 'explicit.jsonl').path,
                         self.workspace / 'explicit.jsonl')

    def test_desktop_defaults_are_preserved_without_override(self):
        with patch.dict(os.environ):
            os.environ.pop('OAS_AI_LOG_DIR', None)
            self.assertEqual(TemplateLibrary(self.cfg).root, PY_ROOT / self.cfg.templates.dir)
            self.assertEqual(KnowledgeBase(self.cfg).path, PY_ROOT / self.cfg.knowledge.path)


class DeviceRecoveryTests(unittest.TestCase):
    def make_task(self):
        config = SimpleNamespace(global_game=SimpleNamespace(costume_config=None))
        device = Device()
        with patch.object(BaseTask, 'check_costume'):
            task = BaseTask(config, device)
        task._ai_cfg = AiRecoveryConfig(enabled=True, mode='auto')
        task._ai_cfg_at = time.time()
        task.ai_recover = Mock(return_value=RecoveryResult(Outcome.RECOVERED, 'stuck'))
        return task, device

    def test_stuck_device_invokes_bound_task_recovery(self):
        task, device = self.make_task()
        device._stuck_since = time.monotonic() - 151
        self.assertFalse(device.stuck_record_check())
        task.ai_recover.assert_called_once()
        self.assertEqual(task.ai_recover.call_args.kwargs['kind'], 'device_stuck')
        self.assertLess(time.monotonic() - device._stuck_since, 1)

    def test_unrecovered_device_still_raises_original_error(self):
        task, device = self.make_task()
        task.ai_recover.return_value = RecoveryResult(Outcome.UNAVAILABLE, 'stuck')
        device._stuck_since = time.monotonic() - 151
        with self.assertRaises(GameStuckError):
            device.stuck_record_check()

    def test_disabled_ai_does_not_call_recovery(self):
        task, device = self.make_task()
        task._ai_cfg.enabled = False
        device._stuck_since = time.monotonic() - 151
        with self.assertRaises(GameStuckError):
            device.stuck_record_check()
        task.ai_recover.assert_not_called()

    def test_new_task_rebinds_device_callback(self):
        task, device = self.make_task()
        with patch.object(BaseTask, 'check_costume'):
            newer = BaseTask(task.config, device)
        self.assertIs(device._ai_stuck_handler.__self__, newer)

    def test_back_uses_virtual_display_api(self):
        device = SimpleNamespace(press_back=Mock(), adb_shell=Mock())
        TaskAdapter(SimpleNamespace(device=device)).back()
        device.press_back.assert_called_once_with()
        device.adb_shell.assert_not_called()

    def test_back_keeps_desktop_adb_fallback(self):
        device = SimpleNamespace(adb_shell=Mock())
        TaskAdapter(SimpleNamespace(device=device)).back()
        device.adb_shell.assert_called_once_with(['input', 'keyevent', '4'])

    def test_back_failure_does_not_send_input_to_the_main_screen(self):
        device = SimpleNamespace(press_back=Mock(side_effect=RuntimeError()), adb_shell=Mock())
        with self.assertRaises(RuntimeError):
            TaskAdapter(SimpleNamespace(device=device)).back()
        device.adb_shell.assert_not_called()


class NavigationRecoveryTests(unittest.TestCase):
    def setUp(self):
        timer = Mock()
        timer.start.return_value = timer
        timer.reached.return_value = True
        timer_patch = patch.object(navigator, 'Timer', return_value=timer)
        timer_patch.start()
        self.addCleanup(timer_patch.stop)

    def make_task(self, recovery=True, close=False):
        destination = SimpleNamespace(key='destination', name='Destination')
        task = navigator.GameUi.__new__(navigator.GameUi)
        task.navigator = SimpleNamespace(resolve_page=lambda page: page, current_page=None)
        task._refresh_current_page = Mock(return_value=None)
        task.close_unknown_pages = Mock(return_value=close)
        task._log_navigation_timeout = Mock()
        task._run_enter_success_hooks_if_needed = Mock()
        task._finalize_arrival = Mock(return_value=True)
        task.ai_recover_unknown_page = Mock(return_value=recovery)
        return task, destination

    def test_navigation_timeout_invokes_ai_then_resumes(self):
        task, destination = self.make_task()
        task._refresh_current_page.side_effect = [None, destination]
        self.assertTrue(task.goto_page(destination, timeout=0))
        task.ai_recover_unknown_page.assert_called_once_with()
        task._log_navigation_timeout.assert_not_called()

    def test_successful_back_cannot_indefinitely_delay_ai(self):
        task, destination = self.make_task(close=True)
        task._refresh_current_page.side_effect = [None, destination]
        self.assertTrue(task.goto_page(destination, timeout=0))
        task.ai_recover_unknown_page.assert_called_once_with()

    def test_failed_ai_preserves_navigation_timeout(self):
        task, destination = self.make_task(recovery=False)
        with self.assertRaises(GamePageUnknownError):
            task.goto_page(destination, timeout=0)
        task.ai_recover_unknown_page.assert_called_once_with()

    def test_ai_is_attempted_only_once_per_navigation(self):
        task, destination = self.make_task()
        with self.assertRaises(GamePageUnknownError):
            task.goto_page(destination, timeout=0)
        task.ai_recover_unknown_page.assert_called_once_with()

    def test_navigation_during_ai_does_not_reenter_ai(self):
        task, destination = self.make_task()
        task._ai_busy = True
        with self.assertRaises(GamePageUnknownError):
            task.goto_page(destination, timeout=0)
        task.ai_recover_unknown_page.assert_not_called()

    def test_recovery_adapter_can_close_popups_without_reentering_ai(self):
        task = navigator.GameUi.__new__(navigator.GameUi)
        task.maybe_screenshot = Mock()
        task.device = SimpleNamespace(is_desktop=True, app_lost_login=lambda: False, press_back=Mock())
        task.device.adb_shell = Mock()
        task.navigator = SimpleNamespace(local_unknown_closers=[], unknown_close_history=[])
        task.DEFAULT_UNKNOWN_CLOSERS = ()
        task._record_unknown_close_event = Mock()
        task.ai_try_learned_template = Mock(return_value=True)
        with patch.object(navigator.time, 'sleep'):
            self.assertTrue(TaskAdapter(task).close_popup_local())
        task.ai_try_learned_template.assert_not_called()
        task.device.adb_shell.assert_called_once_with(['input', 'keyevent', '4'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
