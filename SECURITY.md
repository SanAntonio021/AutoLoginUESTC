# Security

## Credential handling

`setup` and `credentials set` read the password through Python `getpass`, so the
password is not echoed in the terminal. Credentials are encrypted with Windows
DPAPI before being written to `credentials.dpapi`.

The default `user` scope binds decryption to the current Windows user on the
same computer. This protects the file at rest, but it does not protect against
malware or another process already running as that user. The optional `machine`
scope has a wider trust boundary and should not be used without restrictive
file ACLs.

Never commit, upload, synchronize, or share `credentials.dpapi`. Do not include
full portal responses, usernames, passwords, cookies, or browser profile data
in bug reports.

## Browser data

This project does not read browser password databases, cookies, LocalStorage,
or saved form data. The setup wizard can only derive an account from the
currently authenticated portal status endpoint. Password entry is always
manual.

## Network boundary

The default UESTC gateway uses HTTPS. The SRun challenge and hashing protocol
does not replace TLS, so keep certificate validation enabled. Use this software
only on a network and gateway you trust, and verify `gateway` in `config.json`
before entering credentials.

`status`, `doctor`, and `setup` do not send a login or logout request. `once`
and `monitor` can send a real login request when the portal reports offline.
`test-recovery` sends at most one login request, and only after the user arms
the bounded test with `y` and an offline status is observed. There is no logout
command.

## Reporting a vulnerability

Use the repository Security tab to report a vulnerability when private
reporting is available. Otherwise, open an issue containing only a minimal,
redacted description. Never attach credential files or unredacted portal
responses.
