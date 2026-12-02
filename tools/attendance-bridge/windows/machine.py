# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
"""Windows installation helpers. No device credentials are placed on command lines."""
import base64
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
from uuid import UUID
import bridge

TASK_PREFIX = 'PSK Attendance Machine '


def connection_id(value):
    return str(UUID(str(value)))


def safe_path(path):
    path = Path(path)
    for parent in (path, *path.parents):
        if parent.exists() and (parent.is_symlink() or getattr(parent.lstat(), 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024)):
            raise ValueError('The installation and data folders must not use links or junctions')
    return path


def data_root():
    if os.name != 'nt':
        raise ValueError('This package requires Windows 10/11, 64-bit')
    return safe_path(Path(os.environ['ProgramData']) / 'PSKAttendance' / 'Machine')


def settings(raw, root):
    if raw.get('source') != 'zk_tcp' or raw.get('mode') == 'DIRECT_CLOUD':
        raise ValueError('Select the Store PC connector setup downloaded after saving the machine settings')
    identifier = connection_id(raw.get('connector_id'))
    device = raw.get('device') or {}
    host, serial = str(device.get('host', '')).strip(), str(device.get('expected_serial', '')).strip()
    port = device.get('port')
    if not host or len(host) > 253 or any(c in host for c in '/\\\r\n\t ') or not serial or len(serial) > 200:
        raise ValueError('Save the real device IP/address and serial number in the application first')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Save the confirmed device communication port in the application first')
    directions = raw.get('directions')
    if not isinstance(directions, dict) or not directions or any(not isinstance(k, str) or v not in ('IN', 'OUT', 'UNKNOWN') for k, v in directions.items()):
        raise ValueError('Confirm and save the device check-in/out codes in the application first')
    zone = raw.get('timezone')
    if not isinstance(zone, str) or not zone:
        raise ValueError('Save the device timezone in the application first')
    bridge.ZoneInfo(zone)
    suffix = identifier.replace('-', '').upper()
    config = {'connector_id': identifier, 'endpoint': raw.get('endpoint', ''), 'source': 'zk_tcp', 'timezone': zone,
              'directions': directions, 'state_file': str(Path(root) / identifier / (identifier + '.sqlite3')),
              'key_env': 'PSK_ATTENDANCE_KEY_' + suffix,
              'device': {'host': host, 'port': port, 'expected_serial': serial,
                         'communication_password_env': 'PSK_DEVICE_PASSWORD_' + suffix}}
    bridge.queue_binding(config)
    if not config['endpoint'].endswith('/api/v1/integrations/attendance/punches'):
        raise ValueError('Select the final HTTPS attendance setup downloaded from your application')
    return config


def validate_keys(config, key, communication):
    if not key.startswith(config['connector_id'] + '.') or not key.split('.', 1)[1].strip() or '\n' in key or '\r' in key:
        raise ValueError('The connection key must match this device connection')
    if not re.fullmatch(r'[0-9]{1,10}', communication) or int(communication) > 2147483647:
        raise ValueError('Enter the confirmed numeric machine Comm Key, including 0 only if confirmed')


class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def _blob(value):
    buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    return Blob(len(value), buffer), buffer


def protect(value, identifier, decrypt=False):
    if os.name != 'nt':
        raise ValueError('Windows credential protection is required')
    raw = base64.b64decode(value, validate=True) if decrypt else value.encode('utf-8')
    incoming, keep1 = _blob(raw)
    entropy, keep2 = _blob(('PSKAttendance:' + connection_id(identifier)).encode())
    output = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Blob)]
    function.restype = ctypes.c_int
    # LocalMachine is needed for the least-privileged scheduled account; file ACLs restrict who can read it.
    if not function(ctypes.byref(incoming), None, ctypes.byref(entropy), None, None, 1 if decrypt else 5, ctypes.byref(output)):
        raise ValueError('Windows could not protect/read this PC\'s connector credentials')
    try:
        result = ctypes.string_at(output.data, output.size)
        return result.decode('utf-8') if decrypt else base64.b64encode(result).decode('ascii')
    finally:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        kernel.LocalFree(output.data)


def powershell(script):
    exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()], capture_output=True, text=True, timeout=45, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        error = ValueError('Windows background-task configuration failed. Check administrator access and company policy')
        error.windows_error = result.stderr[-6000:]
        raise error
    return result.stdout


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def secure_folder(path):
    safe_path(path).mkdir(parents=True, exist_ok=True)
    # Replace the ACL rather than leaving any pre-existing explicit Users/Everyone grants.
    powershell(f"""$ErrorActionPreference='Stop'
$acl=New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetOwner((New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')))
$acl.SetAccessRuleProtection($true,$false)
foreach($pair in @(@('S-1-5-18','FullControl'),@('S-1-5-32-544','FullControl'),@('S-1-5-19','Modify'))){{
 $sid=New-Object System.Security.Principal.SecurityIdentifier($pair[0])
 $rule=New-Object System.Security.AccessControl.FileSystemAccessRule($sid,$pair[1],'ContainerInherit,ObjectInherit','None','Allow')
 $acl.AddAccessRule($rule)
}}
Set-Acl -LiteralPath {quote(path)} -AclObject $acl
""")


def atomic_json(path, value):
    path = safe_path(path)
    temporary = path.with_name(path.name + '.new')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def migrate_queue(source, target, config):
    """Copy by SQLite backup only, retaining the old queue and its device/store binding."""
    source, target = Path(source), Path(target)
    if not source.is_file() or target.exists() or source.resolve() == target.resolve():
        raise ValueError('Choose an existing queue only when this installation has no queue yet')
    incoming = sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)
    temporary = target.with_suffix('.migrating')
    try:
        saved = incoming.execute("select value from metadata where name='connection'").fetchone()
        if not saved or saved[0] != bridge.queue_binding(config):
            raise ValueError('The selected queue belongs to another device, store or server; it was not changed')
        if incoming.execute('pragma quick_check').fetchone()[0] != 'ok':
            raise ValueError('The old queue needs recovery before it can be copied')
        with contextlib.closing(sqlite3.connect(temporary)) as destination:
            incoming.backup(destination)
        os.replace(temporary, target)
    finally:
        incoming.close()
        temporary.unlink(missing_ok=True)



def task_state(name, pause=False):
    """An absent root task is normal; enumeration failures must still fail closed."""
    action = "$t | Disable-ScheduledTask | Out-Null; $t | Stop-ScheduledTask -ErrorAction SilentlyContinue" if pause else ''
    script = f"""$ErrorActionPreference='Stop'
$t=@(Get-ScheduledTask -ErrorAction Stop | Where-Object {{$_.TaskPath -eq '\\' -and $_.TaskName -eq {quote(name)}}})
if($t.Count -gt 1){{throw 'Ambiguous attendance task'}}
if($t.Count -eq 1){{
 $state=if($t[0].Settings.Enabled){{'ENABLED'}}else{{'DISABLED'}}
 {action}
 Write-Output $state
}}
exit 0
"""
    return powershell(script).strip()


def remove_task(name):
    # Query all tasks with terminating errors: a missing task is not a PowerShell
    # failure, whereas an unavailable scheduler or denied enumeration still is.
    powershell(f"""$ErrorActionPreference='Stop'
$t=@(Get-ScheduledTask -ErrorAction Stop | Where-Object {{$_.TaskPath -eq '\\' -and $_.TaskName -eq {quote(name)}}})
if($t.Count -gt 0){{$t | Unregister-ScheduledTask -Confirm:$false}}
exit 0
""")


def register_task(identifier, executable, root):
    identifier = connection_id(identifier)
    safe_path(executable)
    if not Path(executable).resolve().is_relative_to(Path(os.environ['ProgramFiles']).resolve()):
        raise ValueError('Run the installed connector from Program Files before enabling automatic startup')
    name = TASK_PREFIX + identifier
    script = f"""$ErrorActionPreference='Stop'
$action=New-ScheduledTaskAction -Execute {quote(executable)} -Argument {quote('--run ' + identifier)} -WorkingDirectory {quote(Path(executable).parent)}
$boot=New-ScheduledTaskTrigger -AtStartup
$minute=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$account=New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName {quote(name)} -Action $action -Trigger @($boot,$minute) -Principal $account -Settings $settings -Force | Out-Null
"""
    powershell(script)


def status_file(config):
    return Path(config['state_file']).parent / 'status.json'


def run_once(identifier):
    identifier = connection_id(identifier)
    folder = safe_path(data_root() / identifier)
    config = json.loads((folder / 'config.json').read_text(encoding='utf-8'))
    config = settings(config, data_root())
    secrets = json.loads((folder / 'credentials.json').read_text(encoding='utf-8'))
    names = [config['key_env'], config['device']['communication_password_env']]
    try:
        key = protect(secrets['key'], identifier, True)
        communication = protect(secrets['communication'], identifier, True)
        validate_keys(config, key, communication)
        os.environ[names[0]], os.environ[names[1]] = key, communication
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            bridge.run(config)
        from datetime import datetime, timezone
        result = {'state': 'Connected', 'lastSync': datetime.now(timezone.utc).isoformat(), 'pending': pending(config)}
        atomic_json(status_file(config), result)
        return 0
    except Exception:
        previous = {}
        try:
            previous = json.loads(status_file(config).read_text())
        except Exception:
            pass
        atomic_json(status_file(config), {**previous, 'state': 'Connection needs attention; automatic retry is enabled', 'pending': pending(config)})
        return 1
    finally:
        for name in names:
            os.environ.pop(name, None)


def pending(config):
    path = Path(config['state_file'])
    if not path.exists():
        return 0
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        return db.execute('select count(*) from punches where sent=0').fetchone()[0]
