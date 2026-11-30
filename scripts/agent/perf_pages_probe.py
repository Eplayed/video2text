# -*- coding: utf-8 -*-
"""工作台五个列表页「第一次点进去」为什么慢：真浏览器量，每页都开全新会话（不吃缓存）。

分开量三段，才知道该动哪一头：
  ① 接口：点下去到数据回来多少毫秒、响应体多大
  ② 渲染：数据回来到列表出现卡片、再到节点数稳定（主线程有没有被长任务卡住）
  ③ 图片：卡片里挂了多少张图、一共多少字节、画完要多久（最容易藏耗时的一头）

耗时一律读浏览器自己的 Resource Timing（performance.getEntriesByType('resource')），
不拿探针收到的事件时间相减——那是 Playwright 同步 API 的投递延迟，
上一版就是这么把 /api/todo 的 110ms 量成 1528ms 的（五个接口全被同一个 1.5s 假象盖住）。

跑法：工作台要在 15801 上。  python3 scripts/agent/perf_pages_probe.py
只读：只点左侧菜单，不点任何会改数据的按钮。
"""
import sys
import time

BASE = "http://127.0.0.1:15801"
PAGES = [("素材库", "nav-videos", "#grid-videos"),
         ("整理稿", "nav-summaries", "#grid-summaries"),
         ("AI海报", "nav-poster", "#grid-poster"),
         ("头条图文", "nav-toutiao", "#grid-toutiao"),
         ("公众号图文", "nav-wechat", "#grid-wechat")]

from playwright.sync_api import sync_playwright  # noqa: E402

# 只统计点完菜单之后才发的请求（按 responseEnd 落在起点之后筛）
RES_JS = """(a) => {
    const since = a.since;
    const rs = performance.getEntriesByType('resource')
        .filter(e => e.responseEnd > since && !e.name.includes('favicon'))
        .map(e => ({u: e.name.replace(location.origin, ''), kind: e.initiatorType,
                    dur: Math.round(e.duration), ttfb: Math.round(e.responseStart - e.startTime),
                    kb: Math.round((e.transferSize || e.encodedBodySize || 0) / 1024)}));
    return rs;
}"""


def measure(pg, name, nav, sel):
    pg.goto(BASE + "/#dashboard", wait_until="domcontentloaded")
    pg.wait_for_selector("#todo-list", timeout=40000)
    time.sleep(2.0)                    # 让首页那几发请求走完，别算到这页头上
    since = pg.evaluate("() => performance.now()")
    t0 = time.time()
    pg.evaluate("(id) => document.getElementById(id).click()", nav)
    cards_ms = -1
    try:
        pg.wait_for_function("(s) => { const g = document.querySelector(s);"
                             " return g && g.children.length > 0; }", arg=sel, timeout=30000)
        cards_ms = int((time.time() - t0) * 1000)
    except Exception:
        pass
    prev, stable, t1 = -1, 0, time.time()
    while time.time() - t1 < 20:
        n = pg.evaluate("(s) => { const g = document.querySelector(s);"
                        " return g ? g.querySelectorAll('*').length : -1; }", sel)
        if n == prev:
            stable += 1
            if stable >= 4:
                break
        else:
            stable, prev = 0, n
        time.sleep(0.12)          # 采样间隔就是这一列的下限，别把它读成页面耗时
    settle_ms = int((time.time() - t0) * 1000)
    info = pg.evaluate("""(s) => {
        const g = document.querySelector(s) || {children:[], querySelectorAll:()=>[]};
        const imgs = Array.from(g.querySelectorAll('img'));
        return {cards: g.children.length, nodes: g.querySelectorAll('*').length,
                dom: document.getElementsByTagName('*').length,
                imgs: imgs.length, lazy: imgs.filter(i => i.loading==='lazy').length,
                loaded: imgs.filter(i => i.complete && i.naturalWidth>0).length,
                long: (window.__lt || []).slice(-6)};
    }""", sel)
    t2 = time.time()
    # 只等"在视口里的那几张"画完：标了 lazy 的图本来就不该在视口外下载，
    # 拿全量当分母会一直等不到，上一版就是这么把素材库那一页读成"9.5 秒没画完"。
    vis_js = ("(s) => { const a = Array.from((document.querySelector(s)"
              "||{querySelectorAll:()=>[]}).querySelectorAll('img'))"
              ".filter(i => {const r=i.getBoundingClientRect();"
              " return r.top < innerHeight && r.bottom > 0; });"
              " return a.length ? (a.filter(i=>i.complete&&i.naturalWidth>0).length+'/'+a.length) : '全'; }")
    while time.time() - t2 < 8:
        done = pg.evaluate(vis_js, sel)
        if done == "全" or done.split("/")[0] == done.split("/")[1]:
            break
        time.sleep(0.3)
    all_ms = int((time.time() - t0) * 1000)
    res = [r for r in pg.evaluate(RES_JS, {"since": since})]
    api = [r for r in res if r["u"].startswith("/api")]
    media = [r for r in res if r["u"].startswith("/media")]
    thumb = [r for r in media if "w=" in r["u"]]
    remote = [r for r in res if r["u"].startswith("http")]
    slow = sorted(res, key=lambda r: -r["dur"])[:5]
    top = sorted(api, key=lambda r: -r["kb"])[:2]
    print("\n── %s ──" % name)
    print("   接口 %d 发共 %dKB（最大 %s = %dKB/%dms）｜卡片出现 %d ms｜渲染稳定 %d ms｜含图片全画完 %d ms"
          % (len(api), sum(r["kb"] for r in api),
             (top[0]["u"][:38] if top else "-"),
             (top[0]["kb"] if top else 0), (top[0]["dur"] if top else 0),
             cards_ms, settle_ms, all_ms))
    print("   卡片 %d 张｜列表内节点 %d｜全站节点 %d｜卡片里 img %d 张（标 lazy %d、已回 %d）"
          "｜/media %d 个 %dKB（走缩略图 %d 个）｜站外远程图 %d 个 %dKB"
          % (info["cards"], info["nodes"], info["dom"], info["imgs"], info["lazy"],
             info["loaded"], len(media), sum(r["kb"] for r in media), len(thumb),
             len(remote), sum(r["kb"] for r in remote)))
    print("   最慢 5 发：%s" % " ".join("%dms/%dKB %s" % (r["dur"], r["kb"], r["u"][:40]) for r in slow))
    if info["long"]:
        print("   主线程长任务(ms)：%s  ← 这段人眼看着就是「卡一下」" % info["long"])
    return (name, cards_ms, settle_ms, all_ms, info,
            sum(r["kb"] for r in media) + sum(r["kb"] for r in remote),
            len(media) + len(remote), sum(r["kb"] for r in api))


def main():
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        for name, nav, sel in PAGES:
            pg = b.new_page(viewport={"width": 1500, "height": 1000})
            pg.add_init_script("""(() => { window.__lt = [];
                if (performance.setResourceTimingBufferSize) performance.setResourceTimingBufferSize(5000);
                if ('PerformanceLongTaskTiming' in window) {
                  new PerformanceObserver(l =>
                    l.getEntries().forEach(e => window.__lt.push(Math.round(e.duration))))
                    .observe({entryTypes: ['longtask']});
                } })();""")
            try:
                rows.append(measure(pg, name, nav, sel))
            finally:
                pg.close()
        b.close()
    print("\n================ 汇总（首次进入这一页）================")
    print("%-10s %8s %8s %10s %6s %14s %10s" % ("页", "卡片ms", "稳定ms", "全画完ms", "卡片", "图片量", "接口KB"))
    for name, c, s, a, info, kb, n, apikb in rows:
        print("%-10s %8d %8d %10d %6d %9dKB/%d张 %9dKB"
              % (name, c, s, a, info["cards"], kb, n, apikb))
    return 0


if __name__ == "__main__":
    sys.exit(main())
