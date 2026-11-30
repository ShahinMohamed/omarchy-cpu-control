import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('thermal', Path(__file__).parent/'backend.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class PresetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        p = patch.object(m, 'STATE', Path(self.temp.name)); p.start()
        self.addCleanup(p.stop); self.addCleanup(self.temp.cleanup)
        self.config = m.presets()[0]['config']

    def test_exact_user_presets(self):
        values = [(85,45,45000,55000,48000),(95,95,55000,65000,60000),(95,95,65000,80000,75000)]
        for item, expected in zip(m.presets(), values):
            c = m.validate_config(item['config'])
            self.assertEqual(tuple(c[k] for k in ('tctl-temp','apu-skin-temp','stapm-limit','fast-limit','slow-limit')), expected)
            self.assertNotIn('chtc-temp',c)
            self.assertEqual(c['stapm-time'],64); self.assertEqual(c['slow-time'],128)
            self.assertTrue(all(c[k]==180000 for k in c if k.endswith('-current')))

    def test_custom_persists_across_boots_without_applying(self):
        with patch.object(m, 'run') as run:
            saved = m.action({'action':'save-preset','name':'My Balanced','config':self.config})
            run.assert_not_called()
        with patch.object(m, 'BOOT','another-boot'):
            self.assertEqual(m.presets()[-1]['id'],saved['savedId'])
            self.assertEqual(m.presets()[-1]['config'],self.config)

    def test_builtin_cannot_be_overwritten(self):
        with self.assertRaises(RuntimeError):
            m.action({'action':'save-preset','name':'Balanced','config':self.config})
        self.assertEqual(len(m.presets()),3)

    def test_arbitrary_options_and_invalid_values_rejected(self):
        for config in ({**self.config,'enable-oc':1}, {**self.config,'tctl-temp':101}, {**self.config,'fast-limit':'80000; reboot'}, {**self.config,'vrm-current':float('inf')}):
            with self.assertRaises(RuntimeError):m.validate_config(config)

    def test_table_readback_uses_correct_units(self):
        c=m.parse_config('| THM LIMIT CORE | 85.000 | tctl-temp |\n| PPT LIMIT FAST | 55.000 | fast-limit |\n| TDC LIMIT VDD | 180.000 | vrm-current |\n| StapmTimeConst | 64.000 | stapm-time |')
        self.assertEqual(c,{'tctl-temp':85,'fast-limit':55000,'vrm-current':180000,'stapm-time':64})

    def test_applies_supported_arguments_and_captures_recovery(self):
        before={**self.config,'tctl-temp':90,'fast-limit':65000,'slow-limit':54000}
        flags=set(m.FIELDS)
        with patch.object(m,'supported_flags',return_value=flags), patch.object(m,'read_config',side_effect=[before,self.config]), patch.object(m,'run',return_value='') as run:
            result=m.action({'action':'apply-preset','name':'Balanced','config':self.config})
            args=run.call_args.args[0]
            self.assertIn('--fast-limit=55000',args)
            self.assertNotIn('--chtc-temp=95',args)
            self.assertFalse(result['warning'])
        self.assertEqual(m.load()['originalConfig'],before)
        self.assertEqual(m.load()['presetAttempt']['status'],'verified')

    def test_firmware_override_never_claims_verified(self):
        before={**self.config,'fast-limit':65000}
        with patch.object(m,'supported_flags',return_value=set(m.FIELDS)), patch.object(m,'read_config',return_value=before), patch.object(m,'run',return_value=''):
            result=m.action({'action':'apply-preset','name':'Balanced','config':self.config})
        self.assertTrue(result['warning']);self.assertIn('Firmware mismatch',result['message'])
        self.assertEqual(m.load()['presetAttempt']['status'],'partial')

    def test_restore_includes_all_recorded_fields(self):
        saved={**self.config,'fast-limit':65000}
        m.save({'boot':m.BOOT,'originalConfig':saved})
        with patch.object(m,'supported_flags',return_value=set(m.FIELDS)), patch.object(m,'read_config',return_value=saved), patch.object(m,'run',return_value='') as run:
            m.action({'action':'restore-cpu'})
        self.assertIn('--vrm-current=180000',run.call_args.args[0])
        self.assertIn('--stapm-time=64',run.call_args.args[0])

if __name__=='__main__': unittest.main()
