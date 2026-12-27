# voice-input

> English: [README.en.md](README.en.md) ｜ 给 AI agent 的复刻步骤：[AGENT.md](AGENT.md)

本地语音听写服务（HTTP）。**按停顿切成小段，每段立刻识别、立刻回填**——边说边能看到字，
比逐字流式只慢一点点，但部署简单得多（不用流式模型、不用长连接）。

- 模型二选一，同一个服务、同一个接口，换一个环境变量的事：
  - **Fun-ASR-Nano-2512**（默认，推荐）：准，支持热词，也要多占点显存。
  - **SenseVoiceSmall**：显存紧的时候用，快，不支持热词。
- 模型权重不进仓，README 给下载命令（都放在 ModelScope，国内直连）。
- 可选的「整段润色」：接一个 OpenAI 兼容接口，把口水词删掉、把断句补好（不改词）。不配就不润色。

## 装

```bash
git clone <本仓地址> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt
```

**下模型**（二选一，下到 `~/voice-input/models/asr/` 下对应名字的目录）：

```bash
# 主推：Fun-ASR-Nano-2512（约 2.0G）
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 \
  --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512

# 显存紧张：SenseVoiceSmall（约 890M）
modelscope download --model iic/SenseVoiceSmall \
  --local_dir ~/voice-input/models/asr/SenseVoiceSmall
```

## 起

```bash
cd ~/voice-input/server
python3 asr_server.py                       # 默认 ASR_MODEL=nano，端口 8902
ASR_MODEL=sensevoice python3 asr_server.py  # 换 SenseVoice
```

要开机自启：`cp deploy/voice-input.service ~/.config/systemd/user/` 然后
`systemctl --user enable --now voice-input`（按你实际路径改一下文件里的 `WorkingDirectory`）。

## 接口

| 请求 | 说明 |
|---|---|
| `GET /health` | 服务活着没、用的哪个模型 |
| `POST /asr` | body `{"audio_b64": "<16kHz/16bit/单声道 wav 的 base64>"}` → `{"text", "dur", "took"}` |
| `POST /asr/pcm` | body 是 float32le 原始采样（16kHz 单声道）→ 同 `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | 边说边推：body 是 float32le 采样块，回草稿；`final=1` 时回定稿 |

流式接口的规矩（客户端照这个来）：

- 一次听写一个 `sid`（自己生成 uuid），`ep` 是这次听写开始的时间戳（秒），`off` 是「推这一块之前已经推过的采样数」。
- 先推块（不带 `final`），响应 `{"text": ..., "final": false}` 是**整段草稿**（每次覆盖，不是增量）。
- 说完最后推一次 `final=1`，响应 `{"text": ..., "final": true}` 是定稿。
- 可选 `polish=0|1`、`struct=0|1`、`hotwords=0|1` 按次开关（不传按服务默认）。

## 参数（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` 或 `sensevoice` |
| `ASR_HOME` | `~/voice-input` | 数据根目录 |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<模型目录名>` | 模型目录 |
| `ASR_PORT` | `8902` | 端口 |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | 热词表 |
| `ASR_LLM_URL` | 空 | 润色用的 OpenAI 兼容 chat/completions 地址（不设=不润色） |
| `ASR_LLM_MODEL` | 空 | 润色模型名 |
| `ASR_LLM_TOKEN` | 空 | 润色接口 token（可选） |
| `ASR_LLM_TIMEOUT` | `8` | 润色超时（秒） |

## 热词

`server/hotwords.txt` 每行一个词，只对 `nano` 生效（SenseVoice 不支持热词）。
放你常说到的人名、术语、产品名。改文件即生效，不用重启。

## 润色（可选）

设了 `ASR_LLM_URL` 才会调：定稿时把整段文字交给模型做三件事——删口水词、补标点、
把被停顿切碎的句子缝回去；**只用原文的字，不换词不加内容**。校验不过（跑偏、长度不对、数字丢了）
自动退回识别原文。

## 目录

```
README.md / README.en.md   说明（中/英）
AGENT.md                   给 AI agent 的复刻步骤
server/asr_server.py   服务本体
server/hotwords.txt    热词表（种子）
deploy/voice-input.service  systemd 模板
requirements.txt
```

模型许可见各自仓库（FunAudioLLM/Fun-ASR-Nano、iic/SenseVoiceSmall）。

---

作者：MarkMa84（中国） · https://github.com/MarkMa84
