from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, render_template, request, session, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from waitress import serve

APP_NAME = "Hasapla"
PORT = int(os.environ.get("HASAPLA_PORT", "8765"))
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
BASE_DIR = Path(os.environ.get(
    "HASAPLA_DATA_DIR",
    str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Hasapla" / "data")
))
BASE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR = Path(os.environ.get(
    "HASAPLA_BACKUP_DIR",
    str(Path(os.environ.get("PROGRAMDATA", os.environ.get("LOCALAPPDATA", Path.home()))) / "Hasapla" / "Backups")
))
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
if BACKUP_DIR.resolve() == BASE_DIR.resolve() or BASE_DIR.resolve() in BACKUP_DIR.resolve().parents:
    raise RuntimeError("Hasapla backups must be stored outside the live data folder.")
DB_PATH = BASE_DIR / "hasapla.sqlite3"
CONFIG_PATH = BASE_DIR / "config.json"

def load_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    config = {
        "secret_key": secrets.token_urlsafe(48),
        "desktop_device_token": secrets.token_urlsafe(48),
        "created_at": datetime.now().isoformat(timespec="seconds")
    }
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass
    return config

CONFIG = load_config()
app = Flask(
    __name__,
    template_folder=str(RESOURCE_DIR / "templates"),
    static_folder=str(RESOURCE_DIR / "static")
)
app.secret_key = CONFIG["secret_key"]
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=False,  # LAN mode is HTTP; use only on a trusted private network.
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024
)
db_lock = threading.RLock()

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 username TEXT NOT NULL UNIQUE COLLATE NOCASE,
 password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('admin','cashier')),
 active INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 code TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL,
 category TEXT NOT NULL DEFAULT 'General',
 price_cents INTEGER NOT NULL DEFAULT 0 CHECK(price_cents >= 0),
 unit_type TEXT NOT NULL DEFAULT 'each' CHECK(unit_type IN ('each','kg')),
 active INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_batches (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 product_id INTEGER NOT NULL REFERENCES products(id),
 quantity INTEGER NOT NULL CHECK(quantity >= 0),
 expiry_date TEXT,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batches_product ON stock_batches(product_id);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON stock_batches(expiry_date);
CREATE TABLE IF NOT EXISTS sales (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 receipt_no TEXT NOT NULL UNIQUE,
 subtotal_cents INTEGER NOT NULL,
 total_cents INTEGER NOT NULL,
 payment_method TEXT NOT NULL CHECK(payment_method IN ('cash','card')),
 amount_tendered_cents INTEGER NOT NULL DEFAULT 0,
 change_cents INTEGER NOT NULL DEFAULT 0,
 cashier TEXT NOT NULL,
 created_at TEXT NOT NULL,
 source TEXT NOT NULL DEFAULT 'pos' CHECK(source IN ('pos','manual')),
 note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sale_items (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 sale_id INTEGER NOT NULL REFERENCES sales(id),
 product_id INTEGER REFERENCES products(id),
 code TEXT NOT NULL,
 product_name TEXT NOT NULL,
 unit_price_cents INTEGER NOT NULL,
 quantity INTEGER NOT NULL,
 line_total_cents INTEGER NOT NULL,
 weight_grams INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS weighed_labels (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 label_code TEXT NOT NULL UNIQUE,
 product_id INTEGER NOT NULL REFERENCES products(id),
 weight_grams INTEGER NOT NULL CHECK(weight_grams > 0),
 unit_price_cents INTEGER NOT NULL,
 total_cents INTEGER NOT NULL,
 created_at TEXT NOT NULL,
 used_at TEXT,
 sale_id INTEGER REFERENCES sales(id)
);
CREATE INDEX IF NOT EXISTS idx_weighed_labels_code ON weighed_labels(label_code);
CREATE TABLE IF NOT EXISTS sale_returns (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 return_no TEXT NOT NULL UNIQUE,
 sale_id INTEGER NOT NULL REFERENCES sales(id),
 refund_cents INTEGER NOT NULL,
 payment_method TEXT NOT NULL CHECK(payment_method IN ('cash','card')),
 reason TEXT NOT NULL DEFAULT '',
 restocked INTEGER NOT NULL DEFAULT 0,
 actor TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sale_return_items (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 return_id INTEGER NOT NULL REFERENCES sale_returns(id),
 sale_item_id INTEGER NOT NULL REFERENCES sale_items(id),
 quantity INTEGER NOT NULL CHECK(quantity > 0),
 refund_cents INTEGER NOT NULL,
 weight_grams INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_returns_sale ON sale_returns(sale_id);
CREATE TABLE IF NOT EXISTS stock_movements (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 product_id INTEGER REFERENCES products(id),
 product_name TEXT NOT NULL,
 code TEXT NOT NULL,
 quantity_change INTEGER NOT NULL,
 reason TEXT NOT NULL,
 expiry_date TEXT,
 actor TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 actor TEXT NOT NULL,
 action TEXT NOT NULL,
 details TEXT NOT NULL,
 created_at TEXT NOT NULL
);
"""

@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 20000")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

with connect() as con:
    con.executescript(SCHEMA)
    # Upgrade existing local databases without discarding sales or inventory.
    sale_columns = {row["name"] for row in con.execute("PRAGMA table_info(sales)").fetchall()}
    if "source" not in sale_columns:
        con.execute("ALTER TABLE sales ADD COLUMN source TEXT NOT NULL DEFAULT 'pos'")
    if "note" not in sale_columns:
        con.execute("ALTER TABLE sales ADD COLUMN note TEXT NOT NULL DEFAULT ''")
    product_columns = {row["name"] for row in con.execute("PRAGMA table_info(products)").fetchall()}
    if "unit_type" not in product_columns:
        con.execute("ALTER TABLE products ADD COLUMN unit_type TEXT NOT NULL DEFAULT 'each'")
    item_columns = {row["name"] for row in con.execute("PRAGMA table_info(sale_items)").fetchall()}
    if "weight_grams" not in item_columns:
        con.execute("ALTER TABLE sale_items ADD COLUMN weight_grams INTEGER NOT NULL DEFAULT 0")
    con.execute("PRAGMA journal_mode = WAL")

BACKUP_INTERVAL = timedelta(days=7)
BACKUP_RETENTION = timedelta(days=30)
BACKUP_PREFIX = "hasapla-weekly-"

def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def verify_backup_folder(folder):
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        database = folder / "hasapla.sqlite3"
        config = folder / "config.json"
        if not database.is_file() or not config.is_file():
            return False
        if sha256_file(database) != manifest["database_sha256"]:
            return False
        con = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                return False
            counts = {
                row[0]: con.execute(f'SELECT COUNT(*) FROM "{row[0]}"').fetchone()[0]
                for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
        finally:
            con.close()
        return counts == manifest["table_rows"]
    except (OSError, ValueError, KeyError, sqlite3.Error, TypeError):
        return False

def create_verified_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    final_dir = BACKUP_DIR / f"{BACKUP_PREFIX}{stamp}"
    temp_dir = BACKUP_DIR / (".creating-" + stamp)
    temp_dir.mkdir(parents=False, exist_ok=False)
    try:
        with db_lock:
            source = sqlite3.connect(DB_PATH, timeout=30)
            target = sqlite3.connect(temp_dir / "hasapla.sqlite3")
            try:
                source.backup(target, pages=256, sleep=0.05)
                integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise RuntimeError("SQLite integrity check failed; backup was not accepted.")
                table_rows = {
                    row[0]: source.execute(f'SELECT COUNT(*) FROM "{row[0]}"').fetchone()[0]
                    for row in source.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                }
                copied_rows = {
                    row[0]: target.execute(f'SELECT COUNT(*) FROM "{row[0]}"').fetchone()[0]
                    for row in target.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                }
                if copied_rows != table_rows:
                    raise RuntimeError("Backup verification failed: table row counts do not match.")
            finally:
                target.close()
                source.close()
            shutil.copy2(CONFIG_PATH, temp_dir / "config.json")
        previous_manifest = None
        previous_folders = sorted(
            (p for p in BACKUP_DIR.glob(BACKUP_PREFIX + "*") if p.is_dir()),
            key=lambda p: p.name,
            reverse=True
        )
        for previous_folder in previous_folders:
            if verify_backup_folder(previous_folder):
                previous_manifest = json.loads(
                    (previous_folder / "manifest.json").read_text(encoding="utf-8")
                )
                break
        monotonic_tables = (
            "sales", "sale_items", "stock_movements", "audit_log",
            "sale_returns", "sale_return_items", "users", "products"
        )
        regressions = {}
        if previous_manifest:
            for table in monotonic_tables:
                previous_count = previous_manifest.get("table_rows", {}).get(table, 0)
                current_count = table_rows.get(table, 0)
                if current_count < previous_count:
                    regressions[table] = {
                        "previous": previous_count,
                        "current": current_count
                    }
        retention_safe = (
            (previous_manifest is None or previous_manifest.get("retention_safe", True))
            and not regressions
        )
        manifest = {
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "database_sha256": sha256_file(temp_dir / "hasapla.sqlite3"),
            "table_rows": table_rows,
            "integrity_check": "ok",
            "retention_safe": retention_safe,
            "row_count_regressions": regressions,
            "includes": ["hasapla.sqlite3", "config.json"]
        }
        (temp_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        if not verify_backup_folder(temp_dir):
            raise RuntimeError("Backup verification failed after writing its manifest.")
        temp_dir.replace(final_dir)
        prune_verified_backups()
        return final_dir
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

def prune_verified_backups():
    folders = sorted(
        (p for p in BACKUP_DIR.glob(BACKUP_PREFIX + "*") if p.is_dir()),
        key=lambda p: p.name,
        reverse=True
    )
    verified = [p for p in folders if verify_backup_folder(p)]
    # A drop in monotonic business-table row counts may indicate data loss.
    # In that case stop automatic deletion until the store owner investigates.
    if verified:
        try:
            newest_manifest = json.loads(
                (verified[0] / "manifest.json").read_text(encoding="utf-8")
            )
            if not newest_manifest.get("retention_safe", True):
                print("Hasapla backup cleanup paused: possible data loss detected.", flush=True)
                return
        except (OSError, ValueError):
            return
    # Never prune unverified copies and always retain at least the two newest
    # verified backups. Cleanup runs only after a new verified backup exists.
    if len(verified) < 2:
        return
    cutoff = datetime.now().timestamp() - BACKUP_RETENTION.total_seconds()
    keep = set(verified[:2])
    for folder in verified:
        if folder in keep:
            continue
        try:
            if folder.stat().st_mtime < cutoff:
                shutil.rmtree(folder)
        except OSError:
            continue

def latest_verified_backup_time():
    folders = sorted(
        (p for p in BACKUP_DIR.glob(BACKUP_PREFIX + "*") if p.is_dir()),
        key=lambda p: p.name,
        reverse=True
    )
    for folder in folders:
        if verify_backup_folder(folder):
            try:
                return datetime.fromtimestamp(folder.stat().st_mtime).astimezone()
            except OSError:
                return None
    return None

def backup_scheduler():
    while True:
        try:
            last_backup = latest_verified_backup_time()
            if last_backup is None or datetime.now().astimezone() - last_backup >= BACKUP_INTERVAL:
                create_verified_backup()
        except Exception as exc:
            print(f"Hasapla automatic backup failed: {exc}", flush=True)
        time.sleep(6 * 60 * 60)

def start_backup_scheduler():
    threading.Thread(target=backup_scheduler, name="HasaplaBackup", daemon=True).start()

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def audit(con, actor, action, details):
    con.execute(
        "INSERT INTO audit_log(actor,action,details,created_at) VALUES(?,?,?,?)",
        (actor, action, json.dumps(details, ensure_ascii=False), now())
    )

def current_role():
    return session.get("role")

def require_roles(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not session.get("role"):
                return jsonify(error="Authentication required"), 401
            if roles and current_role() not in roles:
                return jsonify(error="Permission denied"), 403
            return fn(*args, **kwargs)
        return wrapped
    return decorator

def is_local_request():
    return request.remote_addr in ("127.0.0.1", "::1")

def require_desktop_admin():
    return (
        current_role() == "admin"
        and is_local_request()
        and secrets.compare_digest(
            request.cookies.get("hasapla_desktop_device", ""),
            CONFIG["desktop_device_token"]
        )
    )

def csrf_ok():
    return secrets.compare_digest(
        request.headers.get("X-CSRF-Token", ""),
        session.get("csrf_token", "not-set")
    )

@app.before_request
def protect_mutations():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.endpoint in ("setup", "login", "open_kassa"):
            return None
        if session.get("role") and not csrf_ok():
            return jsonify(error="Security token expired. Reload the page and try again."), 403

@app.after_request
def harden_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )
    return response

def product_row(con, row):
    qty = con.execute(
        "SELECT COALESCE(SUM(quantity),0) AS q FROM stock_batches WHERE product_id=?",
        (row["id"],)
    ).fetchone()["q"]
    sellable = con.execute(
        "SELECT COALESCE(SUM(quantity),0) AS q FROM stock_batches WHERE product_id=? AND (expiry_date IS NULL OR expiry_date>=?)",
        (row["id"], date.today().isoformat())
    ).fetchone()["q"]
    expiry = con.execute(
        "SELECT MIN(expiry_date) AS d FROM stock_batches WHERE product_id=? AND quantity>0 AND expiry_date IS NOT NULL",
        (row["id"],)
    ).fetchone()["d"]
    unit_type = row["unit_type"] if "unit_type" in row.keys() else "each"
    divisor = 1000 if unit_type == "kg" else 1
    return {"id":row["id"],"code":row["code"],"name":row["name"],
        "category":row["category"],"price_cents":row["price_cents"],"unit_type":unit_type,
        "quantity":qty/divisor,"sellable_quantity":sellable/divisor,
        "next_expiry":expiry,"active":bool(row["active"])} 

def actor_name():
    return session.get("username") or ("Kassa" if current_role() == "cashier" else "System")

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/bootstrap")
def bootstrap():
    with connect() as con:
        setup_needed = con.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin'").fetchone()["n"] == 0
    return jsonify(
        setup_required=setup_needed,
        authenticated=bool(session.get("role")),
        role=current_role(),
        username=session.get("username"),
        csrf=session.get("csrf_token", "")
    )

@app.post("/api/setup")
def setup():
    if not is_local_request():
        return jsonify(error="Initial setup must be completed on the market PC."), 403
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if len(username) < 3 or len(username) > 40:
        return jsonify(error="Username must contain 3–40 characters."), 400
    if len(password) < 12:
        return jsonify(error="Use an admin password with at least 12 characters."), 400
    with db_lock, connect() as con:
        exists = con.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone()
        if exists:
            return jsonify(error="Admin account is already configured."), 409
        cur = con.execute(
            "INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)",
            (username, generate_password_hash(password), "admin", now())
        )
        admin_id = cur.lastrowid
        audit(con, username, "initial_setup", {"username": username})
    session.clear()
    session.permanent = True
    session["username"] = username
    session["role"] = "admin"
    session["user_id"] = admin_id
    session["csrf_token"] = secrets.token_urlsafe(32)
    response = jsonify(ok=True, csrf=session["csrf_token"])
    response.set_cookie(
        "hasapla_desktop_device", CONFIG["desktop_device_token"],
        httponly=True, samesite="Strict", secure=False, max_age=31536000,
        path="/"
    )
    return response

@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    with connect() as con:
        user = con.execute(
            "SELECT * FROM users WHERE username=? COLLATE NOCASE AND active=1",
            (username,)
        ).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify(error="Incorrect username or password."), 401
    session.clear()
    session.permanent = True
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    response = jsonify(ok=True, role=user["role"], username=user["username"], csrf=session["csrf_token"])
    if is_local_request():
        response.set_cookie(
            "hasapla_desktop_device", CONFIG["desktop_device_token"],
            httponly=True, samesite="Strict", secure=False, max_age=31536000,
            path="/"
        )
    return response

@app.post("/api/kassa/open")
def open_kassa():
    session.clear()
    session.permanent = True
    session["role"] = "cashier"
    session["username"] = "Kassa"
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(ok=True, role="cashier", csrf=session["csrf_token"])

@app.post("/api/logout")
def logout():
    session.clear()
    response = jsonify(ok=True)
    response.delete_cookie("hasapla_desktop_device", path="/")
    return response

@app.get("/api/products")
@require_roles("admin", "cashier")
def products():
    q = str(request.args.get("q", "")).strip()
    with connect() as con:
        rows = con.execute(
            """SELECT * FROM products WHERE active=1 AND
            (name LIKE ? OR code LIKE ? OR category LIKE ?)
            ORDER BY name COLLATE NOCASE LIMIT 500""",
            (f"%{q}%", f"%{q}%", f"%{q}%")
        ).fetchall()
        return jsonify(products=[product_row(con, r) for r in rows])

@app.post("/api/products")
@require_roles("admin")
def add_product():
    if not require_desktop_admin():
        return jsonify(error="New products can only be created from the Admin screen on the market PC."), 403
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip()
    name = str(data.get("name", "")).strip()
    category = str(data.get("category", "General")).strip() or "General"
    unit_type = str(data.get("unit_type", "each"))
    try:
        price = int(data.get("price_cents", 0))
        quantity_value = float(data.get("quantity", 0))
        quantity = int(round(quantity_value * (1000 if unit_type == "kg" else 1)))
    except (TypeError, ValueError):
        return jsonify(error="Price and quantity must be valid numbers."), 400
    expiry = str(data.get("expiry_date", "")).strip() or None
    if not code or len(code) > 100 or not name or len(name) > 160:
        return jsonify(error="A valid barcode/QR code and product name are required."), 400
    if unit_type not in ("each","kg") or price < 0 or quantity < 0 or quantity > 100000000:
        return jsonify(error="Price, unit or quantity is outside the allowed range."), 400
    if expiry and not valid_date(expiry):
        return jsonify(error="Expiration date must be a valid YYYY-MM-DD date."), 400
    with db_lock, connect() as con:
        try:
            cur = con.execute(
                "INSERT INTO products(code,name,category,price_cents,unit_type,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (code,name,category,price,unit_type,now(),now())
            )
        except sqlite3.IntegrityError:
            return jsonify(error="This code is already assigned to another product."), 409
        pid = cur.lastrowid
        if quantity:
            con.execute(
                "INSERT INTO stock_batches(product_id,quantity,expiry_date,created_at) VALUES(?,?,?,?)",
                (pid, quantity, expiry, now())
            )
            con.execute(
                """INSERT INTO stock_movements(product_id,product_name,code,quantity_change,reason,expiry_date,actor,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (pid, name, code, quantity, "Initial stock", expiry, actor_name(), now())
            )
        audit(con, actor_name(), "product_created", {"id": pid, "code": code, "name": name})
        row = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        return jsonify(product=product_row(con, row)), 201

@app.patch("/api/products/<int:pid>")
@require_roles("admin")
def update_product(pid):
    data = request.get_json(silent=True) or {}
    with db_lock, connect() as con:
        p = con.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        if not p:
            return jsonify(error="Product not found."), 404
        code = str(data.get("code", p["code"])).strip()
        name = str(data.get("name", p["name"])).strip()
        category = str(data.get("category", p["category"])).strip()
        try:
            price = int(data.get("price_cents", p["price_cents"]))
        except (TypeError, ValueError):
            return jsonify(error="Invalid price."), 400
        unit_type = str(data.get("unit_type", p["unit_type"]))
        if unit_type not in ("each","kg"): return jsonify(error="Unit must be each or kg."),400
        if unit_type != p["unit_type"]:
            stock_now=con.execute("SELECT COALESCE(SUM(quantity),0) q FROM stock_batches WHERE product_id=?",(pid,)).fetchone()["q"]
            if stock_now: return jsonify(error="Adjust stock to zero before changing the unit."),409
        if not code or not name or price < 0:
            return jsonify(error="Code, name and a non-negative price are required."), 400
        try:
            con.execute(
                "UPDATE products SET code=?,name=?,category=?,price_cents=?,unit_type=?,updated_at=? WHERE id=?",
                (code,name,category or "General",price,unit_type,now(),pid)
            )
        except sqlite3.IntegrityError:
            return jsonify(error="This code is already assigned to another product."), 409
        audit(con, actor_name(), "product_updated", {"id": pid, "code": code})
        return jsonify(product=product_row(con, con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()))

@app.delete("/api/products/<int:pid>")
@require_roles("admin")
def archive_product(pid):
    with db_lock, connect() as con:
        p = con.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        if not p:
            return jsonify(error="Product not found."), 404
        qty = con.execute("SELECT COALESCE(SUM(quantity),0) q FROM stock_batches WHERE product_id=?", (pid,)).fetchone()["q"]
        if qty:
            return jsonify(error="This product still has stock. Adjust its stock to zero before archiving."), 409
        con.execute("UPDATE products SET active=0,updated_at=? WHERE id=?", (now(), pid))
        audit(con, actor_name(), "product_archived", {"id": pid, "name": p["name"]})
    return jsonify(ok=True)

def valid_date(value):
    try:
        date.fromisoformat(value)
        return len(value) == 10
    except ValueError:
        return False

@app.post("/api/stock/adjust")
@require_roles("admin")
def adjust_stock():
    data=request.get_json(silent=True) or {}; pid=data.get("product_id")
    expiry=str(data.get("expiry_date","")).strip() or None
    reason=str(data.get("reason","Stock adjustment")).strip()[:200]
    if expiry and not valid_date(expiry): return jsonify(error="Invalid expiration date."),400
    with db_lock,connect() as con:
        p=con.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
        if not p: return jsonify(error="Product not found."),404
        try:
            raw=float(data.get("quantity_change"))
            delta=int(round(raw*(1000 if p["unit_type"]=="kg" else 1)))
        except (TypeError,ValueError): return jsonify(error="Quantity change must be numeric."),400
        if not delta or abs(delta)>100000000: return jsonify(error="Enter a non-zero quantity change."),400
        current=con.execute("SELECT COALESCE(SUM(quantity),0) q FROM stock_batches WHERE product_id=?",(pid,)).fetchone()["q"]
        if current+delta<0:
            shown=current/1000 if p["unit_type"]=="kg" else current
            return jsonify(error=f"Only {shown:g} units are currently in stock."),409
        if delta>0:
            con.execute("INSERT INTO stock_batches(product_id,quantity,expiry_date,created_at) VALUES(?,?,?,?)",(pid,delta,expiry,now()))
        else:
            remaining=-delta
            batches=con.execute("""SELECT id,quantity FROM stock_batches WHERE product_id=? AND quantity>0
                ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END,expiry_date,id""",(pid,)).fetchall()
            for batch in batches:
                take=min(remaining,batch["quantity"])
                con.execute("UPDATE stock_batches SET quantity=quantity-? WHERE id=?",(take,batch["id"]))
                remaining-=take
                if remaining==0: break
        con.execute("""INSERT INTO stock_movements(product_id,product_name,code,quantity_change,reason,expiry_date,actor,created_at)
            VALUES(?,?,?,?,?,?,?,?)""",(pid,p["name"],p["code"],delta,reason,expiry,actor_name(),now()))
        audit(con,actor_name(),"stock_adjusted",{"product_id":pid,"delta":delta,"reason":reason})
        return jsonify(quantity=(current+delta)/(1000 if p["unit_type"]=="kg" else 1))


@app.get("/api/stock/alerts")
@require_roles("admin", "cashier")
def stock_alerts():
    today = date.today()
    soon = (today + timedelta(days=7)).isoformat()
    with connect() as con:
        out = con.execute(
            """SELECT p.id,p.code,p.name FROM products p
            WHERE p.active=1 AND
            (SELECT COALESCE(SUM(b.quantity),0) FROM stock_batches b
             WHERE b.product_id=p.id AND (b.expiry_date IS NULL OR b.expiry_date>=?))=0
            ORDER BY p.name""",
            (date.today().isoformat(),)
        ).fetchall()
        exp = con.execute(
            """SELECT b.id batch_id,p.id product_id,p.name,p.code,b.quantity,b.expiry_date
            FROM stock_batches b JOIN products p ON p.id=b.product_id
            WHERE b.quantity>0 AND b.expiry_date IS NOT NULL AND b.expiry_date<=?
            ORDER BY b.expiry_date,p.name""",
            (soon,)
        ).fetchall()
        return jsonify(
            out_of_stock=[dict(r) for r in out],
            expiring=[dict(r, expired=r["expiry_date"] < today.isoformat()) for r in exp]
        )


@app.post("/api/weighed-labels")
@require_roles("admin","cashier")
def create_weighed_label():
    data=request.get_json(silent=True) or {}
    try: pid=int(data.get("product_id")); grams=int(data.get("weight_grams"))
    except (TypeError,ValueError): return jsonify(error="Choose a weighed product and enter weight in grams."),400
    if grams<1 or grams>100000: return jsonify(error="Weight must be between 1 g and 100 kg."),400
    with db_lock,connect() as con:
        con.execute("BEGIN IMMEDIATE")
        p=con.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
        if not p or p["unit_type"]!="kg": return jsonify(error="Select an active product sold by kilogram."),404
        available=con.execute("""SELECT COALESCE(SUM(quantity),0) q FROM stock_batches
            WHERE product_id=? AND (expiry_date IS NULL OR expiry_date>=?)""",(pid,date.today().isoformat())).fetchone()["q"]
        if available<grams: return jsonify(error="Not enough stock for this weight."),409
        total=(p["price_cents"]*grams+500)//1000; code="W"+secrets.token_hex(10).upper()
        con.execute("""INSERT INTO weighed_labels(label_code,product_id,weight_grams,unit_price_cents,total_cents,created_at)
            VALUES(?,?,?,?,?,?)""",(code,pid,grams,p["price_cents"],total,now()))
        audit(con,actor_name(),"weighed_label_created",{"label_code":code,"product_id":pid,"weight_grams":grams,"total_cents":total})
    return jsonify(label_code=code,product_name=p["name"],product_code=p["code"],weight_grams=grams,
        unit_price_cents=p["price_cents"],total_cents=total,created_at=now()),201

@app.get("/api/weighed-labels/<label_code>")
@require_roles("admin","cashier")
def get_weighed_label(label_code):
    with connect() as con:
        row=con.execute("""SELECT l.*,p.name product_name,p.code product_code,p.active
            FROM weighed_labels l JOIN products p ON p.id=l.product_id WHERE l.label_code=?""",(label_code,)).fetchone()
        if not row or not row["active"]: return jsonify(error="Weighed label not found."),404
        if row["used_at"]: return jsonify(error="This weighed label has already been used."),409
        return jsonify(label_code=row["label_code"],product_id=row["product_id"],product_name=row["product_name"],
            product_code=row["product_code"],weight_grams=row["weight_grams"],unit_price_cents=row["unit_price_cents"],
            total_cents=row["total_cents"])

@app.post("/api/sales")
@require_roles("admin","cashier")
def create_sale():
    data=request.get_json(silent=True) or {}; items=data.get("items"); method=data.get("payment_method","cash")
    if not isinstance(items,list) or not items or len(items)>100: return jsonify(error="The cart is empty or too large."),400
    if method not in ("cash","card"): return jsonify(error="Unsupported payment method."),400
    try: tendered=int(data.get("amount_tendered_cents",0))
    except (TypeError,ValueError): return jsonify(error="Invalid payment amount."),400
    with db_lock,connect() as con:
        con.execute("BEGIN IMMEDIATE"); prepared=[]; subtotal=0; seen=set(); reserved={}
        for item in items:
            code=str(item.get("label_code","")).strip()
            if code:
                if code in seen: return jsonify(error="A weighed label cannot be scanned twice."),400
                seen.add(code)
                label=con.execute("""SELECT l.*,p.name,p.code,p.active,p.unit_type FROM weighed_labels l
                    JOIN products p ON p.id=l.product_id WHERE l.label_code=?""",(code,)).fetchone()
                if not label or not label["active"] or label["unit_type"]!="kg": return jsonify(error="Weighed label is invalid."),409
                if label["used_at"]: return jsonify(error="This weighed label has already been used."),409
                avail=con.execute("""SELECT COALESCE(SUM(quantity),0) q FROM stock_batches
                    WHERE product_id=? AND (expiry_date IS NULL OR expiry_date>=?)""",(label["product_id"],date.today().isoformat())).fetchone()["q"]
                needed=reserved.get(label["product_id"],0)+label["weight_grams"]
                if avail<needed: return jsonify(error=f"Not enough stock for {label['name']}."),409
                reserved[label["product_id"]]=needed; subtotal+=label["total_cents"]
                prepared.append({"product_id":label["product_id"],"code":label["code"],"name":label["name"],
                    "unit_price_cents":label["unit_price_cents"],"quantity":1,"weight_grams":label["weight_grams"],
                    "line_total_cents":label["total_cents"],"label_code":code})
            else:
                try: pid,qty=int(item["product_id"]),int(item["quantity"])
                except (KeyError,TypeError,ValueError): return jsonify(error="Invalid cart item."),400
                if qty<1 or qty>10000: return jsonify(error="Invalid item quantity."),400
                p=con.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
                if not p or p["unit_type"]!="each": return jsonify(error="Item unavailable or needs a weighed label."),409
                avail=con.execute("""SELECT COALESCE(SUM(quantity),0) q FROM stock_batches
                    WHERE product_id=? AND (expiry_date IS NULL OR expiry_date>=?)""",(pid,date.today().isoformat())).fetchone()["q"]
                needed=reserved.get(pid,0)+qty
                if avail<needed: return jsonify(error=f"Not enough stock for {p['name']}. Available: {avail}."),409
                reserved[pid]=needed; line=p["price_cents"]*qty; subtotal+=line
                prepared.append({"product_id":pid,"code":p["code"],"name":p["name"],"unit_price_cents":p["price_cents"],
                    "quantity":qty,"weight_grams":0,"line_total_cents":line,"label_code":""})
        if method=="cash" and tendered<subtotal: return jsonify(error="Cash received is less than the total."),400
        if method=="card": tendered=subtotal
        change=tendered-subtotal if method=="cash" else 0
        receipt="H"+datetime.now().strftime("%Y%m%d%H%M%S")+secrets.token_hex(2).upper()
        cur=con.execute("""INSERT INTO sales(receipt_no,subtotal_cents,total_cents,payment_method,amount_tendered_cents,
            change_cents,cashier,created_at) VALUES(?,?,?,?,?,?,?,?)""",
            (receipt,subtotal,subtotal,method,tendered,change,actor_name(),now()))
        sale_id=cur.lastrowid
        for item in prepared:
            con.execute("""INSERT INTO sale_items(sale_id,product_id,code,product_name,unit_price_cents,quantity,
                line_total_cents,weight_grams) VALUES(?,?,?,?,?,?,?,?)""",
                (sale_id,item["product_id"],item["code"],item["name"],item["unit_price_cents"],item["quantity"],
                 item["line_total_cents"],item["weight_grams"]))
            remaining=item["weight_grams"] or item["quantity"]
            batches=con.execute("""SELECT id,quantity FROM stock_batches WHERE product_id=? AND quantity>0
                AND (expiry_date IS NULL OR expiry_date>=?) ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END,expiry_date,id""",
                (item["product_id"],date.today().isoformat())).fetchall()
            for batch in batches:
                take=min(remaining,batch["quantity"]); con.execute("UPDATE stock_batches SET quantity=quantity-? WHERE id=?",(take,batch["id"]))
                remaining-=take
                if remaining==0: break
            con.execute("""INSERT INTO stock_movements(product_id,product_name,code,quantity_change,reason,expiry_date,actor,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",(item["product_id"],item["name"],item["code"],
                -(item["weight_grams"] or item["quantity"]),"Sale "+receipt,None,actor_name(),now()))
            if item["label_code"]:
                con.execute("UPDATE weighed_labels SET used_at=?,sale_id=? WHERE label_code=? AND used_at IS NULL",
                    (now(),sale_id,item["label_code"]))
        audit(con,actor_name(),"sale_completed",{"receipt":receipt,"total_cents":subtotal})
    return jsonify(receipt_no=receipt,subtotal_cents=subtotal,total_cents=subtotal,
        amount_tendered_cents=tendered,change_cents=change,created_at=now(),
        items=[{"name":i["name"],"quantity":i["quantity"],"weight_grams":i["weight_grams"],
            "total_cents":i["line_total_cents"]} for i in prepared]),201


@app.get("/api/sales")
@require_roles("admin")
def sales_history():
    with connect() as con:
        rows = con.execute("SELECT * FROM sales ORDER BY created_at DESC, id DESC LIMIT 300").fetchall()
        return jsonify(sales=[dict(r) for r in rows])

@app.get("/api/sales/<int:sale_id>")
@require_roles("admin")
def sale_detail(sale_id):
    with connect() as con:
        sale=con.execute("SELECT * FROM sales WHERE id=?",(sale_id,)).fetchone()
        if not sale: return jsonify(error="Sale not found."),404
        items=con.execute("""SELECT si.*,
            COALESCE((SELECT SUM(ri.quantity) FROM sale_return_items ri WHERE ri.sale_item_id=si.id),0) returned_quantity
            FROM sale_items si WHERE si.sale_id=?""",(sale_id,)).fetchall()
        return jsonify(sale=dict(sale),items=[dict(i) for i in items])

@app.post("/api/sales/<int:sale_id>/returns")
@require_roles("admin")
def create_sale_return(sale_id):
    if not require_desktop_admin(): return jsonify(error="Returns can only be processed from Admin on the market PC."),403
    data=request.get_json(silent=True) or {}; items=data.get("items")
    reason=str(data.get("reason","Customer return")).strip()[:250]; restock=bool(data.get("restock",False))
    if not isinstance(items,list) or not items or len(items)>100: return jsonify(error="Select at least one item to return."),400
    with db_lock,connect() as con:
        con.execute("BEGIN IMMEDIATE")
        sale=con.execute("SELECT * FROM sales WHERE id=?",(sale_id,)).fetchone()
        if not sale: return jsonify(error="Sale not found."),404
        prepared=[]; refund=0; seen=set()
        for entry in items:
            try: item_id=int(entry["sale_item_id"]); qty=int(entry["quantity"])
            except (KeyError,TypeError,ValueError): return jsonify(error="Invalid return item."),400
            if qty<1 or item_id in seen: return jsonify(error="Return quantities must be positive and listed once."),400
            seen.add(item_id)
            sold=con.execute("SELECT * FROM sale_items WHERE id=? AND sale_id=?",(item_id,sale_id)).fetchone()
            if not sold: return jsonify(error="A selected item does not belong to this sale."),409
            returned=con.execute("SELECT COALESCE(SUM(quantity),0) q FROM sale_return_items WHERE sale_item_id=?",(item_id,)).fetchone()["q"]
            if returned+qty>sold["quantity"]: return jsonify(error=f"Only {sold['quantity']-returned} more units can be returned for {sold['product_name']}."),409
            if sold["weight_grams"]:
                if qty!=1 or returned: return jsonify(error="A weighed package can only be returned as one complete label item."),409
                weight=sold["weight_grams"]; amount=sold["line_total_cents"]
            else: weight=0; amount=sold["unit_price_cents"]*qty
            refund+=amount; prepared.append((sold,qty,weight,amount))
        if refund<=0: return jsonify(error="Refund amount must be positive."),400
        return_no="R"+datetime.now().strftime("%Y%m%d%H%M%S")+secrets.token_hex(2).upper()
        cur=con.execute("""INSERT INTO sale_returns(return_no,sale_id,refund_cents,payment_method,reason,restocked,actor,created_at)
            VALUES(?,?,?,?,?,?,?,?)""",(return_no,sale_id,refund,sale["payment_method"],reason,int(restock),actor_name(),now()))
        rid=cur.lastrowid
        for sold,qty,weight,amount in prepared:
            con.execute("INSERT INTO sale_return_items(return_id,sale_item_id,quantity,refund_cents,weight_grams) VALUES(?,?,?,?,?)",
                (rid,sold["id"],qty,amount,weight))
            if restock:
                restored=weight or qty
                con.execute("INSERT INTO stock_batches(product_id,quantity,expiry_date,created_at) VALUES(?,?,NULL,?)",
                    (sold["product_id"],restored,now()))
                con.execute("""INSERT INTO stock_movements(product_id,product_name,code,quantity_change,reason,expiry_date,actor,created_at)
                    VALUES(?,?,?,?,?,?,?,?)""",(sold["product_id"],sold["product_name"],sold["code"],restored,
                    "Customer return "+return_no,None,actor_name(),now()))
        audit(con,actor_name(),"sale_returned",{"return_no":return_no,"sale_id":sale_id,"refund_cents":refund,"restocked":restock,"reason":reason})
    return jsonify(return_no=return_no,sale_id=sale_id,refund_cents=refund,
        payment_method=sale["payment_method"],restocked=restock,created_at=now()),201


@app.post("/api/admin/manual-sales")
@require_roles("admin")
def create_manual_sale():
    # Manual ledger reconciliation is intentionally restricted to the local Admin PC.
    if not require_desktop_admin():
        return jsonify(error="Manual sales can only be entered from Admin on the market PC."), 403
    data = request.get_json(silent=True) or {}
    items = data.get("items")
    method = data.get("payment_method", "cash")
    sale_date = str(data.get("sale_date", date.today().isoformat())).strip()
    note = str(data.get("note", "")).strip()[:500]
    if not isinstance(items, list) or not items or len(items) > 100:
        return jsonify(error="Add at least one product to the manual sale."), 400
    if method not in ("cash", "card"):
        return jsonify(error="Unsupported payment method."), 400
    if not valid_date(sale_date):
        return jsonify(error="Enter a valid sale date."), 400

    # Keep the entered calendar date while assigning a neutral local midday time.
    sale_created_at = datetime.fromisoformat(sale_date).replace(hour=12).astimezone().isoformat(timespec="seconds")
    with db_lock, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        prepared = []
        subtotal = 0
        seen = set()
        for item in items:
            try:
                pid, qty = int(item["product_id"]), int(item["quantity"])
            except (KeyError, TypeError, ValueError):
                return jsonify(error="Invalid product or quantity in the manual sale."), 400
            if qty < 1 or qty > 10000 or pid in seen:
                return jsonify(error="Each product must appear once with a valid positive quantity."), 400
            seen.add(pid)
            product = con.execute(
                "SELECT * FROM products WHERE id=? AND active=1", (pid,)
            ).fetchone()
            if not product:
                return jsonify(error="A selected product is no longer available."), 409
            if product["unit_type"] != "each":
                return jsonify(error="Enter weighed labels through the register; manual ledger entry currently supports unit products only."), 400
            available = con.execute(
                """SELECT COALESCE(SUM(quantity),0) q FROM stock_batches
                WHERE product_id=? AND (expiry_date IS NULL OR expiry_date>=?)""",
                (pid, date.today().isoformat())
            ).fetchone()["q"]
            if available < qty:
                return jsonify(error=f"Not enough stock for {product['name']}. Available: {available}."), 409
            line_total = product["price_cents"] * qty
            subtotal += line_total
            prepared.append((product, qty, line_total))

        receipt = "M" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()
        cur = con.execute(
            """INSERT INTO sales(
                receipt_no,subtotal_cents,total_cents,payment_method,
                amount_tendered_cents,change_cents,cashier,created_at,source,note
            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (receipt, subtotal, subtotal, method, subtotal, 0, actor_name(),
             sale_created_at, "manual", note)
        )
        sale_id = cur.lastrowid
        for product, qty, line_total in prepared:
            con.execute(
                """INSERT INTO sale_items(
                    sale_id,product_id,code,product_name,unit_price_cents,quantity,line_total_cents
                ) VALUES(?,?,?,?,?,?,?)""",
                (sale_id, product["id"], product["code"], product["name"],
                 product["price_cents"], qty, line_total)
            )
            remaining = qty
            batches = con.execute(
                """SELECT id,quantity FROM stock_batches
                WHERE product_id=? AND quantity>0 AND (expiry_date IS NULL OR expiry_date>=?)
                ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END, expiry_date, id""",
                (product["id"], date.today().isoformat())
            ).fetchall()
            for batch in batches:
                take = min(remaining, batch["quantity"])
                con.execute(
                    "UPDATE stock_batches SET quantity=quantity-? WHERE id=?",
                    (take, batch["id"])
                )
                remaining -= take
                if remaining == 0:
                    break
            con.execute(
                """INSERT INTO stock_movements(
                    product_id,product_name,code,quantity_change,reason,expiry_date,actor,created_at
                ) VALUES(?,?,?,?,?,?,?,?)""",
                (product["id"], product["name"], product["code"], -qty,
                 "Manual sale " + receipt, None, actor_name(), sale_created_at)
            )
        audit(con, actor_name(), "manual_sale_entered", {
            "receipt": receipt, "total_cents": subtotal, "sale_date": sale_date,
            "items": [{"product_id": p["id"], "quantity": q} for p, q, _ in prepared]
        })
    return jsonify(
        receipt_no=receipt, sale_id=sale_id, total_cents=subtotal,
        created_at=sale_created_at, source="manual"
    ), 201


@app.get("/api/admin/users")
@require_roles("admin")
def list_users():
    with connect() as con:
        rows = con.execute("SELECT id,username,role,active,created_at FROM users ORDER BY id").fetchall()
        return jsonify(users=[dict(r) for r in rows])

@app.post("/api/admin/users")
@require_roles("admin")
def create_user():
    if not require_desktop_admin():
        return jsonify(error="User accounts can only be created on the market PC."), 403
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    role = data.get("role", "cashier")
    if len(username) < 3 or len(username) > 40 or len(password) < 12 or role not in ("admin", "cashier"):
        return jsonify(error="Use a 3–40 character username, a password of at least 12 characters, and a valid role."), 400
    with db_lock, connect() as con:
        try:
            cur = con.execute(
                "INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)",
                (username, generate_password_hash(password), role, now())
            )
        except sqlite3.IntegrityError:
            return jsonify(error="That username already exists."), 409
        audit(con, actor_name(), "user_created", {"username": username, "role": role})
        return jsonify(id=cur.lastrowid, username=username, role=role), 201

@app.patch("/api/admin/users/<int:uid>")
@require_roles("admin")
def update_user(uid):
    data = request.get_json(silent=True) or {}
    active = bool(data.get("active", True))
    password = data.get("password")
    with db_lock, connect() as con:
        user = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not user:
            return jsonify(error="User not found."), 404
        if user["id"] == session.get("user_id") and not active:
            return jsonify(error="You cannot deactivate your own account."), 409
        if password:
            if len(str(password)) < 12:
                return jsonify(error="Password must contain at least 12 characters."), 400
            con.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(str(password)), uid))
        con.execute("UPDATE users SET active=? WHERE id=?", (int(active), uid))
        audit(con, actor_name(), "user_updated", {"id": uid, "active": active, "password_changed": bool(password)})
    return jsonify(ok=True)

@app.get("/api/admin/movements")
@require_roles("admin")
def movements():
    with connect() as con:
        rows = con.execute("SELECT * FROM stock_movements ORDER BY id DESC LIMIT 500").fetchall()
        return jsonify(movements=[dict(r) for r in rows])

@app.get("/api/admin/summary")
@require_roles("admin", "cashier")
def summary():
    today_key = date.today().isoformat()
    with connect() as con:
        products_count = con.execute("SELECT COUNT(*) n FROM products WHERE active=1").fetchone()["n"]
        stock_count = con.execute("SELECT COALESCE(SUM(quantity),0) n FROM stock_batches").fetchone()["n"]
        sales = con.execute(
            "SELECT COUNT(*) n,COALESCE(SUM(total_cents),0) total FROM sales WHERE substr(created_at,1,10)=?",
            (today_key,)
        ).fetchone()
        out_count = con.execute(
            """SELECT COUNT(*) n FROM products p WHERE p.active=1 AND
            (SELECT COALESCE(SUM(quantity),0) FROM stock_batches b
             WHERE b.product_id=p.id AND (b.expiry_date IS NULL OR b.expiry_date>=?))=0""",
            (today_key,)
        ).fetchone()["n"]
        return jsonify(products=products_count, stock_units=stock_count,
                       sales_today=sales["n"], revenue_today_cents=sales["total"],
                       out_of_stock=out_count)

@app.get("/api/admin/backup")
@require_roles("admin")
def database_backup():
    backup_folder = create_verified_backup()
    backup_path = backup_folder / "hasapla.sqlite3"
    return send_file(backup_path, as_attachment=True, download_name=backup_path.name,
                     mimetype="application/vnd.sqlite3")

@app.get("/api/admin/backup/status")
@require_roles("admin")
def database_backup_status():
    folders = sorted(
        (p for p in BACKUP_DIR.glob(BACKUP_PREFIX + "*") if p.is_dir()),
        key=lambda p: p.name,
        reverse=True
    )
    verified = [p for p in folders if verify_backup_folder(p)]
    latest = verified[0] if verified else None
    return jsonify(
        backup_directory=str(BACKUP_DIR),
        schedule_days=7,
        retention_days=30,
        verified_backups=len(verified),
        latest_backup=latest.name if latest else None,
        latest_backup_verified=bool(latest)
    )

@app.get("/api/admin/audit")
@require_roles("admin")
def audit_history():
    with connect() as con:
        rows = con.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500").fetchall()
        return jsonify(events=[dict(r) for r in rows])

@app.get("/health")
def health():
    return jsonify(ok=True, app=APP_NAME)

def open_browser():
    url = f"http://127.0.0.1:{PORT}"
    if os.name == "nt" and os.environ.get("HASAPLA_KIOSK") == "1":
        roots = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        ]
        for root in roots:
            edge = root / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if edge.is_file():
                subprocess.Popen(
                    [str(edge), "--kiosk", url, "--edge-kiosk-type=fullscreen", "--no-first-run"],
                    close_fds=True
                )
                return
    webbrowser.open(url)

if __name__ == "__main__":
    print(f"{APP_NAME} data folder: {BASE_DIR}")
    print(f"Local PC: http://127.0.0.1:{PORT}")
    print(f"Phone on the same private Wi-Fi: http://<MARKET-PC-IP>:{PORT}")
    start_backup_scheduler()
    threading.Timer(1.2, open_browser).start()
    serve(app, host="0.0.0.0", port=PORT, threads=8)
