# 拾言语音输入法

**SmartVoice Input** · 本地语音转文字服务：边说边出字，数据不出本机，中文准，术语可教。

不用流式模型也能边说是边看——按停顿切成小段，每段说完立刻识别回填，定稿带标点。
可接任意 OpenAI 兼容接口做润色：只删口水词、补标点、缝句子，只用原文里的字，跑偏就丢弃。
润色觉得某句读不通时，会把**那一小段音频**送回去重听一遍再润色——纠错靠重听，不靠猜。

> English: [README.en.md](README.en.md) ｜ 给 AI agent 的复刻步骤：[AGENT.md](AGENT.md)

## 适合谁

- **想省钱**：不想按分钟给云端语音服务付钱的人 —— 本机跑，免费
- **重隐私**：对自己说的内容有隐私、安全要求的人 —— 音频不出本机
- **嫌主流输入法笨**：对市面上主流语音输入不满意的人 —— 不懂你的术语、不懂你的说话习惯

## 特性

- **两个模型，一个开关**：`nano`（Fun-ASR-Nano，默认，准、支持热词）／`sensevoice`（SenseVoiceSmall，快、省显存）
- **停顿切段回填**：短句说完就出字，不用专门的流式模型
- **热词**：`hotwords.txt` 一行一个词，改完即生效不用重启（nano）
- **可选润色**：接自己的 LLM 接口；不接就出识别原文
- **疑句回炉**：润色标疑 → 重听那段音频 → 再润色一次（可选）
- **防静音幻觉**：纯噪声段不进模型
- **多语言**：中／英／日／韩／粤
- **零外部依赖服务**：纯 Python，模型权重自己下，无账号、无额度、不出网

## 运行环境
我们现役就在一台小机器上跑（算力1）：
| 项 | 现役配置 |
|---|---|
| 主机 | x86_64 小主机，Ubuntu 24.04 |
| CPU / 内存 | 8 核 / 32GB |
| 显卡 | NVIDIA RTX 2060 SUPER，8GB 显存 |
| 显存占用 | nano 约 3.6GB（两个模型都载着）；sensevoice 更省 |
| 硬盘 | nano 模型 2.0GB；sensevoice 模型 0.9GB |
| Python | 3.12 |
一句话：一张 8GB 显存的消费级显卡就够，跑着它还能同时干别的。

## 两个模型怎么选
| | nano（Fun-ASR-Nano，默认） | sensevoice（SenseVoiceSmall） |
|---|---|---|
| 长处 | 更聪明、更灵活；中文准；支持热词，术语可教 | 稳、快；资源占用友好；短句识别够用 |
| 代价 | 有时灵活过头（会自作主张改词）；吃显存和算力更多（约 3.6GB） | 呆板一些，不能教热词，专有名词容易认错 |
| 模型大小 | 2.0GB | 0.9GB |
| 建议 | 中文用户优先推荐 | 显存/算力紧张，或只要快 → 照样可用 |
如果主要说英文，也可以看 Whisper large / turbo 这类主流英文模型（不在本仓范围）。

## 30 秒上手

```bash
git clone <本仓地址> ~/voice-input
cd ~/voice-input
pip install -r requirements.txt

# 下模型（二选一；默认推荐 nano）
modelscope download --model FunAudioLLM/Fun-ASR-Nano-2512 --local_dir ~/voice-input/models/asr/Fun-ASR-Nano-2512
# modelscope download --model iic/SenseVoiceSmall --local_dir ~/voice-input/models/asr/SenseVoiceSmall

cd server && python3 asr_server.py   # 默认端口 8902
curl -s http://127.0.0.1:8902/health
```

## 接口

| 请求 | 说明 |
|---|---|
| `GET /health` | 活着没、用的哪个模型 |
| `POST /asr` | `{"audio_b64": "<16kHz/16bit/单声道 wav 的 base64>"}` → `{"text","dur","took"}` |
| `POST /asr/pcm` | body = float32le 采样（16kHz 单声道）→ 同 `/asr` |
| `POST /asr/stream?sid=&ep=&off=&final=1` | 边说边推；回草稿，`final=1` 回定稿 |

流式：一个 `sid` 一次听写，`ep` 是开始时间戳（秒），`off` 是此前已推的采样数。推块回 `{"text","final":false}`（到此刻为止的整段草稿，覆盖不是追加），最后一次带 `final=1` 回定稿。可按次开关 `polish=0|1`、`struct=0|1`、`hotwords=0|1`。

## 配置

| 变量 | 默认 | 说明 |
|---|---|---|
| `ASR_MODEL` | `nano` | `nano` 或 `sensevoice` |
| `ASR_HOME` | `~/voice-input` | 数据根目录 |
| `ASR_MODEL_DIR` | `$ASR_HOME/models/asr/<目录>` | 模型目录 |
| `ASR_PORT` | `8902` | 端口 |
| `ASR_HOTWORDS` | `$ASR_HOME/hotwords.txt` | 热词表（仅 nano） |
| `ASR_LLM_URL` | 空 | 润色接口（OpenAI 兼容 chat/completions）；不设 = 不润色 |
| `ASR_LLM_MODEL` | 空 | 润色模型名 |
| `ASR_LLM_TOKEN` | 空 | 可选 token |
| `ASR_LLM_TIMEOUT` | `8` | 润色超时（秒） |

开机自启：`deploy/voice-input.service`（systemd 模板，改路径即可）。

## 目录

```
README.md / README.en.md     说明（中/英）
AGENT.md                     给 AI agent 的复刻步骤
server/asr_server.py         服务本体
server/hotwords.txt          热词种子
deploy/voice-input.service   systemd 模板
requirements.txt
```

## 边界

- 热词只对 nano 生效。
- 疑句回炉一次只救一小段，只重听音频，不做语义纠错。
- 润色需自配 LLM 接口，否则只出识别原文。
- 后续：更小模型档位、WebSocket 接口、更多语言、Windows 一键包。

---

模型许可见上游仓库（`FunAudioLLM/Fun-ASR-Nano`、`iic/SenseVoiceSmall`）。

作者：MarkMa84（中国） · https://github.com/MarkMa84

许可：Apache-2.0（见 [LICENSE](LICENSE)）
