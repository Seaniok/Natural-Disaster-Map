import os
import threading
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template

from modules import database, sources
from modules.natural_disaster import TYPES


def create_app(db_path: str | None = None, fetch_all=sources.fetch_all) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or os.environ.get("DISASTER_DB", database.DEFAULT_DB_PATH)
    database.init_db(app.config["DB_PATH"])
    refresh_lock = threading.Lock()

    @app.get("/")
    def index():
        return render_template("index.html", types=TYPES)

    @app.get("/api/events")
    def events():
        since = (datetime.now(timezone.utc) - timedelta(days=sources.LOOKBACK_DAYS)).strftime("%Y-%m-%d")
        return jsonify(
            events=database.get_events(app.config["DB_PATH"], since=since),
            updated_at=database.get_updated_at(app.config["DB_PATH"]),
        )

    @app.post("/api/refresh")
    def refresh():
        if not refresh_lock.acquire(blocking=False):
            return jsonify(error="An update is already running."), 409
        try:
            fetched, errors = fetch_all()
            added = database.save_events(fetched, app.config["DB_PATH"])
            print(f"[refresh] fetched {len(fetched)}, new {added}, errors {errors or 'none'}")
            return jsonify(fetched=len(fetched), added=added, errors=errors)
        finally:
            refresh_lock.release()

    return app


if __name__ == "__main__":
    # 5001, not Flask's default 5000: on macOS the AirPlay Receiver already listens on 5000.
    create_app().run(port=int(os.environ.get("PORT", 5001)), debug=os.environ.get("FLASK_DEBUG") == "1")
