# Yatta やった

**Your face. Your voice. Any words.**

Yatta (やった, Japanese for *"Yay!"* or *"I did it!"*) is a personal avatar studio. You write a script and pick a face and a voice; Yatta renders a talking video you can download or share with a link. Everything runs on one GPU you own: your face and voice never leave the machine.

## Final project

Yatta is Henry Tan's final project for CS 2823R (Harvard, Fall 2026): can open-source models give you a personal avatar you fully own, on one workstation GPU? **Trailer:** [youtu.be/dzVj8jo94no](https://youtu.be/dzVj8jo94no).

What we found, on four consenting people, 30 scripts and a blind A/B study (6 raters, 204 judgments):

- **Zero-shot mouth editing works today.** People judged LatentSync 1.6 real 69% of the time, against 29% for a 3D GaussianTalker head trained on the person and 3% for LongCat-Video-Avatar. They preferred it over the 3D head in 24 of 26 direct pairs.
- **It keeps your face.** ArcFace similarity to the real person stays at 0.94 for a whole minute, with no drift; the one-photo models score lower (MiniMax H3 0.88, LongCat 0.76 and falling).
- **It costs 12–18 GPU-seconds per second of video** on one 48 GB GPU: about 12–18 minutes for a one-minute video, with no training.
- **Fine-tuning on the person did not help.** Per-person fine-tunes were worse in every new place we tested, and one fine-tune on all 37.5 minutes of footage was worse in 31 of 36 held-out tests and better in none. Raters could not tell fine-tuned from stock.
- **Older open models were worse.** Wav2Lip, MuseTalk, SadTalker and EchoMimic all scored below LatentSync on lip sync and on keeping the face, over the same 30 scripts.

Caveat: the rated clips were shown at 360 × 360 px per side, and the real-vs-LatentSync pairs used the real recording's own audio, so 69% is a best case on a small screen. Singing and non-English speech remain open.

- **Engines.** Each video model is a plug-in (`backend/yatta/engines/`), and the studio offers whichever are installed:
  - **Realistic:** [LatentSync 1.6](https://github.com/bytedance/LatentSync) keeps real footage of you and regenerates only the mouth to match the speech. It needs no training: a 15–60 s clip is enough.
  - **Lifelike:** [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) generates the video from one photo and keeps the person's look. It runs locally through ComfyUI; its licence needs MiniMax's authorization in the US, which this deployment has for Harvard research (a private studio for a final project).
  - **Expressive** (experimental): [LongCat-Video-Avatar 1.5](https://github.com/meituan-longcat/LongCat-Video) generates the whole video from one photo, so the head and face move freely.
  - **Fast:** a [GaussianTalker](https://github.com/cvlab-kaist/GaussianTalker) avatar trained on 3–6 minutes of video. It renders in about 20 s and supports custom backgrounds.
- **Voices:**
  - [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) stock voices (free and local; English). This is the default.
  - [ElevenLabs](https://elevenlabs.io) stock voices (optional; a cloud service with paid credits, so the script text leaves the machine).
  - Meta MMS (free and local; English and Indonesian).
  - Your own voice, cloned from 10–15 s of speech with [F5-TTS](https://github.com/SWivid/F5-TTS) through [narrate](https://github.com/htansetiawan/narrate).
  - An uploaded or recorded audio file.
- **Sharing:** every video can get a public `/watch/<slug>` page with iMessage, WhatsApp and Open Graph previews.
- **Quick avatars:** upload a short video of a face (15–60 s, facing the camera) and it is ready to use in a few minutes, cropped to 1024 × 1024 px.
- **Rating study:** private per-rater links (`/rate/<token>`) for blind A/B comparisons of real and generated clips.

## Try it

- **Watch:** the [trailer](https://youtu.be/dzVj8jo94no) and the website, **[htansetiawan.github.io/yatta](https://htansetiawan.github.io/yatta/)**.
- **Use the hosted studio:** [yatta.enrica.ai](https://yatta.enrica.ai/) is a private beta for course staff and invited testers, running on the author's GPU. Ask the author for the access key, then open `https://yatta.enrica.ai/?key=<key>` once to sign in. Only upload a face or voice that is yours or whose owner agreed.
- **Run your own:** see [Run locally](#run-locally).

This repository is the product system: the API, the render and training services, and the web app. It contains **no data, no media, no model weights and no keys**; those live on the host, outside the repository.

## Architecture

```
web/ (React + TypeScript + Vite)          typed client generated from the OpenAPI schema
   │  /api/v1  (JSON, access-key session)
backend/yatta/
   app.py       FastAPI app: host and session guard, media, share pages, serves web/dist
   api.py       /api/v1 routers: session, status, avatars, voices, uploads, renders, trainings
   schemas.py   request/response models → OpenAPI (/api/v1/openapi.json, docs at /api/docs)
   services.py  render queue (one GPU worker), training manager, voice clones, Quick avatars
   steps.py     speech (Kokoro, ElevenLabs, MMS, cloned voices), audio levels, final MP4
   gpu.py       GPU gate: never compete with other projects' jobs
   engines/     one module per video model (latentsync, minimax_h3, longcat, gaussiantalker) + the registry
   study.py     rating study: private per-rater links, blind A/B trials, answers (page: templates/rate.html)
   core.py      pure helpers (pose looping, speech splitting, log parsing, registry)
   training/    train_avatar.sh + configs: GaussianTalker training as a systemd unit
site/           landing page, deployed to GitHub Pages by .github/workflows/pages.yml
```

Read [docs/architecture.md](docs/architecture.md) for the request lifecycle, the GPU policy and how to add an engine.

## Run locally

Requirements:
- Linux with an NVIDIA GPU (developed on an RTX PRO 5000 Blackwell, 48 GB);
- `ffmpeg`, [uv](https://docs.astral.sh/uv/) and Node 22;
- the engine environments: a GaussianTalker checkout with its environments and scripts (`GAUSSIAN_TALKER_ROOT`), LatentSync with its checkpoints (`LATENTSYNC_ROOT`, `LATENTSYNC_PYTHON`), and optionally narrate (`NARRATE_BIN`), LongCat and ComfyUI for MiniMax H3. The research repository that prepares these, with the study code and data, is private because it contains participants' footage.

```bash
cd backend && uv venv --python 3.11 && uv pip install -e ".[dev]" && cd ..
cd web && npm ci && npm run build && cd ..
cd backend && .venv/bin/python -m yatta.auth          # prints an access key and sign-in link
.venv/bin/python -m yatta.app --port 8790            # http://localhost:8790
```

For development with hot reload, `scripts/dev.sh` runs the API (without the render worker) and Vite on :5173.

## Configuration

Settings come from the environment or from `~/.config/yatta/env` (`KEY=VALUE`, outside the repository). See [`backend/yatta/config.py`](backend/yatta/config.py).

| Variable | Default | Meaning |
|---|---|---|
| `YATTA_DATA` | `~/.local/share/yatta` | Uploads, renders, voices, avatars, caches |
| `YATTA_AUTH_FILE` | `~/.config/yatta/auth.json` | Hash of the access key and the session secret |
| `YATTA_HOSTS` | `yatta.enrica.ai,avatar.enrica.ai` | Allowed hosts; the first is canonical, the others redirect to it |
| `GAUSSIAN_TALKER_ROOT` | `~/git/gaussian-talker` | GaussianTalker environments and scripts |
| `LATENTSYNC_ROOT`, `LATENTSYNC_PYTHON` | under `GAUSSIAN_TALKER_ROOT/.local` | LatentSync checkout and interpreter |
| `LONGCAT_ROOT`, `LONGCAT_PYTHON` | under `GAUSSIAN_TALKER_ROOT/.local` | LongCat-Video checkout (with `weights/`) and interpreter |
| `COMFYUI_ROOT`, `COMFYUI_PYTHON`, `YATTA_COMFYUI_PORT` | under `GAUSSIAN_TALKER_ROOT/.local`, `8188` | ComfyUI for MiniMax H3 (weights linked into its `models/`) |
| `NARRATE_BIN` | `~/git/narrate/narrate` | Voice cloning |
| `YATTA_GPU_POLL` | `1800` | Seconds between GPU checks while another project is using it |
| `YATTA_WORKER` | `1` | `0` serves the API without processing renders |

Research avatars trained outside Yatta can be listed in `$YATTA_DATA/registry.json` ([example](docs/registry.example.json)).

## Rating study

```bash
cd backend
.venv/bin/python -m yatta.study new "Rater A"                  # prints https://<host>/rate/<token>
.venv/bin/python -m yatta.study new "Rater B" --study finetune # main | finetune | backyard (see yatta/study.py)
.venv/bin/python -m yatta.study list                           # links and progress
```

Each link is for one person: the trials come in a fixed random order, left and right are shuffled, and model names are never sent to the page. The trial manifest and clips (`YATTA_STUDY_MANIFEST`) and the answers (`$YATTA_DATA/study`) stay outside this repository.

## API

Everything the web app does goes through the versioned JSON API under `/api/v1`, documented at `/api/docs`. The OpenAPI document is at `/api/v1/openapi.json`, and `npm run gen:api` regenerates the TypeScript types from it.

Access is one shared key:
- `POST /api/v1/session {key}` sets an HttpOnly session cookie for 30 days.
- Opening `/?key=…` does the same.
- State-changing requests must send `X-Yatta: 1`.

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q                       # unit and API tests
YATTA_KEY=… uv run --no-project --with playwright python scripts/e2e.py   # browser smoke test
```

## Deploy

`deploy/yatta.service` runs the server as a systemd user service on `127.0.0.1:8790`, and a Cloudflare Tunnel publishes it; see [deploy/README.md](deploy/README.md).

## Licences and consent

Yatta's own code is © Henry Tan. The engines it drives have their own licences:

| Engine | Licence |
|---|---|
| GaussianTalker | Research-only |
| Basel Face Model | Non-commercial |
| F5-TTS weights | CC-BY-NC 4.0 |
| MMS voices | CC-BY-NC 4.0 |
| Kokoro-82M | Apache-2.0 |
| LatentSync | Apache-2.0 |
| LongCat-Video-Avatar | MIT |
| MiniMax H3 | MiniMax H3 Community License (US use by authorization) |

So the current stack is for personal and research use. Only create avatars or voice clones of people who agreed; Yatta asks for confirmation every time.
