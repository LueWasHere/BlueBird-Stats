set -eu
mountpoint -q /mnt/storage
cd /mnt/storage/BlueBird-Stats
test ! -L cache && test ! -L logs || exit 1
test -f config/service.env && test -r .deps/waitress.whl || exit 1
mkdir -p cache logs
if ! id bluebird-stats >/dev/null 2>&1; then
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin bluebird-stats
fi
chown bluebird-stats:bluebird-stats cache logs
chmod 750 cache logs
install -m 644 deploy/bluebird-stats.service /etc/systemd/system/bluebird-stats.service
systemctl daemon-reload
systemctl enable --now bluebird-stats
