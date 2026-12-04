
import os
import time
import json
import socket
import ssl
import threading
import subprocess
import platform
import sqlite3

from datetime import datetime, timedelta
from urllib.parse import urlparse
from contextlib import contextmanager

import requests
from flask import (
    Flask, request, redirect, url_for, render_template,
    session, flash, jsonify, abort
)
from werkzeug.security import generate_password_hash, check_password_hash


APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(APP_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)

DB_PATH = os.environ.get(
    "DATABASE_PATH",
    os.path.join(DATA_DIR, "monitor.db")
)

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "CHANGE-ME-PyMonitor-secret"
)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax"
)

DEFAULT_USER = os.environ.get("ADMIN_USER", "admin")
DEFAULT_PASSWORD = os.environ.get("ADMIN_PASSWORD", "ChangeMe123!")

CHECK_INTERVAL = max(15, int(os.environ.get("CHECK_INTERVAL", "60")))
TIMEOUT = max(2, int(os.environ.get("REQUEST_TIMEOUT", "10")))
HISTORY_DAYS = max(1, int(os.environ.get("HISTORY_DAYS", "30")))

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


def db():
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30,
        check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db():
    conn = db()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS monitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            type TEXT NOT NULL,
            target TEXT NOT NULL,
            interval INTEGER NOT NULL DEFAULT 60,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_status TEXT DEFAULT 'pending',
            last_latency REAL,
            last_code TEXT,
            last_message TEXT,
            last_check TEXT,
            ssl_days INTEGER
        );

        CREATE TABLE IF NOT EXISTS checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            monitor_id INTEGER NOT NULL,
            checked_at TEXT NOT NULL,
            status TEXT NOT NULL,
            latency REAL,
            code TEXT,
            message TEXT,
            FOREIGN KEY(monitor_id)
                REFERENCES monitors(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_checks_monitor_time
        ON checks(monitor_id, checked_at);
        """)

        row = c.execute(
            "SELECT id FROM users WHERE username=?",
            (DEFAULT_USER,)
        ).fetchone()

        if not row:
            c.execute(
                "INSERT INTO users(username,password_hash) VALUES(?,?)",
                (
                    DEFAULT_USER,
                    generate_password_hash(DEFAULT_PASSWORD)
                )
            )


init_db()


def now():
    return datetime.utcnow().replace(
        microsecond=0
    ).isoformat() + "Z"


# 修复：原来定义了三个参数，但调用时只传入两个参数
def t(zh, en):
    lang = session.get("lang", "zh")
    return en if lang == "en" else zh


def login_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(
                url_for("login", next=request.path)
            )
        return fn(*args, **kwargs)

    return wrapper


def telegram_send(message):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return

    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            data={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": message
            },
            timeout=8
        )
    except requests.RequestException:
        pass


def check_http(target):
    started = time.perf_counter()

    try:
        r = requests.get(
            target,
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={"User-Agent": "PyMonitor/1.0"}
        )

        latency = round(
            (time.perf_counter() - started) * 1000,
            2
        )

        ok = 200 <= r.status_code < 400

        return (
            "up" if ok else "down",
            latency,
            str(r.status_code),
            f"HTTP {r.status_code}",
            None
        )

    except requests.RequestException as e:
        latency = round(
            (time.perf_counter() - started) * 1000,
            2
        )

        return (
            "down",
            latency,
            "",
            str(e)[:240],
            None
        )


def check_tcp(target):
    parsed = urlparse(
        target if "://" in target else "//" + target
    )

    host = parsed.hostname
    port = parsed.port

    if not host or not port:
        raise ValueError("TCP target format must be host:port")

    started = time.perf_counter()

    try:
        with socket.create_connection(
            (host, port),
            timeout=TIMEOUT
        ):
            latency = round(
                (time.perf_counter() - started) * 1000,
                2
            )

        return (
            "up",
            latency,
            "CONNECTED",
            "TCP connection successful",
            None
        )

    except OSError as e:
        latency = round(
            (time.perf_counter() - started) * 1000,
            2
        )

        return (
            "down",
            latency,
            "",
            str(e)[:240],
            None
        )


def check_ping(target):
    host = target.strip()

    if not host:
        raise ValueError("Ping target is empty")

    cmd = [
        "ping",
        "-n" if platform.system().lower() == "windows" else "-c",
        "1",
        "-W",
        str(TIMEOUT),
        host
    ]

    started = time.perf_counter()

    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=TIMEOUT + 2
        )

        latency = round(
            (time.perf_counter() - started) * 1000,
            2
        )

        if p.returncode == 0:
            return (
                "up",
                latency,
                "PING OK",
                "Ping successful",
                None
            )

        return (
            "down",
            latency,
            "",
            (p.stderr or p.stdout or "Ping failed")[-240:],
            None
        )

    except (OSError, subprocess.TimeoutExpired) as e:
        latency = round(
            (time.perf_counter() - started) * 1000,
            2
        )

        return (
            "down",
            latency,
            "",
            str(e)[:240],
            None
        )


def check_ssl(target):
    parsed = urlparse(
        target if "://" in target else "https://" + target
    )

    host = parsed.hostname
    port = parsed.port or 443

    if not host:
        raise ValueError("Invalid SSL hostname")

    started = time.perf_counter()
    context = ssl.create_default_context()

    with socket.create_connection(
        (host, port),
        timeout=TIMEOUT
    ) as sock:

        with context.wrap_socket(
            sock,
            server_hostname=host
        ) as ssock:
            cert = ssock.getpeercert()

    latency = round(
        (time.perf_counter() - started) * 1000,
        2
    )

    expires = datetime.strptime(
        cert["notAfter"],
        "%b %d %H:%M:%S %Y %Z"
    )

    days = (expires - datetime.utcnow()).days

    return (
        "up" if days >= 0 else "down",
        latency,
        f"{days} days",
        f"Certificate expires in {days} days",
        days
    )


def run_check(m):
    try:
        typ = m["type"]

        if typ in ("http", "https"):
            return check_http(m["target"])

        if typ == "tcp":
            return check_tcp(m["target"])

        if typ == "ping":
            return check_ping(m["target"])

        if typ == "ssl":
            return check_ssl(m["target"])

        return (
            "down",
            None,
            "",
            "Unknown monitor type",
            None
        )

    except Exception as e:
        return (
            "down",
            None,
            "",
            str(e)[:240],
            None
        )


def perform_monitor(m):
    status, latency, code, message, ssl_days = run_check(m)
    checked = now()

    with get_db() as c:
        previous = m["last_status"]

        c.execute("""
            UPDATE monitors
            SET last_status=?,
                last_latency=?,
                last_code=?,
                last_message=?,
                last_check=?,
                ssl_days=?
            WHERE id=?
        """, (
            status,
            latency,
            code,
            message,
            checked,
            ssl_days,
            m["id"]
        ))

        c.execute("""
            INSERT INTO checks(
                monitor_id,
                checked_at,
                status,
                latency,
                code,
                message
            )
            VALUES(?,?,?,?,?,?)
        """, (
            m["id"],
            checked,
            status,
            latency,
            code,
            message
        ))

        c.execute(
            "DELETE FROM checks WHERE checked_at < ?",
            (
                (
                    datetime.utcnow() -
                    timedelta(days=HISTORY_DAYS)
                ).isoformat() + "Z",
            )
        )

    if status != previous and previous in ("up", "down"):
        label = "恢复正常" if status == "up" else "发生故障"

        telegram_send(
            f"PyMonitor：{m['name']} {label}\n"
            f"目标：{m['target']}\n"
            f"状态：{status}\n"
            f"详情：{message}"
        )


def monitor_loop():
    while True:
        try:
            with get_db() as c:
                monitors = c.execute(
                    "SELECT * FROM monitors WHERE enabled=1"
                ).fetchall()

            for row in monitors:
                m = dict(row)
                last = m.get("last_check")
                due = True

                if last:
                    try:
                        last_dt = datetime.fromisoformat(
                            last.replace("Z", "")
                        )

                        due = (
                            datetime.utcnow() - last_dt
                        ).total_seconds() >= m["interval"]

                    except ValueError:
                        pass

                if due:
                    perform_monitor(m)

        except Exception as e:
            app.logger.exception(
                "Monitor loop error: %s",
                e
            )

        time.sleep(5)


threading.Thread(
    target=monitor_loop,
    daemon=True,
    name="pymonitor-worker"
).start()


@app.context_processor
def inject_globals():
    return {
        "lang": session.get("lang", "zh"),
        "check_interval": CHECK_INTERVAL,
        "tr": lambda zh, en: (
            en if session.get("lang") == "en" else zh
        )
    }


@app.route("/lang/<language>")
def set_language(language):
    if language in ("zh", "en"):
        session["lang"] = language

    return redirect(
        request.referrer or url_for("dashboard")
    )


@app.route("/")
def index():
    return redirect(
        url_for("dashboard")
        if session.get("user_id")
        else url_for("login")
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get(
            "username",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        )

        with get_db() as c:
            user = c.execute(
                "SELECT * FROM users WHERE username=?",
                (username,)
            ).fetchone()

        if user and check_password_hash(
            user["password_hash"],
            password
        ):
            session["user_id"] = user["id"]
            session["username"] = user["username"]

            return redirect(
                request.args.get("next")
                or url_for("dashboard")
            )

        flash(
            t(
                "用户名或密码错误",
                "Invalid username or password"
            ),
            "error"
        )

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    with get_db() as c:
        rows = c.execute(
            "SELECT * FROM monitors ORDER BY id DESC"
        ).fetchall()

    monitors = [dict(r) for r in rows]

    total = len(monitors)
    up = sum(
        1 for m in monitors
        if m["last_status"] == "up"
    )
    down = sum(
        1 for m in monitors
        if m["last_status"] == "down"
    )
    pending = total - up - down

    return render_template(
        "dashboard.html",
        monitors=monitors,
        total=total,
        up=up,
        down=down,
        pending=pending
    )


@app.route("/monitors")
@login_required
def monitors_page():
    with get_db() as c:
        monitors = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM monitors ORDER BY id DESC"
            )
        ]

    return render_template(
        "monitors.html",
        monitors=monitors
    )


@app.route("/monitors/add", methods=["POST"])
@login_required
def add_monitor():
    name = request.form.get("name", "").strip()
    typ = request.form.get("type", "").strip().lower()
    target = request.form.get("target", "").strip()
    interval = request.form.get("interval", "60")

    if (
        not name
        or not target
        or typ not in ("http", "https", "tcp", "ping", "ssl")
    ):
        flash(
            t(
                "请填写有效的监控信息",
                "Please enter valid monitor details"
            ),
            "error"
        )

        return redirect(url_for("monitors_page"))

    try:
        interval = min(
            3600,
            max(15, int(interval))
        )
    except ValueError:
        interval = 60

    if typ in ("http", "https") and not target.startswith(
        ("http://", "https://")
    ):
        target = (
            "https://" if typ == "https" else "http://"
        ) + target

    with get_db() as c:
        c.execute(
            """
            INSERT INTO monitors(
                name,
                type,
                target,
                interval,
                created_at
            )
            VALUES(?,?,?,?,?)
            """,
            (
                name,
                typ,
                target,
                interval,
                now()
            )
        )

    flash(
        t("监控项目已添加", "Monitor added"),
        "success"
    )

    return redirect(url_for("monitors_page"))


@app.route("/monitors/<int:monitor_id>")
@login_required
def monitor_detail(monitor_id):
    with get_db() as c:
        row = c.execute(
            "SELECT * FROM monitors WHERE id=?",
            (monitor_id,)
        ).fetchone()

        if not row:
            abort(404)

        checks = [
            dict(r)
            for r in c.execute(
                """
                SELECT * FROM checks
                WHERE monitor_id=?
                ORDER BY id DESC
                LIMIT 100
                """,
                (monitor_id,)
            )
        ]

    checks.reverse()

    total = len(checks)

    uptime = (
        round(
            sum(
                1 for x in checks
                if x["status"] == "up"
            ) / total * 100,
            2
        )
        if total else 0
    )

    return render_template(
        "monitor_detail.html",
        monitor=dict(row),
        checks=checks,
        uptime=uptime
    )


@app.route(
    "/monitors/<int:monitor_id>/toggle",
    methods=["POST"]
)
@login_required
def toggle_monitor(monitor_id):
    with get_db() as c:
        c.execute(
            """
            UPDATE monitors
            SET enabled=CASE enabled
                WHEN 1 THEN 0
                ELSE 1
            END
            WHERE id=?
            """,
            (monitor_id,)
        )

    return redirect(
        request.referrer or url_for("monitors_page")
    )


@app.route(
    "/monitors/<int:monitor_id>/delete",
    methods=["POST"]
)
@login_required
def delete_monitor(monitor_id):
    with get_db() as c:
        c.execute(
            "DELETE FROM monitors WHERE id=?",
            (monitor_id,)
        )

    flash(
        t("监控项目已删除", "Monitor deleted"),
        "success"
    )

    return redirect(url_for("monitors_page"))


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        old = request.form.get("old_password", "")
        new = request.form.get("new_password", "")

        if len(new) < 8:
            flash(
                t(
                    "新密码至少需要 8 位",
                    "New password must be at least 8 characters"
                ),
                "error"
            )

        else:
            with get_db() as c:
                user = c.execute(
                    "SELECT * FROM users WHERE id=?",
                    (session["user_id"],)
                ).fetchone()

                if user and check_password_hash(
                    user["password_hash"],
                    old
                ):
                    c.execute(
                        """
                        UPDATE users
                        SET password_hash=?
                        WHERE id=?
                        """,
                        (
                            generate_password_hash(new),
                            session["user_id"]
                        )
                    )

                    flash(
                        t(
                            "密码修改成功",
                            "Password updated"
                        ),
                        "success"
                    )

                else:
                    flash(
                        t(
                            "当前密码不正确",
                            "Current password is incorrect"
                        ),
                        "error"
                    )

    return render_template("settings.html")


@app.route("/status")
def public_status():
    with get_db() as c:
        monitors = [
            dict(r)
            for r in c.execute(
                """
                SELECT
                    id,
                    name,
                    type,
                    last_status,
                    last_latency,
                    last_check,
                    last_message
                FROM monitors
                WHERE enabled=1
                ORDER BY id
                """
            )
        ]

    return render_template(
        "status.html",
        monitors=monitors
    )


@app.route("/api/summary")
@login_required
def api_summary():
    with get_db() as c:
        rows = c.execute(
            """
            SELECT last_status, COUNT(*) n
            FROM monitors
            GROUP BY last_status
            """
        ).fetchall()

    return jsonify({
        r["last_status"]: r["n"]
        for r in rows
    })


@app.route("/health")
def health():
    return jsonify({
        "ok": True,
        "service": "PyMonitor",
        "time": now()
    })


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "25199")),
        threaded=True
    )
