# voice-input

A local speech-to-text (dictation) service over HTTP. It **cuts speech into short segments at pauses and transcribes each segment as soon as it ends**, so text shows up while you are still talking — only a bit slower than true streaming, and far simpler to deploy (no streaming model, no long-lived socket).

- Two models, same server, same API — switch by one environment variable:
  - **Fun-ASR-Nano-2512** (default, recommended): more accurate, supports hotwords, needs a bit more VRAM.
  - **SenseVoiceSmall**: when VRAM is tight; faster, no hotword support.
- Model weights are **not** in this repo — download commands are below (both on ModelScope).
- Optional whole-utterance polish: plug in any OpenAI-compatible chat endpoint to drop filler words and fix punctuation/sentence breaks (it must not change words). Leave it unset to disable.

## Install

```bash
git clone <this repo> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt
```

**Download a model** (pick one, into `~/voice-input/models/asr/<name>`):

```bash
# Recommended: Fun-ASR-Nano-2512 (~2.0 GB)
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 \
  --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512

# Low-VRAM: SenseVoiceSmall (~890 MB)
modelscope download --model iic/SenseVoiceSmall \
  --local_dir ~/voice-input/models/asr/SenseVoiceSmall
```

## Run

```bash
cd ~/voice-input/server
python3 asr_server.py                        # ASR_MODEL=nano by default, port 8902
ASR_MODEL=sensevoice python3 asr_server.py   # switch model
```

Autostart: copy `deploy/voice-input.service` to `~/.config/systemd/user/`, adjust `WorkingDirectory`, then
`systemctl --user enable --now voice-input`.

## API

| Endpoint | Description |
|---|---|
| `GET /health` | Liveness + which model is loaded |
| `POST /asr` | body `{"audio_b64": "<base64 of 16kHz/16-bit/mono wav>"}` → `{"text", "dur", "took"}` |
| `POST /asr/pcm` | body = float32le raw samples (16 kHz mono) → same as `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | push-as-you-talk: body is float32le chunks; drafts while talking, final on `final=1` |

Streaming protocol:

- One dictation session = one `sid` (your own uuid); `ep` = session start timestamp (seconds); `off` = number of samples pushed before this chunk.
- Push chunks without `final` → response `{"text": ..., "final": false}` is the **whole draft so far** (replace, not append).
- Push the last chunk with `final=1` → `{"text": ..., "final": true}` is the final text.
- Optional per-request switches: `polish=0|1`, `struct=0|1`, `hotwords=0|1`.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` or `sensevoice` |
| `ASR_HOME` | `~/voice-input` | Data root |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<model dir>` | Model directory |
| `ASR_PORT` | `8902` | Listening port |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | Hotword list (nano only) |
| `ASR_LLM_URL` | empty | OpenAI-compatible chat/completions URL for polish (empty = off) |
| `ASR_LLM_MODEL` | empty | Model name for polish |
| `ASR_LLM_TOKEN` | empty | Optional bearer token for polish |
| `ASR_LLM_TIMEOUT` | `8` | Polish timeout (seconds) |

## Hotwords

`server/hotwords.txt`, one word per line. Works with `nano` only (SenseVoice has no hotword support). Put your names, jargon, product names there. The file is hot-reloaded — no restart needed.

## Polish (optional)

Enabled when `ASR_LLM_URL` is set: the final text is sent to a model to drop fillers, add punctuation,
and stitch sentences split by pauses — **using only words from the transcript**, no rewrites, no additions.
Results that fail validation (drift, too short, lost numbers) are discarded and the raw transcript is used.

## Layout

```
server/asr_server.py        the service
server/hotwords.txt         hotword seed list
deploy/voice-input.service  systemd template
requirements.txt
```

Model licenses: see the upstream repos (`FunAudioLLM/Fun-ASR-Nano`, `iic/SenseVoiceSmall`).

---

Author: MarkMa84 (China) · https://github.com/MarkMa84
