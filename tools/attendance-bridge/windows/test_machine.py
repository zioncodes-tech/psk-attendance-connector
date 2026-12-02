# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge
import machine
import app

ID = '11111111-1111-4111-8111-111111111111'


def raw():
    return {'connector_id': ID, 'source': 'zk_tcp', 'mode': 'CONNECTOR', 'endpoint': 'https://example.com/catalog/api/v1/integrations/attendance/punches', 'timezone': 'Asia/Kolkata', 'directions': {'0': 'IN', '1': 'OUT'}, 'key_env': 'PATH', 'state_file': 'untrusted-location', 'device': {'host': '192.0.2.2', 'port': 4370, 'expected_serial': 'TEST-SERIAL', 'communication_password_env': 'PATH'}}


class MachineTest(unittest.TestCase):
    def test_device_settings_are_explicit_and_saved_path_environment_are_controlled(self):
        config = machine.settings(raw(), '/protected')
        self.assertNotEqual('PATH', config['key_env'])
        self.assertNotEqual('PATH', config['device']['communication_password_env'])
        self.assertEqual(str(Path('/protected') / ID / (ID + '.sqlite3')), config['state_file'])
        for name in ('host', 'port', 'expected_serial'):
            bad = raw(); bad['device'].pop(name)
            with self.assertRaises(ValueError):
                machine.settings(bad, '/protected')
        for source in ('export', 'direct_adms', 'custom-adapter'):
            bad = raw(); bad['source'] = source
            with self.assertRaises(ValueError):
                machine.settings(bad, '/protected')
        for endpoint in ('http://example.com/catalog/api/v1/integrations/attendance/punches', 'https://user:secret@example.com/api/v1/integrations/attendance/punches', 'https://example.com/not-attendance'):
            bad = raw(); bad['endpoint'] = endpoint
            with self.assertRaises(ValueError):
                machine.settings(bad, '/protected')

    def test_first_last_setup_is_compatible_with_existing_windows_configuration(self):
        settings = raw()
        settings['directions'] = {'AUTO_FIRST_LAST': 'UNKNOWN'}
        config = machine.settings(settings, '/protected')
        self.assertEqual({'AUTO_FIRST_LAST': 'UNKNOWN'}, config['directions'])
        self.assertEqual('UNKNOWN', config['directions'].get('0', 'UNKNOWN'))
        self.assertEqual('UNKNOWN', config['directions'].get('1', 'UNKNOWN'))

    def test_keys_are_device_bound_and_never_assume_a_comm_key(self):
        config = machine.settings(raw(), '/protected')
        machine.validate_keys(config, ID + '.test', '0')
        for key, comm in [('wrong.test', '0'), (ID + '.', '0'), (ID + '.secret', ''), (ID + '.secret', '-1'), (ID + '.secret', 'not-numeric')]:
            with self.assertRaises(ValueError):
                machine.validate_keys(config, key, comm)

    def test_migration_copies_unsent_and_sent_rows_without_deleting_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); config = machine.settings(raw(), root); old, target = root / 'old.sqlite3', Path(config['state_file']); target.parent.mkdir()
            with contextlib.closing(bridge.database(old, bridge.queue_binding(config))) as db:
                bridge.stage(db, [{'employeeCode': '001', 'at': '2026-01-01T03:30:00+00:00', 'direction': 'IN'}])
            before = old.read_bytes()
            machine.migrate_queue(old, target, config)
            self.assertEqual(before, old.read_bytes())
            self.assertEqual(1, machine.pending(config))
            with self.assertRaises(ValueError):
                machine.migrate_queue(old, target, config)
            self.assertEqual(1, machine.pending(config))

    def test_wrong_device_queue_is_not_imported_or_rebound(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); config = machine.settings(raw(), root); old, target = root / 'old.sqlite3', Path(config['state_file']); target.parent.mkdir()
            other = {**config, 'connector_id': '22222222-2222-4222-8222-222222222222'}
            with contextlib.closing(bridge.database(old, bridge.queue_binding(other))) as db:
                bridge.stage(db, [{'employeeCode': '001', 'at': '2026-01-01T03:30:00+00:00', 'direction': 'IN'}])
            with self.assertRaisesRegex(ValueError, 'another device'):
                machine.migrate_queue(old, target, config)
            self.assertFalse(target.exists())
            self.assertTrue(old.is_file())

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI test runs on the Windows build runner')
    def test_windows_machine_credentials_round_trip_without_plaintext(self):
        encrypted = machine.protect('test-only-secret', ID)
        self.assertNotIn('test-only-secret', encrypted)
        self.assertEqual('test-only-secret', machine.protect(encrypted, ID, True))
        with self.assertRaises(ValueError):
            machine.protect(encrypted, '22222222-2222-4222-8222-222222222222', True)

    def test_task_uses_startup_minute_local_service_and_no_secrets_or_policy_bypass(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {'ProgramFiles': temporary}), patch('machine.powershell') as run:
            executable = Path(temporary) / 'PSKAttendance.exe'
            machine.register_task(ID, executable, temporary)
            script = run.call_args.args[0]
            for expected in ('-AtStartup', '-Minutes 1', "'S-1-5-19'", '-LogonType ServiceAccount', '-MultipleInstances IgnoreNew'):
                self.assertIn(expected, script)
            for forbidden in ('ExecutionPolicy', 'Bypass', '-RunLevel Highest', '.secret'):
                self.assertNotIn(forbidden, script)

    def test_existing_permissive_acl_is_replaced_with_only_system_admin_and_service(self):
        with tempfile.TemporaryDirectory() as temporary, patch('machine.powershell') as run:
            machine.secure_folder(Path(temporary) / 'data')
            script = run.call_args.args[0]
            self.assertIn('DirectorySecurity', script)
            self.assertIn('SetAccessRuleProtection($true,$false)', script)
            self.assertNotIn('S-1-1-0', script)
            self.assertNotIn('S-1-5-32-545', script)

    def test_resume_uses_flat_names_and_retains_recovery_list_on_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tracking = root / 'paused-for-update.json'
            task = machine.TASK_PREFIX + ID
            tracking.write_text(json.dumps([task]), encoding='utf-8-sig')
            with patch('app.installed_executable', return_value=root / 'PSKAttendance.exe'), patch('machine.data_root', return_value=root), patch('machine.secure_folder'), patch('machine.powershell', side_effect=ValueError('resume failed')) as run:
                with self.assertRaisesRegex(ValueError, 'resume failed'):
                    app.matching_tasks('resume')
                script = run.call_args.args[0]
                self.assertIn('$names=@(' + machine.quote(task) + ')', script)
                self.assertIn('could not be resumed', script)
                self.assertNotIn('ConvertFrom-Json', script)
                self.assertTrue(tracking.exists())
            with patch('app.installed_executable', return_value=root / 'PSKAttendance.exe'), patch('machine.data_root', return_value=root), patch('machine.secure_folder'), patch('machine.powershell'):
                app.matching_tasks('resume')
            self.assertFalse(tracking.exists())


if __name__ == '__main__':
    unittest.main()
