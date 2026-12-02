# PSK Attendance Connector

A Windows connector for authorised attendance-log synchronisation between a compatible ZK-protocol LAN terminal and a user-configured PSK attendance server.

**Signing status: not approved and not signed.** This repository prepares an application to the SignPath Foundation. No certificate, signing account, or approval has been granted. Current build artifacts are development candidates and may be blocked by Windows Smart App Control. They are not a fix for a blocked installation. Keep Windows protection enabled.

## What it does

- Reads employee codes, punch times and punch states from the configured terminal.
- Sends those events to the HTTPS attendance endpoint chosen by the installer/operator.
- Retains a device-bound SQLite queue for retry and duplicate handling.
- Runs under Windows Local Service at startup and every minute after an operator enables automatic sync.
- Applies explicitly authorised employee name/code commands from the configured server. Fingerprint enrolment and replacement remain at the physical terminal. Employee profile writes never upload fingerprint templates to the server.

It does not calculate salary. Worker mapping, shift calculation, leave approval and payroll are handled by the attendance application. The reader supports verified ZK-compatible LAN terminals; it does not claim universal device support.

## Install and operate

This source is based on connector version 1.0.3. A signed release is pending. [Release status](RELEASE_STATUS.md) and [Code signing policy](CODE_SIGNING_POLICY.md) describe the outstanding checks.

Once an approved signed release exists:

1. Install as the PC administrator.
2. Download the setup JSON from the correct application's attendance device connection. Enter its connection key and the terminal's confirmed Comm Key in the connector window.
3. Choose **Test device (no upload)**, verify the machine and employee mappings, then authorise **Enable automatic sync**.
4. Verify a real check-in/check-out and a PC restart. Keep the PC on the device network.

The connector has no fixed production server, machine address, serial number or account key. Example configuration files contain blank settings; tests use synthetic identities and reserved example hosts. Configure only devices and servers you are authorised to use.

## Build and test

Requirements: Windows 10/11 x64, Python 3.11 x64 for building, Inno Setup 6, and the pinned dependencies in `tools/attendance-bridge/requirements-device.txt`. The installed application bundles Python.

```powershell
python tools/attendance-bridge/windows/test_task_lifecycle.py
tools/attendance-bridge/windows/build.ps1
tools/attendance-bridge/windows/test_install.ps1
tools/attendance-bridge/windows/verify-signatures.ps1
```

The Windows integration tests install into a disposable CI directory and exercise task registration, protected credentials, Local Service execution, upgrade/resume and uninstall. Run them on a disposable development machine, not a client attendance PC. They do not test physical hardware, an actual restart, or Smart App Control enforcement.

Portable unit tests:

```bash
python -m unittest discover -s tools/attendance-bridge -p test_bridge.py -v
python -m unittest discover -s tools/attendance-bridge/windows -p test_machine.py -v
```

The standard GitHub-hosted Windows workflow publishes explicitly **unsigned development candidates** as prereleases, together with tests, checksums and an Authenticode inventory. It uses no Actions artifact/cache storage or paid runners. It never promotes them to a trusted production release. Signing-service integration will be configured only after provider approval.

## Privacy and security

Read the [privacy policy](PRIVACY.txt), [security policy](SECURITY.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [contribution guide](CONTRIBUTING.md). This program will not transfer information to other networked systems unless requested by the person installing or operating it. Its configured attendance server receives employee codes and punch timestamps, and can supply authorised employee name/code updates.

## License

The connector source in this repository is released under **MIT**, without a proprietary alternative license. See [LICENSE](LICENSE). Third-party components retain their own licenses. The bundled pyzk reader is GPL v2; its corresponding source and notices must accompany distribution. The MIT license does not replace third-party license obligations. The separate PSK billing/payroll server and its business records are not distributed in this repository.
