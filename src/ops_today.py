"""首页运营入口。选题沿用排产匹配，稿件和出图沿用各渠道产线。"""
import datetime as dt
import re
import unicodedata

from . import content_store, frame_pool, plan_brief, plan_series, supplements


_CONTEXT_TERMS = re.compile(
    "魔兽世界|魔兽|无限服|测试服|国服|正式服|攻略|实测|猎人|术士|法师|牧师|"
    "战士|盗贼|圣骑士|萨满|德鲁伊"
)


def topic_overlap(main_title, supplement_title):
    """游戏、服务器或职业相同，还要有具体机制、事件或操作的交集。"""
    return any(len(_CONTEXT_TERMS.sub("", part)) >= 3
               for part in supplements.strong_fragments(main_title, supplement_title))


def material(video):
    entry = {"video_id": video["id"], "title": video["title"], "author": video["author"],
             "date": (video.get("published_at") or "")[:10], "sheet": video["source_sheet"],
             "row": video["source_row"]}
    if video.get("version_note"):
        entry["version_note"] = video["version_note"]
    return entry


def standalone_topic(key, title, videos, reason, *, custom=False, summary_id=None):
    return {"slot_key": key, "title": title, "form": "guide", "angle": "", "boundary": "",
            "reason": reason, "stage": "已有整合稿" if summary_id else "有候选",
            "summary_id": summary_id, "has_package": False, "task_error": "", "task_error_at": "",
            "materials": [material(v) for v in videos], "candidate_id": None,
            "standalone": True, "custom": custom}


def recent_videos(db_path, today, excluded, limit):
    if limit <= 0:
        return []
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=plan_brief.FRESH_DAYS)).isoformat()
    conn = content_store.open_readonly(db_path)
    try:
        owner = plan_series.douyin_owner_map(conn)
        rows = conn.execute(
            "SELECT id, source_sheet, source_row, title, author, published_at, category, game,"
            " source, author_sec_uid, substr(transcript, 1, 1200) AS tr FROM videos"
            " WHERE published_at >= ? AND published_at < ? AND length(trim(transcript)) >= ?"
            " ORDER BY published_at DESC, id DESC",
            (start, (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat(), plan_series.MIN_TL))
        results = []
        for entry in rows:
            v = dict(entry)
            if not v["title"] or v["id"] in excluded:
                continue
            sheet = v["source_sheet"] or ""
            verdict, _ = plan_series.forever_call(v["title"], v["author"], v["tr"], sheet)
            if verdict == "off":
                continue
            if "正式服" in v["title"] and plan_series.forever_call(v["title"], "", "", sheet)[0] != "yes":
                continue
            if plan_series.level1_ok(sheet, v["category"], verdict, v["game"], owner=owner, row=v)[0]:
                results.append(v)
                if len(results) == limit:
                    break
        return results
    finally:
        conn.close()


_FOREVER_NAME = re.compile(r"魔兽(?:世界)?[:：\s]*无限(?:服)?|(?:wow[:：\s]*)?forever|无限服", re.I)
_TEST_BUILD = re.compile(r"闭测|内测|测试服|[ab]\s*测|ptr|beta", re.I)
_VERSION_HISTORY = re.compile(r"旧版|公测前|开服前瞻|开服前预测")
_EXPIRED_TITLE = re.compile(r"已失效|已过期|不再适用")
_RECENT_QUERY = re.compile(r"最新|近期|最近|当前版本|现版本|本周|今天|今日|现在")
_SEARCH_FRESH_DAYS = 14
_FACTIONS = ("部落", "联盟")
_LEVELING = ("练级", "升级", "冲级")
_LEVEL_RANGE = re.compile(r"(?<!\d)(\d{1,2})\s*级?\s*[-~至到]\s*(\d{1,2})(?!\d)\s*级?")
_LEVEL_POINT = re.compile(r"(?<!\d)(\d{1,2})\s*级")
_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-", "－": "-", "〜": "~"})
_SEARCH_SPLIT = re.compile(
    r"[\s，、；：？！。,:;!?/]+|怎么|怎样|如何|哪里|在哪|去哪|是什么|有哪些|值得")
_QUERY_PREFIX = re.compile(r"^(?:获得|获取|领取|想要|帮我|拿|找|查|领)+")


def _search_text(value):
    return unicodedata.normalize("NFKC", value or "").translate(_DASHES).casefold()


def _level_match(text, bounds):
    """优先同一区间，其次覆盖范围，再其次可作为部分等级的素材。"""
    ranges = [tuple(map(int, match.groups())) for match in _LEVEL_RANGE.finditer(text)
              if "级" in match.group()]
    low, high = bounds
    if bounds in ranges:
        return 3
    if any(a <= low and b >= high for a, b in ranges):
        return 2
    if any(max(a, low) < min(b, high) for a, b in ranges):
        return 1
    if not ranges and any(low <= int(n) < high for n in _LEVEL_POINT.findall(text)):
        return 1
    return 0


def search_topic(db_path, theme, limit=12):
    """从有转写的视频检索自然语言选题，在排序后截取结果。"""
    query = _search_text(theme)
    forever = bool(_FOREVER_NAME.search(query))
    factions = tuple(name for name in _FACTIONS if name in query)
    testing = bool(_TEST_BUILD.search(query))
    prefer_recent = bool(_RECENT_QUERY.search(query))
    today = plan_series.cn_now().date().toordinal()
    leveling = any(word in query for word in _LEVELING)
    interval = next((match for match in _LEVEL_RANGE.finditer(query)
                     if leveling or "级" in match.group()), None)
    bounds = tuple(sorted(map(int, interval.groups()))) if interval else None
    topic = query[:interval.start()] + " " + query[interval.end():] if interval else query
    remaining = _FOREVER_NAME.sub(" ", topic)
    remaining = _RECENT_QUERY.sub(" ", _TEST_BUILD.sub(" ", remaining))
    for word in (*factions, *(_LEVELING if leveling else ())):
        remaining = remaining.replace(word, " ")
    terms = []
    for part in _SEARCH_SPLIT.split(remaining):
        part = _QUERY_PREFIX.sub("", part)
        if leveling:
            part = re.sub(r"(?:攻略|指南|路线|教程)$", "", part)
        if len(part) >= 2 and part not in terms:
            terms.append(part)
    groups = [(word,) for word in terms[:8]]
    if leveling:
        groups.append(_LEVELING)

    conn = content_store.open_readonly(db_path)
    hits = []
    try:
        sheets = ",".join("?" for _ in supplements.VIDEO_SHEETS)
        rows = conn.execute(
            "SELECT id, title, author, published_at, source_sheet, source_row, game, ai_tags, transcript"
            " FROM videos WHERE source_sheet IN (" + sheets + ") AND length(trim(transcript)) > 0",
            supplements.VIDEO_SHEETS)
        for row in rows:
            title = _search_text(row["title"])
            body = _search_text(row["transcript"])
            head = title + "\n" + _search_text(row["ai_tags"])
            text = head + "\n" + body
            exact = query in text
            if forever:
                verdict = plan_series.forever_call(title, row["author"], body, row["source_sheet"])[0]
                if verdict == "off" or (verdict != "yes" and not _FOREVER_NAME.search(row["game"] or "")):
                    continue
            if factions and not all(name in text for name in factions):
                continue
            if len(factions) == 1 and any(name not in factions and name + "专属" in title for name in _FACTIONS):
                continue
            levels = _level_match(text, bounds) if bounds else 0
            if bounds and not levels and not exact:
                continue
            if leveling and not any(word in text for word in _LEVELING):
                continue
            matched = sum(any(word in text for word in group) for group in groups)
            if groups and not matched and not exact:
                continue
            if not (groups or factions or bounds or exact or forever or testing):
                continue
            title_matches = sum(any(word in title for word in group) for group in groups)
            title_level = _level_match(title, bounds) if bounds else 0
            test_material = bool(_TEST_BUILD.search(title))
            expired = bool(_EXPIRED_TITLE.search(title))
            history = bool(_VERSION_HISTORY.search(title))
            published_day = plan_series._day_ordinal(row["published_at"])
            recent = 0 <= today - published_day <= _SEARCH_FRESH_DAYS
            relevance = (query in title, exact, matched, title_matches, title_level, levels,
                         sum(name in title for name in factions))
            priority = (not expired, test_material == testing, not history)
            if prefer_recent:
                fresh_score = (recent, matched, title_matches, bool(title_level), published_day)
                score = priority + fresh_score + relevance + (row["id"],)
            else:
                score = priority + relevance + (published_day, row["id"])
            video = {column: row[column] for column in
                     ("id", "title", "author", "published_at", "source_sheet", "source_row")}
            if expired:
                video["version_note"] = "标题注明失效，核对更新说明"
            elif test_material:
                video["version_note"] = "测试期资料，核对当前版本"
            elif history:
                video["version_note"] = "涉及旧版或开服前信息，核对适用范围"
            elif not published_day:
                video["version_note"] = "发布日期不明"
            elif not recent:
                video["version_note"] = "发布时间较早，核对适用版本"
            hits.append((score, video))
    finally:
        conn.close()
    hits.sort(key=lambda hit: hit[0], reverse=True)
    return [video for _, video in hits[:limit]]


def recommend(board, package_for, used=()):
    """只推荐已有明确素材或在制稿件的可采用题位。"""
    today = board["today"]
    channel = board["channel"]
    day = dt.date.fromisoformat(today).toordinal()
    cutoff = day - plan_brief.FRESH_DAYS
    legacy_dates = {item["id"]: item["date"] for item in plan_brief.load_data()["items"]}
    frames_available = {}
    items = []
    for slot in board["slots"]:
        if slot["published"] or slot["pending_review"] or not slot["adoptable"]:
            continue
        key = slot["slot_key"]
        scheduled_date = legacy_dates.get(key)
        task = slot["task"] or {}
        form = task.get("form") or slot["form"]
        if form not in ("guide", "mix") or (scheduled_date and scheduled_date > today):
            continue
        sid = task.get("summary_id")
        package = package_for(sid, channel) if sid else None
        rows = slot["adopted_rows"]
        priority = 2
        custom = key.startswith("topic-") and slot.get("origin") == "today"
        reason = "自定义选题 · 已选素材合稿" if custom and len(rows) > 1 else (
            "自定义选题" if custom else "继续处理排产表中已采用的素材")
        if package:
            priority, reason = 1, "已有图文包，先查看成品与审核结果"
        elif not rows:
            if task:
                # 人清空过采用清单，交回排产表重新选。
                continue
            fresh = []
            for row in slot["candidates"]:
                material_day = plan_series._day_ordinal(row["date"])
                if row["video_id"] in used or not cutoff <= material_day <= day:
                    continue
                hits = plan_series._match_terms(slot["keywords"], row["title"], "", "")
                aid = str(row.get("aweme_id") or "").strip()
                if not hits or not aid:
                    continue
                if aid not in frames_available:
                    frames_available[aid] = bool((frame_pool.load(aid) or {}).get("frames"))
                if not frames_available[aid]:
                    continue
                # 优先具体的标题命中，避免转写顺带一提就被当作成稿的主要依据。
                score = (sum(len(word.replace(" ", "")) for word in hits),
                         material_day, int(row.get("nk") or 0))
                fresh.append((score, row, hits))
            if not fresh:
                continue
            _, row, hits = max(fresh, key=lambda match: match[0])
            rows = [row]
            priority = 0
            reason = "近期素材标题命中「%s」" % "、".join(hits)
        stage = "待审图文" if package else slot["stage_label"]
        if sid and not package:
            stage = "已有整合稿"
        task_error = ""
        if not sid and task.get("status") in ("failed", "aborted"):
            task_error = task.get("error") or "上次整合稿生成未完成"
            stage = "整合稿中断" if task["status"] == "aborted" else "整合稿失败"
        item = {
            "slot_key": key,
            "title": (rows[0]["title"] if priority == 0 else task.get("title") or slot["title"]),
            "form": form, "angle": "" if priority == 0 else slot.get("angle") or "",
            "boundary": slot.get("boundary") or "", "reason": reason,
            "stage": stage, "summary_id": sid, "has_package": bool(package),
            "task_error": task_error,
            "task_error_at": (task.get("updated_at") or "") if task_error else "",
            "materials": [{k: r.get(k) for k in ("video_id", "title", "author", "date",
                                                 "sheet", "row")} for r in rows],
            "candidate_id": rows[0]["video_id"] if priority == 0 else None,
            "custom": custom,
        }
        date = max((plan_series._day_ordinal(r["date"]) for r in rows), default=0)
        items.append(((priority, bool(priority == 0 and not scheduled_date),
                       -date, key), item))
    ordered = []
    seen = set()
    for _, item in sorted(items, key=lambda pair: pair[0]):
        candidate = item["candidate_id"]
        if candidate and candidate in seen:
            continue
        if candidate:
            seen.add(candidate)
        ordered.append(item)
    return ordered


def source_overview(tasks):
    """同一个账号可能属于多个定时任务，成员回执只显示一次。"""
    labels = {"douyin": "抖音", "bilibili": "B 站", "wechat": "公众号 RSS"}
    by_platform = {}
    sources = []
    for task in tasks:
        if task.get("kind") == "source":
            sources.append({"label": task.get("source_label") or task["name"],
                            "at": task["last_run"], "status": task["last_status"],
                            "note": task["last_note"], "members": []})
        for member in task["members"]:
            by_platform.setdefault(member["platform"], {})[member["id"]] = member
    for platform, group in by_platform.items():
        members = sorted(group.values(), key=lambda m: m["synced_at"], reverse=True)
        failed = [m for m in members if any(token in m["sync_note"]
                  for token in ("失败", "异常", "拒绝", "未配置", "过期"))]
        at = members[0]["synced_at"]
        if len(failed) == len(members):
            status, note = "error", "%d 个订阅最近一次拉取失败" % len(failed)
        elif failed:
            status, note = "error", "%d/%d 个订阅最近一次拉取失败" % (len(failed), len(members))
        elif at:
            status, note = "logged", "%d 个订阅有同步记录" % sum(bool(m["synced_at"]) for m in members)
        else:
            status, note = "", "暂无同步记录"
        sources.append({"label": labels.get(platform, platform), "at": at,
                        "status": status, "note": note, "members": members})
    return sources


# ─── 2026-11-29 排产分工：70% A类（热点/职业强度/团本新机制）+ 30% B类（单副本长尾词条）───
_A_TIER_RE = re.compile(
    r"蓝贴|热修|更新|加强|削弱|改动|团本|12月|12\.10|海加尔|奥妮克希亚|深穴|黑龙|门任务|"
    r"直升|超模|伤害|排行|梯度|T0|T1|9职业|九职业|全职业|各职业|套装|制造业|人口普查|"
    r"60级|团前|BiS|种族天赋|战场|物价|节奏|大改|魔改|重做|机制|曝光|全新|史诗级|新形态|极品|必带|最强|第一|领先",
    re.I,
)
_B_TIER_RE = re.compile(
    r"无限冒险笔记|副本任务与专属掉落|领主大厅|洛丹伦废墟|挖掘场|沉没之城|达拉然|克罗多克|"
    r"死亡矿井|哀嚎洞穴|影牙城堡|怒焰裂谷|血色修道院|玛拉顿|祖尔法拉克|诺莫瑞根|剃刀|"
    r"监狱|黑暗深渊|奥达曼|沉没的神庙|单刷|隐藏任务|宏命令|插件|接取坐标|路线",
    re.I,
)


def classify_topic_tier(title, *, form="", reason="", slot_key=""):
    """基于 2026-11-29 公众号+头条号周度实测数据划分 A/B 类排产等级。"""
    t = str(title or "")
    sk = str(slot_key or "")
    if sk.startswith("grimoire-"):
        tier = "B"
    elif _A_TIER_RE.search(t):
        tier = "A"
    elif _B_TIER_RE.search(t):
        tier = "B"
    elif form == "mix":
        tier = "A"
    else:
        tier = "A" if any(k in str(reason or "") for k in ("热点", "团本", "版本", "蓝贴")) else "B"

    if tier == "A":
        return {
            "tier": "A",
            "tier_label": "A类 · 热点/职业强度（70%主力）",
            "publish_advice": "公众号可开群发通知（每日限1篇）+ 同步发头条号「微头条」",
            "notify_recommended": True,
            "toutiao_recommended": True,
        }
    return {
        "tier": "B",
        "tier_label": "B类 · 副本/长尾词条（30%蓄水）",
        "publish_advice": "公众号建议关闭群发通知（静默吃搜一搜长尾），不发头条号",
        "notify_recommended": False,
        "toutiao_recommended": False,
    }


def enrich_topic_tier(topic):
    """给单条今日选题注入 A/B 分级、发布建议与 ≤20 字小绿书短标题。"""
    if not isinstance(topic, dict):
        return topic
    meta = classify_topic_tier(
        topic.get("title") or "",
        form=topic.get("form") or "",
        reason=topic.get("reason") or "",
        slot_key=topic.get("slot_key") or "",
    )
    topic.update(meta)
    try:
        from . import wechat_mp_publisher
        topic["short_title"] = wechat_mp_publisher.make_short_title(topic.get("title") or "", 20)
    except Exception:
        topic["short_title"] = str(topic.get("title") or "")[:20]
    return topic


def allocate_ab_topics(topics, total=5, a_ratio=0.7):
    """按目标 70% A类 / 30% B类从候选池中配额选取今日选题，A类排前、B类排后。"""
    pool = [enrich_topic_tier(t) for t in (topics or [])]
    a_pool = [t for t in pool if t.get("tier") == "A"]
    b_pool = [t for t in pool if t.get("tier") != "A"]

    target_total = max(1, int(total or 5))
    target_a = max(1, min(target_total, int(round(target_total * float(a_ratio)))))
    target_b = max(0, target_total - target_a)

    picked_a = a_pool[:target_a]
    picked_b = b_pool[:target_b]
    # 某类候选不足时用另一类补齐配额
    rem_a = a_pool[len(picked_a):]
    rem_b = b_pool[len(picked_b):]
    while len(picked_a) + len(picked_b) < target_total and (rem_a or rem_b):
        if rem_a:
            picked_a.append(rem_a.pop(0))
        elif rem_b:
            picked_b.append(rem_b.pop(0))

    selected = picked_a + picked_b
    n_total = len(selected)
    n_a = len(picked_a)
    n_b = len(picked_b)
    summary = {
        "target_a_pct": int(round(a_ratio * 100)),
        "target_b_pct": 100 - int(round(a_ratio * 100)),
        "actual_a": n_a,
        "actual_b": n_b,
        "actual_a_pct": int(round(100.0 * n_a / n_total)) if n_total else 0,
        "actual_b_pct": int(round(100.0 * n_b / n_total)) if n_total else 0,
        "pool_a": len(a_pool),
        "pool_b": len(b_pool),
        "total": n_total,
        "daily_notify_cap": 1,
    }
    return selected, summary


# ─── 2026-11-30 NGA 社区热议（A类高互动/微头条利器）+ 跳过管理 ───
import glob as _glob
import json as _json
import os as _os
from pathlib import Path as _Path

_DISMISS_FILE = "today_dismissed.json"
_NGA_DATA_DEFAULT = _os.path.expanduser("~/.nga/data")
_NGA_BASE_URL = "https://bbs.nga.cn/read.php?tid=%s"

_NGA_NOISE_RE = re.compile(
    r"招募|公会.*怎么找|收人|招人|找固定|点菜广告|出号|卖号|代练|陪玩|"
    r"有没有.*插件|监视.*插件|监控.*插件|求.*插件|求.*宏|第一次写宏|"
    r"萌新求助|求助帮助|多少级可以学|哪里看|哪里有.*公式|网站或者手机软件|"
    r"生理不适|老显卡|BOSS战能发言|出过多少件紫装|小布尔乔亚|怎么样才能遇到正常队友|"
    r"护送任务.*弱智|求带|找队友",
    re.I,
)
_NGA_DEBATE_CUE_RE = re.compile(
    r"争议|风向|为什么|为啥|怎么看|该不该|能不能|凭什么|太烂|恶臭|必死|平衡|"
    r"数据说话|吐槽|杂谈|G团|金团|ROLL|跨甲|需求|计生|削弱|加强|删除|难度|养老|独狼|原味|互刷|卖水|附魔|交通",
    re.I,
)
_NGA_PREFIX_RE = re.compile(r"^\s*(?:[\[【][^\]】]{1,8}[\]】]\s*|[\]】]\s*)+")

_NGA_CLASS_KEYS = (
    ("warlock", ("术士", "血转蓝")),
    ("mage", ("法师", "FS", "卖水")),
    ("hunter", ("猎人", "LR")),
    ("paladin", ("圣骑士", "防骑", "FQ", "奶骑", "惩戒")),
    ("druid", ("德鲁伊", "鸟德", "奶德", "熊坦", "猫德")),
    ("warrior", ("战士", "防战", "狂暴战", "武器战")),
    ("priest", ("牧师", "暗牧", "神牧", "戒律")),
    ("rogue", ("盗贼", "潜行者")),
    ("shaman", ("萨满", "增强萨", "元素萨", "奶萨")),
)


def _dismiss_path(output_dir):
    return _Path(output_dir) / _DISMISS_FILE


def load_dismissed(output_dir, today=None):
    """读取尚未过期的已跳过选题映射 {slot_key: {at, title, expires}}。"""
    day = today or plan_series.cn_now().date().isoformat()
    path = _dismiss_path(output_dir)
    if not path.is_file():
        return {}
    try:
        raw = _json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    active = {}
    for k, v in raw.items():
        if not isinstance(v, dict):
            continue
        exp = str(v.get("expires") or "")
        if not exp or exp >= day:
            active[str(k)] = v
    return active


def _save_dismissed(output_dir, data):
    path = _dismiss_path(output_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(_json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _os.replace(str(tmp), str(path))


def dismiss_topic(output_dir, slot_key, title="", ttl_days=7, today=None):
    day = today or plan_series.cn_now().date().isoformat()
    active = load_dismissed(output_dir, today=day)
    exp = (dt.date.fromisoformat(day) + dt.timedelta(days=max(1, int(ttl_days)))).isoformat()
    active[str(slot_key)] = {
        "at": plan_series.cn_now().strftime("%Y-%m-%d %H:%M:%S"),
        "title": str(title or "")[:120],
        "expires": exp,
    }
    _save_dismissed(output_dir, active)
    return active


def restore_dismissed(output_dir, slot_key=""):
    active = load_dismissed(output_dir)
    if slot_key:
        active.pop(str(slot_key), None)
    else:
        active = {}
    _save_dismissed(output_dir, active)
    return active


def _clean_nga_subject(subject):
    s = _NGA_PREFIX_RE.sub("", str(subject or "")).strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _classify_nga_cluster(subject):
    """把高互动热帖归入清晰的 A 类话题簇，防止 5 条全撞同一个话题（如全都是 G 团）。"""
    s = _clean_nga_subject(subject)
    # 1. 装备需求 / 跨甲 / 跨天赋争议（优先于职业，避免鸟德/猎人需装备被拆散）
    if re.search(r"跨甲|跨天赋|法伤布甲|奶妈布甲|需皮甲|需布甲|全需|职责第一|奶装|输出装|奥兰纳的拥抱.*ROLL|ROLL说", s, re.I):
        return ("loot-need", "🔥 装备分配争议", "装备分配与跨甲需求争议")
    # 2. G团 / ROLL团 / 金币经济争议
    if re.search(r"G团|金团|ROLL团|DKP|RMT|工作室|什么都要G|用G解决|FM.*赚钱|羊皮纸.*FM|卖个水|卖水", s, re.I):
        if re.search(r"卖个水|卖水|FM.*赚钱|羊皮纸|什么都要G|用G解决", s, re.I) and not re.search(r"G团|金团|ROLL团", s, re.I):
            return ("econ-service", "🔥 经济/物价热议", "无限服金币生态与玩家服务收费争议")
        return ("g-raid", "🔥 经济/分配热议", "G团 vs ROLL团激辩：普通玩家拿装与版本体验之争")
    # 3. 团本难度 / 12.10 开荒风向
    if re.search(r"团本|海加尔|奥妮克希亚|深穴|黑龙|12月|12\.10|NAXX|副本难度|越难越好|不会简单", s, re.I):
        return ("raid-diff", "🔥 团本/难度风向", "12.10新团本难度争议：硬核开荒还是亲民体验？")
    # 4. 战场 / 奥山 / 阵营生态
    if re.search(r"奥山|战场|互刷|守龙门|交通.*偏爱|真正主城|联盟.*部落|部落.*联盟", s, re.I):
        return ("bg-faction", "🔥 战场/阵营热议", "奥山战场平衡与联盟/部落体验对比")
    # 5. 职业节奏与强弱争议（按主职业细分，避免不同职业混成一簇）
    for ckey, kws in _NGA_CLASS_KEYS:
        if any(kw in s for kw in kws):
            return ("class-" + ckey, "🔥 职业节奏/争议", "")
    # 6. 版本生态 / 养老 / 独狼 / 怀旧定位
    if re.search(r"养老|独狼|原味|原汁|既要又要|付费转移|沟通好困难|续航困扰|小团体", s, re.I):
        return ("ecology", "🔥 版本生态热议", "无限服生态热议：独狼、养老与社区节奏探讨")
    return ("", "", "")


def _find_related_db_rows(conn, tids, title_hint, today_str):
    """查 NGA 帖在 videos 表中的记录 + 近 14 天相关视频/官方公告（辅助核验）。"""
    nga_rows = []
    if tids:
        urls = [_NGA_BASE_URL % tid for tid in tids]
        ph = ",".join("?" for _ in urls)
        for r in conn.execute(
            "SELECT id, title, author, published_at, source_sheet, source_row, source_url, length(trim(transcript)) AS blen"
            " FROM videos WHERE source_url IN (" + ph + ")",
            urls,
        ):
            nga_rows.append(dict(r))

    # 匹配 1-2 条近 14 天相关的视频/官方蓝贴做辅助参考
    cutoff = (dt.date.fromisoformat(today_str) - dt.timedelta(days=14)).isoformat()
    tokens = [tok for tok in re.findall(r"[一-鿿A-Za-z0-9]{2,}", _clean_nga_subject(title_hint))
              if tok not in ("无限服", "无限", "魔兽", "魔兽世界", "玩家", "大家", "什么", "为什么", "真的", "是不是", "一下", "一个", "还是", "觉得")]
    tokens = list(dict.fromkeys(tokens))[:8]
    related_vids = []
    if tokens:
        rows = conn.execute(
            "SELECT id, title, author, published_at, source_sheet, source_row"
            " FROM videos WHERE source_sheet IN ('暴雪官方', '抖音视频数据', 'B站视频')"
            " AND published_at >= ? AND length(trim(transcript)) >= 120"
            " ORDER BY published_at DESC, id DESC LIMIT 120",
            (cutoff,),
        ).fetchall()
        scored = []
        for r in rows:
            rt = str(r["title"] or "")
            hits = [tok for tok in tokens if tok in rt]
            if len(hits) >= 2 or (len(hits) == 1 and len(hits[0]) >= 3 and r["source_sheet"] == "暴雪官方"):
                scored.append((len(hits) + (2 if r["source_sheet"] == "暴雪官方" else 0), r["published_at"] or "", dict(r)))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        related_vids = [x[2] for x in scored[:2]]
    return nga_rows, related_vids


def nga_hot_topics(db_path, today, *, data_dir=None, limit=5, dismissed=None):
    """从 ~/.nga/data/hot-*.json 精选 3-5 条 A 类高互动社区热议选题（微头条/公众号推文利器）。"""
    d_dir = data_dir or _os.environ.get("NGA_DATA_DIR") or _NGA_DATA_DEFAULT
    dismissed_set = set(dismissed or ())
    hot_paths = sorted(_glob.glob(_os.path.join(d_dir, "hot-*.json")))
    if not hot_paths:
        return []

    # 优先取今天和昨天的热帖快照；若今天尚未落盘则取最近 2 份
    day_obj = dt.date.fromisoformat(today)
    target_dates = {day_obj.isoformat(), (day_obj - dt.timedelta(days=1)).isoformat()}
    picked = [p for p in hot_paths if _os.path.basename(p)[4:-5] in target_dates]
    if not picked:
        picked = hot_paths[-2:]
    else:
        picked = picked[-2:]

    latest_snap_date = _os.path.basename(picked[-1])[4:-5]
    by_tid = {}
    for p in picked:
        snap_d = _os.path.basename(p)[4:-5]
        try:
            data = _json.loads(_Path(p).read_text(encoding="utf-8"))
        except Exception:
            continue
        for t in data.get("threads") or []:
            if not isinstance(t, dict) or not t.get("tid"):
                continue
            tid = int(t["tid"])
            rep = int(t.get("replies") or 0)
            prev = by_tid.get(tid)
            if not prev or rep >= prev["replies"]:
                thread_file = _os.path.join(d_dir, "threads", "%d.json" % tid)
                has_body = False
                if _os.path.isfile(thread_file):
                    try:
                        btxt = (_json.loads(_Path(thread_file).read_text(encoding="utf-8")).get("body") or "").strip()
                        has_body = len(btxt) >= 30
                    except Exception:
                        pass
                by_tid[tid] = {
                    "tid": tid,
                    "subject": _clean_nga_subject(t.get("subject") or ""),
                    "raw_subject": str(t.get("subject") or "").strip(),
                    "replies": rep,
                    "postdate": int(t.get("postdate") or 0),
                    "date": str(t.get("postdateCst") or "")[:10] or snap_d,
                    "postdate_cst": str(t.get("postdateCst") or ""),
                    "snap_date": snap_d,
                    "url": _NGA_BASE_URL % tid,
                    "has_body": has_body,
                }

    # 按热度筛选 A 类高互动帖子并聚类去重
    clusters = {}
    for item in sorted(by_tid.values(), key=lambda x: (x["replies"], x["postdate"]), reverse=True):
        subj = item["subject"]
        if len(subj) < 6 or _NGA_NOISE_RE.search(subj):
            continue
        if item["replies"] < 15:
            continue
        cid, tag, default_headline = _classify_nga_cluster(subj)
        if not cid:
            if item["replies"] >= 35 and _NGA_DEBATE_CUE_RE.search(subj):
                cid = "misc-%d" % item["tid"]
                tag = "🔥 社区高热议题"
                default_headline = ""
            else:
                continue
        bucket = clusters.setdefault(cid, {
            "cid": cid,
            "debate_tag": tag,
            "default_headline": default_headline,
            "threads": [],
        })
        bucket["threads"].append(item)

    ranked = []
    for bucket in clusters.values():
        threads = sorted(bucket["threads"], key=lambda x: (x["replies"], x["postdate"]), reverse=True)
        lead = threads[0]
        slot_key = "nga-%d" % lead["tid"]
        if slot_key in dismissed_set:
            # 若领衔帖已被跳过，看看同簇是否全部被跳过
            if all(("nga-%d" % x["tid"]) in dismissed_set for x in threads):
                continue
            continue
        top_threads = threads[:3]
        total_replies = sum(x["replies"] for x in threads)
        extra_replies = sum(x["replies"] for x in threads[1:4])
        in_latest = any(x["snap_date"] == latest_snap_date for x in threads)
        # 优先保证热度门槛：单帖 >= 20 或同簇合计 >= 35
        if lead["replies"] < 20 and total_replies < 35:
            continue
        score = lead["replies"] + extra_replies * 0.35 + (25 if len(threads) >= 2 else 0) + (18 if in_latest else 0)
        ranked.append((score, lead["replies"], slot_key, bucket, lead, top_threads, total_replies, len(threads)))

    ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
    picked_clusters = ranked[:max(1, int(limit or 5))]

    conn = content_store.open_readonly(db_path)
    out = []
    try:
        for _score, _lrep, slot_key, bucket, lead, top_threads, total_replies, total_cnt in picked_clusters:
            tids = [x["tid"] for x in top_threads]
            headline = bucket["default_headline"] if (bucket["default_headline"] and total_cnt >= 2) else lead["subject"]
            if len(headline) > 36:
                headline = headline[:35].rstrip("，、；： ") + "…"
            nga_rows, related_vids = _find_related_db_rows(conn, tids, headline + " " + lead["subject"], today)
            by_url = {r.get("source_url"): r for r in nga_rows}
            materials = []
            for t in top_threads:
                db_r = by_url.get(t["url"])
                if db_r:
                    materials.append(material(db_r))
            for rv in related_vids:
                materials.append(material(rv))

            reason = (
                "NGA 近48h 高热讨论 · 聚合 %d 帖共 %d 条回复（最高单帖 %d 回复，仅作选题引子、生成时脱敏重创作）"
                % (total_cnt, total_replies, lead["replies"])
                if total_cnt > 1
                else "NGA 近48h 高热讨论 · 单帖 %d 条回复（仅作选题引子、生成时脱敏重创作）" % lead["replies"]
            )
            topic = {
                "slot_key": slot_key,
                "source_kind": "nga_hot",
                "title": headline,
                "lead_subject": lead["subject"],
                "lead_tid": lead["tid"],
                "debate_tag": bucket["debate_tag"],
                "total_replies": total_replies,
                "lead_replies": lead["replies"],
                "thread_count": total_cnt,
                "latest_date": max(x["date"] for x in top_threads),
                "form": "mix",
                "angle": "",
                "boundary": "仅内部选题雷达；严禁搬运原帖正文与ID，事实以资料库与官方口径为准",
                "reason": reason,
                "stage": "社区热议",
                "summary_id": None,
                "has_package": False,
                "task_error": "",
                "task_error_at": "",
                "materials": materials,
                "related_videos": [material(rv) for rv in related_vids],
                "nga_threads": [
                    {
                        "tid": x["tid"],
                        "subject": x["subject"],
                        "replies": x["replies"],
                        "date": x["date"],
                        "url": x["url"],
                        "has_body": x["has_body"],
                    }
                    for x in top_threads
                ],
                "candidate_id": None,
                "standalone": True,
                "custom": False,
                "tier": "A",
                "tier_label": "A类 · NGA高互动热议（微头条利器）",
                "publish_advice": "优先发头条号「微头条」带互动提问 + 公众号热点评论（借题发挥，绝不搬运原帖）",
                "notify_recommended": True,
                "toutiao_recommended": True,
            }
            try:
                from . import wechat_mp_publisher
                topic["short_title"] = wechat_mp_publisher.make_short_title(headline, 20)
            except Exception:
                topic["short_title"] = headline[:20]
            out.append(topic)
    finally:
        conn.close()
    return out


# ─── 2026-12-02 NGA 搜一搜长尾问答词池（三级搜索词雷达） ───
_NGA_QA_INTENT_RE = re.compile(
    r"怎么|如何|在哪|哪里|多少级|有没有|请问|请教|求助|不懂就问|必做|怎么做|怎么冲|怎么转|怎么算|怎么选|怎么刷|"
    r"门任务|前置|配方|图纸|声望|训练点|在哪看|收益|实装|冷却|爆本|飞行点|天赋|宏",
    re.I,
)
_NGA_QA_SKIP_RE = re.compile(
    r"吐槽|破事|全需队|G团|金团|ROLL团|毛人|恶臭|屠宰场|缺奶吗|怎么改名字|改名字|手柄|天气系统|"
    r"动作条|团队框架|屏蔽插件|广告|找不到.*憋死|好玩的东西|战复|正常队友|生理不适|老显卡|怎么找公会|"
    r"招募|收人|出号|代练|陪玩|卖水|血变多了|大洋那边|没我身上好能不能需|小团体",
    re.I,
)
_NGA_QA_TID_RE = re.compile(r"tid=(\d+)")

_NGA_QA_CLUSTERS = (
    ("qa-level60-todo", "🔍 满级与团本筹备", r"满级.*必做|60级.*必做|门任务|黑龙门|奥妮克希亚.*门|龙火护符",
     "魔兽无限服60级满级必做任务", "魔兽无限服60级满级必做任务清单与团本前置攻略"),
    ("qa-hyjal-rep", "🔍 声望与任务", r"海加尔.*声望|海山.*声望|海加尔守护者",
     "魔兽无限服海加尔声望", "魔兽无限服海加尔守护者声望怎么冲？任务路线汇总"),
    ("qa-supply-rep", "🔍 声望与任务", r"杜隆塔尔.*声望|后勤补给部|黑喉.*声望",
     "魔兽无限服阵营声望攻略", "魔兽无限服新增声望怎么冲？后勤补给与黑喉路线"),
    ("qa-lockout-cd", "🔍 副本与机制", r"爆本|1小时CD|一小时CD|副本.*CD|重置次数",
     "魔兽无限服爆本CD怎么算", "魔兽无限服爆本CD怎么算？副本1小时次数规则答疑"),
    ("qa-bs-spec", "🔍 专业与配方", r"锻造.*分支|铸剑.*护甲|护甲大师|武器大师|大师级.*裁缝|大师级.*炼金|剥皮.*暴击|采矿.*耐力|专业收益",
     "魔兽无限服专业分支与收益", "魔兽无限服专业收益与分支转换怎么弄？实装门槛一览"),
    ("qa-eng-recipes", "🔍 专业与配方", r"新增.*工程.*图纸|工程图纸|新配方|附魔.*卷轴",
     "魔兽无限服新增工程图纸", "魔兽无限服新增工程图纸与专业配方出处汇总"),
    ("qa-brd-drop", "🔍 副本与装备", r"黑石深渊.*饰品|博学坠饰|有没有实装|单刷厄运|箱子.*战利品",
     "魔兽无限服副本掉落实装", "魔兽无限服热门副本饰品与单刷掉落实装核对"),
    ("qa-bg-queue", "🔍 战场与声望", r"战场.*怎么排|怎么排队|奥山.*声望|战场.*声望",
     "魔兽无限服战场怎么排", "魔兽无限服战场排队入口与奥山声望获取说明"),
    ("qa-flight-map", "🔍 地图与跑图", r"飞行点|环形山.*飞|跑图|坐骑.*多少级",
     "魔兽无限服飞行点与跑图", "魔兽无限服飞行点解锁与关键地图跑图路线"),
    ("qa-pet-hunter", "🔍 职业与天赋", r"宝宝.*技能|训练点|猎人.*兽王|凶暴.*天赋",
     "魔兽无限服猎人宝宝天赋", "魔兽无限服猎人宝宝技能训练点与兽王天赋答疑"),
    ("qa-druid-level", "🔍 职业与天赋", r"德鲁伊.*天赋|小德.*升级|鸟德.*天赋",
     "魔兽无限服德鲁伊练级天赋", "魔兽无限服德鲁伊用什么天赋升级？练级加点思路"),
    ("qa-warrior-tank", "🔍 职业与天赋", r"小号战士|做好一个T|战士.*装备|防战.*仇恨|防骑.*神圣之盾",
     "魔兽无限服坦克与战士练级", "魔兽无限服战士练级配装与副本做T实用要点"),
)


def _match_qa_cluster(subject):
    s = _clean_nga_subject(subject)
    for cid, cat, pat, seo_kw, seo_title in _NGA_QA_CLUSTERS:
        if re.search(pat, s, re.I):
            return (cid, cat, seo_kw, seo_title)
    # 兜底：保留带明确游戏词（职业/副本/声望/专业/任务/装备/技能/宏）的高清问答帖
    if re.search(r"天赋|声望|配方|图纸|任务|副本|装备|饰品|专业|锻造|裁缝|炼金|附魔|工程|采矿|剥皮|草药|猎人|战士|法师|术士|牧师|盗贼|圣骑士|萨满|德鲁伊|幻化|宏", s, re.I):
        short_q = re.sub(r"^(?:请问|请教一下?|求助|不懂就问|老哥们|各位大佬|彦祖们|问一下)[，,、：:\s]*", "", s).strip()
        short_q = short_q[:18].rstrip("？?！!，, ")
        if len(short_q) >= 5:
            seo_kw = ("魔兽无限服" + short_q[:9])[:14]
            seo_title = f"魔兽无限服答疑：{short_q}"[:28]
            return ("qa-misc-" + hashlib.sha1(short_q.encode("utf-8")).hexdigest()[:8], "🔍 玩法长尾问答", seo_kw, seo_title)
    return ("", "", "", "")


import hashlib


def nga_qa_topics(db_path, today, *, limit=6, dismissed=None):
    """从最近 7 天 NGA 玩家高频提问帖提炼「微信搜一搜三级长尾问答选题」。"""
    dismissed_set = set(dismissed or ())
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat()
    conn = content_store.open_readonly(db_path)
    clusters = {}
    try:
        rows = conn.execute(
            "SELECT id, title, author, published_at, source_sheet, source_row, source_url, length(trim(transcript)) AS blen"
            " FROM videos WHERE source_sheet='NGA无限板块' AND published_at >= ?"
            " ORDER BY published_at DESC, id DESC LIMIT 600",
            (cutoff,),
        ).fetchall()
        for r in rows:
            raw_t = str(r["title"] or "").strip()
            subj = _clean_nga_subject(raw_t)
            if len(subj) < 6 or len(subj) > 90:
                continue
            if not _NGA_QA_INTENT_RE.search(subj) or _NGA_QA_SKIP_RE.search(subj):
                continue
            cid, cat, seo_kw, seo_title = _match_qa_cluster(subj)
            if not cid:
                continue
            m_tid = _NGA_QA_TID_RE.search(str(r["source_url"] or ""))
            tid = int(m_tid.group(1)) if m_tid else 0
            item = {
                "video_id": int(r["id"]),
                "tid": tid,
                "subject": subj,
                "date": str(r["published_at"] or "")[:10],
                "url": str(r["source_url"] or ""),
                "has_body": int(r["blen"] or 0) >= 30,
                "row": dict(r),
            }
            bucket = clusters.setdefault(cid, {
                "cid": cid,
                "qa_category": cat,
                "seo_keyword": seo_kw,
                "seo_title": seo_title,
                "items": [],
            })
            bucket["items"].append(item)

        ranked = []
        for b in clusters.values():
            items = b["items"]
            lead = items[0]
            slot_key = "ngaqa-%d" % lead["video_id"]
            if slot_key in dismissed_set:
                continue
            is_named = not b["cid"].startswith("qa-misc-")
            score = (
                (40 if is_named else 0)
                + len(items) * 25
                + (15 if any(x["has_body"] for x in items) else 0)
                + (10 if lead["date"] >= (dt.date.fromisoformat(today) - dt.timedelta(days=2)).isoformat() else 0)
            )
            ranked.append((score, lead["date"], slot_key, b, lead, items[:3]))

        ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
        out = []
        for _score, _ldate, slot_key, b, lead, top_items in ranked[:max(1, int(limit or 6))]:
            tids = [x["tid"] for x in top_items if x["tid"]]
            _nga_rows, related_vids = _find_related_db_rows(conn, tids, b["seo_title"] + " " + lead["subject"], today)
            materials = [material(x["row"]) for x in top_items] + [material(rv) for rv in related_vids]
            reason = (
                "微信搜一搜三级长尾问答 · 近7天 %d 位玩家提及同题（主词前置 + 问答摘要，吃搜索长尾）" % len(b["items"])
                if len(b["items"]) > 1
                else "微信搜一搜三级长尾问答 · 玩家真实卡点提问（用我方客户端实装数据一锤定音作答）"
            )
            topic = {
                "slot_key": slot_key,
                "source_kind": "nga_qa",
                "title": b["seo_title"],
                "seo_keyword": b["seo_keyword"],
                "qa_category": b["qa_category"],
                "question_count": len(b["items"]),
                "latest_date": lead["date"],
                "form": "guide",
                "angle": "",
                "boundary": "仅内部搜一搜长尾问答雷达；严禁搬运原帖文字与ID，事实以实装数据为准",
                "reason": reason,
                "stage": "搜一搜长尾",
                "summary_id": None,
                "has_package": False,
                "task_error": "",
                "task_error_at": "",
                "materials": materials,
                "related_videos": [material(rv) for rv in related_vids],
                "nga_threads": [
                    {
                        "tid": x["tid"],
                        "subject": x["subject"],
                        "date": x["date"],
                        "url": x["url"],
                        "has_body": x["has_body"],
                    }
                    for x in top_items
                ],
                "candidate_id": None,
                "standalone": True,
                "custom": False,
                "tier": "B",
                "tier_label": "搜一搜 · 三级长尾问答",
                "publish_advice": "公众号建议关闭群发通知（静默吃微信搜一搜长尾），标题前15字已前置主词",
                "notify_recommended": False,
                "toutiao_recommended": False,
            }
            try:
                from . import wechat_mp_publisher
                topic["short_title"] = wechat_mp_publisher.make_short_title(b["seo_title"], 20)
            except Exception:
                topic["short_title"] = b["seo_title"][:20]
            out.append(topic)
        return out
    finally:
        conn.close()
