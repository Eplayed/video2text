# -*- coding: utf-8 -*-
"""同一个 AI 海报列表页，缩略图 vs 原图直接对一遍（同台机器、全新会话、不吃缓存）。

为什么单独做这一条：perf_pages_probe 只有"改完是多少"，没有"改前是多少"，
20125KB→1013KB 这种字节数说服不了人，人要看的是"点进去那一眼等了多久"。
这里把前端的 thumbOf 换成恒等函数（`window.thumbOf = u => u`）就是改前的行为，
其余代码、数据、视口都一样。

跑法：工作台在 15801。  python3 scripts/agent/perf_thumb_ab.py
只读：只点菜单和让页面自己下图，不碰任何按钮。
"""
import sys
import time

BASE = "http://127.0.0.1:15801"
SEL = "#grid-poster"
SHOT_DIR = "output/样稿/2026-10-24-列表缩略图"

from playwright.sync_api import sync_playwright  # noqa: E402


def run_one(browser, label, disable_thumb):
    ctx = browser.new_context(viewport={"width": 1500, "height": 1000})
    pg = ctx.new_page()
    pg.goto(BASE + "/#dashboard", wait_until="domcontentloaded")
    pg.wait_for_selector("#todo-list", timeout=40000)
    if disable_thumb:
        # 必须在页面脚本跑完之后再改：函数声明会在解析时把同名绑定写回去，
        # 用 init_script 抢在前面等于没改（第一版就是这么量出"改前也和改后一样"的）
        pg.evaluate("() => { window.thumbOf = u => u; }")
    time.sleep(2.0)
    since = pg.evaluate("() => performance.now()")
    t0 = time.time()
    pg.evaluate("() => document.getElementById('nav-poster').click()")
    pg.wait_for_function("(s) => { const g = document.querySelector(s);"
                         " return g && g.children.length > 0; }", arg=SEL, timeout=30000)
    cards_ms = int((time.time() - t0) * 1000)
    all_ms = -1
    t1 = time.time()
    # 只等视口里那些：lazy 的图本来就不该在视口外下载，全量当分母会一直等不到
    all_done = ("(s) => { const g = document.querySelector(s) || {querySelectorAll: () => []};"
                " const a = Array.from(g.querySelectorAll('img'))"
                ".filter(i => { const r = i.getBoundingClientRect();"
                " return r.top < innerHeight && r.bottom > 0; });"
                " return a.length > 0 && a.every(i => i.complete && i.naturalWidth > 0); }")
    while time.time() - t1 < 40:
        if pg.evaluate(all_done, SEL):
            all_ms = int((time.time() - t0) * 1000)
            break
        time.sleep(0.2)
    res = pg.evaluate("""(a) => performance.getEntriesByType('resource')
        .filter(e => e.responseEnd > a.since && e.name.includes('/media/'))
        .map(e => ({u: e.name.replace(location.origin,''), kb: Math.round((e.transferSize||e.encodedBodySize||0)/1024)}))""",
        {"since": since})
    info = pg.evaluate("""(s) => { const a = Array.from((document.querySelector(s)||{querySelectorAll:()=>[]}).querySelectorAll('img'));
        return {n: a.length, px: a.reduce((t,i)=>t+i.naturalWidth*i.naturalHeight, 0),
                w: a.slice(0,1).map(i=>i.naturalWidth)[0] || 0}; }""", SEL)
    pg.screenshot(path="%s/列表-%s.png" % (SHOT_DIR, label))
    print("%-10s 卡片 %d ms｜整页图到齐 %d ms｜/media %d 张共 %dKB（其中走缩略图 %d 张）"
          "｜实际像素宽 %d｜解码后位图 %.0f MB"
          % (label, cards_ms, all_ms, len(res), sum(r["kb"] for r in res),
             len([r for r in res if "w=" in r["u"]]), info["w"],
             info["px"] * 4 / 1048576.0))
    ctx.close()
    return cards_ms, all_ms, sum(r["kb"] for r in res), info["px"]


def main():
    import os
    os.makedirs(SHOT_DIR, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        a = run_one(b, "原图(改前)", True)
        c = run_one(b, "缩略图(改后)", False)
        d = run_one(b, "缩略图(第二次)", False)   # 服务端缩略图缓存已热
        b.close()
    print("\n判定：进这一页等图到齐 改前 %d ms → 改后 %d ms（缓存已热 %d ms）"
          % (a[1], c[1], d[1]))
    print("      下载量 %dKB → %dKB｜浏览器解码的像素量 %.1f 倍差"
          % (a[2], c[2], a[3] / max(1.0, c[3])))
    if a[1] < 0 or c[1] < 0:
        print("      ✗ 有一趟没在 40 秒内等到全部图片，别拿这组数下结论")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
