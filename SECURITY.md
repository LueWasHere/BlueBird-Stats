# Security and operations

Keep the origin on 127.0.0.1. The shipped proxy model assumes a local
Cloudflare Tunnel with CF-Connecting-IP and X-Forwarded-Proto set by the
edge. Never expose the origin directly. Local processes can supply forwarding
headers and bypass IP-based throttles. This cannot grant a key scope.
Use an HTTPS-only edge redirect as well. The application redirects public
HTTP GETs and rejects forwarded HTTP requests carrying Authorization, but
a secret sent over plaintext is already exposed. Revoke it immediately.

Use high-entropy bearer tokens only over HTTPS. No query keys, cookies,
third-party repository credentials or remote administrative endpoints.
Token material is generated with secrets.token_urlsafe(32) and stored only
as SHA-256 digests. Audit logs use public IDs. Never include tokens, private
URLs, machine addresses or logs containing credentials in issues. If you
find a security problem, contact the operator privately before disclosure.

The default limits are 120 anonymous requests per client per minute, a
600/minute ceiling on requests with an Authorization header, separate key
quotas and a 1200/minute global bucket. Buckets are local to one process,
allow an initial burst and reset on restart. Use an edge rate rule scoped
to the API hostname. GitHub image proxy clients can share an IP address.
Do not challenge those requests with a browser login.

Strict repo and branch allowlists, GitHub-only HTTPS with redirects disabled,
no checkout, and a restricted Git environment limit retrieval. The worker
runs in a separate process group with per-process CPU, address-space and file
limits. It shares the service identity and is not a separate security domain.
Only allow trusted public repositories. The per-branch retained size check
runs after fetch. The pack file cap is per file, not an aggregate disk quota.
The default unit restricts memory, CPU and writes. Set filesystem quotas if
hard total disk enforcement is required. Slow upstream refreshes share a
single slot. Use an external monitor for latency, stale data and disk use.

The SQLite file and backups contain authentication metadata and must stay
private. Keep them out of Git and outside any HTTP document root. Review the
allowlist before deployment and after maintenance. Revoke unused credentials
and rotate when a device, database or operator account might be compromised.
