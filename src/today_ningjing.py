#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""today_ningjing.py — 将「今日选题」素材/整合稿一键编译为「宁静之光风格」双皮肤图文包与公众号内联排版

工作流：
1. 读取今日选题关联的视频正文/转写（含已勾选的补充资料与已有整合稿），过 term_glossary 同音字纠错；
2. 从 wow-forever 真源数据提取实名线索与高清图标候选（职业、副本、技能、物品、套装）；
3. 调用 DeepSeek / OpenAI 兼容模型按「短叙事正文 + 模块化毛玻璃信息卡」双轨结构生成 JSON；
4. 交给 ningjing_studio.render_pack() 一次性渲染：
   - carousel/slide_01..NN.png（1080×1440 3:4 小绿书/头条图包）+ caption.txt
   - wechat/card_01..MM.png（去顶底栏 1080px 内嵌卡）+ article.html（双色语义高亮 + 一键推草稿箱）
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sqlite3
from datetime import datetime
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from . import ningjing_studio

try:
    from . import talent_vision
except Exception:
    talent_vision = None


def _find_v2t_root() -> pathlib.Path:
    here = pathlib.Path(__file__).resolve()
    if here.parent.name == "src":
        return here.parents[1]
    return pathlib.Path.home() / "Documents/project/video2text"


def _parse_llm_json(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```\s*$", "", raw).strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    start = raw.find("{")
    if start < 0:
        return {}
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(raw[start:], start):
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            in_str = not in_str
        elif not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(raw[start : i + 1])
                    except Exception:
                        return {}
    return {}


def gather_topic_materials(
    db_path: pathlib.Path,
    *,
    video_ids: Optional[List[int]] = None,
    summary_id: Optional[int] = None,
    supplement_ids: Optional[List[int]] = None,
    title: str = "",
) -> Dict[str, Any]:
    """收集今日选题对应的全部有效文本材料并做确定性同音纠错。"""
    v_ids: List[int] = []
    for x in (video_ids or []) + (supplement_ids or []):
        try:
            xi = int(x)
            if xi not in v_ids:
                v_ids.append(xi)
        except (TypeError, ValueError):
            pass

    summary_doc = None
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        if summary_id:
            row = conn.execute("SELECT * FROM ai_summaries WHERE id = ?", (int(summary_id),)).fetchone()
            if row:
                summary_doc = dict(row)
                try:
                    src_ids = json.loads(row["source_video_ids"] or "[]")
                except Exception:
                    src_ids = []
                if not src_ids and row["video_id"]:
                    src_ids = [row["video_id"]]
                for xi in src_ids:
                    if int(xi) not in v_ids:
                        v_ids.append(int(xi))

        videos: List[Dict[str, Any]] = []
        if v_ids:
            ph = ",".join("?" for _ in v_ids)
            rows = conn.execute(f"SELECT * FROM videos WHERE id IN ({ph})", v_ids).fetchall()
            by_id = {int(r["id"]): dict(r) for r in rows}
            videos = [by_id[vid] for vid in v_ids if vid in by_id]
    finally:
        conn.close()

    # 同音字清洗
    try:
        from . import term_glossary
        def _clean(txt: str, ctx: str) -> str:
            t1, _ = term_glossary.apply_confirmed(txt or "")
            return term_glossary.normalize_wow(t1, ctx or title)
    except Exception:
        def _clean(txt: str, ctx: str) -> str:
            return str(txt or "")

    sources_meta: List[str] = []
    blocks: List[str] = []
    for idx, v in enumerate(videos, 1):
        vt = _clean(v.get("title") or "", title)
        vb = _clean(v.get("transcript") or "", f"{title} {vt}")
        author = (v.get("author") or "未知作者").strip()
        sheet = (v.get("source_sheet") or "视频素材").strip()
        pub = (v.get("published_at") or "").strip()[:10]
        sources_meta.append(" · ".join(x for x in (author, sheet, pub) if x))
        blocks.append(f"【素材 {idx}】标题：{vt}\n作者：{author}（{sheet} {pub}）\n正文：\n{vb[:5500]}")

    summary_block = ""
    if summary_doc:
        sc = _clean(summary_doc.get("content") or "", title)
        summary_block = f"\n【已有整理稿参考】\n标题：{_clean(summary_doc.get('title') or '', title)}\n{sc[:5000]}"

    return {
        "title": _clean(title or (summary_doc or {}).get("title") or (videos[0].get("title") if videos else "无限服动态"), title),
        "videos": videos,
        "summary": summary_doc,
        "sources_meta": sources_meta or ["公开视频与社区动态整理"],
        "context_text": "\n\n".join(blocks) + summary_block,
    }


def _match_hero_art(app_root: pathlib.Path, hint_text: str) -> pathlib.Path:
    """根据文章主题精准匹配零商标 Logo 的本地高清原画底板，确保封面与主题强贴合。"""
    txt = hint_text or ""

    def _pick(rel: str) -> Optional[pathlib.Path]:
        p = app_root / rel
        return p if p.is_file() else None

    # 1. 多职业 / 全职业总览（避免被某个单一职业词劫持，按子主题区分锻造大厅 vs 英雄雕像）
    is_multi_class = any(k in txt for k in ("全职业", "九职业", "九大职业", "9大职业", "9职业", "各职业"))
    is_craft_or_gear = any(k in txt for k in ("制造业", "锻造", "裁缝", "制皮", "工程", "团本套装", "套装", "配装", "BiS", "铁炉堡", "熔炉", "专家级"))
    if is_multi_class:
        if is_craft_or_gear and _pick("img/art/scenes/tielu-dadian.webp"):
            return _pick("img/art/scenes/tielu-dadian.webp")
        if _pick("img/art/factions/city-alliance.webp"):
            return _pick("img/art/factions/city-alliance.webp")

    # 2. 制造业 / 锻造 / 团本套装 / 装备打造（铁炉堡熔炉大殿，炽金氛围）
    if is_craft_or_gear and _pick("img/art/scenes/tielu-dadian.webp"):
        return _pick("img/art/scenes/tielu-dadian.webp")

    # 3. 单职业主题（仅当文章聚焦某一个职业时使用该职业专属高清原画）
    class_map = [
        (("猎人", "宝宝", "兽王", "生存猎", "射击猎"), "img/art/classbanners/hunter.webp"),
        (("圣骑士", "防骑", "惩戒骑", "奶骑"), "img/art/classbanners/paladin.webp"),
        (("萨满", "增强萨", "元素萨", "奶萨"), "img/art/classbanners/shaman.webp"),
        (("战士", "防战", "狂暴战", "武器战"), "img/art/classbanners/warrior.webp"),
        (("牧师", "暗牧", "戒律牧", "神牧"), "img/art/classbanners/priest.webp"),
        (("法师", "冰法", "火法", "奥法"), "img/art/classbanners/mage.webp"),
        (("术士", "痛苦术", "毁灭术", "恶魔术"), "img/art/classbanners/warlock.webp"),
        (("盗贼", "潜行者", "战斗贼", "刺杀贼"), "img/art/classbanners/rogue.webp"),
        (("德鲁伊", "野德", "熊坦", "猫德", "鸟德", "奶德"), "img/art/classbanners/druid.webp"),
    ]
    matched_classes = [rel for kws, rel in class_map if any(kw in txt for kw in kws)]
    if len(matched_classes) == 1 and _pick(matched_classes[0]):
        return _pick(matched_classes[0])

    # 4. 种族专篇（零 Logo 种族原画）
    race_map = [
        (("天裔",), "img/art/races/skyborne.webp"),
        (("矮人",), "img/art/races/dwarf.webp"),
        (("兽人",), "img/art/races/orc.webp"),
        (("亡灵",), "img/art/races/undead.webp"),
        (("暗夜精灵",), "img/art/races/night-elf.webp"),
        (("牛头人",), "img/art/races/tauren.webp"),
        (("巨魔",), "img/art/races/troll.webp"),
        (("侏儒",), "img/art/races/gnome.webp"),
    ]
    for kws, rel in race_map:
        if any(kw in txt for kw in kws) and _pick(rel):
            return _pick(rel)

    # 5. 阵营 / 主城 / 人口普查
    if any(k in txt for k in ("部落", "奥格瑞玛")) and _pick("img/art/factions/city-horde.webp"):
        return _pick("img/art/factions/city-horde.webp")
    if any(k in txt for k in ("联盟", "暴风城", "人口普查", "排行")) and _pick("img/art/factions/city-alliance.webp"):
        return _pick("img/art/factions/city-alliance.webp")

    # 6. 自然/海加尔/采集 vs 副本/遗迹/隐藏任务/练级 vs 云海浮空
    if any(k in txt for k in ("海加尔", "自然", "草药", "翡翠", "森林", "精灵")) and _pick("img/art/scenes/guangshu.webp"):
        return _pick("img/art/scenes/guangshu.webp")
    if any(k in txt for k in ("副本", "地下城", "黑石", "遗迹", "隐藏任务", "跑本", "练级", "传承", "达拉然", "死亡矿井", "领主大厅", "洛丹伦", "黑喉", "血色", "通灵", "斯坦索姆")) and _pick("img/art/scenes/gulin.webp"):
        return _pick("img/art/scenes/gulin.webp")
    if any(k in txt for k in ("云海", "浮空", "飞行", "坐骑")) and _pick("img/art/scenes/yunhai.webp"):
        return _pick("img/art/scenes/yunhai.webp")

    for fallback in ("img/art/scenes/gulin.webp", "img/art/scenes/tielu-dadian.webp", "img/art/scenes/guangshu.webp", "img/art/scenes/yunhai.webp"):
        if _pick(fallback):
            return _pick(fallback)
    raise FileNotFoundError("未找到可用的本地原画底板")


_QUALITY_CN = {
    "epic": "史诗", "rare": "精良", "uncommon": "优秀", "common": "普通", "poor": "粗糙", "legendary": "传说",
    "5": "传说", "4": "史诗", "3": "精良", "2": "优秀", "1": "普通", "0": "粗糙",
}

_FALLBACK_ICON_RULES: List[tuple] = [
    # 1. 具体护甲部位 + 护甲类型（优先于泛职业名，确保装备 Tooltip 图标贴合部位）
    (("手套", "护手", "手甲", "手铠", "手部"), "inv_gauntlets_17.jpg"),
    (("护肩", "肩铠", "肩甲", "肩部", "披风"), "inv_shoulder_23.jpg"),
    (("护腿", "长裤", "腿铠", "腿部", "裤子"), "inv_pants_plate_05.jpg"),
    (("长靴", "战靴", "靴子", "鞋子", "脚部"), "inv_boots_plate_03.jpg"),
    (("头盔", "头冠", "兜帽", "头部"), "inv_helmet_02.jpg"),
    (("胸甲", "战甲", "战铠", "法衣", "外衣", "长袍", "胸部"), "inv_chest_armor_dwarfc60_d_02.jpg"),
    # 2. 专业与材料
    (("锻造",), "trade_blacksmithing.jpg"),
    (("裁缝",), "trade_tailoring.jpg"),
    (("制皮",), "trade_leatherworking.jpg"),
    (("工程",), "trade_engineering.jpg"),
    (("配方", "设计图", "图样"), "inv_scroll_06.jpg"),
    (("精华", "自然抗", "材料"), "inv_misc_gem_emerald_01.jpg"),
    # 3. 九大职业图标
    (("战士", "防战", "狂暴战", "武器战", "荣耀战"), "classicon_warrior.jpg"),
    (("圣骑士", "防骑", "奶骑", "惩戒", "正义护", "正义战"), "classicon_paladin.jpg"),
    (("猎人", "兽王", "生存猎", "野蛮猎"), "classicon_hunter.jpg"),
    (("潜行者", "盗贼", "刺杀", "战斗贼"), "classicon_rogue.jpg"),
    (("牧师", "暗牧", "戒律", "神牧", "信念法衣", "信念外衣"), "classicon_priest.jpg"),
    (("萨满", "增强萨", "元素萨", "奶萨", "唤灵者"), "classicon_shaman.jpg"),
    (("法师", "冰法", "火法", "奥法", "法力闪焰"), "classicon_mage.jpg"),
    (("术士", "痛苦术", "毁灭术", "恶魔术"), "classicon_warlock.jpg"),
    (("德鲁伊", "熊坦", "猫德", "野德", "鸟德", "奶德", "丛林守护"), "classicon_druid.jpg"),
]

_SLOT_ARMOR_ICON = {
    ("腿", "布甲"): "inv_pants_cloth_05.jpg",
    ("腿", "皮甲"): "inv_pants_leather_05.jpg",
    ("腿", "锁甲"): "inv_pants_mail_04.jpg",
    ("腿", "板甲"): "inv_pants_plate_05.jpg",
    ("脚", "布甲"): "inv_boots_cloth_05.jpg",
    ("靴", "布甲"): "inv_boots_cloth_05.jpg",
}


def _resolve_icon_uri(app_root: pathlib.Path, icon_name: str, v2t_icons: Any) -> str:
    if not icon_name:
        return ""
    name_str = str(icon_name).strip()
    if v2t_icons is not None:
        meta = v2t_icons.card_visual(name_str)
        p = v2t_icons.visual_path("icons", meta.get("icon"))
        if p:
            return p.as_uri()
        exact, uniq = v2t_icons._load()
        f = uniq.get(name_str)
        if not f:
            for k, val in exact.items():
                if k.endswith("|" + name_str):
                    f = val
                    break
        if f:
            p2 = v2t_icons.visual_path("icons", f)
            if p2:
                return p2.as_uri()

    # 护甲类型+部位精准回退
    for (slot_kw, armor_kw), fname in _SLOT_ARMOR_ICON.items():
        if slot_kw in name_str and armor_kw in name_str:
            pf = app_root / "img" / "icons" / fname
            if pf.is_file():
                return pf.as_uri()

    # 部位 / 专业 / 九职业语义回退（保证 icon_rows 与 item_tooltips 零空白图标）
    for kws, fname in _FALLBACK_ICON_RULES:
        if any(kw in name_str for kw in kws):
            pf = app_root / "img" / "icons" / fname
            if pf.is_file():
                return pf.as_uri()
    return ""


# 来自国服客户端 1.60.1 DB2 / 无限图鉴 / wclbox-world 已逐字核实的非装备类特色物品与隐藏任务（严禁编造数值）
VERIFIED_CLIENT_ITEMS: List[Dict[str, Any]] = [
    {
        "id": 221315,
        "name": "旅行者标志",
        "aliases": ("旅行者标志", "旅行者印记"),
        "quality": "精良",
        "ilvl": 60,
        "bind": "拾取后绑定",
        "unique": "唯一",
        "slot_type": "物品 · 玩具",
        "stats": [],
        "use_lines": [
            "使用：放置一个持续1分钟的旅行者印记。可以在标牌上写下信息，使其持续1小时，并对其他玩家可见。（30分钟冷却）",
        ],
        "flavor": "",
        "source": "黑石深渊隐藏对话（沧桑的旅行者）",
        "meta_right": "售价 46银 18铜",
        "icon_file": "inv_misc_note_05.jpg",
    },
    {
        "id": 216619,
        "name": "混调干果",
        "aliases": ("混调干果", "混条干果"),
        "quality": "优秀",
        "ilvl": 33,
        "bind": "拾取后绑定",
        "unique": "堆叠上限 30",
        "slot_type": "消耗品 · 其它",
        "stats": [],
        "use_lines": [
            "使用：满满吃上一捧，弥补消磨在赶路上的时间！（5分钟冷却，法术：方便零嘴）",
            "实测机制：战斗中可用，持续按比例恢复生命值及怒气、能量或法力值",
        ],
        "flavor": "“经典的葡萄干和花生……以及其他美味！”",
        "source": "任务奖励：从此以后（#82062）×3",
        "meta_right": "无限服无双倍经验条效果",
        "icon_file": "inv_misc_food_pinenut.jpg",
    },
    {
        "id": 221316,
        "name": "普拉莫的苛求体态制服",
        "aliases": ("普拉莫的苛求体态制服", "普拉莫的科球体台制服", "普拉莫"),
        "quality": "普通",
        "ilvl": 55,
        "bind": "拾取后绑定",
        "unique": "唯一",
        "slot_type": "衬衫（不占护甲属性栏）",
        "stats": [],
        "use_lines": [
            "使用：专注。（无冷却时间，点击后立刻将角色朝向/视角转向当前目标）",
        ],
        "flavor": "",
        "source": "任务奖励：从此以后（#82062 · 56级）",
        "meta_right": "售价 71银 37铜",
        "icon_file": "inv_shirt_black_01.jpg",
    },
]

def _item_icon_uri(app_root: pathlib.Path, icon_file: str, item_name: str, v2t_icons: Any) -> str:
    if icon_file:
        p = app_root / "img" / "icons" / icon_file
        if p.is_file():
            return p.as_uri()
        if not icon_file.endswith((".jpg", ".png", ".webp")):
            for ext in (".jpg", ".png", ".webp"):
                p2 = app_root / "img" / "icons" / f"{icon_file}{ext}"
                if p2.is_file():
                    return p2.as_uri()
    return _resolve_icon_uri(app_root, item_name, v2t_icons)


def _match_verified_items(app_root: pathlib.Path, raw_text: str, v2t_icons: Any = None) -> List[Dict[str, Any]]:
    """提取文本中命中的真实游戏物品 Tooltip（仅取已核实 DB2 / items-detail 字段）。"""
    matched: List[Dict[str, Any]] = []
    seen_ids = set()

    for tpl in VERIFIED_CLIENT_ITEMS:
        if any(al in raw_text for al in tpl["aliases"]):
            obj = {k: v for k, v in tpl.items() if k not in ("aliases", "icon_file")}
            obj["stats"] = list(tpl["stats"])
            obj["use_lines"] = list(tpl["use_lines"])
            obj["icon_uri"] = _item_icon_uri(app_root, tpl.get("icon_file") or "", tpl["name"], v2t_icons)
            matched.append(obj)
            seen_ids.add(str(tpl["id"]))

    try:
        items_doc = json.loads((app_root / "data/items.json").read_text(encoding="utf-8")).get("items") or []
        det_doc = json.loads((app_root / "data/items-detail.json").read_text(encoding="utf-8")).get("items") or {}
    except Exception:
        items_doc, det_doc = [], {}

    for it in items_doc:
        nm = (it.get("name") or "").strip()
        iid = str(it.get("id") or "")
        if len(nm) < 4 or iid in seen_ids or nm not in raw_text:
            continue
        d = det_doc.get(iid) or {}
        st_lines = [str(s) for s in (d.get("st") or []) if str(s).strip()]
        use_lines = [s for s in st_lines if s.startswith(("使用：", "装备：", "击中时可能："))]
        if d.get("use") and d["use"] not in use_lines:
            use_lines.append(str(d["use"]))
        other_stats = [s for s in st_lines if s not in use_lines]
        if not other_stats and not use_lines:
            continue
        slot_val = (it.get("slot") or it.get("typeMain") or "").strip()
        if slot_val in ("材料", "任务", "其它") and not use_lines:
            continue
        icon_f = (it.get("icon") or "").strip()
        raw_q = it.get("quality") if it.get("quality") is not None else it.get("q")
        matched.append({
            "id": int(iid) if iid.isdigit() else iid,
            "name": nm,
            "quality": _QUALITY_CN.get(str(raw_q if raw_q is not None else "").lower(), str(raw_q or "")),
            "ilvl": it.get("ilvl") or d.get("ilvl") or "",
            "bind": d.get("bind") or "",
            "unique": "",
            "slot_type": it.get("slot") or it.get("typeMain") or "",
            "req_level": f"需要等级 {d['req']}" if d.get("req") else "",
            "stats": other_stats[:5],
            "use_lines": use_lines[:3],
            "flavor": "",
            "source": " / ".join(it.get("src") or [])[:48],
            "meta_right": f"售价 {d['sell']}" if d.get("sell") else "",
            "icon_uri": _item_icon_uri(app_root, icon_f, nm, v2t_icons),
        })
        seen_ids.add(iid)
        if len(matched) >= 6:
            break

    return matched


_OCR_INFO_KWS = (
    "护甲", "耐力", "智力", "力量", "敏捷", "精神", "物品等级", "装备：", "使用：", "组合：",
    "冷却", "抗性", "法术", "防御提高", "攻击强度", "专家级", "配方", "设计图", "蓝帖",
    "热修复", "暴雪", "Wowhead", "需要等级", "爆击", "命中", "治疗效果", "伤害提高",
)
_OCR_NOISE_RE = re.compile(
    r"^(?:\d{1,2}:\d{2}|\d+/\d+.*|\d+(?:\.\d+)?%.*|离开战斗|等級\s*\d+|通[緩購缓购].*|[0-9.\s%()（）/]+)$"
)


def _extract_frame_ocr_context(
    videos: List[Dict[str, Any]],
    v2t_root: pathlib.Path,
    *,
    max_chars: int = 10500,
) -> str:
    """复用本地零成本 Apple Vision OCR 缓存，提取视频画面里展示的真实装备属性、套装、技能与蓝帖文字。"""
    if talent_vision is None:
        return ""
    ocr_script = v2t_root / "scripts" / "read_frame_text.swift"
    if not ocr_script.is_file():
        return ""

    blocks: List[str] = []
    seen_sigs = set()
    used_chars = 0

    for v in videos or []:
        aid = str(v.get("aweme_id") or "").strip()
        if not aid:
            continue
        fdir = v2t_root / "output" / "assets" / "frames" / aid
        raw_dir = fdir / "raw"
        if not raw_dir.is_dir():
            continue
        jpgs = sorted(raw_dir.glob("*.jpg"))
        if not jpgs:
            continue
        ocr_map = talent_vision._ocr_frames_cached(jpgs, fdir / "ocr_talent_cache.json", ocr_script)
        for p in jpgs:
            lines = ocr_map.get(str(p)) or []
            if not lines:
                continue
            blob = " ".join(lines)
            score = sum(1 for kw in _OCR_INFO_KWS if kw in blob)
            if score < 2:
                continue
            cleaned: List[str] = []
            for ln in lines:
                s = str(ln).strip()
                if len(s) < 2 or _OCR_NOISE_RE.match(s) or "Questie" in s or "Ouestle" in s:
                    continue
                cleaned.append(s)
            if len(cleaned) < 4:
                continue
            joined = " | ".join(cleaned)
            sig = joined[:90]
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            entry = f"[画面 {p.name}] {joined[:760]}"
            if used_chars + len(entry) > max_chars:
                break
            blocks.append(entry)
            used_chars += len(entry)

    if not blocks:
        return ""
    return (
        "\n\n【视频画面实拍提取的装备属性/技能/蓝帖界面文字（本地OCR，可能有极少繁简/形近错字如剔造=制造、法鄰=法师、宋耀=荣耀、烘定=绑定、几事=几率，请结合下方数据库实名校正，但严禁编造画面外数值）】：\n"
        + "\n".join(blocks)
    )


def _verified_db_hints(app_root: pathlib.Path, raw_text: str) -> str:
    """从 wow-forever 真源库提取命中本素材的实名事实参考，供 LLM 校验专有名词、纠正语音/OCR误听。"""
    hints: List[str] = []
    try:
        items_doc = json.loads((app_root / "data/items.json").read_text(encoding="utf-8"))["items"]
        det_doc = json.loads((app_root / "data/items-detail.json").read_text(encoding="utf-8"))["items"]
        dungeons_doc = json.loads((app_root / "data/dungeons.json").read_text(encoding="utf-8"))
        bis_doc = json.loads((app_root / "data/bis.json").read_text(encoding="utf-8"))
        spells_doc = json.loads((app_root / "data/spells.json").read_text(encoding="utf-8")).get("spells") or []
    except Exception:
        items_doc, det_doc, dungeons_doc, bis_doc, spells_doc = [], {}, {}, {}, []

    # 1. 副本实名与等级区间
    for d in (dungeons_doc.get("newDungeons") or []) + (dungeons_doc.get("classicDungeons") or []):
        nm = d.get("nameCn") or ""
        if nm and nm in raw_text:
            hints.append(f"副本：{nm}（推荐 {d.get('levelRange') or '--'} 级，位于 {d.get('zoneCn') or '--'}）")

    # 1b. 海加尔 T1 团本套装官方正名（18套，用于纠正视频 OCR 里的错字如 宋耀->荣耀、野遢->野蛮）
    raid_sets = bis_doc.get("raidSets") or []
    if raid_sets and any(k in raw_text for k in ("团本套装", "团统套装", "专家级", "海加尔", "荣耀战", "正义护", "法力闪焰", "信念法衣", "丛林守护", "野蛮猎", "唤灵者")):
        set_summary = "；".join(
            f"{rs.get('clsCn')}({rs.get('spec')}):{rs.get('name')}[{rs.get('armor')}]"
            for rs in raid_sets
        )
        hints.append(f"本站已登记海加尔峰首套团本套装（18套官方中文名）：{set_summary}")

    # 1c. 36 套无限新增/地下城套装命中
    for iset in (bis_doc.get("itemSets") or []):
        snm = (iset.get("nameCn") or "").strip()
        if len(snm) >= 3 and snm in raw_text:
            hints.append(f"套装：{snm}（{iset.get('level') or '--'}级，{iset.get('pieceCount') or '--'}件套）")

    # 1d. 技能书精准命中（附真实职业与技能说明）
    spell_hits = 0
    for sp in spells_doc:
        snm = (sp.get("nameCn") or sp.get("name") or "").strip()
        if len(snm) >= 3 and snm in raw_text:
            desc = str(sp.get("desc") or sp.get("summary") or "")[:70]
            hints.append(f"技能：{snm}（{sp.get('classCn') or sp.get('classId') or '--'} · {desc}）")
            spell_hits += 1
            if spell_hits >= 5:
                break

    # 2. 海加尔邮政背包等关键任务背包（防 ASR 把 18 格听成 48 格）
    if "背包" in raw_text or "海加尔" in raw_text:
        it_bag = next((x for x in items_doc if str(x.get("id")) == "260307"), None)
        if it_bag:
            st = (det_doc.get("260307") or {}).get("st") or []
            hints.append(f"物品：{it_bag['name']}（{' / '.join(st)}，卖价 {(det_doc.get('260307') or {}).get('sell') or '--'}）")

    # 3. 黑石深渊隐藏任务 #82062 与沧桑的旅行者标准名
    if "从此以后" in raw_text or "旅行者" in raw_text or "黑石深渊" in raw_text:
        hints.append(
            "任务：从此以后（ID #82062，黑石深渊 56 级任务 / 48 级可接，与「沧桑的旅行者」交谈；"
            "奖励 8395 经验、85 银、四大主城声望 +300、普拉莫的苛求体态制服、混调干果×3，另有玩具旅行者标志）；"
            "NPC 附近路线涉及「宝库傀儡」与天裔翼落/缓落/漂浮/降落伞跳桥"
        )

    # 4. 命中物品的完整游戏内属性 Tooltip
    for it in _match_verified_items(app_root, raw_text):
        parts = [
            f"ID {it['id']}" if it.get("id") else "",
            f"品质:{it['quality']}" if it.get("quality") else "",
            f"装等:{it['ilvl']}" if it.get("ilvl") else "",
            it.get("bind") or "",
            it.get("unique") or "",
            it.get("slot_type") or "",
            " / ".join(ningjing_studio._tt_stat_lines(it.get("stats"))),
            " / ".join(ningjing_studio._tt_stat_lines(it.get("use_lines"))),
            it.get("flavor") or "",
            it.get("meta_right") or "",
            it.get("source") or "",
        ]
        hints.append(f"游戏内真实物品「{it['name']}」：" + " ｜ ".join(p for p in parts if p))

    # 5. 高频专名提醒
    if "猎人" in raw_text or "断牙" in raw_text or "断崖" in raw_text:
        hints.append("猎人经典1.0攻速宠物标准名：断牙（荒芜之地稀有豹，非'断崖'）；可与海加尔山新1.0攻速豹对比")

    return "\n".join(f"- {h}" for h in hints[:20])


_ARTICLE_STRUCTURES: List[Dict[str, str]] = [
    {
        "id": "verify",
        "name": "实测核验型",
        "guide": (
            "本篇采用【实测核验型】结构（严禁照搬原素材行文顺序）：\n"
            "  - 第 1 节：先抛核心结论与适用前提（什么等级/职业/场景下成立）；\n"
            "  - 第 2 节：对照上方【数据库已核实名参考】逐项核对，补出原分享没讲全的具体属性、前置或门槛；\n"
            "  - 第 3 节：拆解真实收益与时间/资源账，点出容易被忽略的细节；\n"
            "  - 第 4 节（及后续）：给出不同玩家群体的直接操作建议与避坑提醒。"
        ),
    },
    {
        "id": "pitfall",
        "name": "清单避坑型",
        "guide": (
            "本篇采用【清单避坑型】结构（严禁照搬原素材行文顺序）：\n"
            "  - 第 1 节：开篇直接点出这个主题下玩家最容易踩的 1~2 个高成本大坑；\n"
            "  - 第 2 节：按阶段/优先级理清执行清单（先做什么、后做什么、哪些可以跳过）；\n"
            "  - 第 3 节：用【数据库已核实名参考】里的真实装备/任务/机制给出硬依据；\n"
            "  - 第 4 节（及后续）：收束成一套进游戏就能照着干的省心流程。"
        ),
    },
    {
        "id": "compare",
        "name": "对比拆解型",
        "guide": (
            "本篇采用【对比拆解型】结构（严禁照搬原素材行文顺序）：\n"
            "  - 第 1 节：先摆清大家最容易纠结的核心分歧或常见误区；\n"
            "  - 第 2 节：多维度横向对比不同路线/职业/方案的门槛、投入与实际体验；\n"
            "  - 第 3 节：结合实装数据与真实刷本/练级场景做拆解验证；\n"
            "  - 第 4 节（及后续）：按「独狼/轻度/开荒」给出一句话选型建议。"
        ),
    },
]

_KEYWORD_REPLY_VARIANTS: Dict[str, List[str]] = {
    "团本": [
        "准备打 12.10 团本的兄弟，公众号后台回个【团本】，黑龙门任务 11 步和开荒筹备清单都能直接对照着勾。",
        "想核对黑龙门任务进度或团本药水/抗性准备的，直接在本号后台发【团本】就能拿到对照工具。",
        "12.10 团本门任务和筹备表我都整理好了，进后台回复【团本】就能直接打开看。",
        "还在跑门任务或者算开荒抗性的兄弟，后台顺手回一句【团本】，清单和步骤都有。",
        "需要 12.10 团本筹备清单和门任务打卡表的，公众号后台直接回复【团本】自取。",
    ],
    "配装": [
        "想看 60 级团前配装、海加尔峰 T1 和同部位备选出处的，公众号后台回个【配装】就能直接查。",
        "纠结哪个部位先换、备选去哪刷的兄弟，本号后台发【配装】就能直接翻各职业清单。",
        "60 级团前 27 套配装和备选掉落我都收齐了，进后台回复【配装】就能按部位对照。",
        "刷本前想核一下自己职业的团前备选件，后台回个【配装】直接打开查就行。",
        "需要 60 级团前配装与海加尔峰 T1 出处表的兄弟，公众号后台回复【配装】即可自取。",
    ],
    "天赋": [
        "想对照各职业无限服魔改天赋和练级加点的，公众号后台回个【天赋】就能直接点开模拟器看。",
        "洗天赋前拿不准点法的兄弟，本号后台发【天赋】，九职业实装天赋树和练级加点都能直接对照。",
        "无限服九职业天赋树变动和练级方案都整理好了，进后台回复【天赋】就能直接查。",
        "准备洗点开荒或者练小号的，后台顺手回一句【天赋】就能拿到现行版本对照工具。",
        "需要无限服九职业练级天赋与模拟器对照的兄弟，公众号后台回复【天赋】即可自取。",
    ],
    "副本": [
        "38 座副本的顺路任务、接取坐标和首领掉落都整理好了，公众号后台回个【副本】就能直接查。",
        "进本前想顺手把前置任务全接齐、看看首领掉什么的，本号后台发【副本】直接对照就行。",
        "跑本怕漏任务或者查不到新本入口坐标的兄弟，进后台回复【副本】就能打开完整清单。",
        "刷五人本查顺路任务和掉落的，后台顺手回个【副本】就能按等级直接筛选。",
        "需要 38 座副本顺路任务坐标与掉落清单的兄弟，公众号后台回复【副本】即可自取。",
    ],
    "无限": [
        "平时查副本坐标、配装出处、天赋加点或常用宏，在公众号后台回个【无限】就能直接调出工具。",
        "想把无限服的副本任务、团前配装和天赋速查放在手边的兄弟，本号后台发【无限】就行。",
        "玩无限服常用的副本表、配装清单和宏命令我都归在一处了，后台回复【无限】直接打开。",
        "需要随时查副本掉落、天赋或配装对照的，后台顺手回一句【无限】就能自取。",
        "需要无限服副本坐标、配装清单、天赋模拟与常用宏速查的，公众号后台回复【无限】即可。",
    ],
}

_KEYWORD_REPLY_MAP: Dict[str, str] = {k: v[0] for k, v in _KEYWORD_REPLY_VARIANTS.items()}

_FOOTNOTE_VARIANTS: Dict[str, List[str]] = {
    "nga_hot": [
        "注：以上整理自近期玩家社区讨论与现行客户端信息，仅作思路参考，具体机制请以游戏内实装为准。",
        "注：本文结合社区实测反馈与现行版本规则梳理，不代表官方口径，细节以游戏内实装及公告为准。",
        "注：围绕近期热议整理的实操参考，具体数值与改动请以游戏内最新实装为准。",
    ],
    "nga_qa": [
        "注：以上结合玩家高频实测与现行版本规则梳理，具体机制和细节请以游戏内实装为准。",
        "注：本文按现行客户端数据与实测口径整理，若后续有热修调整，请以游戏内为准。",
        "注：针对常见疑问整理的核对参考，游戏内机制如有更新，请以官方公告及实装为准。",
    ],
    "video": [
        "注：以上结合玩家分享与游戏内实装数据核对整理，具体规则与数值请以实装为准。",
        "注：本文按现行版本实装情况核验梳理，仅作玩法参考，细节以游戏内最新调整为准。",
        "注：部分实测口径来自公开玩家经验并经现行数据复核，实际效果请以游戏内实装为准。",
    ],
}


def _pick_keyword_reply_line(keyword: str, seed_text: str = "") -> str:
    kw = keyword if keyword in _KEYWORD_REPLY_VARIANTS else "无限"
    pool = _KEYWORD_REPLY_VARIANTS[kw]
    idx = hashlib.sha1(f"kw:{kw}:{seed_text}".encode("utf-8")).digest()[0] % len(pool)
    return pool[idx]


def _pick_footnote_line(kind: str, seed_text: str = "") -> str:
    pool = _FOOTNOTE_VARIANTS.get(kind) or _FOOTNOTE_VARIANTS["video"]
    idx = hashlib.sha1(f"fn:{kind}:{seed_text}".encode("utf-8")).digest()[0] % len(pool)
    return pool[idx]


def _load_author_kb(v2t_root: pathlib.Path) -> Dict[str, Any]:
    """加载作者真实经验/避坑知识库（优先读取 video2text/config/author_kb.json，回退仓库内置 seed）。"""
    here = pathlib.Path(__file__).resolve().parent
    for cand in (
        v2t_root / "config" / "author_kb.json",
        pathlib.Path.home() / "Documents/project/video2text/config/author_kb.json",
        here / "author_kb_seed.json",
    ):
        if cand.is_file():
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("entries"), list):
                    return doc
            except Exception:
                pass
    return {"owner": "老张", "entries": []}


_GENERIC_KB_TAGS = {"副本", "地下城", "装备", "任务", "职业", "练级", "专业", "无限", "插件", "声望"}


def _match_author_kb(v2t_root: pathlib.Path, query_text: str, limit: int = 2, *, title_text: str = "") -> Dict[str, Any]:
    """按主题关键词从 author_kb.json 精准挑选真实避坑与视角（避免仅凭泛词硬塞偏题内容）。

    标题命中优先：正文泛提职业名（术士/萨满/战士等）不能让职业热修条目压过标题主题条目，
    否则团本稿会配上「别冲动起号 + 回复【天赋】」这类跑题结尾。
    """
    kb = _load_author_kb(v2t_root)
    txt_low = str(query_text or "").lower()
    title_low = str(title_text or "").lower()
    scored: List[tuple] = []
    for entry in kb.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        tags = [str(t).strip() for t in (entry.get("tags") or []) if str(t).strip()]
        hits = [t for t in tags if t.lower() in txt_low]
        specific_hits = [h for h in hits if h not in _GENERIC_KB_TAGS]
        # 必须命中至少 1 个具体业务词，或命中 >= 2 个标签才选用，严禁泛词「副本」硬拉偏题配装条目
        if specific_hits or len(hits) >= 2:
            t_hits = [t for t in tags if title_low and t.lower() in title_low]
            t_specific = [h for h in t_hits if h not in _GENERIC_KB_TAGS]
            scored.append((len(t_specific), len(t_hits), len(specific_hits), len(hits), sum(len(h) for h in hits), entry))
    scored.sort(key=lambda x: x[:5], reverse=True)
    titled = [x for x in scored if x[1] > 0]
    pool = titled or scored
    picked = [x[5] for x in pool[:max(1, int(limit))]]

    lines: List[str] = []
    for idx, e in enumerate(picked, 1):
        pf = str(e.get("pitfall") or "").strip()
        ang = str(e.get("author_angle") or "").strip()
        lines.append(f"{idx}. 真实避坑：{pf}\n   作者视角：{ang}")

    top_kw = str((picked[0].get("keyword_reply") if picked else "") or "无限").strip()
    if top_kw not in _KEYWORD_REPLY_VARIANTS:
        top_kw = "无限"
    starter_note = str((picked[0].get("author_angle") if picked else "") or "").strip()
    return {
        "owner": str(kb.get("owner") or "老张"),
        "entries": picked,
        "prompt_block": "\n".join(lines),
        "author_note_default": starter_note,
        "keyword_reply": top_kw,
        "keyword_reply_line": _pick_keyword_reply_line(top_kw, query_text[:80]),
    }


def _pick_structure(slot_key: str, title: str) -> Dict[str, str]:
    idx = hashlib.sha1(f"{slot_key}:{title}".encode("utf-8")).digest()[0] % len(_ARTICLE_STRUCTURES)
    return _ARTICLE_STRUCTURES[idx]


def _build_llm_prompt(
    topic_title: str,
    context_text: str,
    db_hints: str = "",
    *,
    kb_block: str = "",
    structure: Optional[Dict[str, str]] = None,
) -> str:
    hints_block = f"\n【本站数据库已核实名参考（遇到同音错听以此为准）】：\n{db_hints}\n" if db_hints else ""
    kb_section = (
        f"\n【作者真实经验/避坑知识库（只能选用以下真实条目融入解读与批注，严禁凭空编造库外个人经历）】：\n{kb_block}\n"
        if kb_block
        else ""
    )
    struct = structure or _ARTICLE_STRUCTURES[0]
    return f"""你是魔兽世界（无限服）资深玩家编辑与信息图表设计师。
请把下方【输入素材】当作「话题引子」，结合【数据库已核实名参考】与【作者真实经验/避坑知识库】，重构出一篇**原创解读与实装核验型**的「双轨内容 JSON」——同时用于渲染 3:4 轮播图卡和公众号内联长文。

【输入选题】：{topic_title}
{hints_block}{kb_section}
【本篇指定结构 —— {struct['name']}】：
{struct['guide']}

【硬性纪律】：
1. **以我方核验与补充为主，绝不复述洗稿**：
   - **禁止照搬原视频的行文顺序和句式**，必须按上方【本篇指定结构】重组内容；把素材观点当作讨论起点，重点用【数据库已核实名参考】和【作者真实经验/避坑知识库】补出原分享没讲全的前提、实装属性与避坑点。
   - 绝对忠于事实：不编造任何未出现的数字、掉落几率、时间或官方未宣布的机制；主播个人经验或猜测必须保留「按玩家实测/社区反馈」，不得写成官方定论。
   - **识别并规避 ASR 错听专名**：若某词明显是同音错写（如“48个背包”实为“18格背包”、“断崖”实为“断牙”、“天意”实为“天裔”），必须对照【数据库已核实名参考】还原正确名称，**绝不能把错别字印上大图**！
2. **去 AI 味、禁止内部术语与套话**：
   - 读者可见文字中严禁出现「口播」「转写」「ASR」「视频1」「整理稿」「素材未提」「素材原话」「素材标题」「待核实」等编辑内部字眼；
   - **严禁使用 AI 套话**（「综上所述」「总而言之」「不难看出」「值得注意的是」「让我们拭目以待」「总的来说」），全文用实在、克制、像老玩家聊天一样的平实口吻；
   - **绝对禁止写「详见视频」「请看画面」「此处略」这类空话**！有具体装备、属性、坐标或机制必须结构化写清。
3. **扎实正文深度（目标阅读时长 ≥1.5 分钟 + 自然覆盖微信搜一搜关键词）**：
   - `prose_sections`：每节写 **2~3 段扎实叙事正文（每节合计 220~320 字）**，既有结论也有为什么、怎么操作、什么坑别踩；自然带出核心搜索词（如 `魔兽世界无限服`、具体职业/副本/装备/任务实名），不要生硬堆砌关键词；重点定性词用 `**词组**` 包裹（染暗金色），重点数字/等级/人数/属性用 `!!数字!!` 包裹（染橙红色）。
   - `author_note`：输出 **1 句 45~90 字的大白话「老张实测批注」**，**必须严格取材自上方【作者真实经验/避坑知识库】**，方便作者发前 10 秒按需微调，绝不编造虚构经历。
   - **当主题涉及具体装备、套装、任务奖励或神器物品时**：
     - 必须专门设计 **2~4 张 `item_tooltips` 真实装备属性卡**（每张卡放 **2 件**装备框 + 1 条简短 `quote`，或放 **1 件**装备框 + `icon_rows`/`pill_rows`），把物品实名、品质、装等、绑定/唯一限制、部位与护甲类型、全部白字基础属性与绿字效果完整填入；
     - 多职业套装全览用 2~3 张 `item_tooltips` + 1~2 张 `icon_rows`（`icon_query` 填纯职业/部位/专业实名）。
   - `cards`：**每张普通卡片包含至少 2 个组件块**，保证 `3:4` 竖版画面饱满（占画高 65%~85%）。
4. **卡片版式多样性（常规选题 4~5 张信息卡；多职业套装全览 5~7 张，相邻卡片变换版式）**：
   - `kpis` / `stat_change` / `hero_stat` / `item_tooltips` / `icon_rows` / `pill_rows` / `timeline` / `compare_boxes` / `q_rows` / `quote` 按需混排。
5. **微信搜一搜 SEO 硬规范（标题 + 摘要 + 首段三处精准埋词）**：
   - `seo_keyword`：提炼本篇唯一核心搜一搜主词（6~14 字，例如 `魔兽无限服黑龙门任务`、`魔兽无限服60级团前配装`、`魔兽无限服九职业天赋`）；
   - `seo_synonyms`：列出 2~3 个玩家可能搜的近义长尾词（例如 `魔兽世界无限`、`奥妮克希亚门任务`、`龙火护符`）；
   - `title`（≤ 28 字）：**主标题前 15 个汉字内必须包含 `魔兽无限` 或 `魔兽无限服` + 本篇核心搜一搜业务词**（不要写漏「魔兽」，不要写空洞情绪标题）；
   - `seo_digest`（60~95 字）：微信搜一搜专用摘要，写成 **「问题 + 核心答案要点」**，必须自然包含 `seo_keyword` 和 1 个近义词（用于直接写入公众号草稿箱摘要栏）；
   - **`lead_text` 与第 1 节首段（前 200 字内）**：必须自然出现 1~2 次 `seo_keyword` 及近义长尾词（不生硬堆砌）；
   - `closing_lines`：**取消打油诗**！只输出 **1~2 句自然大白话收尾**（第 2 句抛一个贴合本篇主题的具体互动提问，引导评论区留言）；
   - **公众号正文零外链纪律**：`prose_sections`、`lead_text`、`author_note`、`closing_lines`、`seo_digest`、`footnote` 中**绝对禁止出现任何网址（如 paoben.top）或二维码/太阳码引导**。

【卡片组件字段精确格式（严格遵守类型，不得把数组写成对象或字符串）】：
- `kpis`: 数组 `[{{"val":"短词","label":"说明"}}]`（最多 3 项）
- `hero_stat`: 对象 `{{"num":"12.10","unit":"首开日期","desc":"一句话说明"}}`
- `compare_boxes`: **2 项对象数组** `[{{"label":"方案A","text":"核心要点（≤55字）","color":"#639BFF"}},{{"label":"方案B","text":"核心要点（≤55字）","color":"#E05A47"}}]`
- `icon_rows`: 数组 `[{{"title":"条目名","icon_query":"纯职业/专业/副本实名","badge":"4字标签","desc":"一句话说明（≤32字）"}}]`
- `pill_rows`: 数组 `[{{"tag":"4字标签","tone":"brown或green或blue","title":"主标题（≤22字）","sub":"补充说明（≤28字）"}}]`
- `q_rows`: 数组 `[{{"symbol":"?","title":"建议或问题（≤22字）","desc":"简短解释（≤36字）"}}]`
- `quote`: **对象** `{{"text":"金句或观察（≤35字）","note":"补充说明（≤25字）"}}`

【严格输出如下 JSON】（不要输出多余解释）：
{{
  "title": "主标题（≤28字，前15字内必含「魔兽无限/魔兽无限服」+核心搜索词）",
  "seo_keyword": "本篇唯一搜一搜主词（6~14字，如 魔兽无限服黑龙门任务）",
  "seo_synonyms": ["近义搜索词1", "近义搜索词2", "近义搜索词3"],
  "seo_digest": "60~95字搜一搜专用摘要（问题 + 核心答案要点，必含主词与近义词，0网址）",
  "column_name": "无限服日报 或 无限服攻略（二选一）",
  "hero_hint": "最贴切主题的2-4字游戏关键词（如 猎人 / 达拉然 / 战士 / 黑上）",
  "lead_text": "1~2句自然口语开篇导语（≤65字，不用AI套话）",
  "cover": {{
    "kicker": "栏目小标签 · 实装核验",
    "title_line1": "封面大标题第一行（≤9字）",
    "title_line2": "封面大标题第二行（≤9字）",
    "subtitle": "副标题一句话（≤22字）"
  }},
  "cards": [
    {{
      "title_line1": "卡片1主标题第一行（≤10字）",
      "title_line2": "卡片1主标题第二行（≤11字，可选）",
      "kpis": [{{"val": "数值", "label": "说明"}}],
      "pill_rows": [{{"tag": "标签", "tone": "green", "title": "要点", "sub": "说明"}}],
      "quote": {{"text": "核心提醒", "note": "补充依据"}}
    }}
  ],
  "prose_sections": [
    {{
      "title": "第1节小标题（≤20字）",
      "paragraphs": [
        "第一段扎实正文（90~140字），自然带出**定性重点**与!!定量数字!!。",
        "第二段结合游戏实装细节与常见误区展开（90~140字），自然引出下方图卡。"
      ],
      "card_index": 1
    }}
  ],
  "author_note": "1句取材自【作者真实经验/避坑知识库】的平实批注（45~90字，严禁编造库外经历）",
  "closing_lines": ["1句自然口语收尾总结。", "💬 互动提问：结合本篇具体玩法抛1个二选一或经验提问？评论区聊聊！"],
  "footnote": "注：本文参考公开玩家分享并结合游戏内实装数据核对整理，具体数值与机制请以游戏内实装及官方公告为准。",
  "caption_text": "200字左右小绿书/头条配文（文末分两行标出：第一行 📱 手机小程序：微信搜「跑本无限助手」；第二行 💻 电脑资料站：浏览器打开 paoben.top）+ 文末5个#话题标签"
}}

【注意】：`prose_sections` 的数量必须与 `cards` 数量**严格一一对应**（常规 4~5 节，多职业套装/装备全览 5~7 节），第 `i` 节的 `prose_sections[i-1]` 必须写第 `i` 张卡 `cards[i-1]` 的同一主题/同一职业，`card_index` 严格等于 `1, 2, ..., N`，**绝对禁止图文错位**！

【输入素材】：
{context_text[:15500]}
"""


def _gather_nga_hot_context(
    nga_threads: Optional[List[Dict[str, Any]]] = None,
    data_dir: Optional[str] = None,
) -> str:
    """将 NGA 热帖线索整理为脱敏背景（不暴露帖主 ID 与原帖链接，防模型抄写原句）。"""
    import os as _os

    d_dir = data_dir or _os.environ.get("NGA_DATA_DIR") or _os.path.expanduser("~/.nga/data")
    lines: List[str] = []
    for idx, th in enumerate(nga_threads or [], 1):
        if not isinstance(th, dict):
            continue
        tid = th.get("tid")
        subj = str(th.get("subject") or th.get("title") or "").strip()
        rep = th.get("replies")
        dt_str = str(th.get("date") or "").strip()
        if not subj and not tid:
            continue
        head = f"- 社区热点线索 {idx}"
        meta = []
        if rep is not None:
            meta.append(f"热议度 {rep} 条讨论")
        if dt_str:
            meta.append(dt_str)
        if meta:
            head += f"（{'，'.join(meta)}）"
        head += f"：{subj}"
        lines.append(head)
        if tid:
            tp = pathlib.Path(d_dir) / "threads" / f"{tid}.json"
            if tp.is_file():
                try:
                    raw = json.loads(tp.read_text(encoding="utf-8"))
                    body = re.sub(r"\s+", " ", str(raw.get("body") or "")).strip()
                    body = re.sub(r"https?://\S+", "", body)
                    body = re.sub(r"\b(?:bbs\.nga\.cn|ngabbs\.com|nga\.178\.com)\S*", "", body, flags=re.I)
                    body = re.sub(r"UID[:：]?\s*\d+", "", body, flags=re.I)
                    body = re.sub(r"\s{2,}", " ", body).strip()
                    if body:
                        lines.append(f"  讨论背景摘录（仅供理解争论焦点，严禁照抄原句）：{body[:900]}")
                except Exception:
                    pass
    if not lines:
        return ""
    return (
        "【近期无限服社区热议线索（仅作选题引子与观点交锋背景，严禁复述原句、严禁提及论坛名或帖主 ID）】\n"
        + "\n".join(lines)
    )


def _build_nga_debate_prompt(
    topic_title: str,
    context_text: str,
    db_hints: str = "",
    *,
    kb_block: str = "",
) -> str:
    hints_block = f"\n【本站数据库已核实名参考（机制/装备/名称以此为准）】：\n{db_hints}\n" if db_hints else ""
    kb_section = (
        f"\n【作者真实经验/避坑知识库（只能选用以下真实条目融入解读与批注，严禁凭空编造库外个人经历）】：\n{kb_block}\n"
        if kb_block
        else ""
    )
    return f"""你是魔兽世界（无限服）资深玩家编辑与爆款微头条/公众号热点评论作者。
请围绕下方【社区热议选题】与【背景线索】，创作一套 **A类高互动热点评论** 的「双轨内容 JSON」——同时用于头条号「微头条」/小绿书 3:4 轮播图卡和公众号内联长文。

【社区热议选题】：{topic_title}
{hints_block}{kb_section}
【合规与创作铁律（必须 100% 遵守）】：
1. **借题发挥、严禁搬运**：
   - 上方社区线索仅用来理解「玩家这几天在吵什么、两派分别站什么立场」。
   - **绝对禁止照抄或改写原帖段落，绝对禁止出现「NGA」「某论坛」「某楼主」「原帖」「链接」及任何发帖人 ID**；统一用「近期无限服社区热议」「不少玩家争论」「支持派/反对派声音」等客观综述口吻。
   - 严禁使用 AI 套话（「综上所述」「总而言之」「不难看出」「值得注意的是」「让我们拭目以待」），全文用老玩家聊天的实在口吻。
2. **事实核验与口径边界**：
   - 凡涉及游戏机制、技能效果、装备属性、副本与官方蓝贴，必须以【数据库已核实名参考】或公开官方信息为准；**严禁编造未出现的官方改动、掉落百分比或内部数据**。
   - 玩家社区的担忧、推测与风向评价，必须明确写「玩家普遍反馈/社区讨论观点」，绝不冒充暴雪官方定论。
3. **A 类高互动结构（4 张高密度竖版图卡 + 4 节扎实正文，专为评论区互动设计）**：
   - 第 1 张卡（争议起火点）：用 `kpis`（讨论焦点/涉及场景/核心分歧，不编造虚假比例）或 `hero_stat` + `pill_rows` + `quote`，一句话讲清「为什么这事最近把玩家吵翻了」。
   - 第 2 张卡（正反观点正面交锋）：**必须使用 `compare_boxes`**（左右两栏鲜明对比支持方 vs 反对方核心逻辑）+ `quote`，制造强冲突感与代入感。
   - 第 3 张卡（背后的玩法账与机制逻辑）：用 `icon_rows`（`icon_query` 填纯职业/装备/专业/副本实名如 `法师`/`术士`/`猎人`/`战士`/`圣骑士`/`德鲁伊`/`锻造`/`附魔`）或 `pill_rows` + `quote`，跳出情绪拆解背后的真实游戏机制、时间成本或资源矛盾。
   - 第 4 张卡（普通玩家应对与互动收尾）：用 `q_rows`（2~3 条中立务实的避坑/选择建议）+ `quote`，不拉偏架，并留下引发评论区站队的思考。
   - 每张普通卡片至少包含 **2 个组件块**，保证 `3:4` 竖版画面饱满不留大黑底。
4. **正文深度、真人批注与微头条配文要求**：
   - `prose_sections`：与 `cards` 严格一一对应（4 节，`card_index` 为 `1, 2, 3, 4`）；每节写 **2~3 段扎实叙事评论（每节合计 200~300 字）**，自然带出 `魔兽世界无限服` 与具体职业/副本/机制词；重点定性词用 `**词组**` 包裹（染暗金色），重点数字/等级/人数用 `!!数字!!` 包裹（染橙红色）。
   - `author_note`：输出 **1 句 45~90 字的大白话「老张实测批注」**，**必须严格取材自上方【作者真实经验/避坑知识库】**，方便作者发前 10 秒按需微调。
   - `title`：必须 **≤ 28 个汉字**，兼顾明确搜索词与冲突悬念感。
   - **公众号正文零外链纪律**：`prose_sections`、`lead_text`、`author_note`、`closing_lines`、`footnote` 中**绝对禁止出现任何网址（如 paoben.top）或二维码引导**。
   - `caption_text`（头条号「微头条」/小绿书配文）：180~240 字，开头第一句直接抛争议钩子，中间 3 行短句提炼两派观点，结尾**必须抛出明确的二选一互动提问**，文末分两行标出双端入口（第一行 `📱 手机小程序：微信搜「跑本无限助手」`；第二行 `💻 电脑资料站：浏览器打开 paoben.top`）+ 5 个 `#魔兽世界无限` 话题标签。
   - `closing_lines`：**取消打油诗**！只输出 1 句自然收尾 + 1 句以 `💬 互动提问：` 开头的专属二选一讨论问题。

【卡片组件字段精确格式（严格遵守类型，不得把数组写成对象或字符串）】：
- `kpis`: 数组 `[{{"val":"短词","label":"说明"}}]`（最多 3 项）
- `hero_stat`: 对象 `{{"num":"12.10","unit":"首开日期","desc":"一句话说明"}}`
- `compare_boxes`: **2 项对象数组** `[{{"label":"支持派观点","text":"核心论据（≤55字）","color":"#639BFF"}},{{"label":"反对派观点","text":"核心论据（≤55字）","color":"#E05A47"}}]`
- `icon_rows`: 数组 `[{{"title":"条目名","icon_query":"纯职业/专业/副本实名","badge":"4字标签","desc":"一句话说明（≤32字）"}}]`
- `pill_rows`: 数组 `[{{"tag":"4字标签","tone":"brown或green或blue","title":"主标题（≤22字）","sub":"补充说明（≤28字）"}}]`
- `q_rows`: 数组 `[{{"symbol":"?","title":"建议或问题（≤22字）","desc":"简短解释（≤36字）"}}]`
- `quote`: **对象** `{{"text":"金句或观察（≤35字）","note":"补充说明（≤25字）"}}`

【严格输出如下 JSON】（不要输出多余解释）：
{{
  "title": "高互动主标题（≤28字，前15字内含「魔兽无限/魔兽无限服」+议题关键词）",
  "seo_keyword": "本篇核心搜一搜词（6~14字）",
  "seo_synonyms": ["近义搜索词1", "近义搜索词2"],
  "seo_digest": "60~95字搜一搜摘要（核心争议问题 + 两派关键结论，0网址）",
  "column_name": "无限服日报",
  "hero_hint": "最贴切主题的2-4字游戏关键词（如 术士 / 法师 / 猎人 / 副本 / 联盟 / 部落 / 铁炉堡）",
  "lead_text": "1~2句自然口语争议导语（≤65字）",
  "cover": {{
    "kicker": "无限服热议 · 观点交锋",
    "title_line1": "封面大标题第一行（≤9字）",
    "title_line2": "封面大标题第二行（≤9字）",
    "subtitle": "副标题一句话（≤22字）"
  }},
  "cards": [
    {{
      "title_line1": "卡片1主标题第一行（≤10字）",
      "title_line2": "卡片1主标题第二行（≤11字，可选）",
      "kpis": [{{"val": "短词", "label": "说明"}}],
      "pill_rows": [{{"tag": "标签", "tone": "green", "title": "要点", "sub": "说明"}}],
      "quote": {{"text": "核心观察", "note": "补充说明"}}
    }}
  ],
  "prose_sections": [
    {{
      "title": "第1节小标题（≤20字）",
      "paragraphs": [
        "第一段扎实评论（90~140字），自然带出**定性重点**与!!定量数字!!。",
        "第二段结合玩法机制与玩家处境展开（90~140字），自然引出下方图卡。"
      ],
      "card_index": 1
    }}
  ],
  "author_note": "1句取材自【作者真实经验/避坑知识库】的平实批注（45~90字，严禁编造库外经历）",
  "closing_lines": ["1句自然口语收尾。", "💬 互动提问：你的选择是A还是B？评论区聊聊！"],
  "footnote": "注：本文围绕近期无限服社区热门讨论整理多方观点与机制参考，不代表官方立场，具体规则与数值请以游戏内实装及官方公告为准。",
  "caption_text": "180-240字微头条/小绿书高互动配文（含二选一提问 + 小程序与资料站双入口 + 5个#话题标签）"
}}

【输入背景线索】：
{context_text[:14000]}
"""


def _build_nga_qa_prompt(
    topic_title: str,
    context_text: str,
    db_hints: str = "",
    *,
    kb_block: str = "",
    seo_keyword_hint: str = "",
) -> str:
    hints_block = f"\n【本站数据库已核实名参考（机制/装备/坐标/任务以此为准）】：\n{db_hints}\n" if db_hints else ""
    kb_section = (
        f"\n【作者真实经验/避坑知识库（只能选用以下真实条目融入解读与批注，严禁凭空编造库外经历）】：\n{kb_block}\n"
        if kb_block
        else ""
    )
    kw_hint = f"\n【建议搜一搜核心主词】：{seo_keyword_hint}\n" if seo_keyword_hint else ""
    return f"""你是魔兽世界（无限服）资深玩家编辑与「微信搜一搜」长尾问答攻略专家。
请围绕下方【玩家高频搜一搜问答选题】与【背景线索】，创作一套 **直接解决玩家具体卡点** 的「搜一搜长尾问答攻略 JSON」——同时用于公众号内联长文和 3:4 轮播图卡。

【玩家高频问答选题】：{topic_title}
{kw_hint}{hints_block}{kb_section}
【合规与 SEO 创作铁律（必须 100% 遵守）】：
1. **以问题作引子、用实装事实作答（绝不搬运原帖）**：
   - 上方社区提问线索仅用来了解「玩家卡在哪一步、最想问什么」。
   - **绝对禁止照抄原帖文字、绝对禁止出现「NGA」「某论坛」「某楼主」「原帖」「链接」及任何发帖人 ID**；统一用「不少无限服玩家问」「很多满级/练级兄弟卡在这一步」等平实口吻。
   - **事实红线**：所有具体任务、装备、配方、技能、坐标、等级门槛优先依据【数据库已核实名参考】或官方公开规则；未在库里确认过的数值或隐藏机制，必须明确标注「以游戏内当前实装为准」，**严禁编造不存在的 NPC 坐标、掉落百分比或假公式**！
2. **微信搜一搜 SEO 3 处精准布局**：
   - `seo_keyword`：唯一搜一搜长尾主词（6~14 字，如 `魔兽无限服海加尔声望`、`魔兽无限服爆本CD`、`魔兽无限服锻造分支`）；
   - `seo_synonyms`：3 个玩家在微信搜索框里会打的近义长尾词；
   - `title`（≤ 28 字）：**前 15 个字内必须自然包含 `魔兽无限服` + 玩家搜索的核心问题词**（采用「问题 + 解决方案」结构，例如 `魔兽无限服爆本CD怎么算？1小时次数规则与避坑`）；
   - `seo_digest`（60~95 字）：写成 **「问题 + 一句话核心答案」**，必含主词与 1 个近义词（0 网址）；
   - **`lead_text` + 第 1 节首段（前 200 字内）**：**先直接给一锤定音的结论**，并自然出现 1~2 次主词和近义词！
3. **扎实问答结构（4 张清晰信息卡 + 4 节实用正文）**：
   - 第 1 节：直接给核心答案与判定条件（省去废话，帮搜索进来的玩家 10 秒解决主问题）；
   - 第 2 节：分步骤操作流程 / 获取路线 / 具体门槛对照；
   - 第 3 节：结合实装数据或游戏机制拆解常见误区（为什么很多人按老 60 经验做会踩坑）；
   - 第 4 节：省心执行建议与延伸关联提醒。
   - 每节写 **2~3 段扎实实操正文（每节 200~300 字）**，禁用「综上所述」「总而言之」「不难看出」等 AI 套话；重点定性词用 `**词组**` 包裹，重点数字/等级用 `!!数字!!` 包裹。
   - `author_note`：1 句 45~90 字的大白话「老张实测批注」，严格取材自上方【作者真实经验/避坑知识库】。
   - **公众号正文零外链纪律**：`prose_sections`、`lead_text`、`author_note`、`closing_lines`、`seo_digest`、`footnote` 中**严禁出现任何网址或二维码引导**。

【卡片组件字段精确格式（严格遵守类型，不得把数组写成对象或字符串）】：
- `kpis`: 数组 `[{{"val":"短词","label":"说明"}}]`（最多 3 项）
- `hero_stat`: 对象 `{{"num":"5次","unit":"每小时上限","desc":"一句话说明"}}`
- `compare_boxes`: **2 项对象数组** `[{{"label":"常见误区","text":"说明（≤55字）","color":"#E05A47"}},{{"label":"正确做法","text":"说明（≤55字）","color":"#52B788"}}]`
- `icon_rows`: 数组 `[{{"title":"条目名","icon_query":"纯职业/专业/副本实名","badge":"4字标签","desc":"一句话说明（≤32字）"}}]`
- `pill_rows`: 数组 `[{{"tag":"4字标签","tone":"brown或green或blue","title":"主标题（≤22字）","sub":"补充说明（≤28字）"}}]`
- `q_rows`: 数组 `[{{"symbol":"?","title":"常见问题（≤22字）","desc":"简短解答（≤36字）"}}]`
- `quote`: **对象** `{{"text":"核心避坑结论（≤35字）","note":"补充说明（≤25字）"}}`

【严格输出如下 JSON】（不要输出多余解释）：
{{
  "title": "搜一搜问答主标题（≤28字，前15字含「魔兽无限服」+核心问题词）",
  "seo_keyword": "唯一搜一搜长尾主词（6~14字）",
  "seo_synonyms": ["近义搜索词1", "近义搜索词2", "近义搜索词3"],
  "seo_digest": "60~95字搜一搜问答摘要（问题 + 核心答案要点，必含主词与近义词，0网址）",
  "column_name": "无限服攻略",
  "hero_hint": "最贴切主题的2-4字游戏关键词（如 副本 / 锻造 / 猎人 / 战士 / 德鲁伊 / 海加尔）",
  "lead_text": "1~2句开门见山直接给结论的导语（≤65字，含核心搜索词）",
  "cover": {{
    "kicker": "无限服答疑 · 实装速查",
    "title_line1": "封面大标题第一行（≤9字）",
    "title_line2": "封面大标题第二行（≤9字）",
    "subtitle": "副标题一句话（≤22字）"
  }},
  "cards": [
    {{
      "title_line1": "卡片1：核心规则与结论",
      "title_line2": "一句话记住关键门槛",
      "kpis": [{{"val": "短词", "label": "核心参数"}}],
      "pill_rows": [{{"tag": "规则", "tone": "green", "title": "要点1", "sub": "简明说明"}}, {{"tag": "规则", "tone": "blue", "title": "要点2", "sub": "简明说明"}}],
      "quote": {{"text": "核心结论", "note": "实装依据"}}
    }},
    {{
      "title_line1": "卡片2：实操步骤与判断",
      "title_line2": "进游戏怎么核对",
      "icon_rows": [{{"title": "实操要点1", "icon_query": "副本", "badge": "实操", "desc": "一句话说明"}}, {{"title": "实操要点2", "icon_query": "插件", "badge": "监控", "desc": "一句话说明"}}],
      "quote": {{"text": "操作提醒", "note": "省心做法"}}
    }},
    {{
      "title_line1": "卡片3：常见误区对比",
      "title_line2": "别按错误印象踩坑",
      "compare_boxes": [{{"label": "常见误区", "text": "错误理解与后果", "color": "#E05A47"}}, {{"label": "正确规则", "text": "游戏内实际机制", "color": "#52B788"}}],
      "quote": {{"text": "避坑要点", "note": "核对口径"}}
    }},
    {{
      "title_line1": "卡片4：省心执行清单",
      "title_line2": "按顺序做少走弯路",
      "q_rows": [{{"symbol": "1", "title": "建议1", "desc": "具体做法"}}, {{"symbol": "2", "title": "建议2", "desc": "具体做法"}}],
      "quote": {{"text": "总结一句", "note": "实战建议"}}
    }}
  ],
  "prose_sections": [
    {{
      "title": "第1节小标题（≤20字）",
      "paragraphs": [
        "第一段开门见山给结论（90~140字），自然带出**定性重点**与!!定量数字!!。",
        "第二段补充前提条件与避坑细节（90~140字），自然引出下方图卡。"
      ],
      "card_index": 1
    }}
  ],
  "author_note": "1句取材自【作者真实经验/避坑知识库】的平实批注（45~90字，直接写内容，不要以「老张实测批注：」开头，严禁偏题或编造经历）",
  "closing_lines": ["1句实在收尾总结。", "💬 互动提问：你在游戏里还遇到过哪步卡住的细节？评论区留言我帮你核对！"],
  "footnote": "注：本文围绕无限服玩家高频疑问结合现行客户端数据与公开规则整理，具体机制与数值请以游戏内实装及官方公告为准。",
  "caption_text": "180-240字小绿书/头条问答干货配文（开头直击痛点+3点结论+小程序与资料站双入口+5个#话题标签）"
}}

【强制硬要求】：`cards` **必须严格输出 4 张不同版式的信息卡**，`prose_sections` 必须同样为 **4 节**，且 `card_index` 严格等于 `1, 2, 3, 4` 一一对应，**严禁只输出 1~2 张图卡**！

【输入提问线索与背景】：
{context_text[:14000]}
"""


_AI_CLICHES = ("综上所述", "总而言之", "不难看出", "值得注意的是", "让我们拭目以待", "总的来说")


def _clean_author_note_text(note: str) -> str:
    s = str(note or "").strip()
    s = re.sub(r"^(?:老张实测批注|实测批注|老张批注|作者批注)\s*[:：]\s*", "", s)
    return s.strip()


try:
    from pypinyin import lazy_pinyin as _lazy_pinyin, Style as _PyStyle
except Exception:
    _lazy_pinyin = None


@lru_cache(maxsize=4096)
def _char_py(ch: str) -> str:
    if _lazy_pinyin is None:
        return ""
    try:
        return _lazy_pinyin(ch, style=_PyStyle.NORMAL)[0]
    except Exception:
        return ""


@lru_cache(maxsize=4)
def _official_name_index(app_root_str: str) -> Dict[str, Any]:
    """真源官方专名索引（副本/区域/团本/套装/技能/物品/职业），供生成后内容级错写扫描。"""
    root = pathlib.Path(app_root_str)
    names: set = set()
    item_names: set = set()
    ids: set = set()

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("nameCn", "name", "titleCn", "title", "zoneCn") and isinstance(v, str) and 2 <= len(v.strip()) <= 12:
                    names.add(v.strip())
                else:
                    _walk(v)
        elif isinstance(node, list):
            for x in node:
                _walk(x)

    for rel in ("data/dungeons.json", "data/raid-launch.json", "data/bis.json", "data/spells.json"):
        try:
            _walk(json.loads((root / rel).read_text(encoding="utf-8")))
        except Exception:
            pass
    try:
        for it in json.loads((root / "data/items.json").read_text(encoding="utf-8")).get("items") or []:
            nm = str(it.get("name") or "").strip()
            if len(nm) >= 2:
                names.add(nm)
                item_names.add(nm)
            if it.get("id") is not None:
                ids.add(str(it["id"]))
    except Exception:
        pass
    for tpl in VERIFIED_CLIENT_ITEMS:
        nm = str(tpl.get("name") or "").strip()
        if nm:
            names.add(nm)
            item_names.add(nm)
        ids.add(str(tpl.get("id") or ""))
    try:
        from . import term_glossary
        names.update(term_glossary.WOW_CLASSES.keys())
        # 词库是人工确认过的官方正名清单：真源库滞后时（如 Mac 克隆未同步新团本）兜底供扫描与核验
        for grp in term_glossary.load().get("groups") or []:
            for t in grp.get("terms") or []:
                t = str(t).strip()
                if 2 <= len(t) <= 12:
                    names.add(t)
                    item_names.add(t)
            for ob in grp.get("observed") or []:
                c = str(ob.get("correct") or "").strip()
                if 2 <= len(c) <= 12:
                    names.add(c)
                    item_names.add(c)
    except Exception:
        pass
    names.discard("")
    prefixes = {nm[:k] for nm in names for k in range(2, len(nm))}
    return {"names": sorted(names), "name_set": names, "item_names": item_names, "ids": ids, "prefixes": prefixes}


# 常见合法同音词（本身是正常汉语词，绝不能当错写拦下）
_LEGIT_WORDS = frozenset((
    "回复", "必须", "必需", "反应", "反映", "权力", "权利", "公式", "公事", "工事", "攻势",
    "截止", "截至", "制定", "制订", "变换", "变幻", "简洁", "简捷", "化妆", "化装",
    "年轻", "年青", "交代", "交待", "厉害", "利害", "品味", "品位", "启事", "启示",
    "审查", "审察", "树立", "竖立", "停止", "停滞", "委屈", "委曲", "消失", "消逝",
    "修养", "休养", "需要", "须要", "震动", "振动", "终身", "终生", "蔓延", "漫延",
    "牟取", "谋取", "溶化", "融化", "熔化", "退化", "蜕化", "水力", "水利", "期中", "期终",
))
# 差异字若是虚词/常用副词，说明窗口跨了词边界（如「海加尔与」），不是错写
_FUNC_CHARS = frozenset("与和及或的了是在有等而并且之其每各另别没不很最更再又也都会能可要")


def _scan_name_typos(blob: str, names: List[str], name_set: set, prefixes: Optional[set] = None) -> List[Tuple[str, str]]:
    """扫描与官方专名同长度、逐位同音（或 >=4 字仅一字之差）的疑似错写窗口。

    不依赖已知错字表：任何新出现的同音错听/OCR 错字，只要与真源官方名构成
    同音替换关系就会被拦下，交给修复轮按官方正名统一改正。
    精度护栏：合法同音词白名单、虚词跨边界护栏、官方名更长前缀（合法简称）保护。
    """
    prefixes = prefixes or set()
    grams = {blob[i:i + 2] for i in range(len(blob) - 1)}
    chars = set(blob)
    out: List[Tuple[str, str]] = []
    seen: set = set()
    for nm in names:
        L = len(nm)
        if L < 2:
            continue
        if L == 2:
            if nm[0] not in chars and nm[1] not in chars:
                continue
        elif not any(nm[i:i + 2] in grams for i in range(L - 1)):
            continue
        for i in range(len(blob) - L + 1):
            w = blob[i:i + L]
            if w == nm or w in seen or w in name_set or w in prefixes or w in _LEGIT_WORDS:
                continue
            diff = [j for j in range(L) if w[j] != nm[j]]
            if not diff:
                continue
            if any(w[j] in _FUNC_CHARS for j in diff):
                continue
            if len(diff) == 1 and L >= 4:
                ok = True
            else:
                ok = all(_char_py(w[j]) and _char_py(w[j]) == _char_py(nm[j]) for j in diff)
            if ok:
                seen.add(w)
                out.append((w, nm))
    return out


def _audit_generated_article(
    parsed: Dict[str, Any],
    *,
    topic_title: str,
    is_nga_any: bool,
    web_dom: str = "paoben.top",
    app_root: Optional[pathlib.Path] = None,
    kb_tags: Optional[List[str]] = None,
    keyword_reply: str = "",
) -> List[str]:
    """每次生成后拿本篇内容做体检：事实红线、图卡数量、SEO、纯净合规，
    以及内容级检查（专名同音错写扫描、装备真源实装核验、结尾主题一致性、封面行宽），返回问题列表（空即通过）。"""
    issues: List[str] = []
    title = str(parsed.get("title") or "").strip()
    seo_digest = str(parsed.get("seo_digest") or "").strip()
    lead = str(parsed.get("lead_text") or "").strip()
    cards = [c for c in (parsed.get("cards") or []) if isinstance(c, dict)]
    secs = [s for s in (parsed.get("prose_sections") or []) if isinstance(s, dict)]

    # 1. 图卡数量与图文对齐
    if len(cards) < 3:
        issues.append(f"信息图卡数量不足（当前仅 {len(cards)} 张，必须严格输出 3~4 张不同版式的 cards 并与 prose_sections 1..N 一一对应）")
    if len(secs) < 3:
        issues.append(f"正文分节数量不足（当前仅 {len(secs)} 节，需 3~4 节扎实正文）")
    elif len(cards) >= 3 and len(cards) != len(secs):
        issues.append(f"图卡数（{len(cards)}）与正文分节数（{len(secs)}）不一致，必须严格一一对应")

    # 2. 搜一搜 SEO 检查
    if not any(k in title[:15] for k in ("魔兽无限", "魔兽世界无限")):
        issues.append(f"主标题前 15 字未包含「魔兽无限」或「魔兽无限服」（当前标题：{title}）")
    if len(seo_digest) < 28:
        issues.append("缺少 60~95 字的搜一搜问答式摘要 seo_digest（问题 + 核心答案要点）")

    # 3. 拼出公众号正文可见文本做红线扫描
    wx_parts = [title, seo_digest, lead, str(parsed.get("author_note") or ""), str(parsed.get("footnote") or "")]
    for s in secs:
        wx_parts.append(str(s.get("title") or ""))
        wx_parts.extend(str(p) for p in (s.get("paragraphs") or []))
    wx_parts.extend(str(x) for x in (parsed.get("closing_lines") or []))
    wx_blob = "\n".join(wx_parts)
    all_blob = wx_blob + "\n" + json.dumps(cards, ensure_ascii=False)

    # 3a. 常见魔兽游戏机制幻觉拦截（爆本 CD 绝非整点重置；排除“不是/绝非/误以为”等辟谣语境）
    if any(k in f"{topic_title} {title}" for k in ("爆本", "1小时CD", "副本CD", "一小时CD")):
        bad_reset = False
        for m in re.finditer(r"整点重置|按整点划分|下一个整点|整点清零|2:00前|2:00后计数重置", all_blob):
            ctx_before = all_blob[max(0, m.start() - 10) : m.start()]
            if not re.search(r"不是|绝非|并非|非|误以为|以为|别按|切忌|错误", ctx_before):
                bad_reset = True
                break
        if bad_reset:
            issues.append(
                "严重游戏事实错误：魔兽爆本 CD 绝不是「整点重置」！正确机制为「滚动 60 分钟窗口」——"
                "同账号全角色共享每小时最多进入 5 个新副本 ID，从第 1 次进新本起满 60 分钟才释放第 1 个名额"
                "（如 1:15 进第 1 次要到 2:15 才解封第 1 个名额，而非 2:00 整点清零）；且未重置副本进出同一 ID 不额外计次。"
                "请立刻修正正文、图卡与 seo_digest 中所有整点重置错误表述！"
            )

    # 3b. 掉率百分比红线（严禁编造掉落几率百分比）
    if re.search(r"(?:掉率|掉落率|掉落几率|爆率)\s*(?:约|为|是|高达|仅有)?\s*\d+(?:\.\d+)?%", all_blob):
        issues.append("触犯红线：文中出现了具体掉落几率百分比，本站严禁写掉率百分比，请删去具体掉率数字")

    # 3c. 公众号正文外链/论坛脱敏/AI套话检查
    if web_dom.lower() in wx_blob.lower() or "http://" in wx_blob.lower() or "https://" in wx_blob.lower():
        issues.append(f"公众号正文字段（title/seo_digest/prose_sections/author_note/footnote）禁止出现站外网址或 {web_dom}")
    if is_nga_any and re.search(r"\bNGA\b|bbs\.nga\.cn|某楼主|原帖链接", wx_blob, re.I):
        issues.append("社区脱敏违规：文中出现了 NGA / 某楼主 / 原帖链接字眼，请改为「近期无限服社区/不少玩家」")
    hit_cliches = [c for c in _AI_CLICHES if c in wx_blob]
    if hit_cliches:
        issues.append(f"出现禁止使用的 AI 套话（{'、'.join(hit_cliches)}），请改为自然实在的玩家口吻")

    # 3d. 内容级专名错写扫描：对真源官方名做同音/近形窗口比对，覆盖词库之外的新错字
    if app_root is not None:
        idx = _official_name_index(str(app_root))
        for w, nm in _scan_name_typos(all_blob, idx["names"], idx["name_set"], idx["prefixes"])[:8]:
            issues.append(f"疑似专名错写：「{w}」与官方正名「{nm}」同音/近形，请核对真源库后全文统一改为「{nm}」")
        # 3e. 装备 Tooltip 真源实装核验：模型编造或错写的 ID/名称一律拦下
        for c in cards:
            for tt in (c.get("item_tooltips") or []):
                if not isinstance(tt, dict):
                    continue
                iid = str(tt.get("id") or "").strip()
                nm = str(tt.get("name") or "").strip()
                if (iid and iid in idx["ids"]) or (nm and nm in idx["item_names"]):
                    continue
                issues.append(f"装备「{nm}」（ID {iid or '无'}）不在真源 items.json 与已确认正名清单，请核对官方 ID/名称或删除该 tooltip")

    # 3f. 结尾与标题主题一致性：顺手提醒/互动结尾必须落在本篇主题或知识库关键词上
    ending = "\n".join([str(parsed.get("author_note") or "")] + [str(x) for x in (parsed.get("closing_lines") or [])])
    if ending.strip():
        bridge = {title[i:i + 2] for i in range(len(title) - 1)}
        bridge.update(str(t) for t in (kb_tags or []))
        if keyword_reply:
            bridge.add(str(keyword_reply))
        if not any(b and b in ending for b in bridge):
            issues.append("结尾（author_note/closing_lines）与标题主题脱节：请围绕本篇标题主题与关键词重写顺手提醒与互动结尾，严禁塞入无关话题")

    # 3g. 封面单行标题宽度：1:1 裁切安全带 720px / 58px 字号约容 12 字
    cov = parsed.get("cover") or {}
    if isinstance(cov, dict):
        for k in ("title_line1", "title_line2"):
            ln = str(cov.get(k) or "")
            if len(ln) > 12:
                issues.append(f"封面 {k} 超 12 字（{len(ln)} 字），会在 1:1 缩略图裁切带内换行溢出，请精简或拆行")

    return issues


def _repair_generated_json(
    client: Any,
    *,
    ai_config: Dict[str, str],
    parsed: Dict[str, Any],
    issues: List[str],
    kb_block: str,
    db_hints: str,
) -> Dict[str, Any]:
    """针对质检发现的问题做 1 次精准校对修复，保证落盘即为可直接发布的正确版本。"""
    issue_txt = "\n".join(f"{i}. {msg}" for i, msg in enumerate(issues, 1))
    kb_txt = f"\n【权威事实与真实经验参考（严禁违背）】：\n{kb_block}\n" if kb_block else ""
    db_txt = f"\n【客户端数据库实名参考】：\n{db_hints}\n" if db_hints else ""
    repair_prompt = f"""你是魔兽世界（无限服）资深审核主编。下方是一份待发布的 JSON 稿件，但自动质检发现了以下必须立刻修正的错误：

【必须逐条修正的问题】：
{issue_txt}
{kb_txt}{db_txt}
【修正要求】：
1. 逐条彻底修掉上面列出的所有事实错误、专名错写、图卡缺失、SEO 主词位置或合规问题；疑似专名错写一律以真源官方正名为准全文统一替换；
2. 保持原 JSON 全部顶层字段结构完整（`title`, `seo_keyword`, `seo_synonyms`, `seo_digest`, `column_name`, `hero_hint`, `lead_text`, `cover`, `cards`, `prose_sections`, `author_note`, `closing_lines`, `footnote`, `caption_text`）；
3. `cards` 必须有 3~4 张不同版式的完整信息卡且与 `prose_sections`（`card_index: 1..N`）严格一一对应，每个卡片组件严格遵守对象数组/对象格式；
4. `author_note` 直接写内容，不要以「老张实测批注：」开头；严禁偏题硬塞无关内容；
5. 严格只输出修正后的完整 JSON（不要输出多余解释）。

【待修正的 JSON】：
{json.dumps(parsed, ensure_ascii=False)}
"""
    kwargs: Dict[str, Any] = {
        "model": ai_config.get("model") or "deepseek-v4-pro",
        "messages": [{"role": "user", "content": repair_prompt}],
        "temperature": 0.15,
        "response_format": {"type": "json_object"},
    }
    if ai_config.get("editorial"):
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
    resp = client.chat.completions.create(**kwargs)
    raw_repaired = resp.choices[0].message.content or ""
    try:
        from . import term_glossary
        raw_repaired = term_glossary.normalize_wow(raw_repaired, raw_repaired)
    except Exception:
        pass
    repaired = _parse_llm_json(raw_repaired)
    return repaired if (repaired and repaired.get("cards") and repaired.get("prose_sections")) else parsed


def generate_pack_from_today_topic(
    *,
    db_path: pathlib.Path,
    ai_config: Dict[str, str],
    out_root: pathlib.Path,
    slot_key: str,
    title: str,
    video_ids: Optional[List[int]] = None,
    summary_id: Optional[int] = None,
    supplement_ids: Optional[List[int]] = None,
    source_kind: str = "",
    nga_threads: Optional[List[Dict[str, Any]]] = None,
    seo_keyword_hint: str = "",
    progress_cb=None,
) -> Dict[str, Any]:
    """端到端将今日选题生成宁静风双模态成品包。"""
    def _prog(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    is_nga_qa = (source_kind == "nga_qa") or str(slot_key or "").startswith("ngaqa-")
    is_nga_hot = (not is_nga_qa) and ((source_kind == "nga_hot") or str(slot_key or "").startswith("nga-"))
    is_nga_any = is_nga_hot or is_nga_qa

    _prog("正在读取选题素材并校验游戏术语...")
    gathered = gather_topic_materials(
        db_path,
        video_ids=video_ids,
        summary_id=summary_id,
        supplement_ids=supplement_ids,
        title=title,
    )
    if is_nga_any:
        nga_ctx = _gather_nga_hot_context(nga_threads)
        # 仅保留非论坛的辅助视频/官方公告正文，避免把原始论坛作者名塞进上下文
        extra_non_forum = []
        for v in gathered["videos"]:
            if (v.get("source_sheet") or "") != "NGA无限板块" and (v.get("transcript") or "").strip():
                extra_non_forum.append(
                    f"【辅助参考（{v.get('source_sheet')} {(v.get('published_at') or '')[:10]}）】"
                    f"标题：{v.get('title')}\n{(v.get('transcript') or '')[:2200]}"
                )
        parts = [x for x in (nga_ctx, "\n\n".join(extra_non_forum)) if x.strip()]
        if not parts and title:
            parts = [f"【近期无限服玩家高频疑问/热议主题】：{title}"]
        gathered["context_text"] = "\n\n".join(parts)
        gathered["sources_meta"] = (
            ["无限服玩家高频问答整理", "无限服资料库实装核验"]
            if is_nga_qa
            else ["近期无限服社区热议整理", "无限服资料库核验"]
        )

    if not gathered["context_text"].strip():
        raise RuntimeError("该选题暂无可用正文或转写素材，请先完成采集/转写。")

    _prog("正在用大模型拆解「宁静风」双轨结构（叙事正文 + 组件化图卡）...")
    import openai

    app_root = ningjing_studio._find_app_root()
    v2t_root = _find_v2t_root()
    frame_ocr_block = "" if is_nga_any else _extract_frame_ocr_context(gathered["videos"], v2t_root)
    full_context = gathered["context_text"] + frame_ocr_block
    db_hints = _verified_db_hints(app_root, f"{gathered['title']} {full_context}")

    # 按需检测视频帧是否包含天赋加点截图（无天赋画面或社区热议/问答跳过，零额外耗时）
    talent_builds: List[Dict[str, Any]] = []
    if (not is_nga_any) and talent_vision is not None:
        try:
            talent_builds = talent_vision.extract_talent_builds_for_videos(
                gathered["videos"],
                app_root=app_root,
                ai_config=ai_config,
                v2t_root=v2t_root,
                progress_cb=_prog,
            )
        except Exception:
            talent_builds = []

    verified_tb_hints = []
    for tb in talent_builds:
        if tb.get("status") == "verified":
            kt = "、".join(tb.get("key_talents") or [])
            verified_tb_hints.append(
                f"- 视频画面已核实天赋：{tb['class_cn']}（{tb['summary_text']}，共 {tb['total_points']} 点"
                + (f"，核心深层天赋：{kt}" if kt else "")
                + "；正文将自动附带模拟器实图，请勿编造未验证的其他职业点数）"
            )
    if verified_tb_hints:
        db_hints = (db_hints + "\n" if db_hints else "") + "\n".join(verified_tb_hints)

    author_kb = _match_author_kb(v2t_root, f"{gathered['title']} {full_context}", limit=2, title_text=gathered["title"])
    structure = _pick_structure(slot_key, gathered["title"])
    promo_mode = (
        ningjing_studio._resolve_wechat_promo_mode()
        if hasattr(ningjing_studio, "_resolve_wechat_promo_mode")
        else "clean"
    )

    client = openai.OpenAI(
        api_key=ai_config["api_key"],
        base_url=ai_config.get("api_base") or "https://api.deepseek.com",
        timeout=150,
        max_retries=1,
    )
    if is_nga_qa:
        prompt = _build_nga_qa_prompt(
            gathered["title"],
            full_context,
            db_hints=db_hints,
            kb_block=author_kb["prompt_block"],
            seo_keyword_hint=seo_keyword_hint,
        )
    elif is_nga_hot:
        prompt = _build_nga_debate_prompt(
            gathered["title"], full_context, db_hints=db_hints, kb_block=author_kb["prompt_block"]
        )
    else:
        prompt = _build_llm_prompt(
            gathered["title"],
            full_context,
            db_hints=db_hints,
            kb_block=author_kb["prompt_block"],
            structure=structure,
        )
    kwargs: Dict[str, Any] = {
        "model": ai_config.get("model") or "deepseek-v4-pro",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    if ai_config.get("editorial"):
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

    resp = client.chat.completions.create(**kwargs)
    raw_content = resp.choices[0].message.content or ""
    # 输出侧兜底纠偏：模型仍可能把官方正名写成同音错字（深学/东泉谷/复苏种甲），按词库硬纠
    try:
        from . import term_glossary
        raw_content = term_glossary.normalize_wow(raw_content, gathered["title"])
    except Exception:
        pass
    parsed = _parse_llm_json(raw_content)
    if not parsed or not parsed.get("cards") or not parsed.get("prose_sections"):
        raise RuntimeError("模型未能输出有效结构化 JSON，请重试。")

    # 内容级质检闭环：拿本篇内容对真源数据/主题一致性体检，发现问题即修、修完复检，最多 3 轮
    _web_dom_chk = ningjing_studio._resolve_web_domain() if hasattr(ningjing_studio, "_resolve_web_domain") else "paoben.top"
    _kb_tags = [str(t) for t in ((author_kb["entries"][0].get("tags") if author_kb["entries"] else []) or [])]
    _audit_kw = dict(
        topic_title=gathered["title"],
        is_nga_any=is_nga_any,
        web_dom=_web_dom_chk,
        app_root=app_root,
        kb_tags=_kb_tags,
        keyword_reply=author_kb["keyword_reply"],
    )
    audit_issues = _audit_generated_article(parsed, **_audit_kw)
    initial_issues = list(audit_issues)
    audit_repaired = False
    audit_passes = 0
    while audit_issues and audit_passes < 3:
        audit_passes += 1
        _prog(f"自动质检发现 {len(audit_issues)} 处内容问题，第 {audit_passes}/3 轮校对修复...")
        try:
            parsed = _repair_generated_json(
                client,
                ai_config=ai_config,
                parsed=parsed,
                issues=audit_issues,
                kb_block=author_kb["prompt_block"],
                db_hints=db_hints,
            )
            audit_repaired = True
        except Exception:
            break
        audit_issues = _audit_generated_article(parsed, **_audit_kw)
    final_audit_issues = audit_issues
    quality_audit = {
        "passed": len(final_audit_issues) == 0,
        "repaired": audit_repaired,
        "passes": audit_passes,
        "initial_issues": initial_issues,
        "remaining_issues": final_audit_issues,
    }

    _prog("正在匹配无限服高清图标与主题原画，准备 Playwright 渲染...")
    try:
        from .graphics import icons as v2t_icons
    except Exception:
        v2t_icons = None

    date_mmdd = datetime.now().strftime("%m.%d")
    full_date = datetime.now().strftime("%Y-%m-%d")
    hint = f"{parsed.get('hero_hint') or ''} {gathered['title']} {parsed.get('title') or ''}"
    hero_art_path = _match_hero_art(app_root, hint)
    col_name = (parsed.get("column_name") or "无限服日报").strip()
    if col_name not in ("无限服日报", "无限服攻略"):
        col_name = "无限服日报"
    emblem_path = app_root / ("img/art/panels/spellbook.webp" if col_name == "无限服日报" else "img/art/panels/library.webp")

    cov = parsed.get("cover") or {}
    cards: List[Dict[str, Any]] = [
        {
            "kind": "cover",
            "kicker": cov.get("kicker") or f"{col_name} · {date_mmdd}",
            "title_line1": cov.get("title_line1") or (parsed.get("title") or gathered["title"])[:9],
            "title_line2": cov.get("title_line2") or "",
            "subtitle": cov.get("subtitle") or (parsed.get("lead_text") or "")[:24],
        }
    ]

    verified_items = _match_verified_items(
        app_root, f"{gathered['title']} {full_context}", v2t_icons
    )
    by_vid = {str(it.get("id")): it for it in verified_items if it.get("id")}
    by_vname = {it.get("name"): it for it in verified_items if it.get("name")}

    def _sanitize_card_obj(c_obj: Dict[str, Any]) -> Dict[str, Any]:
        """防御性规整大模型输出的卡片组件结构，杜绝 dict/str 形态漂移导致渲染崩溃。"""
        def _as_dict_list(val: Any, fallback_builder) -> List[Dict[str, Any]]:
            if not val:
                return []
            if isinstance(val, dict):
                out = []
                for k, v in val.items():
                    if isinstance(v, dict):
                        item = dict(v)
                        item.setdefault("label", str(k))
                        item.setdefault("title", str(k))
                        out.append(item)
                    elif isinstance(v, (str, int, float)):
                        out.append(fallback_builder(str(v), label=str(k)))
                return out
            if isinstance(val, list):
                out = []
                for item in val:
                    if isinstance(item, dict):
                        out.append(dict(item))
                    elif isinstance(item, (str, int, float)) and str(item).strip():
                        out.append(fallback_builder(str(item).strip()))
                return out
            return []

        if "compare_boxes" in c_obj:
            c_obj["compare_boxes"] = _as_dict_list(
                c_obj.get("compare_boxes"),
                lambda s, label="观点": {"label": label, "text": s, "color": "#639BFF"},
            )
            palette = ("#639BFF", "#E05A47", "#E5B869", "#52B788")
            for idx, b in enumerate(c_obj["compare_boxes"]):
                if not b.get("text"):
                    b["text"] = str(b.get("desc") or b.get("content") or b.get("points") or "")
                if isinstance(b.get("text"), list):
                    b["text"] = "\n".join(str(x) for x in b["text"] if x)
                b.setdefault("label", f"观点 {idx + 1}")
                b.setdefault("color", palette[idx % len(palette)])

        if "kpis" in c_obj:
            c_obj["kpis"] = _as_dict_list(
                c_obj.get("kpis"),
                lambda s, label="焦点": {"val": s[:8], "label": label},
            )
        if "pill_rows" in c_obj:
            c_obj["pill_rows"] = _as_dict_list(
                c_obj.get("pill_rows"),
                lambda s, label="要点": {"tag": label[:4], "tone": "brown", "title": s, "sub": ""},
            )
        if "icon_rows" in c_obj:
            c_obj["icon_rows"] = _as_dict_list(
                c_obj.get("icon_rows"),
                lambda s, label="": {"title": label or s[:14], "icon_query": label or s[:8], "badge": "", "desc": s},
            )
        if "q_rows" in c_obj:
            c_obj["q_rows"] = _as_dict_list(
                c_obj.get("q_rows"),
                lambda s, label="": {"symbol": "?", "title": label or s[:22], "desc": "" if not label else s},
            )
        if "timeline" in c_obj:
            c_obj["timeline"] = _as_dict_list(
                c_obj.get("timeline"),
                lambda s, label="阶段": {"time": label, "title": s, "desc": "", "color": "#E5B869"},
            )
        if "quote" in c_obj:
            qv = c_obj.get("quote")
            if isinstance(qv, str) and qv.strip():
                c_obj["quote"] = {"text": qv.strip(), "note": ""}
            elif not isinstance(qv, dict):
                c_obj.pop("quote", None)
        for dkey in ("hero_stat", "stat_change"):
            if dkey in c_obj and not isinstance(c_obj.get(dkey), dict):
                c_obj.pop(dkey, None)
        return c_obj

    raw_cards = [c for c in (parsed.get("cards") or []) if isinstance(c, dict)]
    placed_ids = set()
    for c in raw_cards:
        c_obj = _sanitize_card_obj(dict(c))
        c_obj["kind"] = "info"
        c_obj.setdefault("accent", "#E5B869")
        # 为 icon_rows 挂载真实图标
        if isinstance(c_obj.get("icon_rows"), list):
            for ir in c_obj["icon_rows"]:
                if isinstance(ir, dict):
                    q_name = ir.get("icon_query") or ir.get("title") or ""
                    ir["icon_uri"] = _resolve_icon_uri(app_root, q_name, v2t_icons)
        # 校对并挂载真实游戏物品 Tooltip
        if isinstance(c_obj.get("item_tooltips"), list) and c_obj["item_tooltips"]:
            clean_tts = []
            for tt in c_obj["item_tooltips"]:
                if not isinstance(tt, dict):
                    continue
                hit = by_vid.get(str(tt.get("id") or "")) or by_vname.get(str(tt.get("name") or "").strip())
                if hit:
                    clean_tts.append(dict(hit))
                    placed_ids.add(str(hit.get("id") or hit.get("name")))
                else:
                    tt_copy = dict(tt)
                    tt_copy["stats"] = ningjing_studio._tt_stat_lines(tt_copy.get("stats"))
                    tt_copy["use_lines"] = ningjing_studio._tt_stat_lines(tt_copy.get("use_lines"))
                    if not tt_copy.get("icon_uri"):
                        icon_q = " ".join(
                            str(x) for x in (
                                tt_copy.get("name"),
                                tt_copy.get("slot_type"),
                                tt_copy.get("source"),
                            ) if x
                        )
                        tt_copy["icon_uri"] = _resolve_icon_uri(app_root, icon_q, v2t_icons)
                    clean_tts.append(tt_copy)
            c_obj["item_tooltips"] = clean_tts
        cards.append(c_obj)

    # 仅当模型整篇一张 item_tooltips 都没放、且命中了已核实物品时才自动补齐，避免把低关联同名旧物品硬塞进已有装备卡的封面/概览页
    has_any_tt = any(bool(c_obj.get("item_tooltips")) for c_obj in cards[1:])
    missing_tts = [it for it in verified_items if str(it.get("id") or it.get("name")) not in placed_ids]
    if (not has_any_tt) and missing_tts and len(cards) > 1:
        best_card = None
        for c_obj in cards[1:]:
            blob = json.dumps(c_obj, ensure_ascii=False)
            if any(k in blob for k in ("神器", "奖励", "物品", "装备", "干果", "制服", "标志")):
                best_card = c_obj
                break
        if best_card is None:
            best_card = cards[min(3, len(cards) - 1)]
        existing = best_card.get("item_tooltips") or []
        merged_tts = existing + [it for it in missing_tts if it not in existing]
        best_card["item_tooltips"] = merged_tts[:3]
        if len(best_card["item_tooltips"]) >= 2:
            best_card.pop("pill_rows", None)
            best_card.pop("icon_rows", None)
            best_card.pop("q_rows", None)
            best_card.pop("compare_boxes", None)

    # 规范化 prose_sections（严格对齐 1..len(raw_cards)，防止图文错位或末尾装备卡被漏掉）
    raw_secs = list(parsed.get("prose_sections") or [])
    sections = []
    used_cidx = set()
    for idx_s, sec in enumerate(raw_secs, 1):
        c_idx = int(sec.get("card_index") or idx_s)
        if c_idx < 1 or c_idx > len(raw_cards):
            c_idx = min(idx_s, len(raw_cards))
        used_cidx.add(c_idx)
        sec_tts = cards[c_idx].get("item_tooltips") if 1 <= c_idx < len(cards) else []
        sections.append({
            "title": sec.get("title") or f"要点 {idx_s}",
            "paragraphs": sec.get("paragraphs") or [],
            "card_index": c_idx,
            "item_tooltips": sec_tts or [],
        })
    for c_idx in range(1, len(raw_cards) + 1):
        if c_idx in used_cidx:
            continue
        c_obj = cards[c_idx]
        t1 = (c_obj.get("title_line1") or f"要点 {c_idx}").strip()
        t2 = (c_obj.get("title_line2") or "").strip()
        q_txt = (c_obj.get("quote") or {}).get("text") or ""
        q_note = (c_obj.get("quote") or {}).get("note") or ""
        para = "；".join(x for x in (t2, q_txt, q_note) if x) or "详见下方实装属性图卡。"
        sections.append({
            "title": t1,
            "paragraphs": [para],
            "card_index": c_idx,
            "item_tooltips": c_obj.get("item_tooltips") or [],
        })

    # 生成稳定 pack_id（today-<slot>-<date>-<hash6>）
    safe_slot = re.sub(r"[^a-zA-Z0-9_-]", "", slot_key or "topic")[:20] or "topic"
    sig = hashlib.sha1(f"{safe_slot}:{gathered['title']}".encode("utf-8")).hexdigest()[:6]
    pack_id = f"today-{safe_slot}-{datetime.now().strftime('%m%d')}-{sig}"

    _smart_trim = getattr(ningjing_studio, "smart_trim_title", lambda s, n=48: str(s or "").strip()[:n])
    final_title = _smart_trim(parsed.get("title") or gathered["title"], 48)
    _is_a_tier = any(
        k in final_title
        for k in ("蓝贴", "热修", "更新", "加强", "削弱", "改动", "团本", "12月", "12.10", "海加尔", "奥妮克希亚",
                  "深穴", "黑龙", "门任务", "直升", "超模", "伤害", "排行", "梯度", "9职业", "九职业", "全职业",
                  "套装", "制造业", "人口", "60级", "团前", "BiS", "种族", "战场", "物价")
    )
    if talent_builds and talent_vision is not None:
        try:
            _prog("正在打开跑本无限助手天赋模拟器并截取 .tpanel 加点容器实图...")
            talent_builds = talent_vision.render_talent_panel_screenshots(
                talent_builds,
                app_root=app_root,
                wechat_dir=out_root / pack_id / "wechat",
            )
        except Exception:
            pass

    web_dom = ningjing_studio._resolve_web_domain() if hasattr(ningjing_studio, "_resolve_web_domain") else "paoben.top"
    raw_caption = (parsed.get("caption_text") or final_title).strip()
    missing_lines: List[str] = []
    if "跑本无限助手" not in raw_caption:
        missing_lines.append("📱 手机小程序：微信搜「跑本无限助手」（随身查38座副本任务 / 配装清单 / 天赋与常用宏）")
    if web_dom not in raw_caption:
        missing_lines.append(f"💻 电脑资料站：浏览器打开 {web_dom}（大屏查表 / 3D全职业配装 / 12.10团本筹备）")
    if missing_lines:
        promo_block = "\n".join(missing_lines)
        if "#" in raw_caption:
            idx_hash = raw_caption.find("#")
            raw_caption = raw_caption[:idx_hash].rstrip() + "\n\n" + promo_block + "\n\n" + raw_caption[idx_hash:]
        else:
            raw_caption = raw_caption + "\n\n" + promo_block

    _closing = list(parsed.get("closing_lines") or [
        "先把现行版本的机制和门槛核清楚，进游戏少走弯路才是最实在的。",
    ])
    _has_prompt_q = any("互动提问" in str(x) or "评论区" in str(x) for x in _closing)
    if (_is_a_tier or is_nga_hot) and not _has_prompt_q:
        _closing.append(
            "💬 互动提问：关于这次社区热议，你更站哪一边？欢迎评论区聊聊你的真实经历！"
            if is_nga_hot
            else "💬 互动提问：你在无限服里对这块怎么看？欢迎在评论区聊聊你的实操体验！"
        )

    author_note = _clean_author_note_text(parsed.get("author_note") or "") or _clean_author_note_text(author_kb["author_note_default"])
    _var_seed = f"{slot_key}:{final_title}"
    kw_reply_line = _pick_keyword_reply_line(author_kb["keyword_reply"], _var_seed) if promo_mode == "clean" else ""
    _fn_kind = "nga_hot" if is_nga_hot else ("nga_qa" if is_nga_qa else "video")
    _fallback_footnote = _pick_footnote_line(_fn_kind, _var_seed)
    seo_keyword = str(parsed.get("seo_keyword") or seo_keyword_hint or "").strip()[:24]
    seo_synonyms = [
        str(x).strip()[:20] for x in (parsed.get("seo_synonyms") or []) if str(x).strip()
    ][:4]
    raw_seo_digest = str(parsed.get("seo_digest") or "").strip()
    if not raw_seo_digest:
        lead_clean = str(parsed.get("lead_text") or "").strip()
        raw_seo_digest = f"{final_title}。{lead_clean}" if lead_clean else final_title
    # 防范摘要中出现外链域名
    raw_seo_digest = re.sub(r"https?://\S+", "", raw_seo_digest)
    raw_seo_digest = raw_seo_digest.replace(web_dom, "").strip()
    seo_digest = _smart_trim(raw_seo_digest, 115)

    pinned_comment_text = (
        f"习惯电脑双屏看 3D 全职业配装、高清大地图和 12.10 团本门任务打卡的兄弟，浏览器直接打开 {web_dom} 就行；"
        f"手机端也可以在公众号菜单栏点「跑本无限助手」或后台回复【{author_kb['keyword_reply']}】直接用。"
    )
    wx_sources = (
        list(gathered["sources_meta"]) + ["魔兽世界：无限 现行客户端实装数据核验"]
        if promo_mode in ("clean", "native_mp")
        else gathered["sources_meta"] + [
            f"电脑端资料站：{web_dom}（大屏查表、3D配装预览、12.10团本筹备与门任务打卡）",
            "微信小程序：跑本无限助手（手机随身查副本、配装、天赋模拟器与宏命令）",
        ]
    )

    spec = {
        "pack_id": pack_id,
        "theme": "frosted-daily",
        "title": final_title,
        "seo_keyword": seo_keyword,
        "seo_synonyms": seo_synonyms,
        "seo_digest": seo_digest,
        "column_name": col_name,
        "date_str": date_mmdd,
        "wechat_promo_mode": promo_mode,
        "source_label": " / ".join(gathered["sources_meta"][:2]),
        "hero_art_uri": ningjing_studio._file_uri(hero_art_path),
        "emblem_uri": ningjing_studio._file_uri(emblem_path),
        "lead_text": parsed.get("lead_text") or "",
        "cards": cards,
        "prose_sections": sections,
        "author_note": author_note,
        "keyword_reply_line": kw_reply_line,
        "pinned_comment_text": pinned_comment_text,
        "closing_lines": _closing,
        "footnote": parsed.get("footnote") or _fallback_footnote,
        "sources": wx_sources,
        "caption_text": raw_caption,
        "talent_builds": talent_builds,
    }

    _prog(f"正在渲染 {len(cards)} 张 3:4 轮播图与公众号内联排版...")
    manifest = ningjing_studio.render_pack(spec, out_root)
    manifest["today_meta"] = {
        "slot_key": slot_key,
        "summary_id": summary_id,
        "video_ids": [v["id"] for v in gathered["videos"]],
        "source_kind": "nga_qa" if is_nga_qa else ("nga_hot" if is_nga_hot else (source_kind or "video")),
        "nga_tids": [th.get("tid") for th in (nga_threads or []) if isinstance(th, dict) and th.get("tid")],
        "structure_id": "qa" if is_nga_qa else structure["id"],
        "kb_ids": [e.get("id") for e in author_kb["entries"] if e.get("id")],
        "seo_keyword": seo_keyword,
        "wechat_promo_mode": promo_mode,
        "wechat_layout_style": manifest.get("wechat_layout_style") or "rich_cards",
        "wechat_embedded_cards": len(manifest.get("wechat_embedded_cards") or []),
        "quality_audit": quality_audit,
        "created_date": full_date,
    }
    (out_root / pack_id / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest
