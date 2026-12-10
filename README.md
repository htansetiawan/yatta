# Yatta やった

[![ci](https://github.com/htansetiawan/yatta/actions/workflows/ci.yml/badge.svg)](https://github.com/htansetiawan/yatta/actions/workflows/ci.yml)

**Your face. Your voice. Any words.**

Yatta is a personal avatar studio that runs on one GPU you own. You record a short video of yourself, clone your voice from a few seconds of speech, type a script, and Yatta renders a video of you saying it. Your footage, your voice and the models stay on your machine.

*Yatta* (やった) is Japanese for "I did it!".

[Trailer (2 min)](https://youtu.be/dzVj8jo94no) · [Website](https://htansetiawan.github.io/yatta/) · [Architecture](docs/architecture.md)

## What it does

- **Quick avatars.** Upload 15–60 s of a face talking to the camera. In about a minute it is cropped to a 1024 × 1024 px clip and ready to use. No training.
- **Your voice.** Clone a voice from 10–15 s of speech with [F5-TTS](https://github.com/SWivid/F5-TTS), or use a free local stock voice ([Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Meta MMS). You can also upload or record the audio yourself.
- **Four video engines**, each a plug-in under `backend/yatta/engines/`. The studio offers whichever are installed (see [Engines](#engines)).
- **Sharing.** Any video can get a public `/watch/<slug>` page with link previews.
- **Guest access.** A second key gives reviewers a curated, read-mostly view (see [Guest access](#guest-access)).
- **Rating study.** Private per-rater links (`/rate/<token>`) run blind A/B comparisons of real and generated clips.

## Results

Yatta is Henry Tan's final project for CS 2823R (Harvard, Fall 2026). The question: can open-source models give you an avatar you fully own, on one workstation GPU? We tested eight open models on four consenting people and 30 scripts, and ran a blind A/B study (6 raters, 204 judgments).

- **Zero-shot mouth editing worked best.** Raters judged LatentSync 1.6 real 69% of the time, against 29% for a GaussianTalker 3D head trained on the person and 3% for LongCat-Video-Avatar. They preferred it to the 3D head in 24 of 26 direct pairs.
- **It keeps the face.** ArcFace similarity to the person stays at 0.94 over a full minute. The one-photo generators score lower: MiniMax H3 0.88, and LongCat 0.76 and falling.
- **It costs 12–30 GPU-seconds per second of video** on a 48 GB GPU, with no per-person training.
- **Fine-tuning on the person did not help.** Per-person fine-tunes were worse in every new place we tested. One fine-tune on all 37.5 minutes of footage was worse in 31 of 36 held-out tests and better in none.
- **Older open models trailed.** Wav2Lip, MuseTalk, SadTalker and EchoMimic all scored below LatentSync on lip sync and on identity.

These are best-case numbers. The rated clips were 360 × 360 px, and in pairs against real footage the model was driven by that recording's own audio. On a new script in a cloned voice, shown full screen, the edited mouth often looks soft and shadowed, and people who look closely can tell. In live demos, viewers who did not know the person often preferred MiniMax H3, which has the best lip sync (79% in the study) but changes the face.

## Try it

- **Hosted studio:** [yatta.enrica.ai](https://yatta.enrica.ai/) runs on the author's GPU. Course staff can find a guest key in the project report; anyone else can ask the author. Open `https://yatta.enrica.ai/?key=<key>` once to sign in. Only use your own face and voice, or those of someone who agreed.
- **Your own machine:** follow the [quickstart](#quickstart).

## Quickstart

You need Linux with an NVIDIA GPU (24 GB or more for LatentSync; developed on a 48 GB RTX PRO 5000), `ffmpeg`, [uv](https://docs.astral.sh/uv/) and Node 22.

The minimal setup has the Realistic engine (LatentSync 1.6), Kokoro voices and Quick avatars. Engine installs go under `$YATTA_TOOLS` (default `~/.local/share/yatta/tools`).

**1. Yatta**

```bash
git clone https://github.com/htansetiawan/yatta && cd yatta
(cd backend && uv sync --extra dev)
(cd web && npm ci && npm run build)
```

**2. Tools for the minimal setup**

```bash
TOOLS=~/.local/share/yatta/tools
mkdir -p $TOOLS/src $TOOLS/envs

# LatentSync 1.6: follow its README (setup_env.sh creates the environment and downloads
# the checkpoints into checkpoints/). Yatta was tested at commit a229c39.
git clone https://github.com/bytedance/LatentSync $TOOLS/src/LatentSync

# Kokoro stock voices
uv venv $TOOLS/envs/kokoro --python 3.11
uv pip install --python $TOOLS/envs/kokoro/bin/python kokoro soundfile "misaki[en]"
uv pip install --python $TOOLS/envs/kokoro/bin/python \
  https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl

# Face detection for Quick avatars
uv venv $TOOLS/envs/face --python 3.11
uv pip install --python $TOOLS/envs/face/bin/python face-alignment opencv-python-headless numpy
```

Then tell Yatta where LatentSync's environment is, in `~/.config/yatta/env`:

```bash
LATENTSYNC_PYTHON=/path/to/the/latentsync/env/bin/python   # the environment setup_env.sh created
FACE_PYTHON=~/.local/share/yatta/tools/envs/face/bin/python
```

**3. Run**

```bash
cd backend
uv run python -m yatta.auth             # prints an access key and a sign-in link
uv run python -m yatta.app --port 8790  # then open http://localhost:8790/?key=<key>
```

The sidebar shows whether the GPU is free. On the Create page, engines that aren't installed are hidden.

## Engines

| Engine | Model | You provide | Install | GPU-s per s of video | Licence |
|---|---|---|---|---|---|
| Realistic | [LatentSync 1.6](https://github.com/bytedance/LatentSync) | a 15–60 s clip | `LATENTSYNC_ROOT`, `LATENTSYNC_PYTHON` | 12–30 | Apache-2.0 |
| Lifelike | [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) | one frame of the clip | ComfyUI with the H3 nodes and weights (`COMFYUI_ROOT`, `COMFYUI_PYTHON`) | 32–95 | MiniMax H3 Community License; US use needs MiniMax's authorization |
| Expressive | [LongCat-Video-Avatar 1.5](https://github.com/meituan-longcat/LongCat-Video) | one frame of the clip | `LONGCAT_ROOT` (with `weights/`), `LONGCAT_PYTHON`, and the GaussianTalker checkout's `scripts/run_longcat.py` | 47–77 | MIT |
| Fast | [GaussianTalker](https://github.com/cvlab-kaist/GaussianTalker) | 3–6 min of video, then ~4 h of training | a GaussianTalker checkout with its preprocessing environments (`GAUSSIAN_TALKER_ROOT` and the `*_PYTHON` settings) | 2–4 | Research only |

The Lifelike, Expressive and Fast engines depend on helper scripts from the author's research repository, which also holds participants' footage and is private. Their engine modules document what they call. To add an engine, see [docs/architecture.md](docs/architecture.md#adding-an-engine).

Voices: Kokoro (`KOKORO_PYTHON`), Meta MMS (`MMS_PYTHON`, English and Indonesian), cloned voices through [narrate](https://github.com/htansetiawan/narrate) (`NARRATE_BIN`), and ElevenLabs stock voices if `ELEVENLABS_API_KEY` is set (a paid cloud service: the script text leaves the machine).

## Configuration

Settings come from the environment, then from `$YATTA_ENV_FILE` (default `~/.config/yatta/env`, `KEY=VALUE` lines). Keep that file outside the repository. Every setting is in [`backend/yatta/config.py`](backend/yatta/config.py).

| Variable | Default | Meaning |
|---|---|---|
| `YATTA_DATA` | `~/.local/share/yatta` | Uploads, renders, voices, avatars and caches |
| `YATTA_AUTH_FILE` | `~/.config/yatta/auth.json` | Access key hashes and the session secret |
| `YATTA_HOSTS` | none | Public host names, comma-separated. The first is canonical and the others redirect to it. With none, only `localhost` is served. |
| `YATTA_TOOLS` | `~/.local/share/yatta/tools` | Default home of engine installs: `src/<project>` and `envs/<name>/bin/python` |
| `LATENTSYNC_ROOT`, `LATENTSYNC_PYTHON` | `$YATTA_TOOLS/src/LatentSync`, `…/envs/latentsync/bin/python` | Realistic engine |
| `FACE_PYTHON` | `GAUSSIAN_TALKER_PYTHON` | Python with `face-alignment` and OpenCV, for Quick avatar crops |
| `KOKORO_PYTHON`, `MMS_PYTHON` | `$YATTA_TOOLS/envs/kokoro`, `…/envs/tts` | Stock voices |
| `NARRATE_BIN` | `$YATTA_TOOLS/src/narrate/narrate` | Voice cloning (F5-TTS) |
| `ELEVENLABS_API_KEY` | none | Optional ElevenLabs voices |
| `COMFYUI_ROOT`, `COMFYUI_PYTHON`, `YATTA_COMFYUI_PORT` | `$YATTA_TOOLS/src/ComfyUI`, `…/envs/comfyui`, `8188` | Lifelike engine (MiniMax H3) |
| `LONGCAT_ROOT`, `LONGCAT_PYTHON` | `$YATTA_TOOLS/src/LongCat-Video`, `…/envs/longcat` | Expressive engine |
| `GAUSSIAN_TALKER_ROOT`, `GAUSSIAN_TALKER_PYTHON` | `$YATTA_TOOLS/src/GaussianTalker`, `…/envs/gaussiantalker` | Fast engine and training |
| `DEEPSPEECH_PYTHON`, `SPEECHFEAT_PYTHON` | `$YATTA_TOOLS/envs/deepspeech`, `…/envs/speechfeat` | Speech features for the Fast and Lifelike engines |
| `YATTA_TRAINING_CONFIGS` | `backend/yatta/training/configs` | GaussianTalker training configs |
| `YATTA_STUDY_MANIFEST` | `$YATTA_DATA/study/manifest.json` | Clip list for the rating study |
| `YATTA_WEB_DIST` | `web/dist` | The built web app |
| `YATTA_GPU_POLL` | `1800` | Seconds between GPU checks while another project uses it |
| `YATTA_MIN_FREE_GB` | `15` | Free disk space a video upload must leave |
| `YATTA_WORKER` | `1` | `0` serves the API without processing renders |

Avatars trained outside Yatta can be listed in `$YATTA_DATA/registry.json` ([example](docs/registry.example.json)).

## Guest access

The owner key sees and changes everything. A guest key lets reviewers try the studio without seeing anyone else's footage:

```bash
uv run python -m yatta.auth --guest     # prints a guest key; owner sessions stay signed in
uv run python -m yatta.auth --no-guest  # removes it and signs every guest out
```

Guests see only what `$YATTA_DATA/showcase.json` lists ([example](docs/showcase.example.json)): avatars in your order and with your names, cloned voices, and example videos. They also see what guests made themselves. They can render only with the engines and voice sources you allow, up to a shorter script limit (500 characters by default), and they can't train 3D avatars. Your jobs run before guests' jobs. The file is re-read when it changes, so no restart is needed.

## Rating study

```bash
cd backend
uv run python -m yatta.study new "Rater A"                    # prints https://<host>/rate/<token>
uv run python -m yatta.study new "Rater B" --study finetune   # studies are listed in yatta/study.py
uv run python -m yatta.study list                             # links and progress
```

Each link is for one person. Trials come in a fixed random order per rater, left and right are shuffled, and model names are never sent to the page. The manifest and clips (`YATTA_STUDY_MANIFEST`) and the answers (`$YATTA_DATA/study`) stay outside the repository.

## API

The web app does everything through the versioned JSON API under `/api/v1`, documented at `/api/docs` (OpenAPI at `/api/v1/openapi.json`).

- `POST /api/v1/session {"key": …}`, or opening `/?key=…`, sets an HttpOnly session cookie for 30 days.
- State-changing requests must send the header `X-Yatta: 1`.

```bash
curl -s -c jar -H 'X-Yatta: 1' -H 'Content-Type: application/json' \
  -d '{"key":"<key>"}' http://localhost:8790/api/v1/session
curl -s -b jar -H 'X-Yatta: 1' -H 'Content-Type: application/json' \
  -d '{"avatar":"<avatar id>","engine":"latentsync","text":"Hello!","voice":{"provider":"kokoro","id":"af_heart"}}' \
  http://localhost:8790/api/v1/renders
```

## Development

```bash
scripts/dev.sh      # API on :8790 (no render worker) and Vite with hot reload on :5173

# Backend: unit and API tests need no GPU or models
(cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest -q)

# Web
(cd web && npm run typecheck && npm run lint && npm run format:check && npm test)
(cd web && npm run gen:api)   # regenerate src/api/schema.d.ts after changing the API
```

Python follows the [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) (enforced by ruff) and TypeScript the [Google TypeScript Style Guide](https://google.github.io/styleguide/tsguide.html) (Prettier and ESLint). CI runs all of the above on every pull request.

```
backend/yatta/
  app.py        FastAPI app: host and session guard, media, share pages, the web app
  api.py        /api/v1 routes: session, status, avatars, voices, uploads, renders, trainings
  schemas.py    request and response models, the source of the OpenAPI document
  auth.py       owner and guest keys, signed session cookies
  showcase.py   what guests see
  services.py   render queue (one GPU worker), training, cloned voices, Quick avatars, uploads
  steps.py      speech synthesis, audio levels, encoding
  gpu.py        the GPU gate: wait while other projects use the GPU
  engines/      one module per video model, and the registry
  study.py      the rating study (page: templates/rate.html)
  training/     GaussianTalker training as a systemd unit
web/            React + TypeScript + Vite; types generated from the OpenAPI document
site/           landing page, published to GitHub Pages
deploy/         systemd unit and Cloudflare Tunnel notes
```

## Deploy

`deploy/yatta.service` runs the server as a systemd user service on `127.0.0.1:8790`, and a Cloudflare Tunnel publishes it. See [deploy/README.md](deploy/README.md).

## Licence and consent

Yatta's own code is under the [MIT License](LICENSE). The engines it drives have their own licences: GaussianTalker is research-only, F5-TTS weights and MMS voices are CC-BY-NC 4.0, the Basel Face Model is non-commercial, Kokoro-82M and LatentSync are Apache-2.0, LongCat-Video-Avatar is MIT, and MiniMax H3 has its own community licence. So the full stack is for personal and research use.

Only make avatars or voice clones of yourself or of people who agreed. Yatta asks for that confirmation each time.
