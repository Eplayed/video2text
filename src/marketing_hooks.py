# -*- coding: utf-8 -*-
"""Post-audit deterministic marketing hooks & 3:4 branded tail card renderer.

Strict separation from editorial audit:
- Never alters stored audited `manifest.json` facts, `publish`, or `package_hash`.
- Reads live toggle/templates from `config/marketing_hooks.json` so users can
  switch marketing on/off or tweak CTA copy at any time without re-calling AI.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

from PIL import Image, ImageDraw

from . import poster_typeset

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "marketing_hooks.json"

VALID_GENRES = ("bis", "dungeon", "class", "addon", "default")
VALID_OVERRIDES = ("auto",) + VALID_GENRES

_GENRE_RULES = (
    ("addon", ("旅途小憩", "campportrait", "插件", "网易dd", "dd下载")),
    ("bis", ("配装", "bis", "套装", "t0", "t1", "团前", "团本前", "毕业", "掉落", "戒指", "饰品", "武器", "护甲")),
    ("dungeon", ("副本", "地下城", "五人本", "团本", "顺路", "接任务", "任务线", "睡袋", "帐篷", "坐标", "练级路线", "首领", "boss")),
    ("class", ("职业", "天赋", "改动", "热修", "宏", "技能", "种族", "建号", "pvp", "牧师", "战士", "猎人", "法师", "术士", "盗贼", "潜行者", "圣骑士", "萨满", "德鲁伊")),
)


def _default_config() -> Dict[str, Any]:
    if CONFIG_PATH.is_file():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "enabled": True,
        "append_tail_card": True,
        "genre_override": "auto",
        "brand_mini": "跑本无限助手",
        "brand_wechat_mini": "跑本无限助手",
        "brand_web": "paoben.top",
        "genres": {
            "default": {
                "label": "通用攻略 / 资料汇总",
                "kicker": "WOW FOREVER TOOLS · 双端资料工具",
                "headline": "无限服双端资料工具 · 手机电脑同步查",
                "subline": "38 座副本 · 60级团前与 T1 配装 · 专业配方 · 天赋宏命令",
                "bullets": [
                    "手机端轻量查询与冒险清单追踪，刷本切屏不卡手",
                    "电脑端大屏检索物品、地图与 3D 配装预览",
                    "非官方玩家整理资料库，免费查询、持续校对"
                ],
                "page_path": "pages/home/index",
                "toutiao_tail": "——\n【延伸工具】更多副本与配装查询可微信搜「{brand_mini}」小程序或电脑打开 {brand_web}。",
                "xhs_tail": "📌 完整对照表已整理在个人工具库（电脑端看 {brand_web}），收藏这篇方便随时翻。",
                "xhs_comment": "手机端 wx 搜「{brand_mini}」；电脑端看 {brand_web}",
                "wechat_tail": "想继续查副本掉落、接任务坐标或配装，可打开「{brand_wechat_mini}」小程序。"
            }
        }
    }


def load_config() -> Dict[str, Any]:
    base = _default_config()
    if not CONFIG_PATH.is_file():
        return base
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out["enabled"] = bool(raw.get("enabled", base.get("enabled", True)))
    out["append_tail_card"] = bool(raw.get("append_tail_card", base.get("append_tail_card", True)))
    override = str(raw.get("genre_override") or "auto").strip()
    out["genre_override"] = override if override in VALID_OVERRIDES else "auto"
    for k in ("brand_mini", "brand_wechat_mini", "brand_web"):
        val = str(raw.get(k) if raw.get(k) is not None else base.get(k, "")).strip()
        out[k] = val[:40]
    genres = dict(base.get("genres") or {})
    if isinstance(raw.get("genres"), dict):
        for gkey in VALID_GENRES:
            if isinstance(raw["genres"].get(gkey), dict):
                merged = dict(genres.get(gkey) or genres.get("default") or {})
                merged.update(raw["genres"][gkey])
                genres[gkey] = merged
    out["genres"] = genres
    return out


def save_config(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("配置格式必须为 JSON 对象")
    cur = load_config()
    if "enabled" in payload:
        cur["enabled"] = bool(payload["enabled"])
    if "append_tail_card" in payload:
        cur["append_tail_card"] = bool(payload["append_tail_card"])
    if "genre_override" in payload:
        ov = str(payload.get("genre_override") or "auto").strip()
        if ov not in VALID_OVERRIDES:
            raise ValueError("未知的题材覆盖类型：" + ov)
        cur["genre_override"] = ov
    for k in ("brand_mini", "brand_wechat_mini", "brand_web"):
        if k in payload:
            val = str(payload.get(k) or "").strip()
            if not val:
                raise ValueError("品牌字段不能为空：" + k)
            cur[k] = val[:40]
    if isinstance(payload.get("genres"), dict):
        for gkey, gval in payload["genres"].items():
            if gkey not in VALID_GENRES or not isinstance(gval, dict):
                continue
            target = dict(cur["genres"].get(gkey) or {})
            for fk in ("kicker", "headline", "subline", "page_path",
                       "toutiao_tail", "xhs_tail", "xhs_comment", "wechat_tail"):
                if fk in gval:
                    target[fk] = str(gval.get(fk) or "").strip()[:500]
            if "bullets" in gval and isinstance(gval["bullets"], list):
                target["bullets"] = [str(b or "").strip()[:140] for b in gval["bullets"][:4] if str(b or "").strip()]
            cur["genres"][gkey] = target
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_PATH)
    return cur


def _fmt(template: str, cfg: Dict[str, Any]) -> str:
    txt = str(template or "").strip()
    return (txt
            .replace("{brand_mini}", cfg.get("brand_mini") or "跑本无限助手")
            .replace("{brand_wechat_mini}", cfg.get("brand_wechat_mini") or "跑本无限助手")
            .replace("{brand_web}", cfg.get("brand_web") or "paoben.top"))


def detect_genre(manifest: Dict[str, Any]) -> str:
    bits: List[str] = [str(manifest.get("title") or ""), str(manifest.get("copy_text") or "")]
    plan = manifest.get("plan") if isinstance(manifest.get("plan"), dict) else {}
    bits.append(str(plan.get("title") or ""))
    for pg in (plan.get("pages") or [plan]):
        if isinstance(pg, dict):
            bits.append(str(pg.get("title") or ""))
            for card in (pg.get("cards") or []):
                if isinstance(card, dict):
                    bits.append(str(card.get("t") or ""))
                    bits.append(str(card.get("d") or ""))
    title_hay = " ".join(bits[:1]).lower()
    for gkey, words in _GENRE_RULES:
        if any(w in title_hay for w in words):
            return gkey
    hay = " ".join(bits).lower()
    for gkey, words in _GENRE_RULES:
        if any(w in hay for w in words):
            return gkey
    return "default"


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 3) -> List[str]:
    lines: List[str] = []
    cur = ""
    for ch in str(text or ""):
        if ch == "\n":
            lines.append(cur)
            cur = ""
            if len(lines) >= max_lines:
                return lines[:max_lines]
            continue
        trial = cur + ch
        box = draw.textbbox((0, 0), trial, font=font)
        if box[2] - box[0] <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = ch
            if len(lines) >= max_lines:
                return lines[:max_lines]
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def render_tail_card(genre: str, cfg: Dict[str, Any], style_key: str, output_dir: Path) -> str:
    genres = cfg.get("genres") or {}
    g = genres.get(genre) or genres.get("default") or {}
    skin_name = style_key if style_key in poster_typeset.TYPE_SKINS else "guide_ink"
    skin = poster_typeset.TYPE_SKINS.get(skin_name) or poster_typeset.TYPE_SKINS["guide_ink"]

    kicker = _fmt(g.get("kicker") or "WOW FOREVER TOOLS · 配套工具", cfg)
    headline = _fmt(g.get("headline") or "无限服双端资料工具", cfg)
    subline = _fmt(g.get("subline") or "", cfg)
    bullets = [_fmt(b, cfg) for b in (g.get("bullets") or []) if _fmt(b, cfg)][:3]
    mini_name = cfg.get("brand_mini") or "跑本无限助手"
    web_url = cfg.get("brand_web") or "paoben.top"

    sig_src = json.dumps({
        "v": 2, "genre": genre, "skin": skin_name, "kicker": kicker, "headline": headline,
        "subline": subline, "bullets": bullets, "mini": mini_name, "web": web_url
    }, ensure_ascii=False, sort_keys=True)
    sig = hashlib.sha256(sig_src.encode("utf-8")).hexdigest()[:10]
    rel = f"marketing/tail_{genre}_{skin_name}_{sig}.png"
    out_path = Path(output_dir) / rel
    if out_path.is_file():
        return rel

    W, H = 1248, 1664
    rgb = poster_typeset._rgb
    bg_top = rgb(skin.get("bg_top", "#182721"))
    bg_bot = rgb(skin.get("bg_bot", "#0a1410"))
    panel_c = rgb(skin.get("panel", "#16241f"))
    accent_c = rgb(skin.get("accent", "#e8c877"))
    title_c = rgb(skin.get("title", "#f0d9a0"))
    ink_c = rgb(skin.get("ink", "#e6e6df"))
    muted_c = rgb(skin.get("muted", "#93a497"))
    rule_c = rgb(skin.get("rule", "#2f4a3e"))
    badge_bg = tuple(int(panel_c[i] * 0.78 + accent_c[i] * 0.22) for i in range(3))

    img = Image.new("RGBA", (W, H), bg_top + (255,))
    gdraw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / max(1, H - 1)
        c = tuple(int(bg_top[i] * (1 - t) + bg_bot[i] * t) for i in range(3)) + (255,)
        gdraw.line([(0, y), (W, y)], fill=c)
    draw = ImageDraw.Draw(img, "RGBA")

    pad = 88
    inner = W - pad * 2
    draw.rounded_rectangle([42, 42, W - 42, H - 42], radius=24, outline=accent_c + (120,), width=2)

    f_kicker = poster_typeset._font(skin.get("body_face", "sans_book"), 28)
    f_title = poster_typeset._font(skin.get("title_face", "sans_bold"), 56)
    f_sub = poster_typeset._font(skin.get("body_face", "sans_book"), 30)
    f_num = poster_typeset._font("sans_bold", 30)
    f_b = poster_typeset._font(skin.get("body_face", "sans_book"), 36)
    f_sec = poster_typeset._font("sans_bold", 26)
    f_cta_lb = poster_typeset._font(skin.get("body_face", "sans_book"), 28)
    f_cta_val = poster_typeset._font("sans_bold", 44)
    f_foot = poster_typeset._font(skin.get("body_face", "sans_book"), 25)

    y = 108
    kbox = draw.textbbox((0, 0), kicker, font=f_kicker)
    kw = (kbox[2] - kbox[0]) + 44
    draw.rounded_rectangle([pad, y, pad + kw, y + 52], radius=10,
                           fill=panel_c + (235,), outline=accent_c + (185,), width=2)
    draw.text((pad + 22, y + 11), kicker, font=f_kicker, fill=accent_c + (255,))
    y += 94

    h_lines = _wrap_lines(draw, headline, f_title, inner, max_lines=3)
    if len(h_lines) >= 2 and len(h_lines[-1]) <= 2:
        f_title = poster_typeset._font(skin.get("title_face", "sans_bold"), 50)
        h_lines = _wrap_lines(draw, headline, f_title, inner, max_lines=3)
    for line in h_lines:
        draw.text((pad, y), line, font=f_title, fill=title_c + (255,))
        y += 76
    y += 14

    if subline:
        for line in _wrap_lines(draw, subline, f_sub, inner, max_lines=2):
            draw.text((pad, y), line, font=f_sub, fill=muted_c + (255,))
            y += 46
        y += 18

    draw.line([(pad, y), (W - pad, y)], fill=rule_c + (255,), width=2)
    y += 48

    for idx, b in enumerate(bullets, 1):
        lines = _wrap_lines(draw, b, f_b, inner - 164, max_lines=3)
        bh = max(168, 64 + len(lines) * 54)
        draw.rounded_rectangle([pad, y, W - pad, y + bh], radius=20,
                               fill=panel_c + (235,), outline=accent_c + (105,), width=2)
        badge_x, badge_y = pad + 32, y + 34
        draw.rounded_rectangle([badge_x, badge_y, badge_x + 70, badge_y + 56], radius=12,
                               fill=badge_bg + (255,), outline=accent_c + (210,), width=2)
        draw.text((badge_x + 17, badge_y + 11), f"0{idx}", font=f_num, fill=accent_c + (255,))
        ty = y + 36 if len(lines) > 1 else y + (bh - 44) // 2
        for line in lines:
            draw.text((pad + 128, ty), line, font=f_b, fill=ink_c + (255,))
            ty += 54
        y += bh + 34

    y += 18
    draw.text((pad, y), "双端同步免费入口 · 打开即查", font=f_sec, fill=accent_c + (220,))
    y += 50

    cta_y = max(y, H - 440)
    box_h = 264
    half_w = (inner - 28) // 2
    boxes = [
        (pad, "手机端 · 微信小程序", f"搜「{mini_name}」", "副本顺路单 / 配装缺口 / 常用宏"),
        (pad + half_w + 28, "电脑端 · 网页资料站", web_url, "大屏全表 / 3D配装 / 插件直下")
    ]
    for bx, cap, val, hint in boxes:
        draw.rounded_rectangle([bx, cta_y, bx + half_w, cta_y + box_h], radius=22,
                               fill=panel_c + (248,), outline=accent_c + (215,), width=3)
        draw.text((bx + 32, cta_y + 34), cap, font=f_cta_lb, fill=muted_c + (255,))
        vlines = _wrap_lines(draw, val, f_cta_val, half_w - 64, max_lines=2)
        vy = cta_y + 92
        for vl in vlines:
            draw.text((bx + 32, vy), vl, font=f_cta_val, fill=accent_c + (255,))
            vy += 56
        draw.text((bx + 32, cta_y + box_h - 54), hint, font=f_foot, fill=ink_c + (230,))

    foot = f"非官方玩家整理工具 · 手机/PC 双端免费查询 · {web_url}"
    draw.text((pad, H - 102), foot, font=f_foot, fill=muted_c + (230,))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    img.convert("RGB").save(tmp, format="PNG", optimize=True)
    tmp.replace(out_path)
    return rel


def resolve_for_manifest(manifest: Dict[str, Any], output_dir: Path | None = None,
                         cfg: Dict[str, Any] | None = None) -> Dict[str, Any]:
    cfg = cfg or load_config()
    detected = detect_genre(manifest or {})
    override = cfg.get("genre_override") or "auto"
    active = detected if override == "auto" else override
    if active not in VALID_GENRES:
        active = "default"
    genres = cfg.get("genres") or {}
    g = genres.get(active) or genres.get("default") or {}

    enabled = bool(cfg.get("enabled", True))
    append_tail_card = bool(cfg.get("append_tail_card", True))
    tail_url = ""
    tail_file = ""
    if enabled and append_tail_card and output_dir is not None:
        style_key = str((manifest or {}).get("style_key") or "guide_ink")
        tail_file = render_tail_card(active, cfg, style_key, Path(output_dir))
        tail_url = "/media/" + tail_file

    return {
        "enabled": enabled,
        "append_tail_card": append_tail_card,
        "genre_override": override,
        "detected_genre": detected,
        "active_genre": active,
        "genre_label": g.get("label") or active,
        "page_path": g.get("page_path") or "pages/dungeons/index",
        "toutiao_tail": _fmt(g.get("toutiao_tail") or "", cfg) if enabled else "",
        "xhs_tail": _fmt(g.get("xhs_tail") or "", cfg) if enabled else "",
        "xhs_comment": _fmt(g.get("xhs_comment") or "", cfg) if enabled else "",
        "wechat_tail": _fmt(g.get("wechat_tail") or "", cfg) if enabled else "",
        "tail_card_file": tail_file,
        "tail_card_url": tail_url,
    }
