import importlib.util
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('thermal', Path(__file__).parent / 'backend.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class ThermalTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = patch.object(m, 'STATE', Path(self.temp.name))
        self.state.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.state.stop)

    def test_cpu_preserves_baseline_and_verifies(self):
        base = {'temp': 100, 'slow': 45, 'fast': 54}
        with patch.object(m, 'cpu_info', side_effect=[base, {**base, 'temp': 90}]), patch.object(m, 'run', return_value='') as run:
            m.action({'action': 'apply-cpu', 'temp': 90})
            run.assert_called_once_with(['/usr/bin/ryzenadj', '--tctl-temp=90'], privileged=True)
            self.assertEqual(m.load()['cpuOriginal'], base)

    def test_cpu_override_reported_and_restore_retained(self):
        base = {'temp': 100, 'slow': 45, 'fast': 54}
        with patch.object(m, 'cpu_info', return_value=base), patch.object(m, 'run', return_value=''):
            with self.assertRaisesRegex(RuntimeError, 'did not match'):
                m.action({'action': 'apply-cpu', 'temp': 90})
        self.assertEqual(m.load()['cpuOriginal'], base)

    def test_cpu_will_not_increase_power(self):
        base = {'temp': 100, 'slow': 25, 'fast': 35}
        with patch.object(m, 'cpu_info', return_value=base), patch.object(m, 'run', return_value='') as run:
            with self.assertRaisesRegex(RuntimeError, 'no higher'):
                m.action({'action': 'apply-cpu', 'temp': 90, 'limitPower': True, 'slow': 35, 'fast': 45})
            run.assert_not_called()

    def test_cpu_restore_and_boot_expiry(self):
        base = {'temp': 100, 'slow': 45, 'fast': 54}
        m.save({'boot': m.BOOT, 'cpuOriginal': base})
        with patch.object(m, 'cpu_info', return_value=base), patch.object(m, 'run', return_value='') as run:
            m.action({'action': 'restore-cpu'})
            self.assertIn('--slow-limit=45000', run.call_args.args[0])
        with patch.object(m, 'BOOT', 'new-boot'):
            self.assertNotIn('cpuOriginal', m.load())

class RefreshConcurrencyTests(unittest.TestCase):
    setUp = ThermalTests.setUp

    def test_monitoring_works_while_change_lock_is_held(self):
        import contextlib
        import io
        import json
        import fcntl
        with (m.STATE / 'request.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            output = io.StringIO()
            with patch.object(m.sys, 'argv', ['backend.py', '{"action":"status","gpu":false}']), contextlib.redirect_stdout(output):
                m.main()
            self.assertTrue(json.loads(output.getvalue())['ok'])

    def test_concurrent_tuning_still_blocked(self):
        import contextlib
        import io
        import json
        import fcntl
        with (m.STATE / 'request.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            output = io.StringIO()
            with patch.object(m.sys, 'argv', ['backend.py', '{"action":"apply-gpu","watts":45}']), patch.object(m, 'action') as action, contextlib.redirect_stdout(output):
                m.main()
            self.assertFalse(json.loads(output.getvalue())['ok'])
            action.assert_not_called()
if __name__ == '__main__':
    unittest.main()
