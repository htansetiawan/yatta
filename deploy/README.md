# Deploy

Yatta runs as one process: the API, the render worker and the built web app, on `127.0.0.1:8790`. Put it behind a reverse proxy or a Cloudflare Tunnel for access from elsewhere.

## Settings

Put this machine's settings in `~/.config/yatta/env`. The variables are listed in the [README](../README.md#configuration). For example:

```bash
YATTA_DATA=/srv/yatta/data
YATTA_HOSTS=avatar.example.com
YATTA_TOOLS=/srv/yatta/tools
LATENTSYNC_PYTHON=/srv/yatta/tools/envs/latentsync/bin/python
FACE_PYTHON=/srv/yatta/tools/envs/face/bin/python
```

Create the owner key, and a guest key if reviewers need access:

```bash
cd backend
.venv/bin/python -m yatta.auth           # owner key; signs every browser out
.venv/bin/python -m yatta.auth --guest   # guest key; see "Guest access" in the README
```

## Service

```bash
cp deploy/yatta.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now yatta
journalctl --user -u yatta -f            # logs
```

The unit expects the repository at `~/git/yatta`; edit `WorkingDirectory` and `ExecStart` if it lives elsewhere.

## Cloudflare Tunnel

Add an ingress rule for the canonical host (the first in `YATTA_HOSTS`) and route its DNS to the tunnel:

```yaml
  - hostname: avatar.example.com
    service: http://localhost:8790
```

```bash
cloudflared tunnel route dns <tunnel-id> avatar.example.com
```

Other hosts in `YATTA_HOSTS` can route to the same port; Yatta redirects them to the canonical host. Uploads arrive in chunks of at most 64 MB, under Cloudflare's 100 MB request limit.

## Updating

```bash
git pull
(cd backend && uv sync)
(cd web && npm ci && npm run build)
systemctl --user restart yatta
```

Restart when no render is running. A restart puts the running job back in the queue, and a job interrupted twice is marked failed.

## Licences

Check each engine's licence for your use before you install it (see the README). MiniMax H3's community licence requires MiniMax's authorization for use in the United States.
