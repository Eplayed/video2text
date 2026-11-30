#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量补「好赛雷切片」咨询类视频的口播文案。

沿用 output/research-haosailei-20261021/ 已有的落盘格式：
  audio.m4a / audio.info.json / segments.json / transcript.txt / asr-meta.json
并把 sha256 追加进 evidence-manifest.json，跟前面 6 条对齐。

用法：
  python3 -u scripts/batch_asr_haosailei.py            # 跑还没做的
  python3 -u scripts/batch_asr_haosailei.py --list     # 只看要跑哪些
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

os.environ.setdefault("OMP_NUM_THREADS", str(min(4, os.cpu_count() or 4)))
# faster-whisper 在这台机器上和已加载的 libiomp5 冲突，项目里 main.py 也是这么绕的
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
OUT = os.path.join(BASE, "output", "research-haosailei-20261021")
MANIFEST = os.path.join(OUT, "evidence-manifest.json")

# 咨询/答疑类（旅游探店唱歌闲聊这类不要，40 小时音频里只有一小时是"别人问他问题"）
WANT = [
    ("BV1bdJe6aExe", ""),  # 占位，按标题匹配
]
TITLES = [
    "十年出纳履历太难看",
    "大一月入十几万膨胀了",
    "医药代表还能干吗",
    "老板夫妻离婚分家",
    "土木应届生三选一",
    "保险销售无底线",
    "刚过本科线想学大模型",
    "兄弟被他发小绿了",
    "聊B友爱让主播锐评",
    "勇闯被投医院",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cookie_file():
    """yt-dlp 只认 Netscape cookies.txt，--add-header Cookie 会被 B 站 412 挡掉。"""
    out = os.path.join(BASE, "config", "bilibili_cookies.txt")
    if os.path.isfile(out) and "SESSDATA" in open(out, encoding="utf-8").read():
        return out
    src = None
    for name in ("config.env.local", "config.env.local.bak-20261019-cookie"):
        p = os.path.join(BASE, "config", name)
        if not os.path.isfile(p):
            continue
        for line in open(p, encoding="utf-8"):
            if line.strip().startswith("BILIBILI_COOKIE") and "SESSDATA" in line:
                src = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                break
        if src:
            break
    if not src:
        raise SystemExit("没找到 B 站 cookie（config/config.env.local 的 BILIBILI_COOKIE，必须含 SESSDATA）")
    lines = ["# Netscape HTTP Cookie File", "# 由脚本从 config.env.local 生成，凭据文件，别提交\n"]
    for kv in src.split("; "):
        if "=" not in kv:
            continue
        n, v = kv.split("=", 1)
        n, v = n.strip(), v.strip()
        sec = "TRUE" if n in ("SESSDATA", "bili_jct", "DedeUserID", "buvid3", "b_nut") else "FALSE"
        lines.append(f".bilibili.com\tTRUE\t/\t{sec}\t1893456000\t{n}\t{v}")
    open(out, "w").write("\n".join(lines) + "\n")
    return out


UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36")


def download(bvid, ck, src):
    d = os.path.join(OUT, bvid)
    os.makedirs(d, exist_ok=True)
    url = f"https://www.bilibili.com/video/{bvid}"
    audio = os.path.join(d, "audio.m4a")
    info = os.path.join(d, "audio.info.json")
    if not (os.path.isfile(audio) and os.path.getsize(audio) > 10000):
        cmd = ["yt-dlp", "-f", "bestaudio/best", "--no-playlist", "--cookies", ck,
               "--user-agent", UA, "--referer", "https://www.bilibili.com/",
               "-o", audio, "--write-info-json", "--no-write-playlist-metafiles",
               url]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if not os.path.isfile(audio):
            for cand in (audio + ".m4a", audio + ".mp4", os.path.join(d, bvid + ".m4a")):
                if os.path.isfile(cand):
                    os.replace(cand, audio)
                    break
        if not os.path.isfile(audio):
            return None, f"下载失败: {r.stderr[-240:]}"
    meta = {}
    for cand in (os.path.join(d, bvid + "-info.json"), info):
        if os.path.isfile(cand):
            try:
                meta = json.load(open(cand))
                if cand != info:
                    json.dump(meta, open(info, "w"), ensure_ascii=False)
                    os.remove(cand)
                break
            except Exception:
                pass
    return meta, None


def targets(all_mode=False, bvids=None):
    import sqlite3
    c = sqlite3.connect(os.path.join(BASE, "output", "video2text.db"))
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "select aweme_id,title,duration_sec,published_at from videos "
        "where author='好赛雷切片' order by published_at desc")]
    picked = []
    for r in rows:
        done = os.path.join(OUT, r["aweme_id"], "transcript.txt")
        if bvids is not None:
            hit = r["aweme_id"] in bvids
        else:
            hit = all_mode or any(t in r["title"] for t in TITLES)
        if hit and not os.path.isfile(done):
            picked.append(r)
    if bvids is not None:
        found = {r["aweme_id"] for r in rows}
        missing = sorted(bvids - found)
        if missing:
            print(f"注意：{len(missing)} 个 bvid 不在库里（作者不是「好赛雷切片」）：{' '.join(missing)}")
    return picked


def transcribe(bvid, src):
    d = os.path.join(OUT, bvid)
    audio = os.path.join(d, "audio.m4a")
    from faster_whisper import WhisperModel
    model = transcribe.model
    if model is None:
        model = transcribe.model = WhisperModel("small", device="cpu", compute_type="int8")
    try:
        from src import asr_fix
    except ImportError:
        import asr_fix
    hot = asr_fix.hotwords()
    t0 = time.time()
    segments, info = model.transcribe(audio, language="zh", vad_filter=True,
                                      beam_size=1, initial_prompt=hot or None)
    segs = [{"start": float(s.start), "end": float(s.end), "text": s.text} for s in segments]
    trad, fixed = asr_fix.normalize(segs)
    el = time.time() - t0

    def clock(x):
        x = int(x)
        return f"{x // 3600}:{x % 3600 // 60:02d}:{x % 60:02d}" if x >= 3600 else f"{x // 60:02d}:{x % 60:02d}"
    with open(os.path.join(d, "transcript.txt"), "w", encoding="utf-8") as f:
        for s in segs:
            f.write(f"[{clock(s['start'])}] {s['text'].strip()}\n")
    json.dump(segs, open(os.path.join(d, "segments.json"), "w"), ensure_ascii=False, indent=1)
    dur = float(getattr(info, "duration", 0) or 0)
    meta = {"model": "faster-whisper-small", "compute": "cpu-int8", "duration": dur,
            "segment_count": len(segs), "elapsed": round(el, 1),
            "date": time.strftime("%Y-%m-%d"), "source_url": src,
            "t2s_chars": trad, "term_fixed": fixed,
            "review": "ASR，未逐句人工听校"}
    json.dump(meta, open(os.path.join(d, "asr-meta.json"), "w"), ensure_ascii=False, indent=1)
    return meta


transcribe.model = None


def append_manifest(bvid, meta, src):
    d = os.path.join(OUT, bvid)
    man = json.load(open(MANIFEST)) if os.path.isfile(MANIFEST) else []
    if any(x.get("bvid") == bvid for x in man):
        return
    files = {}
    for fn in ("audio.m4a", "audio.info.json", "transcript.txt", "segments.json", "asr-meta.json"):
        p = os.path.join(d, fn)
        if os.path.isfile(p):
            files[fn] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    man.append({"bvid": bvid, "uploader_id": "59346044", "uploader": "好赛雷切片",
                "title": meta.get("title", ""), "source_url": src,
                "duration_sec": meta.get("duration"), "retrieved_date": time.strftime("%Y-%m-%d"),
                "last_segment_end": meta.get("duration"), "files": files})
    json.dump(man, open(MANIFEST, "w"), ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--all", action="store_true", help="该账号所有还没文案的都跑")
    ap.add_argument("--from-file", help="只跑文件里列的 bvid（每行一个，# 开头忽略）")
    args = ap.parse_args()
    bvids = None
    if args.from_file:
        bvids = {ln.strip() for ln in open(args.from_file, encoding="utf-8")
                 if ln.strip() and not ln.startswith("#")}
        print(f"名单 {args.from_file}：{len(bvids)} 个 bvid")
    todo = targets(args.all, bvids)
    print(f"待补文案 {len(todo)} 条，音频合计 {sum(r['duration_sec'] or 0 for r in todo)/3600:.1f} 小时")
    for r in todo:
        print(f"  {r['published_at']} {(r['duration_sec'] or 0)/60:6.1f}分 {r['title']}")
    if args.list:
        return
    ck = cookie_file()
    src = os.path.basename(ck)
    print(f"cookie 文件 {ck}")
    for i, r in enumerate(todo, 1):
        bvid, url = r["aweme_id"], f"https://www.bilibili.com/video/{r['aweme_id']}"
        t0 = time.time()
        meta, err = download(bvid, ck, src)
        if err:
            print(f"[{i}/{len(todo)}] {bvid} {err}", flush=True)
            continue
        m = transcribe(bvid, url)
        m["title"] = r["title"]
        append_manifest(bvid, m, url)
        txt = open(os.path.join(OUT, bvid, "transcript.txt"), encoding="utf-8").read()
        print(f"[{i}/{len(todo)}] {bvid} 《{r['title'][:28]}》 "
              f"音频{m['duration']/60:.1f}分 → 用时{time.time()-t0:.0f}s，{m['segment_count']}段/{len(txt)}字 "
              f"繁转简{m['t2s_chars']} 术语回改{m['term_fixed']}", flush=True)
    print("全部完成", flush=True)


if __name__ == "__main__":
    main()
