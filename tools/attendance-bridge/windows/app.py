# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
"""Self-contained Windows setup and unattended scheduled runner for PSK attendance."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import ctypes
import machine
import bridge

VERSION = '1.0.3'


def is_admin():
    return os.name == 'nt' and bool(ctypes.windll.shell32.IsUserAnAdmin())


def installed_executable():
    path = machine.safe_path(Path(sys.executable).resolve())
    if not getattr(sys, 'frozen', False) or not path.is_relative_to(Path(os.environ['ProgramFiles']).resolve()):
        raise ValueError('Install PSK-Attendance-Setup.exe first, then open PSK Attendance Setup from Start')
    return path


def self_test(result_path, credential_fixture=None):
    """Offline packaging test: never contacts a device or uploads attendance."""
    import tempfile, sqlite3
    from zk import ZK
    assert ZK and bridge.ZoneInfo('Asia/Kolkata')
    identifier = '11111111-1111-4111-8111-111111111111'
    assert machine.protect(machine.protect('test-only', identifier), identifier, True) == 'test-only'
    if credential_fixture:
        fixture = json.loads(Path(credential_fixture).read_text(encoding='utf-8-sig'))
        assert fixture['identifier'] == identifier and machine.protect(fixture['encrypted'], identifier, True) == 'test-only'
    with tempfile.TemporaryDirectory() as tmp:
        config = {'connector_id': identifier, 'source': 'export', 'endpoint': 'https://example.com/catalog/api/v1/integrations/attendance/punches'}
        with contextlib.closing(bridge.database(str(Path(tmp) / 'queue.sqlite3'), bridge.queue_binding(config))) as db:
            bridge.stage(db, [{'employeeCode': '001', 'at': '2026-01-01T03:30:00+00:00', 'direction': 'IN'}])
        with contextlib.closing(sqlite3.connect(Path(tmp) / 'queue.sqlite3')) as db:
            assert db.execute('select count(*) from punches where sent=0').fetchone()[0] == 1
    Path(result_path).write_text(json.dumps({'passed': True, 'version': VERSION, 'pythonBundled': bool(getattr(sys, 'frozen', False)), 'checks': ['zk reader', 'timezone data', 'Windows protected credentials', 'persistent SQLite queue']}), encoding='utf-8')
    return 0


def matching_tasks(action):
    """Pause/resume/remove only this installed program's own machine tasks."""
    executable = installed_executable()
    if action not in ('pause', 'resume', 'remove'):
        raise ValueError('Invalid task action')
    root = machine.data_root()
    root.mkdir(parents=True, exist_ok=True)
    machine.secure_folder(root)
    tracking = root / 'paused-for-update.json'
    prefix = machine.TASK_PREFIX
    script = f"""$ErrorActionPreference='Stop'
$rows=@(Get-ScheduledTask | Where-Object {{$_.TaskName.StartsWith({machine.quote(prefix)}) -and @($_.Actions | Where-Object {{$_.Execute -eq {machine.quote(executable)}}}).Count -gt 0}})
"""
    if action == 'pause':
        script += f"""$enabled=@($rows | Where-Object {{$_.Settings.Enabled}} | ForEach-Object {{$_.TaskName}})
if(-not (Test-Path -LiteralPath {machine.quote(tracking)})){{ConvertTo-Json -InputObject $enabled | Set-Content -LiteralPath {machine.quote(tracking)} -Encoding UTF8}}
$rows | Disable-ScheduledTask | Out-Null
$rows | Stop-ScheduledTask -ErrorAction SilentlyContinue
"""
    elif action == 'resume':
        if not tracking.exists():
            return
        # Windows PowerShell 5.1 can retain a JSON array as one pipeline
        # object. Parse here so membership always compares individual names.
        names = json.loads(tracking.read_text(encoding='utf-8-sig'))
        if isinstance(names, str):
            names = [names]
        if not isinstance(names, list) or any(not isinstance(name, str) or not name.startswith(prefix) for name in names):
            raise ValueError('Invalid saved update task list; automatic sync was not changed')
        for name in names:
            machine.connection_id(name[len(prefix):])
        literals = ','.join(machine.quote(name) for name in names)
        script += f"""$names=@({literals})
foreach($name in $names){{
  $task=@($rows | Where-Object {{$_.TaskName -eq $name}})
  if($task.Count -ne 1){{throw 'The saved attendance task was not found for this installation'}}
  $task | Enable-ScheduledTask | Out-Null
  if(-not (Get-ScheduledTask -TaskName $name).Settings.Enabled){{throw 'The attendance task could not be resumed'}}
}}
"""
    else:
        script += '$rows | Stop-ScheduledTask -ErrorAction SilentlyContinue\n$rows | Unregister-ScheduledTask -Confirm:$false\n'
    machine.powershell(script)
    if action == 'resume':
        tracking.unlink()


def configure(ui_test_result=None):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    if not is_admin():
        result = ctypes.windll.shell32.ShellExecuteW(None, 'runas', sys.executable, '--configure', None, 1)
        if result <= 32:
            raise ValueError('Administrator access is required once to configure automatic startup')
        return 0
    executable = installed_executable()
    window = tk.Tk()
    window.title(f'PSK Attendance Connector {VERSION}')
    window.geometry('650x640')
    window.minsize(620, 600)
    style = ttk.Style(window)
    style.theme_use('clam')
    style.configure('TFrame', background='#ffffff')
    style.configure('TLabel', background='#ffffff', foreground='#26354b', font=('Segoe UI', 10))
    style.configure('Title.TLabel', font=('Segoe UI', 17, 'bold'))
    style.configure('TButton', padding=(12, 7), font=('Segoe UI', 10))
    frame = ttk.Frame(window, padding=24)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=f'PSK Attendance Connector {VERSION}', style='Title.TLabel').pack(anchor='w')
    ttk.Label(frame, text='Python is included. Setup is needed only once per device.').pack(anchor='w', pady=(6, 18))
    config_path, key, communication, old_queue = [tk.StringVar() for _ in range(4)]
    verified, allow, migrate = None, tk.BooleanVar(), tk.BooleanVar()
    running = False
    widgets = []

    def field(label, variable, secret=False, browse=False):
        ttk.Label(frame, text=label).pack(anchor='w', pady=(8, 4))
        row = ttk.Frame(frame)
        row.pack(fill='x')
        entry = ttk.Entry(row, textvariable=variable, show='*' if secret else '')
        entry.pack(side='left', fill='x', expand=True)
        widgets.append(entry)
        if browse:
            button = ttk.Button(row, text='Browse', command=lambda: variable.set(filedialog.askopenfilename(parent=window, filetypes=[('Setup JSON' if variable is config_path else 'Queue database', '*.json' if variable is config_path else '*.sqlite3 *.db')]) or variable.get()))
            button.pack(side='right', padx=(8, 0))
            widgets.append(button)

    field('Setup file downloaded from Payroll > Attendance > Device records', config_path, browse=True)
    field('Connection key from the application', key, secret=True)
    field('Machine Comm Key (enter the confirmed value)', communication, secret=True)
    field('Existing queue to migrate (optional; leave blank for a new PC)', old_queue, browse=True)
    check = ttk.Checkbutton(frame, text='Replace the old scheduled connector for this connection', variable=migrate)
    check.pack(anchor='w', pady=(12, 0)); widgets.append(check)
    consent = ttk.Checkbutton(frame, text='I verified this device and authorise attendance uploads.', variable=allow)
    consent.pack(anchor='w', pady=(10, 12)); widgets.append(consent)
    status = tk.StringVar(value='Select the setup file, then test the device. No upload happens during the test.')
    label = ttk.Label(frame, textvariable=status, wraplength=590)
    label.pack(anchor='w', pady=(4, 12))
    footer = ttk.Frame(frame)
    footer.pack(fill='x', pady=(8, 0))

    def read():
        raw = json.loads(Path(config_path.get()).read_text(encoding='utf-8-sig'))
        config = machine.settings(raw, machine.data_root())
        machine.validate_keys(config, key.get().strip(), communication.get().strip())
        return config, key.get().strip(), communication.get().strip()

    def background(work, completed):
        nonlocal running
        if running:
            return
        running = True
        for widget in widgets:
            widget.configure(state='disabled')
        def worker():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, str(exc) if isinstance(exc, ValueError) else 'Setup could not finish. Check the setup file and device/network settings.'
            window.after(0, lambda: finish(result, error))
        def finish(result, error):
            nonlocal running
            running = False
            for widget in widgets:
                widget.configure(state='normal')
            if error:
                status.set(error)
                messagebox.showerror('PSK Attendance', error, parent=window)
            else:
                completed(result)
        threading.Thread(target=worker, daemon=True).start()

    def test():
        nonlocal verified
        try:
            values = read()
        except Exception as exc:
            status.set(str(exc) if isinstance(exc, ValueError) else 'Select a valid application setup JSON first.')
            return
        verified = None
        status.set('Reading the machine. This test does not upload or erase punches...')
        def work():
            config, secret, comm = values
            env = {config['key_env']: secret, config['device']['communication_password_env']: comm}
            with contextlib.ExitStack() as stack:
                for name, value in env.items():
                    os.environ[name] = value
                    stack.callback(os.environ.pop, name, None)
                return len(bridge.records(config))
        def completed(count):
            nonlocal verified
            verified = values
            status.set(f'Device test passed: {count} punches can be read. Verify the attendance calculation and employee mappings in the application before enabling sync.')
        background(work, completed)

    def enable():
        try:
            values = read()
            if verified != values or not allow.get():
                raise ValueError('Test these exact settings and tick the upload confirmation first')
            config, secret, comm = values
            source_queue, migrate_old = old_queue.get().strip(), migrate.get()
        except Exception as exc:
            status.set(str(exc) if isinstance(exc, ValueError) else 'Check the setup fields first.')
            return
        status.set('Checking the AWS connection and configuring automatic sync...')
        def work():
            identifier = config['connector_id']
            # Verify key/mode over HTTPS without uploading any punch, before stopping an old task.
            os.environ[config['key_env']] = secret
            try:
                bridge.send(config, [])
            finally:
                os.environ.pop(config['key_env'], None)
            root = machine.data_root()
            machine.secure_folder(root)
            folder = root / identifier
            machine.secure_folder(folder)
            target = Path(config['state_file'])
            if target.exists():
                with contextlib.closing(bridge.database(str(target), bridge.queue_binding(config))):
                    pass
                if source_queue:
                    raise ValueError('This connector already has a saved queue. It will be retained; do not import another queue over it')
            old_name = 'PSK Attendance ' + identifier
            old_enabled = False
            new_state = ''
            registration_attempted = False
            new_name = machine.TASK_PREFIX + identifier
            previous = {name: (folder / name).read_bytes() if (folder / name).exists() else None for name in ('config.json', 'credentials.json')}
            try:
                if migrate_old:
                    old_enabled = machine.task_state(old_name, pause=True) == 'ENABLED'
                elif machine.task_state(old_name):
                    raise ValueError('An older connector exists. Select its saved queue and confirm migration; it has not been stopped')
                if migrate_old and old_enabled and not source_queue and not target.exists():
                    raise ValueError('Select the old queue before replacing an active old connector. Its data will not be deleted')
                if source_queue:
                    machine.migrate_queue(source_queue, target, config)
                new_state = machine.task_state(new_name, pause=True)
                machine.atomic_json(folder / 'config.json', config)
                machine.atomic_json(folder / 'credentials.json', {'key': machine.protect(secret, identifier), 'communication': machine.protect(comm, identifier)})
                registration_attempted = True
                machine.register_task(identifier, str(executable), root)
                machine.powershell(f"Start-ScheduledTask -TaskName {machine.quote(machine.TASK_PREFIX + identifier)}")
                return identifier
            except Exception:
                for name, data in previous.items():
                    path = folder / name
                    if data is not None:
                        path.write_bytes(data)
                    else:
                        path.unlink(missing_ok=True)
                if new_state == 'ENABLED':
                    with contextlib.suppress(Exception):
                        machine.powershell(f"Enable-ScheduledTask -TaskName {machine.quote(new_name)} | Out-Null")
                elif registration_attempted and not new_state:
                    with contextlib.suppress(Exception):
                        machine.remove_task(new_name)
                if old_enabled:
                    with contextlib.suppress(Exception):
                        machine.powershell(f"Enable-ScheduledTask -TaskName {machine.quote(old_name)} | Out-Null")
                raise
        def completed(identifier):
            key.set(''); communication.set('')
            status.set('Automatic sync enabled. It runs each minute and after Windows starts, without a user login. Check Last sync in the application; then test a PC restart.')
            messagebox.showinfo('PSK Attendance ready', 'Automatic startup configured.\nVerify a real check-in and check-out in the application.\nRestart this PC and verify Last sync again.', parent=window)
        background(work, completed)

    test_button = ttk.Button(footer, text='Test device (no upload)', command=test)
    test_button.pack(side='left'); widgets.append(test_button)
    enable_button = ttk.Button(footer, text='Enable automatic sync', command=enable)
    enable_button.pack(side='right'); widgets.append(enable_button)
    ttk.Label(frame, text='Keep the PC powered on and on the machine network.\nSaved queues are retained during program updates and uninstall.', wraplength=590).pack(anchor='w', pady=(16, 0))
    window.protocol('WM_DELETE_WINDOW', lambda: None if running else window.destroy())
    if ui_test_result:
        def finish_ui_test():
            Path(ui_test_result).write_text(json.dumps({'guiOpened': bool(window.winfo_exists()), 'setupControls': len(widgets), 'physicalDeviceContacted': False}), encoding='utf-8')
            window.destroy()
        window.after(1000, finish_ui_test)
    window.mainloop()
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--ui-self-test-result')
    parser.add_argument('--run')
    parser.add_argument('--self-test-result')
    parser.add_argument('--credential-test-file')
    parser.add_argument('--tasks', choices=('pause', 'resume', 'remove'))
    args = parser.parse_args()
    if args.self_test_result:
        return self_test(args.self_test_result, args.credential_test_file)
    if args.run:
        return machine.run_once(args.run)
    if args.tasks:
        if not is_admin():
            raise ValueError('Administrator access is required to change the connector background task')
        matching_tasks(args.tasks)
        return 0
    return configure(args.ui_self_test_result)


if __name__ == '__main__':
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()
    try:
        sys.exit(main())
    except Exception as exc:
        # Maintenance scripts contain task names/paths only, never API keys or punch data.
        if '--tasks' in sys.argv:
            try:
                root = machine.data_root()
                if root.is_dir():
                    machine.atomic_json(root / 'maintenance-error.json', {'error': type(exc).__name__, 'message': str(exc), 'windows': getattr(exc, 'windows_error', '')})
            except Exception:
                pass
        sys.exit(1)
