# Deploying to a VPS

How to run the OpenFoodCL AI app on a virtual private server (VPS), and what
each data source's license allows once the app is reachable by other people.

The app is a CPU-only Streamlit app that reads small local files, so a small
server is enough. The commands below assume Ubuntu 24.04 LTS; other Linux
distributions work with their own package names. Replace `food.example.org`
with your domain.

## Contents

- [1. Decide: private or public](#1-decide-private-or-public)
- [2. License checklist](#2-license-checklist)
- [3. Server requirements](#3-server-requirements)
- [4. Install the app](#4-install-the-app)
- [5. Add the data](#5-add-the-data)
- [6. Run the app as a service](#6-run-the-app-as-a-service)
- [7. Put HTTPS in front](#7-put-https-in-front)
- [8. Firewall](#8-firewall)
- [9. Refresh data](#9-refresh-data)
- [10. Update the app](#10-update-the-app)
- [11. Back up](#11-back-up)
- [12. Troubleshooting](#12-troubleshooting)

## 1. Decide: private or public

| Deployment | Who can open it | What changes |
|---|---|---|
| **Private** | Only you or your team, behind a password | Fewest license obligations; still keep attribution in the app |
| **Public, non-commercial** | Anyone with the link | Every source's attribution and share-alike terms apply; no ads, fees or paid features |
| **Commercial** | Anyone, with any revenue | Not possible with the current sources without permission; see below |

Decide this first: it sets which data the server may show (section 2) and
whether you need the password step (section 7).

## 2. License checklist

What the app can show depends on each source's terms. Today the app displays
**only Open Food Facts data**; the other sources are staged on disk but not
shown. Re-check this table whenever the app starts showing another source.

| Source | Shown in the app today | Private hosting | Public, non-commercial hosting |
|---|---|---|---|
| Open Food Facts | Yes | Allowed | Allowed with attribution, already on the page. Databases derived from it must stay under the ODbL |
| USDA FoodData Central | No | Allowed | Allowed (CC0); USDA asks for attribution |
| PubChem | No | Allowed | Allowed; NCBI places no restrictions on its molecular data, but some deposited material carries its submitter's terms |
| FlavorDB | No | Allowed | Non-commercial only; credit FlavorDB and its paper; share derived data under CC BY-NC-SA 3.0 |
| CulinaryDB | No | Allowed | Non-commercial only; credit CulinaryDB; share derived data under CC BY-NC-SA 3.0 |
| FooDB | No | Keep for your own use | **Do not show** until FooDB's license is confirmed |

Before making the app public:

- [ ] Every source the app displays has visible attribution on the page.
- [ ] No FooDB-derived data is displayed or downloadable.
- [ ] The site has no ads, fees or paid features if it shows FlavorDB or
      CulinaryDB data.
- [ ] Any data offered for download that derives from FlavorDB or CulinaryDB
      is labelled CC BY-NC-SA 3.0.
- [ ] The page keeps the research-tool notice: no health, food-safety or
      shelf-life advice.

A commercial deployment would need written permission from the FlavorDB and
CulinaryDB authors and a confirmed FooDB license, or would have to drop those
sources.

## 3. Server requirements

| Resource | Minimum | Notes |
|---|---|---|
| CPU | 1 vCPU | No GPU |
| Memory | 1 GB | 2 GB is more comfortable when running importers on the server |
| Disk | 10 GB | The app's own data is small; the FooDB CSV release alone is about 950 MB if imported on the server |
| OS | Linux with Python 3.10 or later | Ubuntu 24.04 ships Python 3.12 |
| Network | A domain name pointing at the server | Needed for HTTPS |

## 4. Install the app

Create a dedicated user, so the app doesn't run as root, and install the code
under `/srv`:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv
sudo useradd --system --create-home --home-dir /srv/openfoodcl-ai --shell /usr/sbin/nologin openfoodcl
sudo -u openfoodcl git clone https://github.com/HezekiahsDev/openfoodcl-ai.git /srv/openfoodcl-ai/app
cd /srv/openfoodcl-ai/app
sudo -u openfoodcl python3 -m venv .venv
sudo -u openfoodcl .venv/bin/python -m pip install -e .
```

The `[dev]` extras (pytest, ruff) aren't needed on the server.

Turn off Streamlit's usage statistics, which it otherwise sends by default:

```bash
sudo -u openfoodcl mkdir -p .streamlit
sudo -u openfoodcl tee .streamlit/config.toml > /dev/null <<'EOF'
[browser]
gatherUsageStats = false

[server]
headless = true
address = "127.0.0.1"
port = 8501
EOF
```

`address = "127.0.0.1"` keeps Streamlit reachable only from the server itself;
the reverse proxy in section 7 is the only way in.

If you will run the API importers on the server, add their keys to a private
`.env` file:

```bash
sudo -u openfoodcl tee .env > /dev/null <<'EOF'
FDC_API_KEY=your_key_here
FOODB_API_KEY=your_key_here
EOF
sudo chmod 600 .env
```

Never commit `.env`; it is already git-ignored.

## 5. Add the data

The app reads the active snapshot from `data/curated/`. There are two ways to
get it there.

**Recommended: import locally, then copy.** Run the importers on your own
computer, review the manifests and quality reports, then copy only the curated
data the app reads:

```bash
# On your computer, from the project folder
rsync -av data/curated/ you@food.example.org:/tmp/curated/
# On the server
sudo rsync -a /tmp/curated/ /srv/openfoodcl-ai/app/data/curated/
sudo chown -R openfoodcl:openfoodcl /srv/openfoodcl-ai/app/data/curated
```

This keeps API keys and large raw downloads (such as the FooDB release) off the
server, and nothing reaches the app until you have reviewed it.

**Or import on the server.** Run the same commands as in the README as the
`openfoodcl` user, from `/srv/openfoodcl-ai/app`:

```bash
cd /srv/openfoodcl-ai/app
sudo -u openfoodcl .venv/bin/python -m openfoodcl_ai.ingestion.open_food_facts --limit-per-category 20
```

Complete the Open Food Facts API usage form first. Requests from the server's
IP count toward Open Food Facts' and PubChem's rate limits; the importers
enforce their own limits, but don't run them from several machines at once.

## 6. Run the app as a service

Create `/etc/systemd/system/openfoodcl.service`:

```ini
[Unit]
Description=OpenFoodCL AI Streamlit app
After=network-online.target
Wants=network-online.target

[Service]
User=openfoodcl
Group=openfoodcl
# The app reads data/curated relative to this folder.
WorkingDirectory=/srv/openfoodcl-ai/app
ExecStart=/srv/openfoodcl-ai/app/.venv/bin/streamlit run app.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

Start it and check that it answers locally:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now openfoodcl
systemctl status openfoodcl
curl -sI http://127.0.0.1:8501 | head -1
```

## 7. Put HTTPS in front

[Caddy](https://caddyserver.com/docs/install) is the simplest option: it gets
and renews HTTPS certificates automatically and passes through the WebSocket
connection Streamlit needs. Install it from Caddy's official instructions, then
replace `/etc/caddy/Caddyfile` with:

```caddyfile
food.example.org {
    reverse_proxy 127.0.0.1:8501
}
```

For a **private** deployment, add a password. Generate a hash with
`caddy hash-password`, then:

```caddyfile
food.example.org {
    basic_auth {
        team <paste-the-hash-here>
    }
    reverse_proxy 127.0.0.1:8501
}
```

(Caddy versions before 2.8 spell the directive `basicauth`.) Streamlit has no
login of its own, so this proxy password is the access control.

Reload Caddy and open `https://food.example.org`:

```bash
sudo systemctl reload caddy
```

If you use nginx instead, the proxy block must forward WebSocket upgrades:

```nginx
location / {
    proxy_pass http://127.0.0.1:8501;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_read_timeout 86400;
}
```

## 8. Firewall

Allow only SSH and web traffic:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Port 8501 stays closed; Streamlit listens only on 127.0.0.1.

## 9. Refresh data

Refresh by hand at first: run the importer (locally or on the server), review
its manifest, then publish. The Open Food Facts importer switches the active
snapshot only after the new one is fully written, so a failed refresh leaves the
app on the last good version. The running app picks up a new snapshot the next
time a page loads.

Schedule refreshes (for example with a systemd timer) only once manual
refreshes run cleanly, the source terms allow automated requests, and failures
would reach you. Keep schedules infrequent: Open Food Facts rate-limits search
requests, and each machine keeps its own request history
(`data/raw/openfoodfacts_search_rate_limit.json`), so the server doesn't know
about imports run elsewhere.

## 10. Update the app

```bash
cd /srv/openfoodcl-ai/app
sudo -u openfoodcl git pull
sudo -u openfoodcl .venv/bin/python -m pip install -e .
sudo systemctl restart openfoodcl
```

## 11. Back up

Back up `/srv/openfoodcl-ai/app/data/` and `.env`. Code comes back from GitHub
with `git clone`. Restoring data is a copy back into `data/`, followed by
`sudo systemctl restart openfoodcl`.

## 12. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Page says no Open Food Facts dataset has been imported | `data/curated/openfoodfacts_latest.json` is missing, or the service's `WorkingDirectory` is not the project root |
| Page loads but stays blank or keeps reconnecting | The proxy isn't forwarding WebSockets (see the nginx block above) |
| `502 Bad Gateway` from the proxy | The service isn't running: `journalctl -u openfoodcl -n 50` |
| Permission errors in the logs | Files under `data/` not owned by `openfoodcl`: `sudo chown -R openfoodcl:openfoodcl /srv/openfoodcl-ai/app/data` |
| HTTPS certificate not issued | The domain doesn't point at the server yet, or ports 80/443 are blocked |
