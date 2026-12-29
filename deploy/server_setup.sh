#!/usr/bin/env bash
# One-time setup of an Ubuntu 22.04/24.04 server for GROUND (D-035). Run on the server:
#   sudo bash server_setup.sh <domain>      e.g. ground-run.southafricanorth.cloudapp.azure.com
# Installs the .NET 10 runtime, Python, Caddy (automatic HTTPS), a swap file, and the services: the API, and the
# evening outlook timer. Then, from the laptop, deploy/push.sh copies the app and starts it.
set -euo pipefail
DOMAIN="${1:?usage: sudo bash server_setup.sh <domain>}"
OWNER="${SUDO_USER:?run with sudo from your normal account}"

apt-get update
apt-get install -y python3-venv python3-pip rsync curl sqlite3 gnupg debian-keyring debian-archive-keyring apt-transport-https
# .NET 10: in Ubuntu's own archive on 24.04; on 22.04 from the Ubuntu .NET backports PPA. Microsoft's package feed no
# longer carries .NET for Ubuntu (learn.microsoft.com/dotnet/core/install/linux-ubuntu-install, checked 29 Dec 2026).
if ! apt-get install -y aspnetcore-runtime-10.0; then
  apt-get install -y software-properties-common
  add-apt-repository -y ppa:dotnet/backports
  apt-get update && apt-get install -y aspnetcore-runtime-10.0
fi
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update && apt-get install -y caddy
fi

# Small servers (1 GB) need swap for pip installs and the model run.
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

mkdir -p /opt/ground /var/lib/ground /etc/ground
chown -R "$OWNER":"$OWNER" /opt/ground /var/lib/ground
if [ ! -f /etc/ground/api.env ]; then
  cat > /etc/ground/api.env <<ENV
ASPNETCORE_ENVIRONMENT=Production
Database__Provider=sqlite
Database__ConnectionString="Data Source=/var/lib/ground/ground.db"
Push__VapidFile=/var/lib/ground/vapid-keys.json
Push__VapidSubject=https://$DOMAIN
# Optional: Push__AccessToken=...   (Expo enhanced push security)
# Optional, observed rain for the outlook: EARTHDATA_USERNAME=...  EARTHDATA_PASSWORD=...
ENV
  chmod 640 /etc/ground/api.env && chown root:"$OWNER" /etc/ground/api.env
fi

cat > /etc/systemd/system/ground-api.service <<UNIT
[Unit]
Description=GROUND API
After=network-online.target
[Service]
User=$OWNER
WorkingDirectory=/opt/ground/backend/Ground.Api
EnvironmentFile=/etc/ground/api.env
ExecStart=/usr/bin/dotnet Ground.Api.dll --urls http://127.0.0.1:5080
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/ground-outlook.service <<UNIT
[Unit]
Description=GROUND evening two-week outlook and push alarms
After=network-online.target
[Service]
Type=oneshot
User=$OWNER
EnvironmentFile=/etc/ground/api.env
ExecStart=/opt/ground/scripts/nightly_outlook.sh
UNIT

cat > /etc/systemd/system/ground-outlook.timer <<UNIT
[Unit]
Description=Run the GROUND outlook each evening (19:15 UTC = 20:15 Lagos)
[Timer]
OnCalendar=*-*-* 19:15:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
UNIT

# QA D-08: nightly database backup (scripts/backup_db.sh), 14 days kept in /var/backups/ground.
mkdir -p /var/backups/ground && chown "$OWNER" /var/backups/ground
cat > /etc/systemd/system/ground-backup.service <<UNIT
[Unit]
Description=GROUND nightly database backup
[Service]
Type=oneshot
User=$OWNER
ExecStart=/opt/ground/scripts/backup_db.sh
UNIT

cat > /etc/systemd/system/ground-backup.timer <<UNIT
[Unit]
Description=Back up the GROUND database every night (02:30 UTC)
[Timer]
OnCalendar=*-*-* 02:30:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
UNIT

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode gzip
	# QA D-11: security headers. The CSP allows only this site, OpenStreetMap tiles (dashboard map) and inline styles
	# (Leaflet and React Native Web set them); checked with reports/qa_audit/scripts/csp_check.py.
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options "nosniff"
		X-Frame-Options "DENY"
		Referrer-Policy "strict-origin-when-cross-origin"
		Permissions-Policy "camera=(), microphone=(), geolocation=(self), payment=(), usb=()"
		Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.tile.openstreetmap.org; font-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
		-Server
	}
	handle_path /api/* {
		# The API closes idle connections after 20 s (Server:KeepAliveSeconds); Caddy drops its idle ones first, so it
		# never sends a request on a connection the API has just closed (load test 29 Dec 2026).
		reverse_proxy 127.0.0.1:5080 {
			transport http {
				keepalive 15s
			}
		}
	}
	handle_path /app/* {
		root * /opt/ground/mobile/dist
		try_files {path} /index.html
		file_server
	}
	handle {
		root * /opt/ground/web/build
		try_files {path} /index.html
		file_server
	}
}
CADDY

systemctl daemon-reload
systemctl enable ground-api
systemctl enable --now ground-outlook.timer
systemctl enable --now ground-backup.timer
systemctl reload caddy || systemctl restart caddy
echo "Server ready. From the laptop: deploy/push.sh $OWNER@$DOMAIN"
