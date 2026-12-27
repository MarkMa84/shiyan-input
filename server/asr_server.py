#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地语音听写服务（HTTP）。

做法：按停顿把语音切成小段，每段立刻识别、立刻回填，不等整段说完。
所以边说边能看到字，比逐字流式只慢一点点。

模型二选一（启动前用环境变量选）：
  ASR_MODEL=nano        Fun-ASR-Nano-2512（默认，推荐；支持热词）
  ASR_MODEL=sensevoice  SenseVoiceSmall（省显存；不支持热词）

环境变量：
  ASR_MODEL        nano | sensevoice        默认 nano
  ASR_HOME         数据根目录               默认 ~/voice-input
  ASR_MODEL_DIR    模型目录                 默认 $ASR_HOME/models/asr/<模型目录名>
  ASR_PORT         端口                     默认 8902
  ASR_HOTWORDS     热词表文件               默认 $ASR_HOME/hotwords.txt
  ASR_LLM_URL      可选：润色用的 OpenAI 兼容接口（不设 = 不润色）
  ASR_LLM_MODEL    润色模型名
  ASR_LLM_TOKEN    可选：鉴权 token
  ASR_LLM_TIMEOUT  默认 8 秒

接口：
  GET  /health
  POST /asr
       body: {"audio_b64": "<16kHz/16bit/单声道 wav 的 base64>"}
       回  : {"text": "...", "dur": 5.6, "took": 0.2}
  POST /asr/pcm
       body: float32le 原始采样（16kHz 单声道）→ 同 /asr
  POST /asr/stream?sid=<id>&ep=<起会话时刻>&off=<本块之前已推样本数>[&final=1]
                  [&polish=0|1][&struct=0|1][&hotwords=0|1]
       body: float32le 采样块（一次会话一个 sid，串行推）
       回  : 草稿 {"text", "final": false}（整段覆盖，直接用最新这份）
             定稿 {"text", "final": true, ...}
"""
import base64
import io
import json
import os
import re
import threading
import time
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import funasr as _funasr
from funasr import AutoModel

HOME = os.path.expanduser(os.environ.get("ASR_HOME") or "~/voice-input")
MODEL_KIND = (os.environ.get("ASR_MODEL") or "nano").strip().lower()
PORT = int(os.environ.get("ASR_PORT", "8902"))
_MODEL_DIRNAME = "SenseVoiceSmall" if MODEL_KIND == "sensevoice" else "Fun-ASR-Nano-2512"
MODEL_DIR = os.environ.get("ASR_MODEL_DIR") or os.path.join(HOME, "models", "asr", _MODEL_DIRNAME)
HOTWORDS_FILE = os.environ.get("ASR_HOTWORDS") or os.path.join(HOME, "hotwords.txt")

# ── 切段参数（按 16kHz 采样数算）───────────────────────────────
SEG_FRAME = 480                    # 30ms 一帧
SEG_SIL_CUT = int(16000 * 0.20)    # 连续静音 ≥0.2s：这句算说完
SEG_PAD = int(16000 * 0.20)        # 句尾保留 200ms（短词不容易空）
SEG_MIN = int(16000 * 0.15)        # 太短不送识别
SEG_LONG = int(16000 * 28)         # 一直不停顿：28s 处找最安静点切一刀
SEG_PEAK_MIN = 0.05                # 峰值能量门限：整段低于这个值当纯噪声（防静音幻觉）

_exec = ThreadPoolExecutor(max_workers=3)
_lock = threading.Lock()
_model = None
_sessions = {}


def _load():
    global _model
    import torch
    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    kw = dict(model=MODEL_DIR, hub="ms", trust_remote_code=True,
              device=dev, disable_update=True, disable_pbar=True)
    if MODEL_KIND != "sensevoice":
        rc = os.path.join(os.path.dirname(_funasr.__file__), "models/fun_asr_nano/model.py")
        if os.path.exists(rc):
            kw["remote_code"] = rc
    _model = AutoModel(**kw)
    print("model loaded: %s device=%s dir=%s" % (MODEL_KIND, dev, MODEL_DIR), flush=True)


# ── 音频小工具 ────────────────────────────────────────────────
def _wav_to_f32(raw):
    with wave.open(io.BytesIO(raw), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("only 16-bit wav supported")
    a = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        n = int(round(len(a) * 16000 / sr))
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def _trim(a):
    """掐掉头尾 80ms 之外的静音。"""
    if len(a) < 640:
        return a
    win = 320
    n = len(a) // win
    r = np.sqrt(np.mean(a[:n * win].reshape(n, win) ** 2, axis=1))
    loud = np.flatnonzero(r > 0.008)
    if len(loud) == 0:
        return a
    pad = int(16000 * 0.08)
    return a[max(0, int(loud[0]) * win - pad):min(len(a), (int(loud[-1]) + 1) * win + pad)]


def _peak_rms(a):
    if len(a) < SEG_FRAME:
        return 0.0
    n = len(a) // SEG_FRAME
    fr = a[:n * SEG_FRAME].reshape(n, SEG_FRAME)
    return float(np.sqrt((fr * fr).mean(axis=1)).max())


def _active_secs(a):
    if len(a) < 320:
        return 0.0
    n = len(a) // 320
    r = np.sqrt(np.mean(a[:n * 320].reshape(n, 320) ** 2, axis=1))
    return float((r > 0.01).sum()) * 320 / 16000.0


# ── 热词表（按 mtime 热更新）──────────────────────────────────
_hw_cache = {"mtime": None, "words": []}


def _file_hotwords():
    try:
        mt = os.path.getmtime(HOTWORDS_FILE)
    except Exception:
        return []
    if _hw_cache["mtime"] != mt:
        try:
            with open(HOTWORDS_FILE, encoding="utf-8") as f:
                w = [x.strip() for x in f if x.strip() and not x.startswith("#")]
            _hw_cache["words"] = w[:200]
            _hw_cache["mtime"] = mt
        except Exception:
            return _hw_cache["words"]
    return _hw_cache["words"]


def _clean_sensevoice(t):
    """SenseVoice 输出带 <|zh|><|NEUTRAL|><|Speech|> 这类标签。"""
    try:
        from funasr.utils.postprocess_utils import rich_transcription_postprocess
        t = rich_transcription_postprocess(t)
    except Exception:
        pass
    return t


def _strip_suspects(out):
    """把润色结果尾巴上的【存疑】行摘出来。"""
    sus = []
    keep = []
    for ln in (out or "").splitlines():
        m = re.match(r"^\s*[【\[]?存疑[】\]]?\s*[:：]?\s*(.+)$", ln)
        if m:
            sus.append(m.group(1).strip())
        else:
            keep.append(ln)
    return "\n".join(keep).strip(), sus


# ── 识别 ──────────────────────────────────────────────────────
def _sense_text(a, hotwords=None):
    a = _trim(a)
    import torch
    kw = {}
    if MODEL_KIND != "sensevoice":
        hw = _file_hotwords() if hotwords is None else hotwords
        if hw:
            kw["hotwords"] = list(hw)[:200]
    r = None
    for attempt in (0, 1):
        try:
            with _lock:
                if MODEL_KIND == "sensevoice":
                    r = _model.generate(input=[torch.from_numpy(a)], cache={}, batch_size=1,
                                        language="auto", use_itn=True, **kw)
                else:
                    r = _model.generate(input=[torch.from_numpy(a)], cache={}, batch_size=1,
                                        language=None, itn=True,
                                        llm_kwargs={"do_sample": False}, **kw)
            break
        except RuntimeError as e:
            if "out of memory" not in str(e).lower() or attempt:
                raise
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass
            time.sleep(0.5)
    t = (r[0].get("text") or "") if r else ""
    if MODEL_KIND == "sensevoice" and t:
        t = _clean_sensevoice(t)
    return _sense_clean(t)


# ── 文本清洗 ──────────────────────────────────────────────────
def _norm(t):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", t or "")


def _core(s):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", s or "").lower()


FILL_EN = {"yeah", "okay", "ok", "what", "h", "uh", "um", "ah"}
_DIRTY_RE = re.compile(r"(?:该请求)?无法确定意图[，,。.\s]*请(?:重新|再|换)描述[。.!！?？,，]*")
_EDGE_LEAD = re.compile(r"^\s*(?:好的|好啊|好嘞|好吧|好了|好|行吧|行|嗯|啊|呃|额|哦|喔|噢|唉|哎|诶|喂)\s*[，,、。.！!？?：:]\s*")
_EDGE_TAIL = re.compile(r"[，,、。.！!？?：:]\s*(?:好的|好啊|好嘞|好吧|好了|好|行吧|行|嗯|啊|呃|额|哦|喔|噢|唉|哎|诶|喂)\s*[。.！!？?]*\s*$")


def _sense_clean(t):
    t = _DIRTY_RE.sub("", t or "")
    t = re.sub(r"<\|[^|]*\|>", "", t)
    t = re.sub(r"[\uac00-\ud7af\u3040-\u30ff]+", "", t).strip()
    if re.fullmatch(r"[。.！!？?，,、\s]+", t) or re.fullmatch(r"我[。.！!？?，,、]*", t):
        return ""
    t = re.sub(r"^\s*我[。.！!？?，,、]\s*", "", t)
    t = re.sub(r"\s*我[。.！!？?，,、]*\s*$", "", t)
    t = re.sub(r"^[.\s]+", "", t)
    if re.search(r"[\u4e00-\u9fff]", t):
        t = re.sub(r"^(Yeah|Okay|OK|What|H|Uh|Um|Ah)[.。!！?？]\s*", "", t, flags=re.I)
        t = re.sub(r"(?<=[。.!！?？])\s*(Yeah|Okay|OK|What|H|Uh|Um|Ah)[.。!！?？]?\s*$", "", t, flags=re.I)
    t = re.sub(r"([。！？])\.+$", r"\1", t)
    return t.strip()


def _trim_edge(t):
    s = t or ""
    m = _EDGE_LEAD.match(s)
    if m and len(_core(s[m.end():])) >= 4:
        s = s[m.end():]
    m = _EDGE_TAIL.search(s)
    if m:
        rest = s[:m.start()].rstrip("，,、 ")
        if len(_core(rest)) >= 4:
            if not re.search(r"[。.！!？?]$", rest):
                rest += "。"
            s = rest
    return s.strip()


# ── 切段 ──────────────────────────────────────────────────────
def _new_seg():
    return {"audio": np.zeros(0, dtype=np.float32), "scan_pos": 0, "sil": 0,
            "speech": False, "rmin": 0.003}


def _scan_cut(seg):
    """在段里找断点：返回 (切点, 剩余起点)，没找到返回 None。"""
    a = seg["audio"]
    pos = seg["scan_pos"]
    while len(a) - pos >= SEG_FRAME:
        fr = a[pos:pos + SEG_FRAME]
        r = float(np.sqrt(np.mean(fr * fr)))
        seg["rmin"] = min(r, max(0.001, seg["rmin"] * 1.004))
        thr = max(0.005, min(0.03, seg["rmin"] * 2.5))
        if r < thr:
            seg["sil"] += SEG_FRAME
        else:
            seg["sil"] = 0
            seg["speech"] = True
        pos += SEG_FRAME
        if seg["speech"] and seg["sil"] >= SEG_SIL_CUT:
            end = max(SEG_FRAME, min(pos - seg["sil"] + SEG_PAD, len(a)))
            return end, min(pos, len(a))
    if len(a) >= SEG_LONG:
        n = len(a) // SEG_FRAME
        fr = a[:n * SEG_FRAME].reshape(n, SEG_FRAME)
        rr = np.sqrt((fr * fr).mean(axis=1))
        skip = int(3 * 16000 / SEG_FRAME)
        idx = int(np.argmin(rr[skip:])) + skip if n > skip else 0
        c = max(idx * SEG_FRAME, SEG_FRAME)
        return c, c
    seg["scan_pos"] = pos
    return None


def _seg_close(st, audio, hotwords_on):
    fut = None
    if len(audio) >= SEG_MIN and _active_secs(audio) >= 0.25 and _peak_rms(audio) >= SEG_PEAK_MIN:
        if hotwords_on is False:
            fut = _exec.submit(lambda a=audio.copy(): _sense_text(a, hotwords=[]))
        else:
            fut = _exec.submit(lambda a=audio.copy(): _sense_text(a))
    st["segs"].append({"sense": None, "fut": fut, "dur": round(len(audio) / 16000, 2)})


def _advance(st, a, hotwords_on):
    seg = st["cur"]
    seg["audio"] = np.concatenate([seg["audio"], a]) if len(seg["audio"]) else a
    while True:
        cut = _scan_cut(seg)
        if cut is None:
            break
        end, rest_start = cut
        done = seg["audio"][:end].copy()
        rest = seg["audio"][rest_start:].copy()
        _seg_close(st, done, hotwords_on)
        seg = _new_seg()
        seg["audio"] = rest
        st["cur"] = seg


def _compose(st):
    parts = []
    for s in st["segs"]:
        if s["sense"] is None and s["fut"] is not None and s["fut"].done():
            try:
                s["sense"] = s["fut"].result() or ""
            except Exception:
                s["sense"] = ""
        if s["sense"] is not None:
            parts.append(s["sense"])
        else:
            parts.append(s.get("shown") or "")
    return "".join(parts)


# ── 可选：LLM 润色（加标点 / 删口水词 / 修断句，不改词）────────
_LLM_URL = os.environ.get("ASR_LLM_URL", "")
_LLM_MODEL = os.environ.get("ASR_LLM_MODEL", "")
_LLM_TOKEN = os.environ.get("ASR_LLM_TOKEN", "")
_LLM_TIMEOUT = float(os.environ.get("ASR_LLM_TIMEOUT", "8"))
_LLM_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_LLM_PROMPT = (
    "你是语音听写的整理器。把用户口述的转写文字整理成通顺的话，只做四件事：\n"
    "1. 删掉口水词（嗯、呃、啊、那个等）和重复说的内容，同一个意思只留一遍；\n"
    "2. 补上逗号、句号、问号；\n"
    "3. 修断句：原文是按停顿机械切碎的，一句话常被从中间切断。把这些碎片重新缝回完整通顺的句子，接缝处把标点补对；\n"
    "4. 其余不动：只用原文里的字，不换词、不加新内容、不解释、不答题；拿不准就照原样保留。\n"
    "只输出整理后的文字。"
)
_LLM_STRUCT_PROMPT = (
    "\n\n## 结构化（本轮开启）\n在以上整理基础上，把结果排成 Markdown：\n"
    "1. 开头加一行标题：用 # 开头，十五字以内，用原文的词概括这段话在说什么；\n"
    "2. 正文按语义分成 2～5 条：用 1. 2. 3. 编号，每条先写结论、再写细节；\n"
    "3. 除了标题、编号和必要的连接词，文字仍只用原文的词，不添原文没有的事实，不解释、不替用户下结论。\n"
    "只输出这份 Markdown。"
)


def _llm_valid(a, b):
    if not _norm(a) or not _norm(b):
        return False
    if re.search(r"^(以下是|整理后|好的|当然|我帮你|结构化后)", b):
        return False
    if len(_core(b)) < max(1, int(len(_core(a)) * 0.25)):
        return False
    na = re.findall(r"\d+(?:\.\d+)?", a or "")
    nb = re.findall(r"\d+(?:\.\d+)?", b or "")
    return all(x in nb for x in na)


def _llm_polish(text, structured=False):
    """调外部 LLM 整理。不开/失败/校验不过 → 原样返回。"""
    t = (text or "").strip()
    if not _LLM_URL or not _norm(t):
        return text
    prompt = _LLM_PROMPT + (_LLM_STRUCT_PROMPT if structured else "")
    try:
        body = json.dumps({
            "model": _LLM_MODEL, "temperature": 0,
            "max_tokens": min(1600, len(t) * 3 + 80),
            "messages": [{"role": "system", "content": prompt},
                         {"role": "user", "content": t}],
        }).encode()
        hdrs = {"Content-Type": "application/json"}
        if _LLM_TOKEN:
            hdrs["Authorization"] = "Bearer " + _LLM_TOKEN
        req = urllib.request.Request(_LLM_URL, data=body, headers=hdrs)
        r = json.load(_LLM_OPENER.open(req, timeout=_LLM_TIMEOUT))
        out = (r["choices"][0]["message"]["content"] or "").strip().strip('"“”')
        out = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", out).strip()
    except Exception:
        return text
    out = _strip_suspects(out)[0]
    return out if _llm_valid(t, out) else text


# ── HTTP ──────────────────────────────────────────────────────
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/health":
            self._json(200 if _model is not None else 503,
                       {"ok": _model is not None, "model": MODEL_KIND, "dir": MODEL_DIR})
        elif p == "/api/models":
            self._json(200, {"model": MODEL_KIND, "dir": MODEL_DIR})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        from urllib.parse import parse_qs
        p = self.path.split("?")[0]
        q = {k: v[0] for k, v in parse_qs(self.path.split("?", 1)[1]).items()} if "?" in self.path else {}
        try:
            body = self._body()
            if p in ("/asr", "/asr/pcm"):
                if p == "/asr":
                    d = json.loads(body or b"{}")
                    a = _wav_to_f32(base64.b64decode(d.get("audio_b64") or d.get("audio") or ""))
                    hw = d.get("hotwords")
                else:
                    a = np.frombuffer(body, dtype="<f4").astype(np.float32)
                    hw = None
                t0 = time.time()
                s = _sense_text(a, hw)
                self._json(200, {"text": s, "dur": round(len(a) / 16000, 2),
                                 "took": round(time.time() - t0, 2)})
                return

            if p == "/asr/stream":
                sid = q.get("sid") or "default"
                ep = int(q.get("ep") or 0)
                off = int(q["off"]) if q.get("off") is not None else None
                final = q.get("final") == "1"
                polish_q = True if q.get("polish") == "1" else (False if q.get("polish") == "0" else None)
                struct_q = True if q.get("struct") == "1" else (False if q.get("struct") == "0" else None)
                hot_q = True if q.get("hotwords") == "1" else (False if q.get("hotwords") == "0" else None)
                a = np.frombuffer(body, dtype="<f4").astype(np.float32) if body else np.zeros(0, dtype=np.float32)

                if q.get("reset") == "1":
                    _sessions.pop(sid, None)
                    self._json(200, {"ok": True, "text": "", "final": True})
                    return

                st = _sessions.get(sid)
                if st is None or st.get("ep") != ep or (st.get("done") is not None and len(a)):
                    st = {"ep": ep, "off": 0, "at": time.time(), "done": None,
                          "segs": [], "cur": _new_seg()}
                    _sessions[sid] = st
                if st.get("done") is not None:      # 同一段 final 的重试：直接回上次结果
                    self._json(200, st["done"])
                    return
                st["at"] = time.time()
                if off is not None and len(a):
                    total = off + len(a)
                    if total <= st["off"]:
                        a = np.zeros(0, dtype=np.float32)
                    elif off < st["off"]:
                        a = a[st["off"] - off:]
                    st["off"] = max(st["off"], total)
                if len(a):
                    _advance(st, a, hot_q)
                if not final:
                    self._json(200, {"text": _compose(st), "final": False})
                    return

                # 定稿：收尾段 → 等所有段回来 → 拼 → 可选润色
                cur = st["cur"]
                _seg_close(st, cur["audio"].copy(), hot_q)
                st["cur"] = _new_seg()
                parts = []
                for s in st["segs"]:
                    if s["sense"] is None and s["fut"] is not None:
                        try:
                            s["sense"] = s["fut"].result(timeout=180) or ""
                        except Exception:
                            s["sense"] = ""
                    parts.append(s["sense"] or "")
                text = _sense_clean("".join(parts))
                while text.endswith("。。"):
                    text = text[:-1]
                if _norm(text):
                    eff_polish = _LLM_URL and (polish_q is not False if polish_q is None else polish_q)
                    eff_struct = bool(struct_q) and bool(eff_polish)
                    if eff_polish:
                        text = _llm_polish(text, eff_struct)
                text = _trim_edge(text)
                res = {"text": text, "final": True}
                st["done"] = res
                self._json(200, res)
                return

            self._json(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._json(500, {"error": str(e)[:300]})


def _cleanup_loop():
    while True:
        time.sleep(300)
        now = time.time()
        for k, v in list(_sessions.items()):
            if now - v.get("at", 0) > 600:
                _sessions.pop(k, None)


if __name__ == "__main__":
    _load()
    threading.Thread(target=_cleanup_loop, daemon=True).start()

    class Srv(ThreadingHTTPServer):
        request_queue_size = 16
        allow_reuse_address = True

    srv = Srv(("0.0.0.0", PORT), H)
    print("asr server on :%s  model=%s" % (PORT, MODEL_KIND), flush=True)
    srv.serve_forever()
