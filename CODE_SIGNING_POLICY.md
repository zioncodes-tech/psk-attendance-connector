# Code signing policy

## Current status

We are preparing an application for free code signing. **SignPath Foundation has not approved this project, and no signed release is available.** The project does not claim an existing relationship or an entitlement to a certificate.

If approved, the required attribution will be: "Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/)." The certificate would identify SignPath Foundation rather than issue a business certificate in PSK's name.

## Maintainers and approvals

- Committers and reviewers: the [zioncodes-tech repository maintainer](https://github.com/zioncodes-tech).
- Release/signing approver: the same repository maintainer. A human must review and approve each signing request.
- Multi-factor authentication must be enabled on every maintainer's GitHub and signing-service account before signing is configured. Its current account status has not been verified by this project preparation.
- Contributors submit changes through reviewable pull requests. Build scripts and workflows receive the same review as program source.

## Source and artifacts

Build inputs are the public source commit, the committed build scripts, and pinned dependencies. The GitHub-hosted Windows workflow builds the candidate and records its commit and file hashes. Do not submit locally altered or untraceable executables for signing.

The requested signing scope is the project's own executable, the installer and its generated uninstaller/helper components. Third-party code keeps its original identity and license; do not sign upstream binaries as if authored by this project. Provider approval of the artifact configuration is required. An unsigned DLL or helper can still block a Windows installation even if its outer installer is signed.

Before a production release, verify Authenticode trust, publisher identity, timestamps and file hashes for the final payload, setup and installed uninstaller. The verifier must reject a candidate containing unsigned or invalid executable components. Rebuilding or modifying files after signing requires verification again.

A successful CI install test does not establish compatibility with Smart App Control. Test the exact signed candidate on an enforcement-enabled Windows PC, including its background task, upgrade, uninstall, a real device punch and a restart. Do not disable endpoint protection or use a self-signed root as a client deployment workaround.

## Privacy

[Privacy policy](PRIVACY.txt): This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. No client configuration, connection key, biometric template or attendance database belongs in a build/signing submission.
