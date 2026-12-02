#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
"""Outbound-only attendance transport. Python 3.11+, optional per-protocol adapters.
Each device uses explicit configuration; biometric templates remain on the device.
"""
import argparse
import contextlib
import csv
import glob
import hashlib
import io
import json
import os
from pathlib import Path
from importlib import metadata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import sqlite3
import sys
from uuid import UUID
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Redirect refused; configure the final HTTPS attendance endpoint')


def timestamp(value, config):
    value = str(value).strip()
    if ':' not in value:
        raise ValueError('Punch time is missing')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        date_format = config.get('date_format')
        if not date_format:
            raise ValueError('Configure the device export date format') from None
        stamp = datetime.strptime(value, date_format)
    if stamp.tzinfo is None:
        if config.get('timezone'):
            try:
                zone = ZoneInfo(config['timezone'])
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise ValueError('Unknown device timezone; configure its IANA name and install tzdata if needed') from None
            first = stamp.replace(tzinfo=zone, fold=0)
            second = stamp.replace(tzinfo=zone, fold=1)
            if first.utcoffset() != second.utcoffset():
                raise ValueError('Ambiguous or invalid device clock time; supply an explicit UTC offset')
            stamp = first
        else:
            minutes = config.get('utc_offset_minutes')
            if type(minutes) is not int or abs(minutes) > 840:
                raise ValueError('Configure the device timezone or UTC offset explicitly')
            stamp = stamp.replace(tzinfo=timezone(timedelta(minutes=minutes)))
    return stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')


def export_records(config):
    paths = sorted(glob.glob(config['source_glob']))
    if not paths:
        raise ValueError('No export files found; check the vendor export folder')
    fields = config['columns']
    directions = {str(k).strip().upper(): v for k, v in config.get('directions', {}).items()}
    if fields.get('direction') and (not directions or any(v not in ('IN', 'OUT', 'UNKNOWN') for v in directions.values())):
        raise ValueError('Configure exact direction mappings to IN, OUT or UNKNOWN')
    result = []
    for filename in paths:
        path = Path(filename)
        if path.stat().st_size > 20_000_000:
            raise ValueError('Export file exceeds 20 MB; split by date')
        raw = path.read_text(encoding=config.get('encoding', 'utf-8-sig'))
        if config.get('format', 'csv') == 'json':
            rows = json.loads(raw)
            if not isinstance(rows, list):
                raise ValueError('JSON export must contain an array of punch objects')
        elif config.get('format', 'csv') == 'csv':
            first = raw.splitlines()[0] if raw else ''
            delimiter = config.get('delimiter') or ('\t' if '\t' in first else ';' if ';' in first else ',')
            rows = csv.DictReader(io.StringIO(raw), delimiter=delimiter, strict=True)
        else:
            raise ValueError('Supported export formats: csv or json')
        for index, row in enumerate(rows, 2):
            try:
                # Never combine multiple machines with overlapping employee codes.
                device_column = config.get('device_column')
                if device_column and str(row[device_column]).strip() != str(config['device_value']):
                    continue
                raw_code = row[fields['employee_code']]
                if not isinstance(raw_code, str):
                    raise ValueError('Employee codes must be text')
                code = raw_code.strip()
                if not code or len(code) > 80:
                    raise ValueError('Employee code missing or too long')
                direction_column = fields.get('direction')
                direction = 'UNKNOWN' if not direction_column else directions.get(str(row[direction_column]).strip().upper())
                if direction is None:
                    raise ValueError('Unmapped direction; configure its exact vendor meaning')
                result.append({'employeeCode': code, 'at': timestamp(row[fields['timestamp']], config), 'direction': direction})
            except (KeyError, TypeError, ValueError) as exc:
                # Do not print employee names, codes, raw records, credentials or file content.
                raise ValueError(f'Export row {index} is invalid: {type(exc).__name__}; check column/date/direction mapping') from None
    return result


def device_records(config):
    """Read attendance only from a supported ZK-compatible LAN terminal.
    No disable, clear, enrolment, time change, template read or device write calls.
    """
    try:
        from zk import ZK
    except ImportError:
        raise ValueError('Direct-device adapter missing; install the tested pyzk requirement') from None
    directions = {str(k).strip(): v for k, v in config.get('directions', {}).items()}
    if not directions or any(v not in ('IN', 'OUT', 'UNKNOWN') for v in directions.values()):
        raise ValueError('Confirm the device punch-state mapping with its technician')
    device = config['device']
    expected_serial = str(device.get('expected_serial', '')).strip()
    if not expected_serial:
        raise ValueError('Configure the expected machine serial number before reading punches')
    host = str(device.get('host', '')).strip()
    if not host:
        raise ValueError('Configure the device network address explicitly')
    password_env = device.get('communication_password_env')
    password = os.environ.get(password_env) if isinstance(password_env, str) and password_env else None
    if password is None:
        raise ValueError('Configure the device communication password environment variable, even when its confirmed value is 0')
    try:
        password = int(password)
        port = int(device.get('port'))
        if not 1 <= port <= 65535 or password < 0:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError('Invalid device port or communication password') from None
    connection = None
    try:
        with open(os.devnull, 'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            connection = ZK(host, port=port, timeout=15, password=password,
                            force_udp=False, ommit_ping=True, verbose=False).connect()
            if str(connection.get_serialnumber()).strip() != expected_serial:
                raise ValueError('Machine serial does not match the configured device')
            punches = connection.get_attendance()
        result = []
        for punch in punches:
            code = str(punch.user_id).strip()
            if not code or len(code) > 80 or not isinstance(punch.timestamp, datetime):
                raise ValueError('Invalid device punch; technician review required')
            # Unrecognised states remain visible for review; never alternate IN/OUT.
            direction = directions.get(str(punch.punch), 'UNKNOWN')
            result.append({'employeeCode': code, 'at': timestamp(punch.timestamp.isoformat(), config), 'direction': direction})
        return result
    except Exception:
        # SDK exceptions can contain network/credential information.
        raise ValueError('Unable to read device attendance; verify model, LAN connection and communication settings. Existing logs are retained') from None
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:
                pass


SOURCE_ADAPTERS = {'zk_tcp': device_records, 'export': export_records}


def normalise_events(events):
    result = []
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('Adapter returned an invalid punch record')
        code, at, direction = event.get('employeeCode'), event.get('at'), event.get('direction')
        if not isinstance(code, str) or not code.strip() or len(code.strip()) > 80:
            raise ValueError('Adapter must preserve employee codes as text')
        if direction not in ('IN', 'OUT', 'UNKNOWN'):
            raise ValueError('Adapter returned an invalid punch direction')
        try:
            stamp = datetime.fromisoformat(at.replace('Z', '+00:00')) if isinstance(at, str) else None
            if stamp is None or stamp.tzinfo is None:
                raise ValueError()
        except ValueError:
            raise ValueError('Adapter must return timestamps with explicit UTC offsets') from None
        # All adapters share one strict contract; extra vendor fields are discarded.
        result.append({'employeeCode': code.strip(), 'at': stamp.astimezone(timezone.utc).isoformat(timespec='microseconds'), 'direction': direction})
    return result


def records(config):
    source = config.get('source')
    if not isinstance(source, str) or not source.strip():
        raise ValueError('Choose the device connection type explicitly')
    adapter = SOURCE_ADAPTERS.get(source)
    if adapter is None:
        # Only installed packages can register adapters; no downloaded code or module paths from configuration.
        plugins = list(metadata.entry_points(group='psk_attendance.sources', name=source))
        if len(plugins) != 1:
            raise ValueError('This device protocol needs a matching installed API/SDK adapter')
        try:
            adapter = plugins[0].load()
        except Exception:
            raise ValueError('Unable to load the installed device adapter') from None
        try:
            return normalise_events(adapter(config))
        except Exception:
            raise ValueError('Installed device adapter failed or returned invalid events; technician review required') from None
    return normalise_events(adapter(config))


def queue_binding(config):
    try:
        connector = str(UUID(config['connector_id']))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('Configure the application connection ID before synchronising') from None
    endpoint = config.get('endpoint', '')
    url = urlsplit(endpoint)
    if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('Configure the final HTTPS attendance endpoint')
    return json.dumps({'connector': connector, 'endpoint': endpoint, 'source': config.get('source'),
                      'serial': config.get('device', {}).get('expected_serial')}, sort_keys=True)


def database(path, binding=None):
    db = sqlite3.connect(path, timeout=10)
    db.execute('create table if not exists punches (id text primary key, payload text not null, sent integer not null default 0)')
    db.execute('create table if not exists metadata (name text primary key, value text not null)')
    if binding is not None:
        saved = db.execute("select value from metadata where name='connection'").fetchone()
        if saved and saved[0] != binding:
            db.close()
            raise ValueError('This queue belongs to another connection or device. Use its original settings or a separate state file')
        if not saved:
            if db.execute('select count(*) from punches').fetchone()[0]:
                db.close()
                raise ValueError('Existing queue has no connection identity. Retain it for review and choose a new state file')
            db.execute("insert into metadata(name,value) values('connection',?)", (binding,))
    db.commit()
    return db


def stage(db, punches):
    with db:
        for punch in punches:
            payload = json.dumps(punch, sort_keys=True, separators=(',', ':'))
            event_id = hashlib.sha256(payload.encode()).hexdigest()
            db.execute('insert or ignore into punches(id,payload) values(?,?)', (event_id, payload))


def send(config, punches):
    endpoint = config['endpoint']
    url = urlsplit(endpoint)
    if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('Use a complete HTTPS endpoint without credentials or query parameters')
    if not url.path.endswith('/api/v1/integrations/attendance/punches'):
        raise ValueError('Configure the attendance punch endpoint')
    key = os.environ.get(config.get('key_env', 'PSK_ATTENDANCE_KEY'), '')
    if not key:
        raise ValueError('Attendance connector key environment variable is missing')
    if key.split('.', 1)[0] != config.get('connector_id'):
        raise ValueError('The connector key does not match this device connection ID')
    request = urllib.request.Request(endpoint, data=json.dumps({'events': punches}).encode(),
        headers={'Content-Type': 'application/json', 'X-Attendance-Key': key}, method='POST')
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            result = json.loads(response.read(65536))
    except urllib.error.HTTPError as exc:
        raise ValueError(f'Attendance server returned HTTP {exc.code}; queued records retained') from None
    except (urllib.error.URLError, TimeoutError):
        raise ValueError('Attendance server unavailable; queued records retained') from None
    expected = ['accepted', 'duplicates', 'imported', 'pending']
    if not isinstance(result, dict) or any(type(result.get(k)) is not int or result[k] < 0 for k in expected):
        raise ValueError('Invalid server acknowledgement; queued records retained')
    if result['accepted'] + result['duplicates'] != len(punches):
        raise ValueError('Incomplete server acknowledgement; queued records retained')
    return {k: result[k] for k in expected}


def run(config, transport=send):
    binding = queue_binding(config)
    # Read and validate before staging: a partial export/device response is retried next run.
    punches = records(config)
    with contextlib.closing(database(config['state_file'], binding)) as db:
        stage(db, punches)
        batches = 0
        while True:
            queued = db.execute('select id,payload from punches where sent=0 order by rowid limit 500').fetchall()
            if not queued:
                if not batches:
                    print(json.dumps(transport(config, [])))  # Heartbeat, never invent a punch.
                break
            result = transport(config, [json.loads(row[1]) for row in queued])
            # A lost response is retried safely; the server deduplicates across restarts.
            with db:
                db.executemany('update punches set sent=1 where id=?', [(row[0],) for row in queued])
            print(json.dumps(result))
            batches += 1
            if batches >= 20:  # Bound scheduled-task runtime; continue from queue next run.
                break

    if transport is send and not queued:
        sync_employee_profiles(config)


def apply_employee_profile(connection, command, expected_serial):
    """Write name/code only. Fingerprint enrollment/clearing stays at the terminal."""
    if str(command.get('serial', '')).strip() != expected_serial or str(connection.get_serialnumber()).strip() != expected_serial:
        raise ValueError('Employee upload serial mismatch')
    code, name = str(command['employee_code']), str(command['employee_name']).strip()
    if not code.isdigit() or not 1 <= len(code) <= 9 or not name or len(name.encode('utf-8')) > 24:
        raise ValueError('Employee code or name exceeds this terminal adapter capability')
    if command.get('replacement') and not command.get('cleared') and not command.get('enrollment_required'):
        raise ValueError('Clear previous employee credentials on the terminal first')
    users = connection.get_users()
    matches = [u for u in users if str(u.user_id) == code]
    aliases = [u for u in users if str(u.user_id).isdigit() and int(u.user_id) == int(code) and str(u.user_id) != code]
    if len(matches) > 1 or aliases:
        raise ValueError('Machine employee code is ambiguous')
    old = matches[0] if matches else None
    if old and not command.get('replacement') and not command.get('allow_existing'):
        raise ValueError('Existing employee code needs verified mapping or replacement')
    if old and int(old.privilege) != 0:
        raise ValueError('Administrator profiles cannot be changed by employee upload')
    if old and str(old.name).strip() == name:
        return  # A lost server receipt is safe to retry, without writing twice.
    if old and (int(old.privilege) != 0 or str(old.name).strip() != str(command.get('expected_name', '')).strip()):
        raise ValueError('Existing machine user differs; review before uploading')
    used = {int(u.uid) for u in users}
    uid = int(old.uid) if old else next((n for n in range(1, 65536) if n not in used), None)
    if uid is None:
        raise ValueError('No free machine user slot')
    replace = bool(command.get('replacement'))
    result = connection.set_user(uid=uid, name=name, privilege=0,
        password='' if replace or old is None else old.password,
        group_id='' if replace or old is None else old.group_id,
        user_id=code, card=0 if replace or old is None else old.card)
    if result is False:
        raise ValueError('Machine rejected employee upload')
    confirmed = [u for u in connection.get_users() if str(u.user_id) == code and str(u.name).strip() == name]
    if len(confirmed) != 1:
        raise ValueError('Machine employee read-back failed')


def sync_employee_profiles(config):
    if config.get('source') != 'zk_tcp':
        return
    endpoint = config['endpoint'].removesuffix('/punches') + '/employees'
    key = os.environ.get(config.get('key_env', 'PSK_ATTENDANCE_KEY'), '')
    headers = {'X-Attendance-Key': key, 'Content-Type': 'application/json'}
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(urllib.request.Request(endpoint, headers=headers), timeout=20) as response:
            commands = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # Existing server release, before employee-write deployment.
            return
        raise ValueError('Unable to fetch employee uploads') from None
    except (urllib.error.URLError, TimeoutError):
        raise ValueError('Employee upload server unavailable') from None
    if not isinstance(commands, list) or len(commands) > 1:
        raise ValueError('Invalid employee upload response')
    if not commands:
        return
    command = commands[0]
    connection = None
    success = False
    try:
        from zk import ZK
        d = config['device']
        serial = str(d['expected_serial']).strip()
        with open(os.devnull, 'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            connection = ZK(d['host'], port=int(d['port']), timeout=15,
                password=int(os.environ[d['communication_password_env']]), force_udp=False, ommit_ping=True, verbose=False).connect()
            apply_employee_profile(connection, command, serial)
        success = True
    except Exception:
        pass  # Never send raw SDK errors, employee details or credentials to the server.
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:
                pass
    receipt = json.dumps({'id': command['id'], 'success': success}).encode()
    try:
        with opener.open(urllib.request.Request(endpoint, data=receipt, headers=headers, method='POST'), timeout=20) as response:
            if json.load(response).get('recorded') is not True:
                raise ValueError('Employee upload receipt not confirmed')
    except (urllib.error.URLError, TimeoutError):
        raise ValueError('Employee receipt interrupted; upload will be checked again') from None


def main():
    parser = argparse.ArgumentParser(description='Synchronise attendance devices securely with PSK')
    parser.add_argument('--config', required=True)
    parser.add_argument('--validate', action='store_true', help='Check export without sending punches')
    args = parser.parse_args()
    try:
        config = json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
        if args.validate:
            print(json.dumps({'validPunches': len(records(config)), 'sent': False}))
        else:
            run(config)
    except Exception as exc:
        # Network/vendor exceptions can contain credentials: print only deliberate safe messages.
        print(str(exc) if isinstance(exc, ValueError) else f'Connector failed ({type(exc).__name__}); queued records retained', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
