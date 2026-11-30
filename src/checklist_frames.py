"""已审关键帧的逐页确认、快照校验和排版输入。"""
import hashlib
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from PIL import Image

from . import frame_pool, guide_mother, poster_content
from .guide_checklist import ChecklistError
from .graphics import icons


COVER_KEY = "__cover__"


def _parse_ts(ts_str):
    parts = str(ts_str or "").strip().split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except (TypeError, ValueError):
        pass
    return 0.0


def page_key(page):
    return guide_mother._digest([page["title"], page["cards"]])[:24]


def candidates(materials, output_dir, *, include_all=False):
    output = Path(output_dir).resolve()
    out = {}
    for material in materials:
        aid = material["aweme_id"]
        if not aid:
            continue
        pool = frame_pool.load(aid)
        if include_all:
            raw_list = (pool or {}).get("frames") or []
        else:
            raw_list = [f for f in frame_pool.usable(pool) if f.get("checked")]
        for frame in raw_list:
            f_str = frame.get("file") or frame.get("raw") or ""
            path = Path(f_str).resolve() if f_str else (output / "assets" / "frames" / aid / "raw" / ("f_%03d.jpg" % int(frame.get("i") or 0))).resolve()
            if not path.is_file():
                alt = (output / "assets" / "frames" / aid / "raw" / ("f_%03d.jpg" % int(frame.get("i") or 0))).resolve()
                if alt.is_file():
                    path = alt
                else:
                    continue
            try:
                rel = path.relative_to(output / "assets" / "frames" / aid)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except (OSError, ValueError):
                continue
            is_clean = bool(frame.get("clean") and frame.get("checked"))
            key = "%s/%s" % (aid, frame["i"])
            out[key] = {
                "id": key, "file": str(path), "digest": digest,
                "url": "/media/assets/frames/" + quote(aid + "/" + rel.as_posix()) + "?v=" + digest[:16],
                "time": frame.get("ts") or "", "subject": frame.get("subject") or ("原片第 %s 帧" % frame.get("i")),
                "video_id": material["video_id"], "source": material["title"],
                "source_url": material.get("url") or "", "author": material.get("author") or "",
                "clean": is_clean,
                "why": "" if is_clean else (frame.get("why") or "原片未审帧（建议确认无遮挡字幕）"),
            }
    return out


def _allowed(frame, page, pages):
    caption = frame["subject"]
    owner = poster_content._page_class(page)
    image_owner = poster_content._classes(caption)
    if owner and image_owner and not image_owner.issubset(owner):
        return False
    if poster_content.frame_related(page, caption):
        return True
    # 模型看不清装备名时允许操作员明确核对条目。已识别到其他页主体时直接拦住。
    return not any(other is not page and poster_content.frame_related(other, caption)
                   for other in pages)


def _matched_cards(frame, page):
    return {card["t"] for card in page["cards"] if card["t"] in frame["subject"]}


def _scene_only(frame, page, selected):
    return selected.get("usage", "evidence" if selected["anchor"] in _matched_cards(frame, page)
                        else "scene") == "scene"


def _generic_scene(frame, pages):
    subject = frame["subject"]
    return not poster_content._classes(subject) and not any(
        poster_content.frame_related(page, subject) for page in pages)


def _page_visual(page, sheet):
    saved = (sheet.get("visuals") or {}).get(page_key(page))
    return "asset" if saved != "text" and icons.page_visual(page) else "text"


def describe(plan, sheet, frames):
    pages = plan["pages"]
    saved = sheet.get("frames") or {}
    valid_keys = {page_key(page) for page in pages}
    outdated_keys = set(saved) - valid_keys - {COVER_KEY}
    cover_sel = saved.get(COVER_KEY)
    cover_avail = frames.get(cover_sel["id"]) if isinstance(cover_sel, dict) and cover_sel.get("id") else None
    cover_stale = bool(cover_sel and (not cover_avail or cover_avail["digest"] != cover_sel.get("digest")))
    cover_choices = []
    for frame in frames.values():
        cover_choices.append({k: frame[k] for k in ("id", "url", "time", "subject", "source", "source_url", "digest")})
        cover_choices[-1]["suggested"] = poster_content.frame_related({"title": plan.get("title") or "", "cards": []}, frame["subject"])
        cover_choices[-1]["anchor"] = plan.get("title") or "封面"
        cover_choices[-1]["reusable_scene"] = True
    cover_vis_saved = (sheet.get("visuals") or {}).get(COVER_KEY, "")
    cover_has_asset = icons.page_visual({"title": plan.get("title") or "", "cards": [c for p in pages for c in (p.get("cards") or [])]})
    cover_info = {
        "key": COVER_KEY, "page": 0, "title": "封面 · " + (plan.get("title") or "攻略封面"),
        "labels": [plan.get("title") or "封面"],
        "selected": dict(cover_sel, usage="scene") if (cover_sel and not cover_stale) else None,
        "stale": cover_stale, "candidates": cover_choices,
        "visual": "frame" if (cover_sel and not cover_stale) else (cover_vis_saved or ("asset" if cover_has_asset else "text")),
        "manual_visual": cover_vis_saved,
        "has_asset": cover_has_asset,
        "recommended": "evidence" if cover_choices else ("asset" if cover_has_asset else "text"),
    }
    response = {"revision": sheet["revision"], "outdated": len(outdated_keys), "cover": cover_info, "pages": []}
    max_sec = max((_parse_ts(f.get("time")) for f in frames.values()), default=0.0)
    for c_item in cover_choices:
        f_orig = frames.get(c_item["id"]) or {}
        c_item["clean"] = f_orig.get("clean", True)
        c_item["why"] = f_orig.get("why", "")
    for order, page in enumerate(pages, 1):
        key = page_key(page)
        selected = saved.get(key)
        t_ratio = page.get("timeline_ratio")
        if t_ratio is None:
            t_ratio = (order - 0.5) / max(1, len(pages))
        target_sec = round(float(t_ratio) * max_sec, 1) if max_sec > 0 else 0.0
        target_ts = "%02d:%02d" % (int(target_sec) // 60, int(target_sec) % 60) if max_sec > 0 else ""
        choices = []
        for frame in frames.values():
            if frame.get("clean", True) and not _allowed(frame, page, pages):
                continue
            labels = sorted(_matched_cards(frame, page))
            choices.append({k: frame[k] for k in ("id", "url", "time", "subject", "source", "source_url", "digest")})
            choices[-1]["clean"] = frame.get("clean", True)
            choices[-1]["why"] = frame.get("why", "")
            choices[-1]["suggested"] = poster_content.frame_related(page, frame["subject"])
            choices[-1]["anchor"] = labels[0] if len(labels) == 1 else ""
            choices[-1]["reusable_scene"] = _generic_scene(frame, pages) or not frame.get("clean", True)
            f_sec = _parse_ts(frame.get("time"))
            diff = round(abs(f_sec - target_sec), 1) if max_sec > 0 else 999.0
            choices[-1]["timeline_diff"] = diff
            choices[-1]["timeline_target"] = target_ts
            choices[-1]["timeline_near"] = bool(max_sec > 0 and diff <= max(6.0, max_sec * 0.18))
        choices.sort(key=lambda frame: (
            not frame.get("clean", True),
            not frame["suggested"],
            not frame.get("timeline_near", False),
            frame.get("timeline_diff", 999.0),
        ))
        available = frames.get(selected["id"]) if selected else None
        stale = bool(selected and (not available or available["digest"] != selected["digest"]
                                   or not any(c["id"] == selected["id"] for c in choices)))
        if available and not stale:
            selected = dict(selected, usage="scene" if _scene_only(available, page, selected) else "evidence")
        response["pages"].append({
            "key": key, "page": order, "title": page["title"],
            "labels": list(dict.fromkeys(card["t"] for card in page["cards"])),
            "selected": selected, "stale": stale, "candidates": choices,
            "visual": "frame" if selected and not stale else _page_visual(page, sheet),
            "manual_visual": (sheet.get("visuals") or {}).get(key, "") if icons.page_visual(page)
                             else "text" if (sheet.get("visuals") or {}).get(key) == "text" else "",
            "has_asset": icons.page_visual(page),
            "recommended": ("evidence" if any(row["suggested"] for row in choices) else
                            "asset" if icons.page_visual(page) else "scene" if choices else "text"),
        })
    return response


CROP_SCALE = 10000
FULL_CROP = [0, 0, CROP_SCALE, CROP_SCALE]


def _crop_bounds(crop):
    if crop is None:
        return None
    if (not isinstance(crop, list) or len(crop) != 4
            or any(type(value) is not int or not 0 <= value <= CROP_SCALE for value in crop)
            or not (crop[0] < crop[2] and crop[1] < crop[3])):
        raise ChecklistError("裁剪范围无效，请重新框选")
    return None if crop == FULL_CROP else crop


def _pixel_box(bounds, size):
    width, height = size
    box = tuple(round(value * extent / CROP_SCALE)
                for value, extent in zip(bounds, (width, height, width, height)))
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ChecklistError("裁剪范围太小，请扩大选区")
    return box


def edit(plan, sheet, frames, body):
    pages = plan["pages"]
    keyed = {page_key(page): page for page in pages}
    keep_keys = set(keyed) | {COVER_KEY}
    bindings = {key: value for key, value in (sheet.get("frames") or {}).items() if key in keep_keys}
    visuals = {key: value for key, value in (sheet.get("visuals") or {}).items() if key in keep_keys}
    if body.get("discard_stale") is True:
        bindings = {k: v for k, v in bindings.items() if k in keyed}
        visuals = {k: v for k, v in visuals.items() if k in keyed}
        return dict(sheet, frames=bindings, visuals=visuals)
    key = body.get("page")
    if key == COVER_KEY:
        frame_id = body.get("id")
        if frame_id in ("", None):
            bindings.pop(COVER_KEY, None)
            visual = body.get("visual", "auto")
            if visual not in ("auto", "asset", "text"):
                raise ChecklistError("请选择可用的封面画面方案")
            if visual == "auto":
                visuals.pop(COVER_KEY, None)
            else:
                visuals[COVER_KEY] = visual
            return dict(sheet, frames=bindings, visuals=visuals)
        frame = frames.get(frame_id) if isinstance(frame_id, str) else None
        if not frame:
            raise ChecklistError("这张帧尚未审核通过，请重新选择")
        if body.get("digest") and body.get("digest") != frame["digest"]:
            raise ChecklistError("这张图刚更新，请重新打开预览后再确认")
        basis = str(body.get("basis") or "").strip()[:200]
        crop = _crop_bounds(body.get("crop"))
        if crop:
            try:
                with Image.open(frame["file"]) as original:
                    _pixel_box(crop, original.size)
            except OSError as exc:
                raise ChecklistError("关键帧无法读取，请重新选择") from exc
        bindings[COVER_KEY] = {
            "id": frame_id, "anchor": plan.get("title") or "封面",
            "basis": basis, "digest": frame["digest"], "usage": "scene",
        }
        if crop:
            bindings[COVER_KEY]["crop"] = crop
        visuals.pop(COVER_KEY, None)
        return dict(sheet, frames=bindings, visuals=visuals)
    page = keyed.get(key) if isinstance(key, str) else None
    if not page:
        raise ChecklistError("页面内容已更新，请重新打开逐页配图")
    frame_id = body.get("id")
    if frame_id in ("", None):
        bindings.pop(key, None)
        visual = body.get("visual", "text")
        if visual not in ("auto", "asset", "text"):
            raise ChecklistError("请选择可用的画面方案")
        if visual == "asset" and not icons.page_visual(page):
            raise ChecklistError("本页暂无匹配的本地画面，可使用纯文字页")
        if visual == "auto":
            visuals.pop(key, None)
        else:
            visuals[key] = visual
        return dict(sheet, frames=bindings, visuals=visuals)
    frame = frames.get(frame_id) if isinstance(frame_id, str) else None
    if not frame or (frame.get("clean", True) and not _allowed(frame, page, pages)):
        raise ChecklistError("这张帧尚未审核通过，或画面主体属于另一页")
    if body.get("digest") != frame["digest"]:
        raise ChecklistError("这张图刚更新，请重新打开预览后再确认")
    usage = body.get("usage")
    if usage is not None and usage not in ("evidence", "scene"):
        raise ChecklistError("请选择画面用途")
    matched = _matched_cards(frame, page)
    anchor = body.get("anchor")
    if not anchor and page.get("cards"):
        if usage == "evidence" and len(matched) == 1:
            anchor = next(iter(matched))
        elif usage != "evidence":
            anchor = page["cards"][0]["t"]
    if not isinstance(anchor, str) or anchor not in {card["t"] for card in page["cards"]}:
        raise ChecklistError("请选择这张图展示的本页条目")
    other_uses = [other for k, other in bindings.items() if k != key and other.get("id") == frame_id]
    if other_uses and (usage != "scene" or len(other_uses) >= 2 or not _generic_scene(frame, pages)
                       or any(other.get("usage") != "scene" for other in other_uses)):
        raise ChecklistError("证据画面只用于一页，通用场景最多用于两页")
    if usage == "evidence" and matched and anchor not in matched:
        raise ChecklistError("画面已识别为「%s」，请改选对应条目或标为场景参考" % "、".join(sorted(matched)))
    basis = body.get("basis") or ""
    if not isinstance(basis, str) or len(basis.strip()) > 200:
        raise ChecklistError("画面使用依据最多 200 字")
    crop = _crop_bounds(body.get("crop"))
    if crop:
        try:
            with Image.open(frame["file"]) as original:
                _pixel_box(crop, original.size)
        except OSError as exc:
            raise ChecklistError("关键帧无法读取，请重新选择") from exc
    bindings[key] = {"id": frame_id, "anchor": anchor, "basis": basis.strip(), "digest": frame["digest"]}
    if usage is not None:
        bindings[key]["usage"] = usage
    if crop:
        bindings[key]["crop"] = crop
    visuals.pop(key, None)
    return dict(sheet, frames=bindings, visuals=visuals)


def attach(plan, sheet, frames):
    saved = sheet.get("frames") or {}
    visuals = sheet.get("visuals") or {}
    pages = plan["pages"]
    materials = []
    if visuals.get(COVER_KEY) in ("text", "asset"):
        plan["cover_visual"] = visuals[COVER_KEY]
    cover_sel = saved.get(COVER_KEY)
    if isinstance(cover_sel, dict) and cover_sel.get("id"):
        cframe = frames.get(cover_sel["id"])
        if cframe and cover_sel.get("digest") == cframe["digest"]:
            cphoto = {
                "path": cframe["file"], "frame": cframe["id"],
                "caption": plan.get("title") or "封面", "ts": cframe["time"],
                "judged": True, "sha256": cframe["digest"], "scene_only": True,
            }
            if cover_sel.get("crop"):
                cphoto["crop"] = cover_sel["crop"]
            plan["cover_photo"] = cphoto
            materials.append({"ref": "%s %s" % (cframe["id"], cframe["time"]), "url": cframe["source_url"],
                              "author": cframe["author"], "usage": "封面引用画面",
                              "rights_basis": cover_sel.get("basis") or "视频原片封面",
                              "review": "可发布" if cover_sel.get("basis") else "未审"})
    for index, page in enumerate(pages, 1):
        selected = saved.get(page_key(page))
        page["visual_mode"] = _page_visual(page, sheet)
        if not selected:
            continue
        frame = frames.get(selected["id"])
        if (not frame or selected["digest"] != frame["digest"]
                or (frame.get("clean", True) and not _allowed(frame, page, pages))
                or selected["anchor"] not in {card["t"] for card in page["cards"]}):
            continue
        page["visual_mode"] = "frame"
        page["photos"] = [{
            "path": frame["file"], "frame": frame["id"], "caption": selected["anchor"],
            "ts": frame["time"], "judged": True, "sha256": frame["digest"],
        }]
        scene = _scene_only(frame, page, selected)
        page["photos"][0]["scene_only"] = scene
        if scene and selected.get("usage") == "scene" and _generic_scene(frame, pages):
            page["photos"][0]["reusable_scene"] = True
        if selected.get("crop"):
            page["photos"][0]["crop"] = selected["crop"]
        materials.append({"ref": "%s %s" % (frame["id"], frame["time"]), "url": frame["source_url"],
                          "author": frame["author"], "usage": "被引用的画面",
                          "rights_basis": selected["basis"], "review": "可发布" if selected["basis"] else "未审"})
    return materials


def freeze(plan, folder):
    """逐页保存经过预览的同一文件，避免帧池刷新影响出图或历史成品。"""
    for index, page in enumerate(plan["pages"], 1):
        for photo in page.get("photos") or []:
            source = Path(photo["path"])
            try:
                data = source.read_bytes()
            except OSError:
                raise ChecklistError("第 %d 页的关键帧已丢失，请重新选择" % index)
            if hashlib.sha256(data).hexdigest() != photo["sha256"]:
                raise ChecklistError("第 %d 页的关键帧已更新，请重新预览" % index)
            crop = _crop_bounds(photo.get("crop"))
            suffix = ".png" if crop else source.suffix
            target = folder / "_frames" / ("page-%d%s" % (index, suffix))
            target.parent.mkdir(parents=True, exist_ok=True)
            if crop:
                with Image.open(BytesIO(data)) as original:
                    original.crop(_pixel_box(crop, original.size)).convert("RGB").save(target, format="PNG")
            else:
                target.write_bytes(data)
            photo["path"] = str(target)
