# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
"""Disposable Windows-runner test of the actual upgrade task lifecycle."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import machine
import app

identifier = str(uuid4())
name = machine.TASK_PREFIX + identifier
with tempfile.TemporaryDirectory(prefix='PSK-Task-Test-', dir=os.environ['ProgramFiles']) as temporary:
    executable = Path(temporary) / 'PSKAttendance.exe'
    executable.write_bytes(b'fixture-never-executed')
    with patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'executable', str(executable)):
        try:
            # Fresh PCs have neither a legacy nor a machine task. These are the
            # exact production lookup, pause, and cleanup paths used by Enable.
            assert machine.task_state('PSK Attendance ' + identifier) == ''
            assert machine.task_state(name, pause=True) == ''
            machine.remove_task(name)
            machine.remove_task(name)
            print('FRESH_INSTALL_ABSENT_TASK_PASS')
            machine.register_task(identifier, executable, machine.data_root())
            assert machine.task_state(name) == 'ENABLED'
            assert machine.task_state(name, pause=True) == 'ENABLED'
            assert machine.task_state(name) == 'DISABLED'
            machine.powershell(f"Enable-ScheduledTask -TaskName {machine.quote(name)} | Out-Null")
            def enabled():
                return machine.powershell(f"(Get-ScheduledTask -TaskName {machine.quote(name)}).Settings.Enabled").strip().lower() == 'true'
            assert enabled(), 'Task must initially be enabled'
            app.matching_tasks('pause')
            assert not enabled(), 'Pause did not disable the task'
            print('PAUSED_LIST', (machine.data_root() / 'paused-for-update.json').read_text(encoding='utf-8-sig'))
            app.matching_tasks('resume')
            assert enabled(), 'Resume did not re-enable the saved task'
            app.matching_tasks('remove')
            assert machine.task_state(name) == ''
            print('PRODUCTION_TASK_LIFECYCLE_PASS')
        except Exception as exc:
            print('WINDOWS_TASK_ERROR', getattr(exc, 'windows_error', str(exc)))
            raise
        finally:
            machine.remove_task(name)
