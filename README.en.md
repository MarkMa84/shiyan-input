# voice-input — a local speech-to-text server

> 中文版: [README.md](README.md) ｜ Steps for an AI agent to reproduce: [AGENT.md](AGENT.md)

**A speech-to-text service you can run on your own machine: text appears while you talk, Chinese is accurate,
your jargon can be taught, and nothing leaves your box.**

---

## The diagnosis: five common ways to add speech input — and where each hurts

| Common approach | What it is | Where it hurts |
|---|---|---|
| **Cloud dictation API** | upload audio, pay per minute | data leaves your machine; dies without a network; proper nouns and domain jargon get misheard; gets expensive |
| **Local Whisper, one shot** | transcribe after the recording ends (faster-whisper / whisper.cpp) | you wait until you finish speaking — no text while talking; slow on long audio; no hotwords |
| **Streaming ASR models** | a dedicated streaming model emits words as you go | needs a separate streaming model; often no punctuation; accuracy is usually below an offline model of the same size; more integration work |
| **Wire the pipeline yourself** (VAD + ASR + punctuation + hotwords + LLM rewrite) | stitch open-source pieces | every piece needs tuning; the LLM rewrite drifts; hard to debug when it breaks |
| **LLM text-only correction** | hand the transcript to an LLM to fix it | it never heard the audio, so it can only guess — and nothing stops a bad guess |

## Our prescription — what we do about each of those

Not a re-shell of the same parts — it fills the gap where each of those five approaches gets stuck:

1. **Pause-segment + backfill: streaming feel without a streaming model** — for "Whisper waits till you finish" and "streaming models are less accurate / lack punctuation". Cut speech into short segments at pauses; each is transcribed the moment it ends and filled in immediately.
2. **Two models, one switch** — for "one deployment, one model". Default **Fun-ASR-Nano** (accurate, teaches hotwords); tight on VRAM, use **SenseVoiceSmall** (fast, low memory). Same service, same API, one env var.
3. **Hotwords you can teach — and that grow by themselves** — for "names and jargon keep coming out wrong". One word per line in a text file; hot-reloaded (Nano); words you corrected are added automatically (see the word bank section below).
4. **Polish tidies, never rewrites** — for "LLM rewrites drift". Optional OpenAI-compatible endpoint only drops fillers, adds punctuation and stitches sentences broken by pauses — **using only words from the transcript**. Drift, shrinkage or a lost number and the polish is discarded.
5. **Suspicion → re-listen (a self-repair loop)** — for "LLM text-only correction cannot be verified". When polish finds a sentence that reads wrong, it flags it: the service sends **that audio segment** (with context) back to the ASR to be heard again, then polishes once more. Words change by re-hearing, not guessing. (Our flagship point — see below.)
6. **No hallucination in silence** — for "the model invents words in quiet". A peak-energy gate keeps pure-noise segments away from the model.
7. **Local, free, no cloud** — for "cloud dictation costs money, needs the network, leaks data". Plain Python + public models (weights downloaded by you, not in the repo); no account, no quota, data stays home.
8. **Minimal API** — for "wiring a dictation stack takes a pile of glue". Two endpoints: `POST /asr` (one wav) and `POST /asr/stream` (push chunks); replies are JSON text.
9. **Multilingual** — Chinese, English, plus Japanese, Korean and Cantonese (SenseVoice: five languages; Nano: zh/en/ja plus dialects and accents).

## Our flagship point: suspicion → re-listen — two mainstream paths each solve half; we close the loop

This idea is rare in public projects. Looking at whisper, FunASR, sherpa-onnx and the usual patterns, there are only two mainstream paths and each does half the job:

| Mainstream approach | The half it solves | The half it cannot |
|---|---|---|
| **Confidence-gated re-decode**: Whisper's logprob/compression-ratio retry, asr-enhancer's secondary ASR on low-confidence segments | notices "this bit was not heard clearly" → re-hears it | only reads the model's own score; cannot tell "this sentence does not read right / contradicts what came before" |
| **LLM text-only correction**: hand the transcript to an LLM to fix (the common paper approach) | spots "this sentence reads wrong" | never heard the audio, so it can only guess — and nothing stops a bad guess |
| **This project: the two joined into a loop** | the LLM flags "this sentence reads wrong" → **that audio segment** (with context) goes back to the ASR to be heard again → polish once more | words change by re-hearing, not guessing; closed loop |

So it is not "we added an LLM polish step": **the side that judges has no ears, the side with ears has no judgement** — joining them is what makes it repair itself.

## Hotwords are not a dead list — they are a word bank that grows

- **What exists now**: a hotword list, one word per line, hot-reloaded (Nano); plus **self-cleaning** — when a user corrects a transcript, the corrected words are extracted into the hotword list automatically. It learns your jargon as you use it.
- **Where we are going**: **MoE-style multiple word banks chosen by context** — a separate list per setting (tech terms / daily words / a project's proper nouns); look back at what you said in the previous sentences to infer the topic and pick the matching bank. Surveyed around: others only offer "pass a batch of words per request" or "blend several banks with fixed weights" — none pick by topic. That is our direction.

## Who it is for · Use cases

| Scenario | How |
|---|---|
| System-wide dictation (voice typing) | client streams raw PCM, gets drafts and a final, pastes into the cursor |
| Giving an AI agent ears | `POST /asr` with a wav → text → use as prompt |
| Meetings / interviews / long recordings | streaming endpoint for live text, or send whole files to `/asr` |
| Privacy-sensitive / intranet / offline | inference is local: no network, no billing, no third party |
| Machines with little VRAM | switch to `SenseVoiceSmall` (fast, low memory) |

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
