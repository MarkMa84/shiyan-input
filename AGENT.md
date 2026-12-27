# AGENT.md — 给 AI agent 的复刻步骤 / Steps for an AI agent to reproduce this

> 目标：让另一个 AI agent 照着这份文件，把整套服务在自己的机器上跑起来，并能自己验证。
> Goal: let another AI agent reproduce and verify this service on its own machine.

## 0. 你（agent）要做什么

把这个仓 clone 下来，装依赖、下模型、起服务、用一段音频验证 `/asr` 和 `/asr/stream` 都有正确输出。
不需要读全部代码；只在出错时读 `server/asr_server.py`。

## 1. 环境

- OS: Linux or macOS, Python ≥ 3.10
- 磁盘：模型 890 MB (SenseVoiceSmall) 或 2.0 GB (Fun-ASR-Nano-2512)
- CPU 可跑；有 GPU（CUDA）或 Apple Silicon（MPS）更快
- 需要能连 ModelScope（下载模型）和 PyPI（装依赖）

## 2. 复刻步骤（照做）

```bash
# 1) 拉代码，约定放 ~/voice-input
git clone <本仓地址> ~/voice-input
cd ~/voice-input

# 2) 装依赖
pip install -r requirements.txt

# 3) 下模型（二选一；默认用 nano）
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 \
  --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512
# 或者低显存：
# modelscope download --model iic/SenseVoiceSmall \
#   --local_dir ~/voice-input/models/asr/SenseVoiceSmall

# 4) 起服务（后台）
cd ~/voice-input/server
nohup python3 asr_server.py > /tmp/voice-input.log 2>&1 &
# 首次加载模型要几秒到几十秒；若换 SenseVoice：ASR_MODEL=sensevoice nohup python3 asr_server.py ...
```

## 3. 验收（必须都过才算复刻成功）

```bash
# (1) 健康检查 → {"ok": true, "model": "nano", ...}
curl -s http://127.0.0.1:8902/health

# (2) 准备一段 16kHz/16bit/单声道 wav（用你自己的录音或任意测试音频）
#     ffmpeg -i any.mp3 -ar 16000 -ac 1 -c:a pcm_s16le test.wav

# (3) 一次性转写 → 应返回 {"text": "…", "dur": …, "took": …}，text 非空且与音频内容相符
python3 - <<'PY'
import base64, json, urllib.request
b = base64.b64encode(open('test.wav','rb').read()).decode()
req = urllib.request.Request('http://127.0.0.1:8902/asr',
      data=json.dumps({'audio_b64': b}).encode(),
      headers={'Content-Type': 'application/json'})
print(urllib.request.urlopen(req, timeout=120).read().decode())
PY

# (4) 流式接口 → 边推边回草稿，final=1 拿定稿
python3 - <<'PY'
import json, urllib.request, wave, numpy as np
w = wave.open('test.wav'); a = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype('<f4')/32768
sid, off, step = 'agent-test', 0, 4000          # 250 ms 一块
while off < len(a):
    chunk = a[off:off+step]; off += len(chunk)
    r = urllib.request.urlopen(f'http://127.0.0.1:8902/asr/stream?sid={sid}&ep=1&off={off-len(chunk)}',
                               data=chunk.tobytes(), timeout=60)
    print('draft:', json.loads(r.read()))
r = urllib.request.urlopen(f'http://127.0.0.1:8902/asr/stream?sid={sid}&ep=1&off={off}&final=1',
                           data=b'', timeout=120)
print('final:', r.read().decode())
PY
```

通过标准：
- `/health` 返回 `ok: true`
- `/asr` 返回非空 `text`，与你说的话一致
- `/asr/stream` 至少有一次草稿响应，`final` 的 `text` 与 `/asr` 基本一致

## 4. 出错时看哪

| 现象 | 看哪 |
|---|---|
| 启动报模型找不到 | `ASR_MODEL_DIR` 或 `~/voice-input/models/asr/<模型目录>` 对不对 |
| CUDA OOM | 换 `ASR_MODEL=sensevoice`，或换更大显存的机器 |
| 转写为空 | 音频是不是 16kHz 单声道 16bit？太短（<0.15s）或纯噪声会被丢掉 |
| 热词没效果 | 热词只对 `nano` 生效 |
| 想开润色 | 设 `ASR_LLM_URL`（OpenAI 兼容 chat/completions）+ `ASR_LLM_MODEL`，重启 |

## 5. 想改什么

- 切段松紧：`server/asr_server.py` 顶部 `SEG_SIL_CUT`（静音多久算说完，默认 0.2s）、`SEG_PAD`、`SEG_LONG`
- 端口/路径/模型：全部走环境变量，见 README
- 热词：改 `server/hotwords.txt`，不重启即生效
