# voice-input — a local speech-to-text server

> 中文版: [README.md](README.md) ｜ Steps for an AI agent to reproduce: [AGENT.md](AGENT.md)

**A speech-to-text service you can run on your own machine: text appears while you talk, Chinese is accurate,
your jargon can be taught, and nothing leaves your box.**

A dictation backend for AI agents, input methods and self-hosted toolchains — one process, one port,
a few HTTP endpoints, plug it in and it listens.

---

## The problem it solves

- **Cloud dictation**: audio is uploaded, billed per minute, proper nouns and domain terms get misheard, and it dies without a network.
- **Rolling your own open models**: you have to wire VAD, segmentation, punctuation, hotwords, correction, polish —
  a lot of glue, and it is fiddly to tune.
- **voice-input**: does all of that and ships it as one service. Start it, and you have a port.

## Who it is for · Use cases

| Scenario | How |
|---|---|
| System-wide dictation (voice typing) | client streams raw PCM, gets drafts and a final, pastes into the cursor |
| Giving an AI agent ears | `POST /asr` with a wav → text → use as prompt |
| Meetings / interviews / long recordings | streaming endpoint for live text, or send whole files to `/asr` |
| Privacy-sensitive / intranet / offline | inference is local: no network, no billing, no third party |
| Machines with little VRAM | switch to `SenseVoiceSmall` (fast, low memory) |

## Highlights

1. **Pause-segment + backfill — streaming feel without a streaming model.** Speech is cut into short segments
   at pauses; each segment is transcribed the moment it ends and filled in right away. You see your words as you talk,
   only a bit slower than true streaming — and deployment is far simpler (no streaming model, no long-lived socket).
2. **Two models, one switch.** Default **Fun-ASR-Nano** (accurate, supports hotwords); tight on VRAM, use
   **SenseVoiceSmall**. Same service, same API — change one environment variable, no code change.
3. **Hotwords you can teach.** One word per line in a text file; edit and it takes effect without a restart (Nano).
   Names, jargon, product names — recognised right away.
4. **Polish tidies, never rewrites.** Optional OpenAI-compatible endpoint drops filler words, adds punctuation
   and stitches sentences broken by pauses — **using only words from the transcript**. If it drifts, shrinks or loses
   a number, the polish is discarded and the raw transcript is used.
5. **Suspicion → re-listen (a self-repair loop).** When the polish step finds a sentence that reads wrong or does not
   hang together, it flags it as suspect: the service sends **that audio segment** (with a bit of context on both
   sides) back to the ASR to be heard again, then polishes once more. The words are changed by re-recognition, not by
   the model guessing.
6. **No hallucination in silence.** A peak-energy gate keeps pure-noise segments away from the model, so it cannot invent
   words in quiet.
7. **Local, free, no cloud.** Plain Python plus public models; weights are downloaded by you (not in the repo);
   no account, no quota, data stays on the machine.
8. **Minimal API.** `POST /asr` (one wav) and `POST /asr/stream` (push chunks) are all you need; replies are plain JSON.
9. **Chinese + English**, and the models also cover Japanese, Korean and Cantonese (SenseVoice: five languages;
   Nano: zh/en/ja plus dialects and accents).

## 30-second start

```bash
git clone <this repo> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt

# download a model (pick one; Nano is recommended)
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512
# modelscope download --model iic/SenseVoiceSmall --local_dir ~/voice-input/models/asr/SenseVoiceSmall

cd server && python3 asr_server.py     # default port 8902
```

```bash
curl -s http://127.0.0.1:8902/health
# {"ok": true, "model": "nano", "dir": ".../Fun-ASR-Nano-2512"}
```

Then POST a 16 kHz mono wav to the endpoint below and read the text.
For a step-by-step reproduction for a human or an agent: [AGENT.md](AGENT.md).

## API

| Endpoint | Description |
|---|---|
| `GET /health` | liveness + which model is loaded |
| `POST /asr` | body `{"audio_b64": "<base64 of 16kHz/16-bit/mono wav>"}` → `{"text", "dur", "took"}` |
| `POST /asr/pcm` | body = float32le raw samples (16 kHz mono) → same as `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | push-as-you-talk: body is float32le chunks; drafts while talking, final on `final=1` |

**Streaming protocol** (what a client should do):

- One dictation session = one `sid` (your own uuid); `ep` = session start timestamp (seconds);
  `off` = samples pushed before this chunk.
- Push a chunk (no `final`) → `{"text": ..., "final": false}` is the **whole draft so far** (replace, not append).
- Push the last chunk with `final=1` → `{"text": ..., "final": true}` is the final text (polish included if enabled).
- Optional per-request switches: `polish=0|1`, `struct=0|1`, `hotwords=0|1`.

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` or `sensevoice` |
| `ASR_HOME` | `~/voice-input` | data root |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<model dir>` | model directory |
| `ASR_PORT` | `8902` | listening port |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | hotword list (nano only) |
| `ASR_LLM_URL` | empty | OpenAI-compatible chat/completions URL for polish (empty = off) |
| `ASR_LLM_MODEL` | empty | model name for polish |
| `ASR_LLM_TOKEN` | empty | optional token |
| `ASR_LLM_TIMEOUT` | `8` | polish timeout (seconds) |

Hotwords: `server/hotwords.txt`, one per line, hot-reloaded; nano only.
Autostart: `deploy/voice-input.service` (systemd template; adjust the path).

## Layout

```
README.md / README.en.md     docs (Chinese / English)
AGENT.md                     step-by-step reproduction for an AI agent
server/asr_server.py         the service
server/hotwords.txt          hotword seed list
deploy/voice-input.service   systemd template
requirements.txt
```

## Limits · Roadmap

- Hotwords work with Nano only (SenseVoice has no hotword support).
- The suspicion → re-listen loop fixes one short segment at a time, and it only re-hears the audio —
  it is not semantic correction. When it saves a word, that is a bonus.
- Polish needs your own LLM endpoint; without it you get the raw transcript.
- Next: smaller model tiers, WebSocket API, more languages, a one-click Windows bundle.

---

Model licenses: see the upstream repos (`FunAudioLLM/Fun-ASR-Nano`, `iic/SenseVoiceSmall`).

---

Author: MarkMa84 (China) · https://github.com/MarkMa84
