# -*- coding: utf-8 -*-
"""游戏图标解析：条目上写的名字 → 本地真图标（file:// 就绪的 icon_uri）。

数据从哪来：`tools/sync_wow_icons.py` 从 wow-forever 单向同步过来（图标字节来自暴雪官方 CDN，
那边 fetch-icons.py 限死了域名）。落点在 `output/_assets/` 下——video2text 是 GitHub 公开仓库，
暴雪图标一张都不许进 git，所以映射表和图都待在 gitignore 覆盖的地方。

三条硬规矩（都是踩过才知道要写的）：
1. **只认条目上显式写的 `icon`，不从 `name` 猜**。同一个字在天赋里是另一回事：
   实测按裸名查「复仇」会命中德鲁伊那条，配错图印出去就是错攻略，比空着严重。
2. **查不到就不画图**，绝不拿相近的图凑数——和 wow-forever 那份 `icon-gaps.json` 同一套纪律。
   缺了什么名字，`attach()` 的返回里逐条列出来，不许静默。
3. **键带职业前缀优先**：卡片给 `class`（如「圣骑士」）就先查 `圣骑士|定罪`；
   没给职业时只接受全库唯一的名字，重名一律不画。
"""
import json
import os
from pathlib import Path

# 本文件在 src/graphics/ 下，比 src/*.py 深一层，parents[2] 才是仓库根（写成 parent.parent
# 会指到 src/ 去，映射表判空、图标全查不到——路径按目录层级算，这类坑本项目踩过不止一次）。
ROOT = Path(__file__).resolve().parents[2]
MAP_FILE = ROOT / "output" / "_assets" / "icons_cn.json"
ICON_DIR = ROOT / "output" / "_assets" / "icons"

_cache = {"sig": None, "exact": {}, "uniq": {}}


def _load():
    """读映射，带 mtime 缓存；文件不在就返回空表——渲染照常出，只是全部无图（会报缺）。"""
    if not MAP_FILE.exists():
        return {}, {}
    sig = MAP_FILE.stat().st_mtime
    if _cache["sig"] == sig:
        return _cache["exact"], _cache["uniq"]
    doc = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    exact = {k: v for k, v in (doc.get("map") or {}).items() if (ICON_DIR / v).exists()}
    by_name = {}
    for k, v in exact.items():
        name = k.split("|", 1)[-1]
        by_name.setdefault(name, set()).add(v)
    uniq = {n: next(iter(s)) for n, s in by_name.items() if len(s) == 1}
    _cache.update(sig=sig, exact=exact, uniq=uniq)
    return exact, uniq


def attach(cards):
    """给卡片条目补 icon_uri，返回 {"attached": n, "missing": [名字…], "map_ready": bool}。

    条目字段：`icon` 写游戏内真名（天赋/技能/道具），可选 `icon_class` 或卡级 `class` 指定职业。
    封面 hooks 也支持，方便「四条线」那种摘要行配图。
    """
    exact, uniq = _load()
    rep = {"attached": 0, "missing": [], "map_ready": bool(exact)}
    if not isinstance(cards, list):
        return rep
    for card in cards:
        if not isinstance(card, dict):
            continue
        cls = str(card.get("class") or "").strip()
        groups = [card.get("items") or [], card.get("hooks") or []]
        for group in groups:
            for it in group:
                if not isinstance(it, dict):
                    continue
                want = str(it.get("icon") or "").strip()
                if not want:
                    continue
                it.pop("icon_uri", None)
                use_cls = str(it.get("icon_class") or cls).strip()
                f = exact.get("%s|%s" % (use_cls, want)) if use_cls else None
                if not f:
                    f = uniq.get(want)
                if f and (ICON_DIR / f).exists():
                    it["icon_uri"] = (ICON_DIR / f).as_uri()
                    rep["attached"] += 1
                else:
                    rep["missing"].append(want)
    return rep


_WOW_CARDS = {"signature": None, "cards": {}}


def wow_card(name):
    """读取同步的实名卡片，不做近似匹配。"""
    path = MAP_FILE.with_name("wow_cards.json")
    try:
        sig = (path, path.stat().st_mtime_ns)
        if sig != _WOW_CARDS["signature"]:
            data = json.loads(path.read_text(encoding="utf-8"))
            _WOW_CARDS.update(signature=sig, cards=data.get("cards") or {})
    except (OSError, ValueError, AttributeError):
        return {}
    return _WOW_CARDS["cards"].get(name) or {}


def visual_path(folder, name):
    if not isinstance(name, str) or not name:
        return None
    root = (MAP_FILE.parent / folder).resolve()
    path = (root / name).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def card_visual(name):
    """精确匹配条目名或标题中含有的职业/专精别名，素材仅用于配图。"""
    from ..term_glossary import WOW_CLASSES

    name = str(name or "")
    card = wow_card(name)
    if card.get("icon") or card.get("banner") or card.get("map_img"):
        return card
    owner = next((cls for cls in WOW_CLASSES if name.endswith(cls)), "")
    if not owner:
        alias_map = (
            ("兽王猎", "猎人"), ("射击猎", "猎人"), ("生存猎", "猎人"), ("猎人", "猎人"),
            ("狂暴战", "战士"), ("武器战", "战士"), ("防战", "战士"), ("战士", "战士"),
            ("惩戒骑", "圣骑士"), ("防骑", "圣骑士"), ("奶骑", "圣骑士"), ("圣骑士", "圣骑士"),
            ("暗牧", "牧师"), ("戒律牧", "牧师"), ("神牧", "牧师"), ("牧师", "牧师"),
            ("冰法", "法师"), ("火法", "法师"), ("奥法", "法师"), ("法师", "法师"),
            ("痛苦术", "术士"), ("恶魔术", "术士"), ("毁灭术", "术士"), ("术士", "术士"),
            ("猫德", "德鲁伊"), ("熊德", "德鲁伊"), ("鸟德", "德鲁伊"), ("奶德", "德鲁伊"), ("德鲁伊", "德鲁伊"),
            ("增强萨", "萨满祭司"), ("元素萨", "萨满祭司"), ("奶萨", "萨满祭司"), ("萨满", "萨满祭司"),
            ("战斗贼", "潜行者"), ("刺杀贼", "潜行者"), ("敏锐贼", "潜行者"), ("盗贼", "潜行者"), ("潜行者", "潜行者"),
        )
        owner = next((target for token, target in alias_map if token in name), "")
    return (wow_card(owner) or wow_card("潜行者")) if owner == "盗贼" else wow_card(owner)


def page_visual(page):
    names = [page["title"]] + [c["t"] for c in page.get("cards") or []]
    assets = [card_visual(name) for name in names]
    for asset in assets:
        if visual_path("art", asset.get("map_img") or asset.get("banner")) or visual_path("icons", asset.get("icon")):
            return True
    return False
