# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import bridge

class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'TEST_DEVICE_PASSWORD':'17'});self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.file = self.root/'logs.csv'
        self.file.write_text('Code,LogDate,Direction\n001,2026-11-03 09:00:00,in\n001,2026-11-03 19:00:00,out\n')
        self.config = {'source':'export','connector_id':'11111111-1111-4111-8111-111111111111','endpoint':'https://example.com/catalog/api/v1/integrations/attendance/punches','utc_offset_minutes':330,'source_glob':str(self.file),'state_file':str(self.root/'queue.db'),'columns':{'employee_code':'Code','timestamp':'LogDate','direction':'Direction'},'directions':{'in':'IN','out':'OUT'}}
    def tearDown(self):
        self.tmp.cleanup()
        self.env.stop()
    def test_leading_zero_codes_indian_time_and_exact_directions(self):
        records = bridge.records(self.config)
        self.assertEqual('001',records[0]['employeeCode'])
        self.assertEqual('2026-11-03T03:30:00.000000+00:00',records[0]['at'])
        self.assertEqual(['IN','OUT'],[p['direction'] for p in records])
    def test_outage_and_lost_ack_retry_same_events_then_heartbeat(self):
        received=[]
        def offline(c,events):
            received.extend(events)
            raise ValueError('Offline')
        with self.assertRaises(ValueError):
            bridge.run(self.config, offline)
        attempts=[]
        def recovered(c,events):
            attempts.append(events)
            return {'accepted':len(events),'duplicates':0,'imported':len(events),'pending':0}
        with contextlib.redirect_stdout(io.StringIO()):
            bridge.run(self.config,recovered)
            bridge.run(self.config,recovered)
        self.assertEqual(received,attempts[0])
        self.assertEqual([],attempts[1])
    def test_unknown_direction_is_not_inferred_and_incomplete_export_does_not_queue(self):
        self.file.write_text('Code,LogDate,Direction\n001,2026-11-03 09:00:00,in\n002,2026-11-03 10:00:00,0\n')
        with self.assertRaises(ValueError):
            bridge.run(self.config, lambda c,e: self.fail('Must not send'))
        self.assertFalse(Path(self.config['state_file']).exists())
        self.config['directions']['0']='UNKNOWN'
        self.assertEqual('UNKNOWN',bridge.records(self.config)[1]['direction'])
    def test_device_filter_avoids_overlapping_employee_codes(self):
        self.file.write_text('Code,LogDate,Direction,Machine\n001,2026-11-03 09:00:00,in,KHM\n001,2026-11-03 09:00:00,out,MNK\n')
        self.config.update(device_column='Machine',device_value='KHM')
        self.assertEqual(1,len(bridge.records(self.config)))
    def test_no_direction_is_review_only_and_json_exports_work(self):
        file=self.root/'logs.json';file.write_text(json.dumps([{'id':'001','time':'2026-11-03T09:00:00+05:30'}]))
        self.config.update(source_glob=str(file),format='json',columns={'employee_code':'id','timestamp':'time'})
        self.assertEqual('UNKNOWN',bridge.records(self.config)[0]['direction'])
    def test_https_and_redirects_are_required_before_sending_key(self):
        for endpoint in ['http://example.com/api/v1/integrations/attendance/punches','https://user:password@example.com/api/v1/integrations/attendance/punches','https://example.com/other']:
            with self.assertRaises(ValueError):bridge.send({'endpoint':endpoint},[])
        with self.assertRaises(ValueError):bridge.NoRedirect().redirect_request(None,None,302,'',{},'https://other.example/')
    def test_bad_ack_never_marks_queue_sent(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self,n): return b'{"accepted":0,"duplicates":0,"imported":0,"pending":0}'
        self.config['endpoint']='https://example.com/catalog/api/v1/integrations/attendance/punches'
        with patch.dict(os.environ,{'PSK_ATTENDANCE_KEY':self.config['connector_id']+'.secret'}),patch('urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=Response()
            with self.assertRaises(ValueError):bridge.run(self.config)
        with contextlib.closing(bridge.database(self.config['state_file'])) as db:self.assertEqual(2,db.execute('select count(*) from punches where sent=0').fetchone()[0])

    def test_direct_device_adapter_only_reads_attendance_and_disconnects(self):
        import types
        from datetime import datetime
        from unittest.mock import MagicMock
        config={'source':'zk_tcp','device':{'host':'192.0.2.35','expected_serial':'SERIAL-01','port':4455,'communication_password_env':'TEST_DEVICE_PASSWORD'},'utc_offset_minutes':330,'directions':{'0':'IN','1':'OUT'}}
        connection=MagicMock()
        connection.get_serialnumber.return_value='SERIAL-01'
        connection.get_attendance.return_value=[types.SimpleNamespace(user_id='001',timestamp=datetime(2026,11,3,9),punch=0),types.SimpleNamespace(user_id='001',timestamp=datetime(2026,11,3,10),punch=255)]
        constructor=MagicMock();constructor.return_value.connect.return_value=connection
        with patch.dict('sys.modules',{'zk':types.SimpleNamespace(ZK=constructor)}):
            punches=bridge.records(config)
        self.assertEqual('001',punches[0]['employeeCode'])
        self.assertEqual(['IN','UNKNOWN'],[p['direction'] for p in punches])
        self.assertEqual(['get_serialnumber','get_attendance','disconnect'],[c[0] for c in connection.method_calls])
        self.assertEqual(False,constructor.call_args.kwargs['verbose'])
        self.assertEqual('192.0.2.35',constructor.call_args.args[0])
        self.assertEqual(4455,constructor.call_args.kwargs['port'])
        self.assertEqual(17,constructor.call_args.kwargs['password'])
    def test_device_read_error_disconnects_and_does_not_discard_queued_punches(self):
        import types
        from unittest.mock import MagicMock
        connection=MagicMock();connection.get_serialnumber.return_value='SERIAL-01';connection.get_attendance.side_effect=RuntimeError('sensitive SDK detail')
        constructor=MagicMock();constructor.return_value.connect.return_value=connection
        config={'source':'zk_tcp','device':{'host':'192.0.2.35','expected_serial':'SERIAL-01','port':4455,'communication_password_env':'TEST_DEVICE_PASSWORD'},'utc_offset_minutes':330,'directions':{'0':'IN'}}
        with patch.dict('sys.modules',{'zk':types.SimpleNamespace(ZK=constructor)}):
            with self.assertRaisesRegex(ValueError,'Unable to read device attendance') as error:
                bridge.records(config)
        self.assertNotIn('sensitive',str(error.exception));connection.disconnect.assert_called_once()
    def test_direct_device_requires_explicit_direction_mapping(self):
        import types
        from unittest.mock import MagicMock
        constructor=MagicMock()
        with patch.dict('sys.modules',{'zk':types.SimpleNamespace(ZK=constructor)}):
            with self.assertRaisesRegex(ValueError,'Confirm the device punch-state mapping'):
                bridge.records({'source':'zk_tcp','device':{'host':'192.0.2.35','expected_serial':'SERIAL-01','port':4455,'communication_password_env':'TEST_DEVICE_PASSWORD'},'utc_offset_minutes':330})
        constructor.assert_not_called()

    def test_wrong_physical_machine_is_rejected_before_reading_its_logs(self):
        import types
        from unittest.mock import MagicMock
        connection=MagicMock();connection.get_serialnumber.return_value='WRONG-SERIAL'
        constructor=MagicMock();constructor.return_value.connect.return_value=connection
        config={'source':'zk_tcp','device':{'host':'192.0.2.35','expected_serial':'SERIAL-01','port':4455,'communication_password_env':'TEST_DEVICE_PASSWORD'},'utc_offset_minutes':330,'directions':{'0':'IN'}}
        with patch.dict('sys.modules',{'zk':types.SimpleNamespace(ZK=constructor)}):
            with self.assertRaises(ValueError):bridge.records(config)
        connection.get_attendance.assert_not_called();connection.disconnect.assert_called_once()

    def test_device_clock_uses_explicit_timezone_or_offset_and_does_not_guess(self):
        self.assertEqual('2026-01-03T15:00:00.000000+00:00',bridge.timestamp('2026-01-03T10:00:00',{'timezone':'America/New_York'}))
        self.assertEqual('2026-01-03T04:30:00.000000+00:00',bridge.timestamp('2026-01-03T10:00:00',{'utc_offset_minutes':330}))
        with self.assertRaisesRegex(ValueError,'timezone or UTC offset'):
            bridge.timestamp('2026-01-03T10:00:00',{})
        with self.assertRaisesRegex(ValueError,'Ambiguous or invalid'):
            bridge.timestamp('2026-11-01T01:30:00',{'timezone':'America/New_York'})
    def test_protocol_must_be_chosen_and_other_installed_adapters_use_same_contract(self):
        import types
        with self.assertRaisesRegex(ValueError,'connection type explicitly'):bridge.records({})
        plugin=types.SimpleNamespace(load=lambda:lambda c:[{'employeeCode':'007','at':'2026-11-03T09:00:00+02:00','direction':'IN','vendorPrivateField':'discard'}])
        with patch('bridge.metadata.entry_points',return_value=[plugin]) as registry:
            events=bridge.records({'source':'different_vendor'})
        registry.assert_called_once_with(group='psk_attendance.sources',name='different_vendor')
        self.assertEqual([{'employeeCode':'007','at':'2026-11-03T07:00:00.000000+00:00','direction':'IN'}],events)
    def test_queue_cannot_move_between_connections_or_servers(self):
        binding=bridge.queue_binding(self.config)
        with contextlib.closing(bridge.database(self.config['state_file'],binding)) as db:
            bridge.stage(db,bridge.records(self.config))
        for changed in [dict(self.config,connector_id='22222222-2222-4222-8222-222222222222'),dict(self.config,endpoint='https://other.example/catalog/api/v1/integrations/attendance/punches')]:
            with self.assertRaisesRegex(ValueError,'another connection'):
                bridge.database(self.config['state_file'],bridge.queue_binding(changed))
        with contextlib.closing(bridge.database(self.config['state_file'],binding)) as db:
            self.assertEqual(2,db.execute('select count(*) from punches where sent=0').fetchone()[0])
    def test_invalid_plugin_events_cannot_reach_queue(self):
        for event in [{'employeeCode':7,'at':'2026-11-03T09:00:00+00:00','direction':'IN'},{'employeeCode':'7','at':'2026-11-03T09:00:00','direction':'IN'},{'employeeCode':'7','at':'2026-11-03T09:00:00+00:00','direction':'invalid'}]:
            with self.assertRaises(ValueError):bridge.normalise_events([event])
    def test_direct_device_has_no_hidden_port_or_password_defaults(self):
        import types
        from unittest.mock import MagicMock
        constructor=MagicMock();config={'source':'zk_tcp','device':{'host':'192.0.2.35','expected_serial':'SERIAL-01','communication_password_env':'TEST_DEVICE_PASSWORD'},'directions':{'0':'IN'}}
        with patch.dict('sys.modules',{'zk':types.SimpleNamespace(ZK=constructor)}):
            with self.assertRaisesRegex(ValueError,'Invalid device port'):bridge.records(config)
            config['device']['port']=4455;config['device'].pop('communication_password_env')
            with self.assertRaisesRegex(ValueError,'communication password environment'):bridge.records(config)
        constructor.assert_not_called()

if __name__ == '__main__':unittest.main()

class EmployeeWriteTests(unittest.TestCase):
    def command(self, **extra):
        return dict(serial='TEST', employee_code='1001', employee_name='TEST NEW WORKER', expected_name='TEST OLD WORKER', replacement=True, cleared=True, **extra)
    def terminal(self, users):
        from types import SimpleNamespace
        class Terminal:
            def __init__(self): self.users=users; self.writes=[]
            def get_serialnumber(self): return 'TEST'
            def get_users(self): return self.users
            def set_user(self, **kwargs): self.writes.append(kwargs);self.users=[SimpleNamespace(**kwargs)];return True
        return Terminal()
    def test_new_employee_is_written_and_read_back(self):
        t=self.terminal([]);bridge.apply_employee_profile(t,self.command(),'TEST');self.assertEqual(t.writes[0]['user_id'],'1001');self.assertEqual(t.writes[0]['privilege'],0)
    def test_wrong_serial_never_writes(self):
        t=self.terminal([])
        with self.assertRaises(ValueError): bridge.apply_employee_profile(t,self.command(),'OTHER')
        self.assertEqual(t.writes,[])
    def test_replacement_requires_old_credentials_cleared(self):
        t=self.terminal([]);c=self.command();c['cleared']=False
        with self.assertRaises(ValueError): bridge.apply_employee_profile(t,c,'TEST')
        self.assertEqual(t.writes,[])
    def test_staged_replacement_uploads_name_before_fingerprint_enrollment(self):
        from types import SimpleNamespace
        t=self.terminal([SimpleNamespace(uid=5,user_id='1001',name='TEST OLD WORKER',privilege=0,password='old',group_id='1',card=123)])
        c=self.command();c['cleared']=False;c['enrollment_required']=True
        bridge.apply_employee_profile(t,c,'TEST')
        self.assertEqual(t.writes[0]['uid'],5);self.assertEqual(t.writes[0]['name'],'TEST NEW WORKER')
        self.assertEqual(t.writes[0]['password'],'');self.assertEqual(t.writes[0]['card'],0)
    def test_lost_receipt_is_idempotent(self):
        t=self.terminal([]);c=self.command();bridge.apply_employee_profile(t,c,'TEST');bridge.apply_employee_profile(t,c,'TEST');self.assertEqual(len(t.writes),1)
    def test_admin_profile_is_never_modified(self):
        from types import SimpleNamespace
        t=self.terminal([SimpleNamespace(uid=1,user_id='1001',name='TEST OLD WORKER',privilege=14)])
        with self.assertRaises(ValueError):bridge.apply_employee_profile(t,self.command(),'TEST')
        self.assertEqual(t.writes,[])
