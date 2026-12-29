# Putting GROUND online (D-035)

One small Ubuntu server runs everything at one HTTPS address:

| Address | What |
|---|---|
| `https://<domain>/` | operator and reviewer dashboard |
| `https://<domain>/app/` | resident app in the browser; on iPhone, "Add to Home Screen" gives alarms |
| `https://<domain>/api/` | the API (the Android app talks to this) |

Every evening at 20:15 Lagos time the server runs the two-week outlook and pushes alarms. HTTPS
certificates come free from Let's Encrypt through Caddy. The database is a SQLite file on the server.

## 1. Get the free student server (Azure for Students)

1. Go to azure.microsoft.com/free/students and sign in with your **university email**. No card is needed.
   The credit is about $100 for 12 months; check the current terms on that page.
2. In the Azure portal: **Create a resource → Virtual machine**.
   - Image: **Ubuntu Server 24.04 LTS**, size **B1s** (1 vCPU, 1 GB; the setup adds swap), the smallest
     size that runs GROUND. The portal shows its monthly cost before you confirm; check it fits the credit.
   - Region: the nearest one offered (e.g. South Africa North).
   - Authentication: **SSH public key**; username `azureuser`. Download the key it creates (`.pem`).
   - Inbound ports: allow **SSH (22), HTTP (80), HTTPS (443)**.
3. After it is created: open the VM → **Overview → DNS name → Configure**, set a label such as
   `ground-run`. Your domain is then something like `ground-run.southafricanorth.cloudapp.azure.com`.
4. Set a budget alert (Cost Management → Budgets, e.g. $5/month) so the credit can't run out unnoticed.

The same steps work on any Ubuntu server (Oracle Cloud Always Free, DigitalOcean). For an ARM server
(Oracle Ampere) run push.sh with `RID=linux-arm64`.

## 2. Set the server up (once)

From the repo root on the laptop:

```bash
chmod 600 ~/Downloads/<key>.pem
scp -i ~/Downloads/<key>.pem deploy/server_setup.sh azureuser@<domain>:
ssh -i ~/Downloads/<key>.pem azureuser@<domain> 'sudo bash server_setup.sh <domain>'
```

To avoid typing `-i`, add to `~/.ssh/config`:

```
Host <domain>
  User azureuser
  IdentityFile ~/Downloads/<key>.pem
```

## 3. Copy GROUND to it (every time the code or models change)

```bash
deploy/push.sh azureuser@<domain>
```

It builds the API, the dashboard and the web app on the laptop, copies only what the server needs (never
`.env` or raw data), installs the Python packages there, restarts the API and loads the current outlook.

### Upgrading to .NET 10 (servers set up before 29 Dec 2026)

The API now runs on .NET 10 (D-045). A server set up earlier has only .NET 8, and `push.sh` stops with a message until the new runtime is installed. Do this once, on the server, before the next `push.sh`:

```bash
. /etc/os-release && echo "$VERSION_ID"           # 24.04 or 22.04
sudo apt-get update
sudo apt-get install -y aspnetcore-runtime-10.0   # 24.04: in Ubuntu's own archive
# 22.04 only, if the line above finds no package:
#   sudo apt-get install -y software-properties-common && sudo add-apt-repository -y ppa:dotnet/backports
#   sudo apt-get update && sudo apt-get install -y aspnetcore-runtime-10.0
dotnet --list-runtimes                            # must list Microsoft.AspNetCore.App 10.x
```

Then run `deploy/push.sh` from the laptop as usual; it restarts the API on .NET 10. Leave .NET 8 installed until the new release has been checked. The Caddy keepalive line from D-044 is in `server_setup.sh` only: on an existing server, add the `transport http { keepalive 15s }` block to `/etc/caddy/Caddyfile` by hand and run `sudo systemctl reload caddy`.

## 4. Create the dashboard sign-ins (once per person)

```bash
ssh azureuser@<domain>
cd /opt/ground/backend/Ground.Api && set -a && . /etc/ground/api.env && set +a
dotnet Ground.Api.dll add-user falowo operator       # asks for a password (10+ characters)
dotnet Ground.Api.dll add-user <name> reviewer
```

## 5. Optional

- **Observed rainfall in the outlook:** add `EARTHDATA_USERNAME=...` and `EARTHDATA_PASSWORD=...` to
  `/etc/ground/api.env` on the server (`sudo nano /etc/ground/api.env`). Without it the outlook uses the
  forecast for recent rain too.
- **Android app with push:** follow `docs/push_setup.md`, with `EXPO_PUBLIC_API_URL` in `mobile/eas.json`
  set to `https://<domain>/api`.

## Checking on it

```bash
ssh azureuser@<domain>
systemctl status ground-api                 # the API
systemctl list-timers ground-outlook.timer  # next evening run
journalctl -u ground-outlook -n 50          # last outlook run and push results
sudo systemctl start ground-outlook         # run the outlook now
```
