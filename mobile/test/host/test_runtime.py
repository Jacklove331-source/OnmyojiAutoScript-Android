"""Behavioral checks of the real mobile modules with an isolated fake game/device."""
import importlib.util
import pathlib
import sys
import threading
import time
import types
import unittest

ROOT = pathlib.Path(sys.argv.pop(1))
sys.path.insert(0, str(ROOT))


class Quiet:
    def __getattr__(self, key):
        return lambda *a, **k: None


def load(name):
    spec = importlib.util.spec_from_file_location('oas_mobile.' + name, ROOT / 'oas_mobile' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.instantiated = threading.Event()
        self.navigation_timer_reset = False
        self.task_started_with_fresh_timer = False
        self.login_ok = True
        self.paused = False
        self.runner = load('task_runner')
        self.runner.prepare_workspace = lambda: '/isolated'
        import logging

        self.task_log_handler = self.runner._task_log_handler
        self.runner._task_log_handler = lambda *args: logging.NullHandler()
        self.runner._make_config = lambda name: types.SimpleNamespace(model=types.SimpleNamespace())
        bridge = types.ModuleType('oas_mobile.bridge')
        bridge.paused = lambda: self.paused
        sys.modules['oas_mobile.bridge'] = bridge
        import oas_mobile
        oas_mobile.bridge = bridge
        login = types.ModuleType('oas_mobile.login')
        login.ensure_logged_in = lambda display, *, package: self.login_ok
        sys.modules['oas_mobile.login'] = login
        device = types.ModuleType('module.device.device')
        device.Device = lambda config: types.SimpleNamespace(
            app_start=lambda: 1, _ensure_display=lambda: 1, _target=lambda: 'test.game',
            stuck_record_clear=lambda: setattr(self, 'navigation_timer_reset', True),
        )
        sys.modules['module.device.device'] = device
        errors = types.ModuleType('module.exception')
        errors.TaskEnd = type('TaskEnd', (Exception,), {})
        sys.modules['module.exception'] = errors
        task_module = types.ModuleType('tasks.Probe.script_task')
        outer = self

        class Task:
            def __init__(self, config, device):
                outer.task_started_with_fresh_timer = outer.navigation_timer_reset
                outer.instantiated.set()

            def run(self):
                outer.entered.set()
                while not outer.release.wait(.01):
                    if 'oas_mobile.runtime' in sys.modules:
                        sys.modules['oas_mobile.runtime'].checkpoint()
                return True

        task_module.ScriptTask = Task
        sys.modules['tasks.Probe.script_task'] = task_module
        logger = types.ModuleType('module.logger')
        logger.logger = Quiet()
        sys.modules['module.logger'] = logger

    def tearDown(self):
        self.paused = False
        self.release.set()

    def wait_done(self):
        deadline = time.monotonic() + 1
        while self.runner.status()['running'] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertFalse(self.runner.status()['running'])

    def test_duplicate_start_returns_without_deadlock(self):
        self.runner.run_task('Probe')
        self.assertTrue(self.entered.wait(1))
        result = []
        caller = threading.Thread(target=lambda: result.append(self.runner.run_task('Probe')), daemon=True)
        caller.start()
        caller.join(.3)
        self.assertFalse(caller.is_alive(), 'duplicate start deadlocked')
        self.assertFalse(result[0]['ok'])

    def test_login_failure_never_starts_business_task(self):
        self.login_ok = False
        self.release.set()
        self.runner.run_task('Probe', wait=True)
        self.assertFalse(self.instantiated.is_set(), 'task started after failed login')
        self.assertFalse(self.runner.status()['ok'])

    def test_manual_restart_leaves_login_to_restart_itself(self):
        self.login_ok = False
        self.release.set()
        sys.modules['tasks.Restart.script_task'] = sys.modules['tasks.Probe.script_task']
        self.addCleanup(sys.modules.pop, 'tasks.Restart.script_task')
        self.runner.run_task('Restart', wait=True)
        self.assertTrue(self.runner.status()['ok'])
        self.assertTrue(self.instantiated.is_set())
        self.assertFalse(self.navigation_timer_reset)

    def test_successful_login_resets_the_navigation_timer_before_the_task(self):
        self.release.set()
        self.runner.run_task('Probe', wait=True)
        self.assertTrue(self.task_started_with_fresh_timer)

    def test_stop_cancels_current_task(self):
        self.assertTrue(callable(getattr(self.runner, 'stop_task', None)), 'no task stop operation')
        self.runner.run_task('Probe')
        self.assertTrue(self.entered.wait(1))
        result = self.runner.stop_task(wait=True)
        self.wait_done()
        self.assertTrue(result['stopped'])
        self.assertTrue(self.runner.status()['cancelled'])
        self.assertFalse(self.runner.status()['ok'])

    def test_status_log_snapshot_cannot_mutate_live_state(self):
        self.runner._log('keep this')
        snap = self.runner.status()
        snap['log_tail'].clear()
        self.assertTrue(self.runner.status()['log_tail'])

    def test_real_task_result_is_written_to_the_private_log_directory(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as workspace:
            self.runner.prepare_workspace = lambda: workspace
            self.runner._task_log_handler = self.task_log_handler
            self.release.set()
            result = self.runner.run_task('Probe', wait=True)
            log_dir = pathlib.Path(workspace) / 'log' / result['run_id']
            written = list(log_dir.glob('*_oas1_Probe.txt'))
            self.assertEqual(len(written), 1)
            text = written[0].read_text(encoding='utf-8')
            self.assertIn('task instantiated: tasks.Probe.script_task', text)
            self.assertIn('task finished: ok=True', text)

    def test_unavailable_log_storage_does_not_stop_the_task(self):
        def fail_to_open(*args):
            raise OSError('isolated disk failure')

        self.runner._task_log_handler = fail_to_open
        self.release.set()
        self.runner.run_task('Probe', wait=True)
        self.assertTrue(self.runner.status()['ok'])
        self.assertTrue(any('could not save task log' in line for line in self.runner.status()['log_tail']))

    def test_successful_task_finishes_normally(self):
        self.release.set()
        self.runner.run_task('Probe', wait=True)
        self.assertTrue(self.runner.status()['ok'])
        self.assertFalse(self.runner.status()['running'])

    def test_pause_blocks_work_until_resume(self):
        self.assertTrue((ROOT / 'oas_mobile/runtime.py').exists(), 'no cooperative runtime control')
        self.paused = True
        self.runner.run_task('Probe')
        time.sleep(.1)
        self.assertFalse(self.entered.is_set())
        self.assertEqual(self.runner.status()['phase'], 'paused')
        self.paused = False
        self.assertTrue(self.entered.wait(1))
        self.assertNotEqual(self.runner.status()['phase'], 'paused')

    def test_stop_while_paused_is_responsive(self):
        self.assertTrue(callable(getattr(self.runner, 'stop_task', None)))
        self.paused = True
        self.runner.run_task('Probe')
        time.sleep(.05)
        self.assertTrue(self.runner.stop_task(wait=True)['stopped'])


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = RuntimeTests('test_successful_task_finishes_normally')
        self.fixture.setUp()
        import oas_mobile
        oas_mobile.task_runner = self.fixture.runner
        self.runner = self.fixture.runner
        self.scheduler = load('scheduler')
        from tempfile import TemporaryDirectory

        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.preferences = pathlib.Path(storage.name) / 'safety_limits.json'
        self.totals = pathlib.Path(storage.name) / 'scheduler_rounds.json'
        self.scheduler._round_files = lambda: (self.preferences, self.totals)
        self.configs = []
        self.scheduler.configuration_tasks = lambda config: self.configs.append(config) or [{'name': 'Probe', 'enabled': True}]
        self.scheduler._defer_if_due = lambda *a: None
        from datetime import datetime, timedelta
        self.future = datetime.now() + timedelta(hours=1)
        self.scheduler._native_next = lambda name: types.SimpleNamespace(command='Probe', next_run=self.future)

    def tearDown(self):
        self.fixture.tearDown()
        self.scheduler.stop(wait=True)

    def test_start_without_explicit_list_reads_enabled_selected_config(self):
        result = self.scheduler.start(config_name='oas3')
        self.assertTrue(result['ok'])
        self.assertEqual(result['tasks'], ['Probe'])
        self.assertEqual(result['config'], 'oas3')
        self.assertIn('oas3', self.configs)

    def test_scheduler_duplicate_start_is_bounded(self):
        self.scheduler.start()
        out = []
        caller = threading.Thread(target=lambda: out.append(self.scheduler.start()), daemon=True)
        caller.start()
        caller.join(.3)
        self.assertFalse(caller.is_alive())
        self.assertFalse(out[0]['ok'])

    def test_scheduler_stop_cancels_its_active_task(self):
        self.scheduler.start('Probe')
        self.assertTrue(self.fixture.entered.wait(1))
        result = self.scheduler.stop(wait=True)
        self.assertTrue(result['stopped'])
        self.assertFalse(self.runner.status()['running'])
        self.assertTrue(self.runner.status()['cancelled'])
        self.assertEqual(self.scheduler.status()['completed'], 0)

    def test_scheduler_stays_stopping_until_its_task_cancels(self):
        first_join = threading.Event()
        stop_task = self.runner.stop_task

        def stop_with_delayed_checkpoint(wait=False, timeout=5, run_id=None):
            if not wait or not first_join.is_set():
                if wait:
                    first_join.set()
                return {'ok': True, 'stopped': False, 'status': self.runner.status()}
            return stop_task(wait=wait, timeout=timeout, run_id=run_id)

        self.runner.stop_task = stop_with_delayed_checkpoint
        self.assertTrue(self.scheduler.start('Probe,Probe')['ok'])
        self.assertTrue(self.fixture.entered.wait(1))
        self.scheduler.stop()
        self.assertTrue(first_join.wait(1))
        self.scheduler._THREAD.join(timeout=2)
        status = self.scheduler.status()
        self.assertFalse(status['running'])
        self.assertEqual(status['error'], '')
        self.assertEqual(status['task_index'], 1)
        self.assertTrue(self.runner.status()['cancelled'])

    def test_failed_restart_prevents_the_next_scheduled_task(self):
        names = []

        def run_task(name, config, *, login):
            names.append((name, login))
            return {'ok': True, 'run_id': 'restart'}

        self.runner.run_task = run_task
        self.runner.status = lambda: {
            'run_id': 'restart', 'running': False, 'phase': 'failed', 'ok': False,
            'error': 'Role could not be confirmed',
        }
        self.assertTrue(self.scheduler.start('Restart,Probe')['ok'])
        self.scheduler._THREAD.join(timeout=1)
        status = self.scheduler.status()
        self.assertFalse(status['running'])
        self.assertIn('Role could not be confirmed', status['error'])
        self.assertEqual(names, [('Restart', False)])

    def test_healthy_long_task_is_not_cut_off_after_forty_minutes(self):
        clock = [0.0]
        self.scheduler.time = types.SimpleNamespace(monotonic=lambda: clock[0],
                                                    time=time.time, strftime=time.strftime)
        self.scheduler.start('Probe')
        self.assertTrue(self.fixture.entered.wait(1))
        clock[0] = 3601.0
        time.sleep(.15)
        self.assertTrue(self.runner.status()['running'], 'a healthy task was stopped by an unrelated outer timeout')

    def test_existing_manual_task_is_not_misreported_as_scheduler_work(self):
        self.runner.run_task('Probe')
        self.assertTrue(self.fixture.entered.wait(1))
        self.assertFalse(self.scheduler.start('Probe')['ok'])

    def test_no_enabled_tasks_rejects_start(self):
        self.scheduler.configuration_tasks = lambda name: [{'name': 'Probe', 'enabled': False}]
        self.assertFalse(self.scheduler.start()['ok'])
        self.assertFalse(self.scheduler.status()['running'])

    def test_future_task_waits_for_its_native_due_time(self):
        self.scheduler.start()
        time.sleep(.05)
        self.assertFalse(self.fixture.entered.is_set())
        self.assertGreater(self.scheduler.status()['next_at'], time.time() + 3000)

    def test_daily_round_limit_stops_and_survives_reopening_the_scheduler(self):
        self.preferences.write_text('{"maxRoundsPerDay": 1}', encoding='utf-8')
        self.fixture.release.set()
        self.assertTrue(self.scheduler.start('Probe')['ok'])
        self.scheduler._THREAD.join(timeout=2)
        ended = self.scheduler.status()
        self.assertFalse(ended['running'])
        self.assertTrue(ended['limit_reached'])
        self.assertEqual(ended['rounds_today'], 1)
        self.assertEqual(ended['completed'], 1)

        reloaded = load('scheduler')
        reloaded._round_files = lambda: (self.preferences, self.totals)
        self.assertEqual(reloaded.status()['rounds_today'], 1)
        self.assertTrue(reloaded.status()['limit_reached'])
        self.assertFalse(reloaded.start('Probe')['ok'])
        self.assertTrue(reloaded.status()['limit_reached'])

    def test_daily_round_counter_resets_on_the_next_local_day(self):
        self.preferences.write_text('{"maxRoundsPerDay": 1}', encoding='utf-8')
        self.totals.write_text('{"date": "2000-01-01", "rounds": 99}', encoding='utf-8')
        self.fixture.release.set()
        self.assertTrue(self.scheduler.start('Probe')['ok'])
        self.scheduler._THREAD.join(timeout=2)
        self.assertEqual(self.scheduler.status()['rounds_today'], 1)

    def test_scheduler_status_is_a_snapshot(self):
        self.scheduler.start()
        snapshot = self.scheduler.status()
        snapshot['tasks'].clear()
        self.assertEqual(self.scheduler.status()['tasks'], ['Probe'])

    def test_shizuku_error_does_not_defer_and_auto_resumes_when_ready(self):
        from datetime import datetime, timedelta
        import oas_mobile

        shizuku_ready = {'value': False}
        deferred = []
        attempts = []
        done = threading.Event()

        oas_mobile.bridge.shizuku_available = lambda: shizuku_ready['value']
        self.scheduler._SHIZUKU_POLL_INTERVAL = 0.02
        self.scheduler._defer_if_due = lambda cfg, name, sec: deferred.append((name, sec))
        past = datetime.now() - timedelta(minutes=1)
        self.scheduler._native_next = lambda name: types.SimpleNamespace(command='Probe', next_run=past)

        state = {'status': {'running': False, 'run_id': ''}}

        def fake_run_task(name, config, *, login=True):
            attempts.append(name)
            run_id = f'run-{len(attempts)}'
            if len(attempts) == 1:
                state['status'] = {
                    'running': False, 'run_id': run_id, 'phase': 'failed', 'ok': False,
                    'cancelled': False,
                    'error': 'RuntimeError: background display start failed: error=shizuku unavailable',
                }
            else:
                state['status'] = {
                    'running': False, 'run_id': run_id, 'phase': 'completed', 'ok': True,
                    'cancelled': False, 'error': '',
                }
                done.set()
                self.scheduler._native_next = lambda _: types.SimpleNamespace(
                    command='Probe', next_run=self.future
                )
            return {'ok': True, 'run_id': run_id}

        self.runner.run_task = fake_run_task
        self.runner.status = lambda: dict(state['status'])

        res = self.scheduler.start()
        self.assertTrue(res['ok'])
        deadline = time.monotonic() + 1.5
        while not self.scheduler.status().get('waiting_shizuku') and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.scheduler.status()['waiting_shizuku'])
        self.assertEqual(deferred, [], 'Shizuku 不可用时绝不能把任务推迟 30 分钟')

        # 模拟用户手动打开 Shizuku，调度器应立刻自动拉起游戏重试该任务
        shizuku_ready['value'] = True
        self.assertTrue(done.wait(1.5), 'Shizuku 恢复后未自动重新拉起任务')
        deadline = time.monotonic() + 1.5
        while self.scheduler.status()['completed'] < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(attempts, ['Probe', 'Probe'])
        self.assertFalse(self.scheduler.status()['waiting_shizuku'])
        self.assertEqual(self.scheduler.status()['completed'], 1)

    def test_restart_shizuku_error_waits_instead_of_killing_scheduler(self):
        import oas_mobile

        shizuku_ready = {'value': False}
        attempts = []
        done = threading.Event()
        oas_mobile.bridge.shizuku_available = lambda: shizuku_ready['value']
        self.scheduler._SHIZUKU_POLL_INTERVAL = 0.02

        state = {'status': {'running': False, 'run_id': ''}}

        def fake_run_task(name, config, *, login=True):
            attempts.append(name)
            run_id = f'restart-{len(attempts)}'
            if len(attempts) == 1:
                state['status'] = {
                    'running': False, 'run_id': run_id, 'phase': 'failed', 'ok': False,
                    'cancelled': False,
                    'error': 'RuntimeError: background display start failed: error=shizuku unavailable',
                }
            else:
                state['status'] = {
                    'running': False, 'run_id': run_id, 'phase': 'completed', 'ok': True,
                    'cancelled': False, 'error': '',
                }
                done.set()
            return {'ok': True, 'run_id': run_id}

        self.runner.run_task = fake_run_task
        self.runner.status = lambda: dict(state['status'])

        self.assertTrue(self.scheduler.start('Restart')['ok'])
        deadline = time.monotonic() + 1.5
        while not self.scheduler.status().get('waiting_shizuku') and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.scheduler.status()['running'], 'Restart 遇 Shizuku 未启动不应杀掉调度器')

        shizuku_ready['value'] = True
        self.assertTrue(done.wait(1.5))
        self.assertEqual(attempts, ['Restart', 'Restart'])

    def test_shizuku_mid_task_disconnect_is_classified_as_shizuku_error(self):
        import oas_mobile

        oas_mobile.bridge.shizuku_available = lambda: False
        self.assertTrue(
            self.scheduler._is_shizuku_error(
                'RuntimeError: background capture stopped; refusing main-screen fallback'
            )
        )
        oas_mobile.bridge.shizuku_available = lambda: True
        self.assertFalse(
            self.scheduler._is_shizuku_error(
                'RuntimeError: background capture stopped; refusing main-screen fallback'
            )
        )

    def test_asset_refresh_at_task_end_does_not_kill_scheduler_before_next_task(self):
        import oas_mobile

        refresh_calls = []

        def slow_refresh(ws, cfg, task_name):
            refresh_calls.append(task_name)
            time.sleep(0.15)
            return {'ok': True, 'reason': 'updated'}

        fake_assets = types.ModuleType('oas_mobile.asset_monitor')
        fake_assets.refresh_after_task = slow_refresh
        orig_assets = sys.modules.get('oas_mobile.asset_monitor')
        sys.modules['oas_mobile.asset_monitor'] = fake_assets
        oas_mobile.asset_monitor = fake_assets
        self.addCleanup(
            lambda: sys.modules.__setitem__('oas_mobile.asset_monitor', orig_assets)
            if orig_assets is not None else sys.modules.pop('oas_mobile.asset_monitor', None)
        )

        self.fixture.release.set()
        res = self.scheduler.start('Probe,Probe', interval=60)
        self.assertTrue(res['ok'])
        deadline = time.monotonic() + 3.0
        while self.scheduler.status()['completed'] < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        st = self.scheduler.status()
        self.assertEqual(st['completed'], 2, f'资产刷新竞态导致调度器提前死亡: {st}')
        self.assertEqual(st['error'], '')
        self.assertTrue(st['running'], '跑完一轮后调度器应保持 running=True 等待下一轮')
        self.assertEqual(len(refresh_calls), 2)

    def test_idle_wait_closes_game_and_virtual_display_when_configured(self):
        import oas_mobile

        actions = []
        oas_mobile.bridge.target_package = lambda: 'com.netease.onmyoji'
        oas_mobile.bridge.game_running = lambda pkg=None: True
        oas_mobile.bridge.vdstream_running = lambda: True
        oas_mobile.bridge.vdstream_stop = lambda: actions.append('vd_stop') or True

        fake_exec = types.ModuleType('oas_mobile.shizuku_exec')
        fake_exec.exec_shell = lambda cmd: actions.append(cmd) or ''
        orig_exec = sys.modules.get('oas_mobile.shizuku_exec')
        sys.modules['oas_mobile.shizuku_exec'] = fake_exec
        self.addCleanup(
            lambda: sys.modules.__setitem__('oas_mobile.shizuku_exec', orig_exec)
            if orig_exec is not None else sys.modules.pop('oas_mobile.shizuku_exec', None)
        )

        # 1) 默认 goto_main：不关闭游戏
        self.runner._make_config = lambda name: types.SimpleNamespace(
            model=types.SimpleNamespace(
                script=types.SimpleNamespace(
                    optimization=types.SimpleNamespace(
                        when_task_queue_empty='goto_main',
                        close_game_wait_duration=types.SimpleNamespace(hour=0, minute=0, second=0),
                    )
                )
            )
        )
        idle_state = {'closed': False}
        self.assertFalse(self.scheduler._close_game_for_idle('oas1', 600.0, idle_state))
        self.assertEqual(actions, [])

        # 2) close_game 且等待阈值 5 分钟，但剩余 2 分钟：不关
        self.runner._make_config = lambda name: types.SimpleNamespace(
            model=types.SimpleNamespace(
                script=types.SimpleNamespace(
                    optimization=types.SimpleNamespace(
                        when_task_queue_empty='close_game',
                        close_game_wait_duration=types.SimpleNamespace(hour=0, minute=5, second=0),
                    )
                )
            )
        )
        self.assertFalse(self.scheduler._close_game_for_idle('oas1', 120.0, idle_state))
        self.assertEqual(actions, [])

        # 3) close_game 且剩余 10 分钟（>=5 分钟）：自动强停游戏并关虚拟屏，且同一等待只执行一次
        self.assertTrue(self.scheduler._close_game_for_idle('oas1', 600.0, idle_state))
        self.assertEqual(actions, ['am force-stop com.netease.onmyoji', 'vd_stop'])
        self.assertFalse(self.scheduler._close_game_for_idle('oas1', 580.0, idle_state))
        self.assertEqual(len(actions), 2)

    def test_scheduler_start_clears_stale_overheat_and_respects_manual_resume(self):
        from tempfile import TemporaryDirectory
        import oas_mobile

        guard = load('device_guard')
        oas_mobile.device_guard = guard
        paused_state = {'value': True}
        oas_mobile.bridge.paused = lambda: paused_state['value']
        oas_mobile.bridge.set_paused = lambda v: paused_state.__setitem__('value', bool(v)) or True

        with TemporaryDirectory() as ws:
            self.runner.prepare_workspace = lambda: ws
            # 场景 1：之前曾高温触发过 auto_paused，但现在温度已降到 38.8℃（<42℃ 上限）
            guard._state['auto_paused'] = True
            guard._state['auto_pause_code'] = 'overheat'
            guard._state['auto_pause_reason'] = '电池温度 38.8℃ 过高，暂停降温'
            guard.read_telemetry = lambda: {
                'battery_pct': 96, 'battery_temp_c': 38.8, 'charging': True,
                'network_online': True, 'network_type': 'wifi',
            }
            res = self.scheduler.start()
            self.assertTrue(res['ok'])
            self.assertFalse(res['guard_paused'])
            self.assertFalse(paused_state['value'], '残留过温滞后锁应在重新点击开始托管时自动清除')
            self.scheduler.stop(wait=True)

            # 场景 2：此刻真高温 43.0℃，开始托管会明确上报 guard_paused，点手动继续则立即解除并不被护航立刻重锁
            guard.read_telemetry = lambda: {
                'battery_pct': 96, 'battery_temp_c': 43.0, 'charging': True,
                'network_online': True, 'network_type': 'wifi',
            }
            res2 = self.scheduler.start()
            self.assertTrue(res2['ok'])
            self.assertTrue(res2['guard_paused'])
            self.assertIn('43.0', res2['guard_reason'])
            self.assertTrue(paused_state['value'])

            guard.on_manual_resume(ws, override_minutes=30)
            self.assertFalse(paused_state['value'])
            guard._guard_tick(ws)
            self.assertFalse(paused_state['value'], '手动继续后 30 分钟内护航不应把同一高温原因立刻重锁')


if __name__ == '__main__':
    unittest.main(verbosity=2)
