# Release status

The current public-source preparation is based on connector 1.0.3. It retains the existing scheduling, retry queue and employee name/code upload behavior. No client data is included.

**There is no trusted signed Windows release yet.** An unsigned development build is not suitable for a PC that currently blocks the connector through Smart App Control. Do not change Windows protection to install it.

Outstanding release steps:

1. Publish the standalone source repository and complete its public Windows build.
2. The maintainer verifies account MFA and supplies accurate name/contact details for the Foundation application.
3. Obtain the Foundation's explicit project approval and signing configuration. Acceptance is discretionary, particularly for a newly public project with limited verifiable reputation.
4. Configure verified-origin signing for our own artifacts and Inno Setup's generated uninstaller/helpers. Resolve any unsigned upstream executable components with their maintainers/provider.
5. Verify trusted signatures and timestamps, then test the exact build on an enforcement-enabled Windows client, including background operation and a restart.
6. Only after those checks, publish the signed installer and update the application's download.

Development downloads appear in this repository's Releases after its public Windows build passes. They are marked prerelease and unsigned, and are not presented as production-ready. Check Actions for the latest build/test result; hardware and Smart App Control client checks remain separate.

See [Code signing policy](CODE_SIGNING_POLICY.md) and [privacy policy](PRIVACY.txt).
