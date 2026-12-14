# Running the website on a server

This folder runs the site on one Linux server with Docker. The server builds the site itself and
serves it. Nothing on it needs backing up: a new server set up from this folder ends in the same
state.

## What runs

| Part | What it does |
|------|--------------|
| `web` container | Caddy. Serves the built site and, given a host name, gets and renews its HTTPS certificate |
| `builder` container | Runs `publish.py` once and exits |
| `mate-update.timer` | Starts `update.sh` every hour |

Each hour `update.sh` fetches this repository, then `publish.py` looks up the newest commit of
every model repository in `_registry.yml`. If this repository or a model repository has changed,
or the site on show is more than 24 hours old, the site is built into a new folder. The new copy
goes on show only if the build passes its own checks. A failed build leaves the site as it was.

Files on the server:

| Path | What it holds |
|------|---------------|
| `/opt/mate-website` | This repository |
| `/opt/mate-website/deploy/.env` | Settings; see `env.example` |
| `/srv/mate/releases/` | The last three built copies of the site |
| `/srv/mate/current` | Link to the copy on show |
| `/srv/mate/state/published.json` | The commits the copy on show was built from |

## Server

- Ubuntu 24.04, 1 vCPU, 2 GB memory, 30 GB disk. The site and its media use under 1 GB.
- Inbound: TCP 80 and 443 from anywhere, and UDP 443; TCP 22 from the addresses that administer
  it only.
- Outbound: HTTPS to GitHub, `doi.org`, Docker Hub, PyPI, the Ubuntu archives and, for HTTPS
  certificates, Let's Encrypt.

## Set up

Launch the server with `cloud-init.yaml` as its user data, after replacing `REPOSITORY_URL` in
it. The first build starts by itself and takes a few minutes.

To do the same by hand on a fresh Ubuntu 24.04 server:

```bash
sudo apt-get update
sudo apt-get install -y git docker.io docker-compose-v2 unattended-upgrades
sudo useradd --system --create-home --home-dir /home/mate --shell /usr/sbin/nologin --groups docker mate
sudo install --directory --owner mate --group mate /opt/mate-website /srv/mate
sudo -u mate git clone REPOSITORY_URL /opt/mate-website
sudo -u mate cp /opt/mate-website/deploy/env.example /opt/mate-website/deploy/.env
sudo cp /opt/mate-website/deploy/systemd/mate-update.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now docker.service mate-update.timer
sudo systemctl start mate-update.service
```

## Settings

Edit `/opt/mate-website/deploy/.env`, then apply it:

```bash
cd /opt/mate-website/deploy
sudo -u mate docker compose up --detach web      # after changing SITE_ADDRESS
sudo -u mate ./update.sh --force                 # after changing BUILD_FLAGS
```

| Setting | Meaning |
|---------|---------|
| `SITE_ADDRESS` | A host name whose DNS record points at the server: HTTPS, with the certificate handled automatically. `:80`: plain HTTP on any name |
| `BUILD_FLAGS` | Options for `scripts/build_site.py`. `--local-media` copies figures and animations into the site. `--preview` marks every page as a copy and asks search engines not to index it |
| `SITE_ROOT` | Folder for the built site |
| `NOTIFY_URL` | Optional address fetched after each run; `/fail` is added after a run that fails |

### Making the server the public site

1. Point the site's DNS record at the server.
2. Set `SITE_ADDRESS` to the host name and take `--preview` out of `BUILD_FLAGS`.
3. If the host name is new, set `SITE_URL` in `scripts/build_site.py` to it and commit.
4. Apply the settings as above.

## Everyday commands

Run these as a user who may use `sudo`.

| To | Command |
|----|---------|
| See when updates run next | `systemctl list-timers mate-update.timer` |
| Read the last update's output | `journalctl -u mate-update.service -n 80` |
| Update now | `sudo systemctl start mate-update.service` |
| Rebuild even if nothing changed | `sudo -u mate /opt/mate-website/deploy/update.sh --force` |
| See what is on show | `cat /srv/mate/state/published.json` |
| Read the web server's log | `sudo docker compose -f /opt/mate-website/deploy/compose.yaml logs --tail 80 web` |
| Restart the web server | `sudo docker compose -f /opt/mate-website/deploy/compose.yaml restart web` |

To go back to an earlier copy, point the link at it. The next hourly update leaves it alone
unless a repository has changed since.

```bash
ls /srv/mate/releases
sudo -u mate ln -sfn releases/<name> /srv/mate/current
```

## If something is wrong

| What you see | What to do |
|--------------|------------|
| The site is up but out of date | Read the last update's output. A line starting `FAIL` gives the cause |
| `could not be reached` or `has no branch` | A model repository was renamed, deleted or made private, or GitHub is unreachable. Fix the repository or its line in `_registry.yml` |
| `Could not fetch ro-crate-metadata.json` | The model's RO-Crate is missing or broken. Fix it or take the model's line out of `_registry.yml` |
| `FAIL` lines from the build's check | Each names the page or file at fault |
| `git pull` fails | A file under `/opt/mate-website` was edited on the server. `sudo -u mate git -C /opt/mate-website status` shows which; undo the edit |
| The site does not answer | `sudo docker compose -f /opt/mate-website/deploy/compose.yaml ps`; if `web` is not running, read its log |
| The browser warns about the certificate | The DNS record must point at the server and ports 80 and 443 must be open. The web server's log shows the failure |
| The disk is full | `sudo docker system prune` removes unused images |

## Keeping it current

- Ubuntu security updates install themselves daily, and the server restarts itself at 18:00 UTC
  when one needs it.
- The web server version is the `image:` line in `compose.yaml`; the Python version is the
  `FROM` line in `Dockerfile`; the Python packages are in `requirements.txt`. Change, commit, and
  the next update applies them.
