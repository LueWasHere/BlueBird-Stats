# BlueBird Stats

Self-hosted source language graphics for GitHub READMEs. Recognizes BlueBird
(.bb), counts bytes, lines and files at an exact Git commit, and renders both
JSON and script-free SVG. Independent of GitHub Linguist.

[Example README markup](EMBED.md) · [Counting rules](METHODOLOGY.md) · [Security](SECURITY.md)

## Deploy on Linux

Requires Python 3.11+ with SQLite, Git 2.43+ with HTTPS, curl, sha256sum and
systemd. The example installation assumes a dedicated, persistent ext4 volume
mounted at /mnt/storage. Only use a trusted administrator-owned checkout.
Confirm the intended disk with findmnt before writing. Do not run development
tests against a live cache.

    mountpoint -q /mnt/storage
    cd /mnt/storage/BlueBird-Stats
    sh deploy/dependencies.sh
    cp -n config/service.env.example config/service.env
    chmod 600 config/service.env
    mkdir -p logs cache
    export TMPDIR=$PWD PYTHONDONTWRITEBYTECODE=1
    python3 -m unittest discover -s tests -v

Edit PUBLIC_BASE_URL to your HTTPS origin and configure config/settings.json.
The example uses the official public BlueBird repository. Review deploy/install.sh
and the unit before installing. The installer creates a dedicated non-login
user, assigns it cache and logs, and enables the service. Keep all code,
dependencies and parent directories readable but unwritable by that user.
The hash-pinned Waitress wheel loads directly from .deps in isolated Python.

    sudo sh deploy/install.sh
    systemctl status bluebird-stats
    curl -fsS http://127.0.0.1:8797/api/v1/health
    python3 -B tests/smoke.py 8797

Bind the public HTTPS hostname to http://127.0.0.1:8797 through Cloudflare
Tunnel. Leave the origin loopback-only. See SECURITY.md for trust boundaries.
Restart after changes to configuration, application code or dependencies.

## Endpoints

GET /api/v1/languages.svg and /api/v1/languages.json accept repo, branch,
theme (light, dark, transparent) and style (bar, table). Defaults are the
first configured repository and branch, light and bar. GET /api/v1/health
checks process and mount availability. Use HTTPS for every public request.

The repos object is the complete allowlist. Its public subset serves
anonymous requests. The default master SVG and JSON are public. Requests for
dev and main require a read or refresh bearer token. A refresh key may add
refresh=1 for an immediate upstream check, once per target per minute.
No API call can add repositories or issue keys. Send a token only through
the Authorization header using the Bearer scheme. Never put it in a README.

Invalid requests return 400, missing or rejected keys 401, disallowed
targets or scopes 403, exhausted quotas 429 and unavailable data 503.
Private responses use no-store. Public fresh results support ETags and
30-second caching. GitHub may independently cache images for longer.

## Local key administration

Use an interactive shell on the host. Keep tokens in a password manager.
No production keys are issued on installation. Run these from the project root.

    sudo -u bluebird-stats python3 -I -S -B credentials.py issue reader --days 90 --rpm 300
    sudo -u bluebird-stats python3 -I -S -B credentials.py issue maintainer --scope refresh
    sudo -u bluebird-stats python3 -I -S -B credentials.py list
    sudo -u bluebird-stats python3 -I -S -B credentials.py rotate KEY_ID --days 30
    sudo -u bluebird-stats python3 -I -S -B credentials.py revoke KEY_ID
    sudo -u bluebird-stats python3 -I -S -B credentials.py audit

Only issuance and rotation display the raw token. Rotation immediately revokes
the predecessor. List columns are ID, label, scope, rpm, expiration, last use
and revocation. Times are Unix seconds. Last-use writes are throttled to once
a minute. Audit shows the most recent 100 issuance and revocation events.
All keys cover all configured targets in their scope. Only public GitHub
repositories are supported, even for authenticated callers.

## Maintenance

    sudo systemctl restart bluebird-stats
    sudo systemctl stop bluebird-stats
    sudo systemctl start bluebird-stats
    sudo journalctl -u bluebird-stats -n 30
    sudo tail -n 30 logs/service.log logs/errors.log
    sudo du -sh cache

Routine logs rotate at 1 MiB with two backups. Monitor stderr separately.
Protect and back up cache/auth independently. Never clear that directory
when purging repository data. Stop the service and archive only the individual
64-hex snapshot directories on the same disk before restarting.

On demand, a 300-second TTL triggers ls-remote. Changed commits get one
depth-one bare snapshot per branch, with no checkout. Atomic JSON survives
upstream failure. Stale results are labeled and may be returned indefinitely,
with retries after 60 seconds. The registry and analyzer fingerprint form
the methodology version. See config/settings.json for all budgets.

## Verification

Run offline unit tests as above. With an isolated development checkout on
the mounted drive, run the following additional network tests.

    python3 -B -m tests.live
    python3 -B -m tests.cache_size

These fetch the configured BlueBird branches and compare against independently
streamed GitHub commit archives or verify same-commit reuse. The independent
counter targets the published repository layout and must be reviewed when file
types or exclusion rules change. Smoke tests assume the shipped allowlist,
an HTTPS public base URL, and the standard Cloudflare proxy headers.

## License

[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE), shared with [BlueBird](https://github.com/LueWasHere/BlueBird).
