"""已核攻略的公众号版本与跑本无限助手宣传素材。"""
import copy
import json
import shutil
from pathlib import Path


MINI_COPY = "想查副本入口、任务和掉落，可以打开「跑本无限助手」的副本手册。"
MINI_CARD = "在公众号编辑器的「小程序」中选择「跑本无限助手」，关联副本手册页并插入原生卡片。"


def _write_manifest(folder, manifest):
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def add_mini_promo(folder, manifest, asset):
    """宣传素材属于公众号文末，独立于攻略画面与已核游戏结论。"""
    if manifest.get("publish_channel") != "wechat":
        return None
    from . import marketing_hooks
    hook = marketing_hooks.resolve_for_manifest(manifest)
    enabled = hook.get("enabled", True)
    copy_line = hook.get("wechat_tail") or MINI_COPY
    page_path = hook.get("page_path") or "pages/dungeons/index"
    card_hint = "在公众号编辑器的「小程序」中选择「跑本无限助手」，关联页面并插入原生卡片。"
    target = "mini-dungeons.png"
    promo = {"enabled": enabled, "copy": copy_line if enabled else "", "card_hint": card_hint,
             "page_path": page_path, "image": "", "genre": hook.get("active_genre", "default")}
    if enabled and Path(asset).is_file():
        shutil.copyfile(asset, folder / target)
        promo["image"] = target
    manifest["mini_promo"] = promo
    _write_manifest(folder, manifest)
    return promo


def rebase_photos(manifest, old, new):
    """打包后的清单与编辑器指向成品帧，而非即将移除的暂存目录。"""
    plan = manifest["plan"]
    for page in [plan] + (plan.get("pages") or []):
        for photo in page.get("photos") or []:
            path = Path(photo.get("path") or "")
            if path.is_relative_to(old):
                photo["path"] = str(new / path.relative_to(old))


def render_wechat(stage, summary, ai_config, plan, publish, render, asset, primary=None, **options):
    """复用出图的同一稿，不经过公众号拆稿或改写模型。"""
    folder = stage / "wechat"
    companion_plan = copy.deepcopy(plan)
    reused = None
    if primary is not None:
        primary_plan = primary["plan"]
        original_pages = primary_plan.get("pages") or [primary_plan]
        companion_pages = companion_plan.get("pages") or [companion_plan]
        if len(original_pages) != len(companion_pages):
            raise ValueError("主包与公众号的页数不一致")
        for page, original in zip(companion_pages, original_pages):
            page["photos"] = copy.deepcopy(original.get("photos") or [])
        reused = primary.get("frames_hardened") or []
    manifest = render(
        summary, ai_config, plan=companion_plan, publish=copy.deepcopy(publish),
        ratio="3:4", publish_channel="wechat", form="article", output_dir=folder,
        copies=1, do_review=False, do_verify=False, reused_frames=reused, **options)
    rebase_photos(manifest, stage, stage.parent / str(int(summary["id"])))
    prefix = "/media/poster/%d/wechat/" % int(summary["id"])
    manifest["url"] = prefix + manifest["image"]
    for rows in (manifest["pages"], manifest["candidates"]):
        for row in rows:
            row["url"] = prefix + row["file"]

    promo = add_mini_promo(folder, manifest, asset)
    lines = ["# " + manifest["title"], ""]
    pages = plan.get("pages") or [plan]
    has_cover = bool(pages[0].get("checklist_cover"))
    for index, page in enumerate(pages):
        filename = manifest["pages"][index]["file"]
        if page.get("checklist_cover"):
            lines.extend(["![封面](%s)" % filename, ""])
            continue
        if index or page.get("title") != manifest["title"]:
            lines.extend(["## " + page["title"], ""])
        if page.get("subtitle"):
            lines.extend([page["subtitle"], ""])
        bignum = page.get("bignum") or {}
        number = " ".join(bignum.get(key) or "" for key in ("v", "label", "note")).strip()
        if number:
            lines.extend([number, ""])
        notes = list(page.get("cards") or []) + list(page.get("contrast") or [])
        if page.get("warn"):
            notes.append(page["warn"])
        for card in notes:
            lines.extend(["**%s**　%s" % (card.get("t", ""), card.get("d", "")), ""])
        lines.extend(["![攻略配图 %d](%s)" % (index + 1 - int(has_cover), filename), ""])
    if manifest.get("public_source_note"):
        lines.extend([manifest["public_source_note"], ""])
    if promo.get("enabled", True) and promo.get("copy"):
        lines.extend([promo["copy"], ""])
        if promo["image"]:
            lines.extend(["![跑本无限助手界面](%s)" % promo["image"], ""])
    (folder / "article.md").write_text("\n".join(lines), encoding="utf-8")
    article_html_url = prefix + "article.html"
    try:
        from . import ningjing_studio
        ningjing_studio.render_poster_companion_html(folder, manifest, plan, promo)
        manifest["article_html_url"] = article_html_url
    except Exception as _nj_err:
        print(f"[poster_companion] ningjing html 跳过: {_nj_err}", flush=True)
    _write_manifest(folder, manifest)
    return {
        "article_url": prefix + "article.md",
        "article_html_url": prefix + "article.html",
        "manifest_url": prefix + "manifest.json",
        "pages": [{"url": row["url"]} for row in manifest["pages"]],
        "promo": {**promo, "image_url": prefix + promo["image"] if promo["image"] else ""},
        "publishable": bool(manifest.get("publishable")),
        "ratio": manifest["ratio"],
    }
