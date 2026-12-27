# voice-input · 本地语音听写服务

> English: [README.en.md](README.en.md) ｜ 给 AI agent 的复刻步骤：[AGENT.md](AGENT.md)

**一个能直接跑在自己机器上的语音转文字服务：边说边出字，中文准，术语可以教，数据不出本机。**

---

## 先看病：想给产品加语音输入，市面常见做法有五种

| 常见做法 | 它是什么 | 大家踩的坑 |
|---|---|---|
| **云听写 API** | 录音上传云端，按分钟计费 | 数据出本机；断网就废；专有名词/人名/行业黑话认不准；用得多就肉疼 |
| **本地 Whisper 一把梭** | 整段录完再转写（faster-whisper / whisper.cpp） | 得等说完才出字，不是边说是边看；长音频慢；没有热词 |
| **流式 ASR 模型** | 专门用流式模型边推边出字（sherpa-onnx streaming 之类） | 要另备一套流式模型；多半没标点；准确率通常低于同尺寸离线模型；接入工程多 |
| **自己拼一条链**（VAD + ASR + 标点 + 热词 + LLM 改字） | 开源件自己接 | 每一件都要调；LLM 改字容易「越改越偏」；出问题难定位 |
| **LLM 只看文字纠错** | 把转写文字丢给大模型改 | 它没听过那段音频，不知道你实际说了什么，只能猜——猜错了没人拦 |

## 我们的药高明在哪

不是把别人的零件换个壳，是补上这五条路各自卡住的地方：

1. **停顿切段回填，不用流式模型也像流式** —— 治的是「Whisper 整段等说完」和「流式模型不够准、缺标点」。
   按停顿切成小段，每段说完立刻识别、立刻回填，边说边能看到字；离线模型的准确度和标点都在。
2. **两个模型，一个开关** —— 治的是「一套部署绑死一个模型」。
   默认 **Fun-ASR-Nano**（准、能教热词）；显存紧张换 **SenseVoiceSmall**（快、省显存）。同一份服务、同一套接口，改一个环境变量。
3. **热词可教，还会自己长** —— 治的是「人名/术语/产品名总认错」。
   一行一个词写进文本文件，改完即生效，不用重启（Nano）；你改过的错字还会自动变成新热词（见下「词库」）。
4. **润色只整理、不改词** —— 治的是「让 LLM 改字越改越玄」。
   可选接一个 OpenAI 兼容接口，只做三件事：删口水词、补标点、把被停顿切碎的句子缝回去；**只用原文里的字**。跑偏、变短、丢数字一律丢弃，退回识别原文。
5. **疑句回炉重听（自纠错闭环）** —— 治的是「LLM 只看文字纠错，没法验证」。
   润色觉得某句读不通时标「存疑」→ 把那**一小段音频**（带前后上下文）送回 ASR 重听一遍 → 再润色一次。改字靠重听，不靠猜。（头号卖点，见下）
6. **防静音幻觉** —— 治的是「安静时模型凭空编字」。
   峰值能量门把纯噪声段挡在模型外面。
7. **本地、免费、无云依赖** —— 治的是「云听写花钱、要联网、数据出门」。
   纯 Python + 公开模型（权重自己下，不塞进代码仓）；没有账号、没有额度、数据不出机器。
8. **接口最小** —— 治的是「接一个听写要写一堆胶水」。
   两条接口就够：`POST /asr`（一段 wav）、`POST /asr/stream`（边推边出）；返回就是 JSON 文本。
9. **多语言** —— 中文、英文之外，模型还覆盖日语、韩语、粤语（SenseVoice 五种；Nano 中日英 + 方言/口音）。

## 头号卖点：疑句回炉 —— 市面上两条路各解决一半，我们把两半接成闭环

这个想法在公开项目里很少见。翻了 whisper、FunASR、sherpa-onnx 的代码和常见做法，主流只有两条路，每条只做了一半：

| 现在的主流做法 | 它做到的那一半 | 它做不到的那一半 |
|---|---|---|
| **按置信度回炉**：Whisper 的 logprob/压缩率回退、asr-enhancer 把低置信片段再送一次 ASR | 知道「这一截没听清」→ 重听 | 只会看模型自己给的数字，判断不出「这句话读不通 / 前后对不上」 |
| **LLM 文本纠错**：把转写文字交给大模型改（论文主流做法） | 看得出「这句不通顺 / 前后矛盾」 | 没听过音频，只能猜字；改错了没人拦 |
| **本项目：两条路接成闭环** | LLM 标出「这句读不通」→ 把**那一小段音频**（带前后上下文）送回 ASR 重听 → 再润色一次 | 改字来自重听，不是猜；闭环 |

所以它不是又一个「加了个 LLM 润色」的功能：**判断的一方没有耳朵，有耳朵的一方没有判断力**——把它俩接起来，才算真能自己改错。

## 热词不是一张死表，是一个会自己长的「词库」

- **现在已经有的**：热词表一行一个词，改完即生效不用重启（Nano）；还会**自净化**——用户把哪句改了（纠错对），系统自动把改对的词提进热词表，越用越懂你的词。
- **正在做的方向**：**MoE 式多套词库按场景挑**——不同场面各存一套词表（技术词 / 生活词 / 某个项目的专有名词），回看你前两句的内容判断话题，自动挑那套送进识别。查过一圈：别家只有「一次传一批词」或「按固定权重叠几套」，没有「按话题自动挑」这一层——这是我们的方向。

## 给谁用 · 哪些场景

| 场景 | 怎么用 |
|---|---|
| 自建系统级语音输入法（听写） | 客户端流式推采样的 PCM，拿到草稿和定稿，粘进光标 |
| 给 AI agent 加「耳朵」 | `POST /asr` 丢一段 wav，拿文本 → 当 prompt 用 |
| 会议 / 访谈 / 长录音转写 | 流式接口边推边出稿，或整段丢给 `/asr` |
| 隐私敏感 / 内网 / 离线环境 | 全程本地推理，不出网、不花钱、不传第三方 |
| 显存小的机器 | 换 `SenseVoiceSmall` 一样跑（快，少占显存） |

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
