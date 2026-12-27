# voice-input · 本地语音听写服务

> English: [README.en.md](README.en.md) ｜ 给 AI agent 的复刻步骤：[AGENT.md](AGENT.md)

**一个能直接跑在自己机器上的语音转文字服务：边说边出字，中文准，术语可以教，数据不出本机。**

给 AI agent、输入法和自建工具链用的「听写底座」——一个进程、一个端口、几条 HTTP 接口，接上就能听。

---

## 它解决什么问题

- **云听写**：录音先传出去、按分钟计费、专有名词和行业术语认不准、断网就废。
- **自己拼开源模型**：要自己接 VAD、切段、标点、热词、纠错、润色……拼一圈，麻烦且难调。
- **voice-input**：把这一圈都做完，打包成一个服务。装完跑起来就是一个端口。

## 给谁用 · 哪些场景

| 场景 | 怎么用 |
|---|---|
| 自建系统级语音输入法（听写） | 客户端流式推采样的 PCM，拿到草稿和定稿，粘进光标 |
| 给 AI agent 加「耳朵」 | `POST /asr` 丢一段 wav，拿文本 → 当 prompt 用 |
| 会议 / 访谈 / 长录音转写 | 流式接口边推边出稿，或整段丢给 `/asr` |
| 隐私敏感 / 内网 / 离线环境 | 全程本地推理，不出网、不花钱、不传第三方 |
| 显存小的机器 | 换 `SenseVoiceSmall` 一样跑（快，少占显存） |

## 卖点（跟别家不一样的地方）

1. **停顿切段回填，不用流式模型也像流式**：按说话停顿切成小段，每段说完立刻识别、立刻回填。
   边说边能看到字，比逐字流式只慢一点点——但部署简单得多（不需要流式模型、不用长连接）。
2. **两个模型，一个开关**：默认 **Fun-ASR-Nano**（准、支持热词）；显存紧张换 **SenseVoiceSmall**。
   同一份服务、同一套接口，只改一个环境变量，不用改代码。
3. **热词可教**：一行一个词写进文本文件，改完即生效、不用重启（Nano）。人名、术语、产品名立刻认对。
4. **润色只整理、不改词**：可选接一个 OpenAI 兼容接口，删口水词、补标点、把被停顿切碎的句子缝回去；
   **只用原文里的字**。跑偏、变短、丢数字一律丢弃，退回识别原文。
5. **疑句回炉重听（自纠错闭环）**：润色时若发现某句读起来不通/前后对不上，会把它标成「存疑」——
   系统把**那一小段音频**（前后带一点上下文）送回 ASR 重听一遍，再润色一次。改字的是重新识别，不是让模型猜。
6. **防静音幻觉**：用峰值能量门把纯噪声段挡在模型外面，不会在静音里凭空编字。
7. **本地、免费、无云依赖**：纯 Python + 公开模型，权重自己下（不塞进代码仓）；没有账号、没有额度、数据不出机器。
8. **接口最小**：`POST /asr`（一段 wav）和 `POST /asr/stream`（边推边出）两条就够；返回就是 JSON 文本。
9. **中英双语**，模型本身支持中文、英文、日文、韩文、粤语（SenseVoice 五种；Nano 中英日 + 方言/口音）。

## 30 秒上手

```bash
git clone <本仓地址> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt

# 下模型（二选一；默认推荐 Nano）
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512
# modelscope download --model iic/SenseVoiceSmall --local_dir ~/voice-input/models/asr/SenseVoiceSmall

cd server && python3 asr_server.py     # 默认端口 8902
```

```bash
curl -s http://127.0.0.1:8902/health
# {"ok": true, "model": "nano", "dir": ".../Fun-ASR-Nano-2512"}
```

再按下面「接口」发一段 16kHz 单声道 wav 就出字。想让人（或 agent）一步步复刻：[AGENT.md](AGENT.md)。

## 接口

| 请求 | 说明 |
|---|---|
| `GET /health` | 活着没、用的哪个模型 |
| `POST /asr` | body `{"audio_b64": "<16kHz/16bit/单声道 wav 的 base64>"}` → `{"text", "dur", "took"}` |
| `POST /asr/pcm` | body = float32le 原始采样（16kHz 单声道）→ 同 `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | 边说边推：body 是 float32le 采样块，回草稿；`final=1` 回定稿 |

**流式协议**（客户端照这个来）：

- 一次听写一个 `sid`（自己生成 uuid），`ep` 是开始听写的时间戳（秒），`off` = 推这一块之前已经推过的采样数。
- 推块（不带 `final`）→ `{"text": ..., "final": false}`，这是**到这一刻为止的整段草稿**（每次覆盖，不是增量）。
- 最后推一次 `final=1` → `{"text": ..., "final": true}` 是定稿（含可选润色）。
- 可选按次开关：`polish=0|1`、`struct=0|1`、`hotwords=0|1`（不传走服务默认）。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` 或 `sensevoice` |
| `ASR_HOME` | `~/voice-input` | 数据根目录 |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<模型目录名>` | 模型目录 |
| `ASR_PORT` | `8902` | 端口 |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | 热词表（仅 nano） |
| `ASR_LLM_URL` | 空 | 润色用的 OpenAI 兼容 chat/completions 地址（不设 = 不润色） |
| `ASR_LLM_MODEL` | 空 | 润色模型名 |
| `ASR_LLM_TOKEN` | 空 | 可选 token |
| `ASR_LLM_TIMEOUT` | `8` | 润色超时（秒） |

热词：`server/hotwords.txt`，一行一个词，改完即生效；只有 `nano` 支持。
开机自启：`deploy/voice-input.service`（systemd 模板，改一下路径即可）。

## 目录

```
README.md / README.en.md     说明（中/英）
AGENT.md                     给 AI agent 的复刻步骤（照着做就能跑起来）
server/asr_server.py         服务本体
server/hotwords.txt          热词种子
deploy/voice-input.service   systemd 模板
requirements.txt
```

## 已知边界 · 路线图

- 热词只对 Nano 生效（SenseVoice 不支持热词）。
- 「疑句回炉」一次只救一小段，而且只重听音频，不做语义纠错——能救对算赚。
- 润色需要自己另配一个 LLM 接口；不配就只出识别原文。
- 下一步：更小的模型档位、WebSocket 接口、更多语言、Windows 一键包。

---

模型许可见各自仓库（`FunAudioLLM/Fun-ASR-Nano`、`iic/SenseVoiceSmall`）。

---

作者：MarkMa84（中国） · https://github.com/MarkMa84
