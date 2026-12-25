"""值班台的可操作界面（本地 Flask）。

启动：python app.py
换一份库试用：设置环境变量 BORROW_DB 指向副本，别动正式库。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from lab import clock, config, db, drafting, leads, llm, seed as seedmod, services
from lab.errors import BusinessError, DraftError


def create_app(db_path: Path | str | None = None) -> Flask:
    app = Flask(__name__)
    target = Path(db_path or config.DB_PATH)

    with db.session(target) as conn:
        seedmod.ensure_seeded(conn)

    def _session():
        return db.session(target)

    @app.errorhandler(BusinessError)
    def _business_error(exc: BusinessError):
        return jsonify({"ok": False, "error": {"code": exc.code, "message": exc.message}}), 400

    @app.errorhandler(DraftError)
    def _draft_error(exc: DraftError):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": {
                        "code": "DRAFT_FAILED",
                        "message": f"整理失败，未生成可办理草稿：{exc}",
                    },
                }
            ),
            422,
        )

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/state")
    def state():
        with _session() as conn:
            return jsonify(
                {
                    "ok": True,
                    "handover_at": db.get_meta(conn, "handover_at", config.HANDOVER_AT),
                    "business_now": clock.business_now(conn),
                    "seeded_at": db.get_meta(conn, "seeded_at"),
                    "sources": {
                        "assets_sha": db.get_meta(conn, "source_assets_sha"),
                        "records_sha": db.get_meta(conn, "source_records_sha"),
                        "assets_rows": db.get_meta(conn, "source_assets_rows"),
                        "records_rows": db.get_meta(conn, "source_records_rows"),
                    },
                    "stats": services.stats(conn),
                    "model_configured": llm.configured(),
                    "db_path": str(target),
                }
            )

    @app.get("/api/assets")
    def assets():
        with _session() as conn:
            return jsonify({"ok": True, "assets": services.list_assets(conn)})

    @app.get("/api/out")
    def out():
        with _session() as conn:
            return jsonify({"ok": True, "items": services.list_out(conn)})

    @app.get("/api/borrowers")
    def borrowers():
        with _session() as conn:
            return jsonify({"ok": True, "names": services.borrowers(conn)})

    @app.get("/api/history/<asset_id>")
    def history(asset_id: str):
        with _session() as conn:
            return jsonify({"ok": True, "data": services.history(conn, asset_id)})

    @app.get("/api/borrower/<name>")
    def borrower(name: str):
        with _session() as conn:
            return jsonify({"ok": True, "items": services.by_borrower(conn, name)})

    @app.get("/api/leads")
    def search_leads():
        query = request.args.get("q", "")
        with _session() as conn:
            return jsonify(
                {"ok": True, "hits": leads.search(query), "asset": leads.search_asset_detail(conn, query)}
            )

    @app.get("/api/summary")
    def summary():
        with _session() as conn:
            return jsonify({"ok": True, "text": services.summary(conn)})

    @app.post("/api/draft")
    def draft():
        payload = request.get_json(silent=True) or {}
        with _session() as conn:
            item = drafting.build_draft(conn, payload.get("text", ""))
            return jsonify({"ok": True, "check": drafting.check_draft(conn, item)})

    @app.post("/api/lend")
    def lend():
        payload = request.get_json(silent=True) or {}
        with _session() as conn:
            record = services.lend(
                conn,
                asset_id=payload.get("asset_id", ""),
                borrower=payload.get("borrower", ""),
                purpose=payload.get("purpose", ""),
                due_date=payload.get("due_date") or None,
                teacher=payload.get("teacher", ""),
            )
            return jsonify({"ok": True, "record": record, "summary": services.summary(conn)})

    @app.post("/api/receive")
    def receive():
        payload = request.get_json(silent=True) or {}
        with _session() as conn:
            record = services.receive(
                conn,
                asset_id=payload.get("asset_id", ""),
                teacher=payload.get("teacher", ""),
            )
            return jsonify({"ok": True, "record": record, "summary": services.summary(conn)})

    @app.post("/api/clock")
    def set_clock():
        payload = request.get_json(silent=True) or {}
        with _session() as conn:
            value = clock.set_business_now(conn, payload.get("now", ""))
            return jsonify({"ok": True, "business_now": value})

    return app


def main() -> int:
    port = int(os.getenv("PORT", "8000"))
    if "--reset-db" in sys.argv:
        with db.session() as conn:
            result = seedmod.seed(conn, reset=True)
        print(f"已按值班资料重建库：设备 {result['assets']} 件，登记 {result['records']} 笔。")
    application = create_app()
    print(f"值班台已启动：http://127.0.0.1:{port}　（库：{config.DB_PATH}）")
    application.run(host="127.0.0.1", port=port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
