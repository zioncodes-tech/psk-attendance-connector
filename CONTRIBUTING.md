# Contributing

Use pull requests for source, dependency and workflow changes. Keep changes to device writes particularly narrow and reviewable. Tests must use synthetic employees and reserved example addresses. Never commit setup JSON downloaded from a live application, keys, exported attendance, saved queues, device serials, photographs or employee records.

Contributions are accepted under this repository's MIT license. Do not contribute code you are not authorised to publish. Third-party notices must remain intact.

Maintainers must enable MFA for repository and signing access. Signing requests require human approval and verified CI provenance. New contributors must not receive signing secrets or production access through pull-request workflows.

Run the portable unit tests documented in README. Windows packaging/task tests require a disposable Windows development runner; never run the installer integration test against a live client installation. Physical-device changes need a separately authorised test.
