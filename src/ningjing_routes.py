# -*- coding: utf-8 -*-
import io
import json
import pathlib
import re
import threading
import time
import uuid
import zipfile
from flask import Blueprint, jsonify, request, send_file, send_from_directory, Response
from . import ningjing_studio, wechat_mp_publisher, today_ningjing, editorial_model, talent_vision

bp = Blueprint("ningjing", __name__)
ROOT = pathlib.Path(__file__).resolve().parents[1]
NJ_DIR = ROOT / "output" / "ningjing"
DB_PATH = ROOT / "output" / "video2text.db"

_nj_jobs = {}
_nj_lock = threading.Lock()


def _editorial_ai_config():
    env_cfg = wechat_mp_publisher._load_env_file(ROOT / "config" / "config.env.local")
    key = (env_cfg.get("TODAY_DEEPSEEK_API_KEY") or "").strip()
    if key:
        return {
            "method": "deepseek",
            "api_key": key,
            "api_base": editorial_model.API_BASE,
            "model": editorial_model.MODEL,
            "editorial": True,
        }
    fb_key = (env_cfg.get("DEEPSEEK_API_KEY") or env_cfg.get("AI_API_KEY_FAST") or env_cfg.get("OPENAI_API_KEY") or "").strip()
    fb_base = (env_cfg.get("DEEPSEEK_API_BASE") or env_cfg.get("AI_API_BASE") or "https://api.deepseek.com").strip()
    fb_model = (env_cfg.get("DEEPSEEK_MODEL") or env_cfg.get("AI_MODEL_FAST") or env_cfg.get("AI_MODEL") or "deepseek-chat").strip()
    if not fb_key:
        raise RuntimeError("未配置 TODAY_DEEPSEEK_API_KEY 或 DEEPSEEK_API_KEY")
    return {"method": "deepseek", "api_key": fb_key, "api_base": fb_base, "model": fb_model, "editorial": False}


def _all_dungeons():
    try:
        app_root = ningjing_studio._find_app_root()
        doc = json.loads((app_root / "data" / "dungeons.json").read_text(encoding="utf-8"))
        out = []
        for d in (doc.get("newDungeons") or []):
            out.append({"id": d["id"], "nameCn": d["nameCn"], "levelRange": d.get("levelRange", ""), "kind": "无限新增"})
        for d in (doc.get("classicDungeons") or []):
            out.append({"id": d["id"], "nameCn": d["nameCn"], "levelRange": d.get("levelRange", ""), "kind": "经典五人本"})
        return out
    except Exception:
        return []


def _read_receipt(wechat_dir: pathlib.Path):
    rf = wechat_dir / "draft_receipt.json"
    if rf.is_file():
        try:
            return json.loads(rf.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None


def _list_packs():
    NJ_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in NJ_DIR.iterdir():
        mf = p / "manifest.json"
        if p.is_dir() and mf.is_file():
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
                m["draft_receipt"] = _read_receipt(p / "wechat")
                sort_key = (str(m.get("generated_at") or ""), mf.stat().st_mtime)
                items.append((sort_key, m))
            except Exception:
                pass
    items.sort(key=lambda x: x[0], reverse=True)
    return [m for _, m in items]


@bp.route("/api/ningjing/today_map")
def api_ningjing_today_map():
    by_slot = {}
    by_summary = {}
    for pk in _list_packs():
        tm = pk.get("today_meta") or {}
        info = {
            "pack_id": pk.get("pack_id"),
            "title": pk.get("title"),
            "article_html_url": f"/media/ningjing/{pk.get('pack_id')}/{pk.get('wechat_article_html')}",
            "carousel_preview_url": f"/ningjing/carousel/{pk.get('pack_id')}",
            "carousel_caption_url": f"/media/ningjing/{pk.get('pack_id')}/{pk.get('carousel_caption')}",
            "draft_receipt": pk.get("draft_receipt"),
            "generated_at": pk.get("generated_at"),
        }
        sk = str(tm.get("slot_key") or "").strip()
        sid = tm.get("summary_id")
        if sk and sk not in by_slot:
            by_slot[sk] = info
        if sid and str(sid) not in by_summary:
            by_summary[str(sid)] = info
    return jsonify({"ok": True, "by_slot": by_slot, "by_summary": by_summary})


@bp.route("/api/ningjing/from_today", methods=["POST"])
def api_ningjing_from_today():
    data = request.get_json(force=True) or {}
    slot_key = str(data.get("slot_key") or "topic").strip()
    title = str(data.get("title") or "").strip()
    video_ids = data.get("video_ids") or []
    summary_id = data.get("summary_id")
    supplement_ids = data.get("supplement_ids") or []
    source_kind = str(data.get("source_kind") or "").strip()
    nga_threads = data.get("nga_threads") or []
    seo_keyword_hint = str(data.get("seo_keyword") or "").strip()

    if not video_ids and not summary_id and not nga_threads:
        return jsonify({"ok": False, "error": "缺少选题素材（video_ids、summary_id 或 nga_threads）"}), 400

    try:
        ai_cfg = _editorial_ai_config()
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    job_id = uuid.uuid4().hex[:12]
    with _nj_lock:
        _nj_jobs[job_id] = {
            "job_id": job_id,
            "slot_key": slot_key,
            "running": True,
            "done": False,
            "progress": "已提交，正在读取素材...",
            "error": "",
            "manifest": None,
            "started_at": time.time(),
        }

    def _worker():
        def _cb(msg):
            with _nj_lock:
                if job_id in _nj_jobs:
                    _nj_jobs[job_id]["progress"] = msg

        try:
            NJ_DIR.mkdir(parents=True, exist_ok=True)
            manifest = today_ningjing.generate_pack_from_today_topic(
                db_path=DB_PATH,
                ai_config=ai_cfg,
                out_root=NJ_DIR,
                slot_key=slot_key,
                title=title,
                video_ids=video_ids,
                summary_id=summary_id,
                supplement_ids=supplement_ids,
                source_kind=source_kind,
                nga_threads=nga_threads,
                seo_keyword_hint=seo_keyword_hint,
                progress_cb=_cb,
            )
            with _nj_lock:
                _nj_jobs[job_id].update({
                    "running": False,
                    "done": True,
                    "progress": "宁静风图文与公众号排版已生成",
                    "manifest": manifest,
                })
        except Exception as exc:
            with _nj_lock:
                _nj_jobs[job_id].update({
                    "running": False,
                    "done": True,
                    "error": str(exc)[:300],
                    "progress": "生成失败",
                })

    threading.Thread(target=_worker, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id})




@bp.route("/api/ningjing/regenerate", methods=["POST"])
def api_ningjing_regenerate():
    """按最新策略（纯净破冰档 + 搜一搜SEO + 3套结构 + 经验库）一键重生成历史图包。"""
    data = request.get_json(force=True, silent=True) or {}
    pack_id = str(data.get("pack_id") or "").strip()
    if not pack_id:
        return jsonify({"ok": False, "error": "缺少 pack_id"}), 400
    mf_path = NJ_DIR / pack_id / "manifest.json"
    if not mf_path.is_file():
        return jsonify({"ok": False, "error": f"找不到历史图包：{pack_id}"}), 404
    try:
        old_mf = json.loads(mf_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        return jsonify({"ok": False, "error": f"读取 manifest 失败：{exc}"}), 500

    # 1. 副本手账（grimoire-*）：直接重渲
    if old_mf.get("theme") == "grimoire" and pack_id.startswith("grimoire-"):
        dungeon_id = pack_id[len("grimoire-"):]
        try:
            app_root = ningjing_studio._find_app_root()
            NJ_DIR.mkdir(parents=True, exist_ok=True)
            spec = ningjing_studio.build_dungeon_notebook_spec(app_root, dungeon_id)
            manifest = ningjing_studio.render_pack(spec, NJ_DIR)
            return jsonify({"ok": True, "sync": True, "manifest": manifest})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:300]}), 500

    # 2. 今日选题/NGA热议/搜一搜问答包（today-*）：走后台大模型重生成任务
    tm = old_mf.get("today_meta") or {}
    slot_key = str(tm.get("slot_key") or "").strip()
    video_ids = tm.get("video_ids") or []
    summary_id = tm.get("summary_id")
    source_kind = str(tm.get("source_kind") or "").strip()
    nga_tids = tm.get("nga_tids") or []
    seo_keyword_hint = str(tm.get("seo_keyword") or old_mf.get("seo_keyword") or "").strip()
    title = str(old_mf.get("title") or "").strip()

    nga_threads = []
    if nga_tids:
        import os as _os
        nga_dir = pathlib.Path(_os.environ.get("NGA_DATA_DIR") or _os.path.expanduser("~/.nga/data"))
        for tid in nga_tids:
            th_info = {"tid": tid, "subject": "", "date": ""}
            tp = nga_dir / "threads" / f"{tid}.json"
            if tp.is_file():
                try:
                    td = json.loads(tp.read_text(encoding="utf-8"))
                    th_info["subject"] = str(td.get("subject") or "").strip()
                    th_info["date"] = str(td.get("firstPostDate") or td.get("listPostdateCst") or "")[:10]
                except Exception:
                    pass
            nga_threads.append(th_info)

    if not video_ids and not summary_id and not nga_threads:
        return jsonify({"ok": False, "error": "该历史图包缺少关联素材（video_ids / summary_id / nga_tids），请通过「生成日报/副本」重新生成"}), 400

    try:
        ai_cfg = _editorial_ai_config()
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    job_id = uuid.uuid4().hex[:12]
    with _nj_lock:
        _nj_jobs[job_id] = {
            "job_id": job_id,
            "slot_key": slot_key or pack_id,
            "running": True,
            "done": False,
            "progress": "已提交，按最新策略重新读取素材...",
            "error": "",
            "manifest": None,
            "started_at": time.time(),
        }

    def _worker():
        def _cb(msg):
            with _nj_lock:
                if job_id in _nj_jobs:
                    _nj_jobs[job_id]["progress"] = msg
        try:
            NJ_DIR.mkdir(parents=True, exist_ok=True)
            manifest = today_ningjing.generate_pack_from_today_topic(
                db_path=DB_PATH,
                ai_config=ai_cfg,
                out_root=NJ_DIR,
                slot_key=slot_key or "regen",
                title=title,
                video_ids=video_ids,
                summary_id=summary_id,
                source_kind=source_kind,
                nga_threads=nga_threads,
                seo_keyword_hint=seo_keyword_hint,
                progress_cb=_cb,
            )
            with _nj_lock:
                _nj_jobs[job_id].update({
                    "running": False,
                    "done": True,
                    "progress": "已按最新策略重生成完成",
                    "manifest": manifest,
                })
        except Exception as exc:
            with _nj_lock:
                _nj_jobs[job_id].update({
                    "running": False,
                    "done": True,
                    "error": str(exc)[:300],
                    "progress": "重生成失败",
                })

    threading.Thread(target=_worker, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id})


@bp.route("/api/ningjing/job/<job_id>")
def api_ningjing_job(job_id):
    with _nj_lock:
        job = _nj_jobs.get(job_id)
        if not job:
            return jsonify({"ok": False, "error": "任务不存在"}), 404
        return jsonify({"ok": True, **job})


@bp.route("/api/ningjing/list")
def api_ningjing_list():
    posters = []
    p_root = ROOT / "output" / "poster"
    for pid in ("128", "124", "123", "121"):
        wdir = p_root / pid / "wechat"
        wf = wdir / "article.html"
        mf = p_root / pid / "manifest.json"
        if wf.is_file() and mf.is_file():
            try:
                mdoc = json.loads(mf.read_text(encoding="utf-8"))
                posters.append({
                    "id": pid,
                    "title": mdoc.get("title") or f"攻略 #{pid}",
                    "article_html_url": f"/media/poster/{pid}/wechat/article.html",
                    "article_md_url": f"/media/poster/{pid}/wechat/article.md",
                    "draft_receipt": _read_receipt(wdir),
                })
            except Exception:
                pass
    return jsonify({
        "ok": True,
        "packs": _list_packs(),
        "dungeons": _all_dungeons(),
        "upgraded_posters": posters,
    })


@bp.route("/api/ningjing/generate", methods=["POST"])
def api_ningjing_generate():
    data = request.get_json(force=True) or {}
    mode = data.get("mode") or "dungeon"
    dungeon_id = data.get("dungeon_id") or "deathmine"
    try:
        app_root = ningjing_studio._find_app_root()
        if mode == "daily":
            spec = ningjing_studio.build_daily_hotfix_spec(app_root)
        else:
            spec = ningjing_studio.build_dungeon_notebook_spec(app_root, dungeon_id)
        manifest = ningjing_studio.render_pack(spec, NJ_DIR)
        return jsonify({"ok": True, "manifest": manifest})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.route("/api/ningjing/push_wechat_draft", methods=["POST"])
def api_ningjing_push_wechat_draft():
    data = request.get_json(force=True) or {}
    pack_id = (data.get("pack_id") or "").strip()
    poster_id = (data.get("poster_id") or "").strip()
    if pack_id:
        wdir = (NJ_DIR / pack_id / "wechat").resolve()
        if not wdir.is_relative_to(NJ_DIR.resolve()) or not wdir.is_dir():
            return jsonify({"ok": False, "error": f"图包不存在：{pack_id}"}), 404
    elif poster_id:
        p_root = (ROOT / "output" / "poster").resolve()
        wdir = (p_root / poster_id / "wechat").resolve()
        if not wdir.is_relative_to(p_root) or not wdir.is_dir():
            return jsonify({"ok": False, "error": f"攻略包不存在：#{poster_id}"}), 404
    else:
        return jsonify({"ok": False, "error": "缺少 pack_id 或 poster_id"}), 400

    try:
        receipt = wechat_mp_publisher.push_article_dir_to_draft(
            wdir,
            title=data.get("title") or None,
            author=(data.get("author") or "跑本无限助手"),
            root=ROOT,
            force=bool(data.get("force")),
        )
        return jsonify(receipt)
    except wechat_mp_publisher.WechatMPError as e:
        msg = str(e)
        if msg.startswith(("DUPLICATE_DRAFT:", "DUPLICATE_TITLE:")):
            return jsonify({"ok": False, "duplicate": True, "error": msg.split(":", 1)[1].strip()}), 409
        return jsonify({"ok": False, "error": msg}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": f"推送草稿箱失败：{e}"}), 500


@bp.route("/media/ningjing/<path:subpath>")
def media_ningjing(subpath):
    return send_from_directory(str(NJ_DIR), subpath)


@bp.route("/ningjing/carousel/<pack_id>")
def page_ningjing_carousel(pack_id):
    pdir = (NJ_DIR / pack_id).resolve()
    mf = pdir / "manifest.json"
    if not pdir.is_relative_to(NJ_DIR.resolve()) or not mf.is_file():
        return Response("<h3>图包不存在</h3>", status=404, mimetype="text/html")
    pk = json.loads(mf.read_text(encoding="utf-8"))
    cap_file = pdir / "carousel" / "caption.txt"
    cap_txt = cap_file.read_text(encoding="utf-8") if cap_file.is_file() else ""
    html = ningjing_studio.compile_carousel_preview_html(
        pack_id=pack_id,
        title=pk.get("title") or pack_id,
        column_name=pk.get("column_name") or "无限服攻略",
        date_str=pk.get("date_str") or "",
        caption_text=cap_txt,
        slides=pk.get("carousel_slides") or [],
        media_prefix=f"/media/ningjing/{pack_id}/carousel/",
        zip_url=f"/api/ningjing/download_carousel_zip/{pack_id}",
        article_url=f"/media/ningjing/{pack_id}/{pk.get('wechat_article_html') or 'wechat/article.html'}",
        back_url="/ningjing",
    )
    return Response(html, mimetype="text/html")


@bp.route("/api/ningjing/download_carousel_zip/<pack_id>")
def api_ningjing_download_carousel_zip(pack_id):
    pdir = (NJ_DIR / pack_id).resolve()
    cdir = pdir / "carousel"
    if not pdir.is_relative_to(NJ_DIR.resolve()) or not cdir.is_dir():
        return jsonify({"ok": False, "error": f"图包不存在：{pack_id}"}), 404
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(cdir.glob("slide_*.png")):
            zf.write(p, arcname=p.name)
        cap = cdir / "caption.txt"
        if cap.is_file():
            zf.write(cap, arcname="caption.txt")
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{pack_id}-carousel.zip",
    )


@bp.route("/api/ningjing/render_talent_panel", methods=["POST"])
def api_ningjing_render_talent_panel():
    data = request.get_json(force=True) or {}
    pack_id = (data.get("pack_id") or "").strip()
    raw_input = (data.get("talent_input") or "").strip()
    def_class = (data.get("class_id") or "").strip().lower()
    pdir = (NJ_DIR / pack_id).resolve()
    mf = pdir / "manifest.json"
    if not pack_id or not pdir.is_relative_to(NJ_DIR.resolve()) or not mf.is_file():
        return jsonify({"ok": False, "error": f"图包不存在：{pack_id}"}), 404

    cid, p_code = talent_vision.parse_talent_url_or_code(raw_input, default_class=def_class)
    if not cid or not p_code:
        return jsonify({"ok": False, "error": "请填入完整的模拟器链接（含 ?c=职业&p=编码）或选择职业后填入 p 编码"}), 400

    try:
        app_root = ningjing_studio._find_app_root()
        res = talent_vision.validate_p_code(app_root, cid, p_code)
        if not res.get("ok"):
            return jsonify({
                "ok": False,
                "error": "天赋编码校验未通过：" + "；".join(res.get("issues") or ["格式错误"]),
                "build": res,
            }), 400

        wdir = pdir / "wechat"
        talent_vision.render_talent_panel_screenshots([res], app_root=app_root, wechat_dir=wdir)
        pk = json.loads(mf.read_text(encoding="utf-8"))
        existing = [b for b in (pk.get("talent_builds") or []) if b.get("class_id") != cid]
        existing.append({
            "status": res["status"],
            "class_id": res["class_id"],
            "class_cn": res["class_cn"],
            "summary_text": res["summary_text"],
            "p_code": res["p_code"],
            "simulator_url": res["simulator_url"],
            "panel_img_rel": res.get("panel_img_rel"),
            "tree_names": res.get("tree_names"),
            "tree_sums": res.get("tree_sums"),
            "total_points": res.get("total_points"),
            "key_talents": res.get("key_talents"),
            "issues": res.get("issues"),
        })
        pk["talent_builds"] = existing
        mf.write_text(json.dumps(pk, ensure_ascii=False, indent=2), encoding="utf-8")

        art_file = wdir / "article.html"
        if art_file.is_file():
            art_html = art_file.read_text(encoding="utf-8")
            sec_html = ningjing_studio.render_talent_panels_section_html(existing)
            pat = re.compile(r"<!-- TALENT_PANELS_START -->.*?<!-- TALENT_PANELS_END -->", re.S)
            if pat.search(art_html):
                art_html = pat.sub(lambda _m: sec_html, art_html, count=1)
                art_file.write_text(art_html, encoding="utf-8")

        return jsonify({"ok": True, "build": res, "manifest": pk})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"截取模拟器失败：{exc}"}), 500


@bp.route("/ningjing")
def page_ningjing():
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>跑本无限助手 · 双皮肤图文与公众号内联排版工坊</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #141118; color: #EFE9DC; font-family: "PingFang SC", "Microsoft YaHei", sans-serif; padding: 28px 36px 60px; }
  .top { display: flex; align-items: center; justify-content: space-between; padding-bottom: 22px; border-bottom: 1px solid rgba(229,184,105,0.22); margin-bottom: 26px; }
  .top h1 { font-size: 24px; color: #F3C969; letter-spacing: 1px; }
  .top p { font-size: 13.5px; color: #A8A093; margin-top: 5px; }
  .back-btn { color: #E5B869; text-decoration: none; border: 1px solid rgba(229,184,105,0.4); padding: 8px 16px; border-radius: 6px; font-size: 13.5px; font-weight: 700; }
  .gen-bar { background: #1E1924; border: 1px solid rgba(229,184,105,0.25); border-radius: 10px; padding: 18px 22px; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 28px; }
  .gen-bar select, .gen-bar button { padding: 9px 16px; border-radius: 6px; font-size: 14px; font-weight: 700; }
  .gen-bar select { background: #120F16; color: #F3E5AB; border: 1px solid #5C4B2B; min-width: 240px; }
  .btn-gold { background: linear-gradient(180deg, #E5B85B, #B58728); color: #19120A; border: none; cursor: pointer; }
  .btn-green { background: linear-gradient(180deg, #2EA043, #1E7E34); color: #FFFFFF; border: none; cursor: pointer; }
  .btn-dark { background: #2A2333; color: #E5B869; border: 1px solid rgba(229,184,105,0.4); cursor: pointer; }
  .status { font-size: 13.5px; color: #95E1B8; margin-left: 8px; }
  .sec-h { font-size: 18px; color: #F3C969; margin: 22px 0 14px; display: flex; align-items: center; gap: 10px; }
  .pack-grid { display: flex; flex-direction: column; gap: 26px; }
  .pack-card { background: #1C1722; border: 1px solid rgba(255,255,255,0.1); border-radius: 12px; padding: 22px; }
  .pack-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; flex-wrap: wrap; gap: 12px; }
  .pack-title { font-size: 19px; font-weight: 800; color: #FFFFFF; }
  .badge { font-size: 12px; padding: 3px 10px; border-radius: 4px; background: rgba(229,184,105,0.18); color: #F3C969; border: 1px solid rgba(229,184,105,0.4); margin-left: 10px; }
  .badge-ok { background: rgba(46,160,67,0.22); color: #7EE787; border-color: rgba(46,160,67,0.5); }
  .pack-actions { display: flex; gap: 10px; flex-wrap: wrap; }
  .pack-actions a, .pack-actions button { text-decoration: none; padding: 8px 16px; border-radius: 6px; font-size: 13.5px; font-weight: 700; }
  .slides-row { display: flex; gap: 14px; overflow-x: auto; padding-bottom: 10px; }
  .slide-item { flex: 0 0 210px; background: #110E14; border-radius: 8px; padding: 6px; border: 1px solid rgba(255,255,255,0.08); text-align: center; }
  .slide-item img { width: 100%; border-radius: 5px; display: block; }
  .slide-item span { display: block; font-size: 12px; color: #A8A093; margin-top: 6px; }
  .poster-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 14px; margin-bottom: 28px; }
  .poster-item { background: #1C1722; border: 1px solid rgba(255,255,255,0.1); border-radius: 10px; padding: 16px 18px; display: flex; flex-direction: column; justify-content: space-between; gap: 12px; }
  .poster-item h4 { font-size: 15.5px; color: #FFF; }
  .poster-btns { display: flex; gap: 8px; flex-wrap: wrap; }
  .poster-btns a, .poster-btns button { text-decoration: none; padding: 6px 12px; border-radius: 5px; font-size: 13px; font-weight: 700; }
</style>
</head>
<body>
  <div class="top">
    <div>
      <h1>📘 跑本无限助手 · 双皮肤图文与公众号直推工坊</h1>
      <p>一套真源数据同时产出：① 小绿书/头条 3:4 翻页图包 ＋ ② 直推公众号草稿箱（自动上传全部高清图卡到微信图床 mmbiz.qpic.cn）</p>
    </div>
    <a class="back-btn" href="/">← 返回 :15801 主工作台</a>
  </div>
  <div class="gen-bar">
    <strong style="color:#F3C969;">一键生成新副本手账 / 日报：</strong>
    <select id="dungeonSel"></select>
    <button class="btn-gold" onclick="genPack('dungeon')">📘 生成该副本「羊皮纸冒险笔记 + 公众号长文」</button>
    <button class="btn-dark" onclick="genPack('daily')">📰 刷新「无限服热修日报 + 公众号长文」</button>
    <span class="status" id="genStatus"></span>
  </div>
  <div class="sec-h">✨ 已升级为「宁静风内联排版 + 毛玻璃内嵌卡」的现有攻略稿（#128 已修同音字）</div>
  <div class="poster-list" id="posterList"></div>
  <div class="sec-h">📚 双模态成品图包（3:4 小绿书轮播图 + 一键推送公众号草稿箱）</div>
  <div class="pack-grid" id="packGrid"></div>
<script>
async function loadAll() {
  const res = await fetch('/api/ningjing/list');
  const data = await res.json();
  const sel = document.getElementById('dungeonSel');
  sel.innerHTML = (data.dungeons || []).map(d =>
    `<option value="${d.id}">[${d.kind}] ${d.nameCn}（Lv.${d.levelRange}）</option>`
  ).join('');
  const pList = document.getElementById('posterList');
  pList.innerHTML = (data.upgraded_posters || []).map(p => {
    const rec = p.draft_receipt ? `<span class="badge badge-ok">已推草稿 ${p.draft_receipt.pushed_at}</span>` : '';
    return `
      <div class="poster-item">
        <h4>#${p.id} · ${p.title}${rec}</h4>
        <div class="poster-btns">
          <button class="btn-green" onclick="pushDraft({poster_id:'${p.id}'}, this)">🚀 推送到公众号草稿箱</button>
          <a class="btn-gold" href="${p.article_html_url}" target="_blank">👁 预览排版</a>
        </div>
      </div>
    `;
  }).join('');
  const grid = document.getElementById('packGrid');
  grid.innerHTML = (data.packs || []).map(pk => {
    const slides = (pk.carousel_slides || []).map((s, idx) => `
      <div class="slide-item">
        <a href="/media/ningjing/${pk.pack_id}/${s}" target="_blank">
          <img src="/media/ningjing/${pk.pack_id}/${s}" loading="lazy" />
        </a>
        <span>3:4 轮播 P${idx+1}</span>
      </div>
    `).join('');
    const inlines = (pk.wechat_inline_cards || []).map((s, idx) => `
      <div class="slide-item">
        <a href="/media/ningjing/${pk.pack_id}/${s}" target="_blank">
          <img src="/media/ningjing/${pk.pack_id}/${s}" loading="lazy" />
        </a>
        <span>公众号内嵌卡 C${idx+1}</span>
      </div>
    `).join('');
    const rec = pk.draft_receipt ? `<span class="badge badge-ok">已推草稿 ${pk.draft_receipt.pushed_at}</span>` : '';
    const modeTag = pk.wechat_promo_mode === 'clean' ? '<span class="badge badge-ok">纯净破冰</span>' : (pk.wechat_promo_mode === 'native_mp' ? '<span class="badge">原生小程序</span>' : '<span class="badge">旧版策略</span>');
    const seoTag = pk.seo_keyword ? `<span class="badge">🔍 ${pk.seo_keyword}</span>` : '';
    const tbs = (pk.talent_builds || []).map(tb => {
      if (tb.status === 'verified') {
        const imgL = tb.panel_img_rel ? ` · <a href="/media/ningjing/${pk.pack_id}/wechat/${tb.panel_img_rel}" target="_blank" style="color:#7EE787;">查看容器图</a>` : '';
        return `<span class="badge badge-ok">✅ ${tb.class_cn} ${tb.summary_text}${imgL}</span>`;
      }
      const refL = tb.ref_frame_rel ? ` · <a href="/media/ningjing/${pk.pack_id}/${tb.ref_frame_rel}" target="_blank" style="color:#F3C969;">看原视频帧</a>` : '';
      return `<span class="badge" style="border-color:#E06C75;color:#FF9E9E;cursor:pointer;" onclick="promptTalent('${pk.pack_id}','${tb.class_id}','${tb.simulator_url || ''}')" title="${(tb.issues || []).join('；')}">⚠️ ${tb.class_cn}需微调（点此填码重截）${refL}</span>`;
    }).join('');
    return `
      <div class="pack-card">
        <div class="pack-head">
          <div>
            <span class="pack-title">${pk.title}</span>
            <span class="badge">${pk.theme === 'grimoire' ? '复古羊皮纸手账风' : '暗调毛玻璃日报风'}</span>
            <span class="badge">${pk.column_name}</span>
            ${modeTag}${seoTag}${rec}${tbs}
          </div>
          <div class="pack-actions">
            <button class="btn-green" onclick="pushDraft({pack_id:'${pk.pack_id}'}, this)">🚀 推送到公众号草稿箱</button>
            <a class="btn-gold" href="/media/ningjing/${pk.pack_id}/${pk.wechat_article_html}" target="_blank">👁 预览公众号长文</a>
            <a class="btn-dark" href="/ningjing/carousel/${pk.pack_id}" target="_blank">📝 查看小绿书/头条配文</a>
            <a class="btn-dark" href="/api/ningjing/download_carousel_zip/${pk.pack_id}">📦 下载图包ZIP</a>
            <button class="btn-dark" onclick="regenPack('${pk.pack_id}', this)">🔄 按最新策略重生成</button>
            <button class="btn-dark" onclick="promptTalent('${pk.pack_id}','','')">🎯 嵌入模拟器天赋</button>
          </div>
        </div>
        <div class="slides-row">${slides}${inlines}</div>
      </div>
    `;
  }).join('');
}
async function promptTalent(packId, defaultCls, defaultUrl) {
  const hint = defaultUrl ? defaultUrl : '#/talent?c=hunter&p=...';
  const raw = window.prompt('粘贴「跑本无限助手」天赋模拟器分享链接（如 #/talent?c=priest&p=025...）：', hint);
  if (!raw) return;
  try {
    const r = await fetch('/api/ningjing/render_talent_panel', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({pack_id: packId, class_id: defaultCls, talent_input: raw})
    });
    const d = await r.json();
    if (!d.ok) {
      alert(d.error || '校验未通过');
    } else {
      alert('已通过模拟器校验并截取 .tpanel 容器嵌入公众号长文：' + d.build.class_cn + '（' + d.build.summary_text + '）');
      await loadAll();
    }
  } catch (e) {
    alert('请求失败：' + e.message);
  }
}
async function pushDraft(payload, btn) {
  const oldTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = '⏳ 上传图片并推送草稿箱...';
  try {
    const r = await fetch('/api/ningjing/push_wechat_draft', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const d = await r.json();
    if (!d.ok && d.duplicate && !payload.force) {
      if (window.confirm('⚠️ 防重复推送拦截：\\n' + d.error + '\\n\\n点击「确定」原地覆盖更新原草稿（不新建重复草稿），点击「取消」放弃。')) {
        btn.disabled = false;
        btn.textContent = oldTxt;
        return await pushDraft(Object.assign({}, payload, {force: true}), btn);
      }
      btn.textContent = oldTxt;
    } else if (!d.ok) {
      alert('推送失败：' + (d.error || '未知错误'));
      btn.textContent = oldTxt;
    } else {
      alert('推送成功！请登录 mp.weixin.qq.com ->「草稿箱」预览发布。\\nmedia_id: ' + d.media_id);
      await loadAll();
    }
  } catch (e) {
    alert('请求失败：' + e.message);
    btn.textContent = oldTxt;
  } finally {
    btn.disabled = false;
  }
}
async function genPack(mode) {
  const st = document.getElementById('genStatus');
  const did = document.getElementById('dungeonSel').value;
  st.textContent = '⏳ 正在使用 Playwright 渲染 3:4 轮播图与公众号内嵌卡（约 8~12 秒）...';
  try {
    const r = await fetch('/api/ningjing/generate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({mode, dungeon_id: did})
    });
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || '生成失败');
    st.textContent = '✅ 生成完成：' + d.manifest.title;
    await loadAll();
  } catch (e) {
    st.textContent = '❌ ' + e.message;
  }
}
async function regenPack(packId, btn) {
  if (!window.confirm('确定按最新策略（纯净破冰 + 搜一搜SEO + 实测批注）重新生成该图包吗？\\n（生成约需 30~45 秒，生成后置顶列表第一条）')) return;
  const oldTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = '⏳ 提交重生成...';
  try {
    const r = await fetch('/api/ningjing/regenerate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({pack_id: packId})
    });
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || '提交失败');
    if (d.sync) {
      alert('✅ 已按最新策略重生成：' + (d.manifest && d.manifest.title || packId));
      await loadAll();
      return;
    }
    const jobId = d.job_id;
    const timer = setInterval(async () => {
      try {
        const jr = await (await fetch('/api/ningjing/job/' + encodeURIComponent(jobId), {cache: 'no-store'})).json();
        if (jr.progress && jr.running) btn.textContent = '⏳ ' + jr.progress.slice(0, 14);
        if (!jr.running) {
          clearInterval(timer);
          btn.disabled = false;
          btn.textContent = oldTxt;
          if (jr.error) {
            alert('重生成失败：' + jr.error);
          } else {
            alert('✅ 已按最新策略重生成完成：' + (jr.manifest && jr.manifest.title || ''));
            await loadAll();
          }
        }
      } catch (e) {
        clearInterval(timer);
        btn.disabled = false;
        btn.textContent = oldTxt;
        alert('查询重生成状态失败：' + e.message);
      }
    }, 2000);
  } catch (e) {
    alert('重生成失败：' + e.message);
    btn.disabled = false;
    btn.textContent = oldTxt;
  }
}
loadAll();
</script>
</body>
</html>"""
    return Response(html, mimetype="text/html")
