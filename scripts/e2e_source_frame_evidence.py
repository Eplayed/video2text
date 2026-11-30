"""用 Mac 保留的 122、116、103 存档回归。数据库只读备份，测试修改隔离库。"""
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import frame_pool, guide_mother, poster_content, source_corrections, source_frame_evidence
from web import app as wa


def run(production):
    output = production / "output"
    plan_122 = json.loads((output / "poster/122/plan.json").read_text())
    saved_116 = json.loads((output / "poster/116/plan.json").read_text())["plan"]
    saved_103 = json.loads((output / "poster/103/plan.json").read_text())
    with tempfile.TemporaryDirectory(prefix="v2t-real-guides-") as tmp:
        db = Path(tmp) / "test.db"
        conn = sqlite3.connect("file:%s?mode=ro" % (output / "video2text.db"), uri=True)
        dest = sqlite3.connect(str(db))
        conn.backup(dest)
        dest.close()
        conn.close()

        source, rev = guide_mother.source_snapshot(db, 122)
        original = source[0]["text"]
        assert "无限壶全职业升级一键红" in original
        assert rev == plan_122["plan"]["source_revision"]
        with patch.object(wa, "DB_PATH", db), patch.object(wa, "OUTPUT_DIR", Path(tmp)), \
                patch.object(wa, "_editorial_config", return_value={"editorial": True, "model": "fixture"}), \
                patch.object(frame_pool, "POOL_DIR", output / "assets/frames"), \
                patch.object(guide_mother, "ensure_mother", side_effect=AssertionError("待核转写不能启动模型")) as mother:
            client = wa.app.test_client()
            reply = client.post("/api/poster/plan", json={"summary_id": 122, "text_mode": "typeset"})
            assert reply.status_code == 200, reply.get_json()
            deadline = time.monotonic() + 65
            while time.monotonic() < deadline:
                status = client.get("/api/poster/status?summary_id=122").get_json()
                if not status["running"]:
                    break
                time.sleep(.1)
            assert not status["running"] and "转写待核" in status["error"], status
            assert "骑兽冲锋" in status["error"]
            mother.assert_not_called()
            record = source_corrections.inspect(db, 376873)
            assert record["raw_text"] == original
            assert "无限服全职业升级一键宏" in record["effective_text"], record["patches"]
            assert "00:00" in record["patches"][0]["evidence"]
            evidence = client.get("/api/source-corrections/376873?frames=1").get_json()
            assert any(frame["ts"] == "00:00" and "一键宏" in "".join(frame["lines"])
                       for frame in evidence["frames"])
            assert all(frame["url"].startswith("/media/assets/frames/") for frame in evidence["frames"])
            stale = client.post("/api/source-corrections/376873", json={
                "base_hash": record["base_hash"], "patch_revision": "stale", "patches": record["patches"]})
            assert stale.status_code == 400 and "其他修订" in stale.get_json()["error"]
            _, new_revision = guide_mother.source_snapshot(db, 122)
            assert new_revision != rev
            old_source = source_corrections.inspect(output / "video2text.db", 376873)
            assert old_source["raw_text"] == original and old_source["effective_text"] == original
            print("122 PASS: 原片词可回查，待核动作进入模型前暂停，原库与旧稿完整")

            page = saved_116["pages"][1]
            notes = poster_content.attach_frames({"pages": [page]}, [
                {"file": "/tmp/fixture-fake.jpg", "subject": "游戏内视野与跑尸画面", "i": 1}
            ])
            assert notes and not page.get("photos")
            assert not poster_content.frame_related(page, "原视频中的游戏画面")
            assert poster_content.frame_related(page, "/console ffxDeath 彩色跑尸")
            print("116 PASS: 视野与跑尸页拒绝泛游戏图，接受明确同命令画面说明")

            summary = wa._poster_get_summary(103)
            hard, _soft = wa._guide_plan_risks(summary, saved_103["plan"], saved_103["publish"])
            assert any("200%" in problem or "40%" in problem for problem in hard), hard
            assert any("切目标" in problem and ("xhs" in problem or "连击点" in problem) for problem in hard), hard
            print("103 PASS: 旧成品虽漏写待核清单，原素材台账仍拦住发布文案用到的数值及不掉星说法")


if __name__ == "__main__":
    run(Path(sys.argv[1]).expanduser())

