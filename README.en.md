# 拾言语音输入法

**SmartVoice Input** · a local speech-to-text server: text appears while you talk, your data stays on your machine,
Chinese is accurate, and your jargon can be taught.

No streaming model needed for a streaming feel — speech is cut into short segments at pauses,
each is transcribed the moment it ends and filled in; the final text carries punctuation.
Optionally attach any OpenAI-compatible endpoint to polish: drop fillers, add punctuation, stitch
sentences, using only words from the transcript; if it drifts, the polish is discarded.
When polish finds a sentence that reads wrong, it sends **that audio segment** back to the ASR to be
heard again and polishes once more — errors are fixed by re-hearing, not guessing.

> 中文版：[README.md](README.md) ｜ Steps for an AI agent to reproduce: [AGENT.md](AGENT.md)

## Who it is for

- **Save money**: tired of paying a cloud speech service by the minute — runs here, for free
- **Privacy**: anything you say must not leave your machine
- **Tired of dumb input**: unhappy with mainstream voice input — it does not know your jargon or how you talk

## Features

- **Two models, one switch**: `nano` (Fun-ASR-Nano, default; accurate, supports hotwords) / `sensevoice` (SenseVoiceSmall; fast, low VRAM)
- **Pause segmentation + backfill**: words appear as each short phrase ends; no dedicated streaming model
- **Hotwords**: `hotwords.txt`, one word per line, hot-reloaded (nano)
- **Optional polish**: bring your own LLM endpoint; leave it out and you get the raw transcript
- **Suspicion → re-listen**: polish flags a doubtful sentence → that audio is heard again → polished once more (optional)
- **No hallucination in silence**: pure-noise segments never reach the model
- **Multilingual**: Chinese / English / Japanese / Korean / Cantonese
- **Plain Python service**: download model weights yourself; no account, no quota, no network calls

## Requirements
What we run today, on one small box:
| Item | Our setup |
|---|---|
| Host | x86_64 mini PC, Ubuntu 24.04 |
| CPU / RAM | 8 cores / 32GB |
| GPU | NVIDIA RTX 2060 SUPER, 8GB VRAM |
| VRAM | ~3.6GB for nano (both models loaded); sensevoice uses less |
| Disk | nano model 2.0GB; sensevoice model 0.9GB |
| Python | 3.12 |
In short: one 8GB consumer GPU is enough, and it still runs other things at the same time.

## Which model to pick
| | nano (Fun-ASR-Nano, default) | sensevoice (SenseVoiceSmall) |
|---|---|---|
| Strengths | smarter, more flexible; accurate Chinese; hotwords you can teach | steady and fast; light on resources; fine for short phrases |
| Costs | can be *too* flexible (rewrites a word on its own); needs more VRAM and compute (~3.6GB) | more rigid; no hotwords; proper nouns come out wrong more often |
| Model size | 2.0GB | 0.9GB |
| Pick it when | Chinese is your main language | VRAM/compute is tight, or you just want speed — still usable |
If you mostly speak English, consider mainstream English models such as Whisper large / turbo (outside this repo).

## Quick start

```bash
git clone <this repo> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt

# download a model (pick one; nano is the default recommendation)
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512
# modelscope download --model iic/SenseVoiceSmall --local_dir ~/voice-input/models/asr/SenseVoiceSmall

cd server && python3 asr_server.py   # default port 8902
curl -s http://127.0.0.1:8902/health
```

## API

| Endpoint | Description |
|---|---|
| `GET /health` | liveness + which model is loaded |
| `POST /asr` | `{"audio_b64": "<base64 of 16kHz/16-bit/mono wav>"}` → `{"text","dur","took"}` |
| `POST /asr/pcm` | body = float32le samples (16 kHz mono) → same as `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | push while talking; drafts, and a final on `final=1` |

Streaming: one `sid` per dictation, `ep` = start timestamp (s), `off` = samples pushed so far.
A chunk returns `{"text","final":false}` (whole draft so far — replace, not append); the last one with
`final=1` returns the final text. Per-request switches: `polish=0|1`, `struct=0|1`, `hotwords=0|1`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` or `sensevoice` |
| `ASR_HOME` | `~/voice-input` | data root |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<dir>` | model directory |
| `ASR_PORT` | `8902` | listening port |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | hotword list (nano only) |
| `ASR_LLM_URL` | empty | polish endpoint (OpenAI-compatible chat/completions); unset = off |
| `ASR_LLM_MODEL` | empty | polish model name |
| `ASR_LLM_TOKEN` | empty | optional token |
| `ASR_LLM_TIMEOUT` | `8` | polish timeout (s) |

Autostart: `deploy/voice-input.service` (systemd template; adjust paths).

## Layout

```
README.md / README.en.md     docs (Chinese / English)
AGENT.md                     step-by-step reproduction for an AI agent
server/asr_server.py         the service
server/hotwords.txt          hotword seed list
deploy/voice-input.service   systemd template
requirements.txt
```

## Limits

- Hotwords work with nano only.
- Suspicion → re-listen rescues one short segment at a time and only re-hears audio; it is not semantic correction.
- Polish needs your own LLM endpoint; without it you get the raw transcript.
- Roadmap: smaller model tiers, WebSocket API, more languages, a one-click Windows bundle.

---

Model licenses: see the upstream repos (`FunAudioLLM/Fun-ASR-Nano`, `iic/SenseVoiceSmall`).

Author: MarkMa84 (China) · https://github.com/MarkMa84

License: Apache-2.0 (see [LICENSE](LICENSE))
