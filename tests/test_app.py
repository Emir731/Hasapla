import os
import sys
import tempfile
from pathlib import Path
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["HASAPLA_DATA_DIR"] = tempfile.mkdtemp(prefix="hasapla-tests-")
import app as hasapla


def fresh_client(tmp_path):
    hasapla.DB_PATH = tmp_path / "test.sqlite3"
    with hasapla.connect() as con:
        con.executescript(hasapla.SCHEMA)
    return hasapla.app.test_client()


def setup_admin(client):
    response = client.post("/api/setup", json={
        "username": "storeadmin",
        "password": "a-long-test-password-123"
    })
    assert response.status_code == 200
    return response.get_json()["csrf"]


def add_product(client, csrf, code, quantity=3, expiry_date=""):
    return client.post("/api/products", json={
        "code": code,
        "name": "Test product",
        "category": "Food",
        "price_cents": 250,
        "quantity": quantity,
        "expiry_date": expiry_date
    }, headers={"X-CSRF-Token": csrf})


def test_admin_can_create_product_only_on_local_pc(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    response = add_product(client, csrf, "TEST-001")
    assert response.status_code == 201
    assert response.get_json()["product"]["quantity"] == 3

    duplicate = add_product(client, csrf, "TEST-001")
    assert duplicate.status_code == 409


def test_phone_admin_cannot_create_new_product(tmp_path):
    local = fresh_client(tmp_path)
    setup_admin(local)

    phone = hasapla.app.test_client()
    login = phone.post(
        "/api/login",
        json={"username": "storeadmin", "password": "a-long-test-password-123"},
        environ_base={"REMOTE_ADDR": "192.168.1.25"}
    )
    assert login.status_code == 200
    csrf = login.get_json()["csrf"]
    response = phone.post(
        "/api/products",
        json={"code": "PHONE-001", "name": "Phone product", "price_cents": 100, "quantity": 1},
        headers={"X-CSRF-Token": csrf},
        environ_base={"REMOTE_ADDR": "192.168.1.25"}
    )
    assert response.status_code == 403


def test_kassa_cannot_access_admin_product_creation(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    client.post("/api/logout", json={}, headers={"X-CSRF-Token": csrf})
    opened = client.post("/api/kassa/open", json={})
    cashier_csrf = opened.get_json()["csrf"]
    response = client.post(
        "/api/products",
        json={"code": "CASHIER-001", "name": "Forbidden", "price_cents": 100, "quantity": 1},
        headers={"X-CSRF-Token": cashier_csrf}
    )
    assert response.status_code == 403


def test_expired_batch_cannot_be_sold(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    expired = (date.today() - timedelta(days=1)).isoformat()
    created = add_product(client, csrf, "OLD-001", quantity=2, expiry_date=expired)
    assert created.status_code == 201
    product = created.get_json()["product"]
    assert product["sellable_quantity"] == 0

    opened = client.post("/api/kassa/open", json={})
    sale = client.post(
        "/api/sales",
        json={"items": [{"product_id": product["id"], "quantity": 1}],
              "payment_method": "cash", "amount_tendered_cents": 1000},
        headers={"X-CSRF-Token": opened.get_json()["csrf"]}
    )
    assert sale.status_code == 409


def test_sale_decrements_stock_and_returns_change(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    created = add_product(client, csrf, "SALE-001", quantity=3)
    product = created.get_json()["product"]
    opened = client.post("/api/kassa/open", json={})
    sale = client.post(
        "/api/sales",
        json={"items": [{"product_id": product["id"], "quantity": 2}],
              "payment_method": "cash", "amount_tendered_cents": 1000},
        headers={"X-CSRF-Token": opened.get_json()["csrf"]}
    )
    assert sale.status_code == 201
    result = sale.get_json()
    assert result["total_cents"] == 500
    assert result["change_cents"] == 500
    assert len(result["items"]) == 1

    stock = client.get("/api/products").get_json()["products"][0]
    assert stock["quantity"] == 1

def test_admin_cannot_disable_own_account(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    user = client.get("/api/admin/users").get_json()["users"][0]
    response = client.patch(
        "/api/admin/users/" + str(user["id"]),
        json={"active": False},
        headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 409


def test_expired_only_stock_is_reported_unavailable(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    expired = (date.today() - timedelta(days=2)).isoformat()
    created = add_product(client, csrf, "EXPIRED-ONLY", quantity=4, expiry_date=expired)
    assert created.status_code == 201
    alerts = client.get("/api/stock/alerts").get_json()
    assert any(p["code"] == "EXPIRED-ONLY" for p in alerts["out_of_stock"])


def test_two_simultaneous_tills_cannot_sell_the_same_last_unit(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    admin = fresh_client(tmp_path)
    admin_csrf = setup_admin(admin)
    created = add_product(admin, admin_csrf, "LAST-UNIT", quantity=1)
    product_id = created.get_json()["product"]["id"]

    clients = [hasapla.app.test_client(), hasapla.app.test_client()]
    csrf_tokens = [
        client.post("/api/kassa/open", json={}).get_json()["csrf"]
        for client in clients
    ]

    def sell(index):
        return clients[index].post(
            "/api/sales",
            json={
                "items": [{"product_id": product_id, "quantity": 1}],
                "payment_method": "cash",
                "amount_tendered_cents": 250,
            },
            headers={"X-CSRF-Token": csrf_tokens[index]},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(sell, [0, 1]))

    assert sorted(statuses) == [201, 409]
    with hasapla.connect() as con:
        assert con.execute("SELECT COUNT(*) n FROM sales").fetchone()["n"] == 1
        assert con.execute(
            "SELECT SUM(quantity) q FROM stock_batches WHERE product_id=?",
            (product_id,),
        ).fetchone()["q"] == 0


def test_manual_sale_is_recorded_and_reduces_stock(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    created = add_product(client, csrf, "MANUAL-001", quantity=8)
    product = created.get_json()["product"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    response = client.post(
        "/api/admin/manual-sales",
        json={
            "sale_date": yesterday,
            "payment_method": "cash",
            "note": "Paper ledger during power outage",
            "items": [{"product_id": product["id"], "quantity": 3}],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    result = response.get_json()
    assert result["source"] == "manual"
    assert result["total_cents"] == 750

    history = client.get("/api/sales").get_json()["sales"]
    assert len(history) == 1
    assert history[0]["source"] == "manual"
    assert history[0]["note"] == "Paper ledger during power outage"
    assert history[0]["created_at"].startswith(yesterday)

    product_after = client.get("/api/products").get_json()["products"][0]
    assert product_after["quantity"] == 5
    with hasapla.connect() as con:
        movement = con.execute(
            "SELECT quantity_change,reason FROM stock_movements ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert movement["quantity_change"] == -3
        assert movement["reason"].startswith("Manual sale ")


def test_manual_sale_rejects_insufficient_stock(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    product = add_product(client, csrf, "MANUAL-LOW", quantity=1).get_json()["product"]
    response = client.post(
        "/api/admin/manual-sales",
        json={"items": [{"product_id": product["id"], "quantity": 2}], "payment_method": "cash"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 409
    assert client.get("/api/sales").get_json()["sales"] == []


def test_manual_sale_is_not_allowed_from_phone_admin(tmp_path):
    local = fresh_client(tmp_path)
    setup_admin(local)
    phone = hasapla.app.test_client()
    login = phone.post(
        "/api/login",
        json={"username": "storeadmin", "password": "a-long-test-password-123"},
        environ_base={"REMOTE_ADDR": "192.168.1.25"},
    )
    assert login.status_code == 200
    csrf = login.get_json()["csrf"]
    response = phone.post(
        "/api/admin/manual-sales",
        json={"items": [{"product_id": 1, "quantity": 1}], "payment_method": "cash"},
        headers={"X-CSRF-Token": csrf},
        environ_base={"REMOTE_ADDR": "192.168.1.25"},
    )
    assert response.status_code == 403


def test_weighed_label_price_and_one_time_sale(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    created = client.post("/api/products", json={
        "code": "POTATO-KG", "name": "Potatoes", "category": "Produce",
        "price_cents": 350, "quantity": 10.0, "unit_type": "kg"
    }, headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    product = created.get_json()["product"]
    assert product["unit_type"] == "kg"
    assert product["quantity"] == 10.0

    opened = client.post("/api/kassa/open", json={})
    kcsrf = opened.get_json()["csrf"]
    label = client.post("/api/weighed-labels", json={
        "product_id": product["id"], "weight_grams": 1250
    }, headers={"X-CSRF-Token": kcsrf})
    assert label.status_code == 201
    label_data = label.get_json()
    assert label_data["total_cents"] == 438

    sale = client.post("/api/sales", json={
        "items": [{"label_code": label_data["label_code"]}],
        "payment_method": "cash", "amount_tendered_cents": 500
    }, headers={"X-CSRF-Token": kcsrf})
    assert sale.status_code == 201
    result = sale.get_json()
    assert result["total_cents"] == 438
    assert result["change_cents"] == 62
    assert result["items"][0]["weight_grams"] == 1250

    duplicate = client.post("/api/sales", json={
        "items": [{"label_code": label_data["label_code"]}],
        "payment_method": "cash", "amount_tendered_cents": 500
    }, headers={"X-CSRF-Token": kcsrf})
    assert duplicate.status_code == 409
    product_after = client.get("/api/products").get_json()["products"][0]
    assert product_after["quantity"] == 8.75


def test_weighed_sale_cannot_oversell_with_two_labels(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    product = client.post("/api/products", json={
        "code": "APPLE-KG", "name": "Apples", "category": "Produce",
        "price_cents": 400, "quantity": 1.0, "unit_type": "kg"
    }, headers={"X-CSRF-Token": csrf}).get_json()["product"]
    kcsrf = client.post("/api/kassa/open", json={}).get_json()["csrf"]
    labels = []
    for _ in range(2):
        response = client.post("/api/weighed-labels", json={
            "product_id": product["id"], "weight_grams": 700
        }, headers={"X-CSRF-Token": kcsrf})
        assert response.status_code == 201
        labels.append(response.get_json()["label_code"])
    response = client.post("/api/sales", json={
        "items": [{"label_code": labels[0]}, {"label_code": labels[1]}],
        "payment_method": "cash", "amount_tendered_cents": 1000
    }, headers={"X-CSRF-Token": kcsrf})
    assert response.status_code == 409
    assert client.get("/api/sales").status_code == 403
    assert client.get("/api/products").get_json()["products"][0]["quantity"] == 1.0


def test_partial_return_refunds_and_prevents_over_return(tmp_path):
    client = fresh_client(tmp_path)
    csrf = setup_admin(client)
    product = add_product(client, csrf, "RETURN-001", quantity=5).get_json()["product"]
    sale = client.post("/api/sales", json={
        "items": [{"product_id": product["id"], "quantity": 3}],
        "payment_method": "cash", "amount_tendered_cents": 1000
    }, headers={"X-CSRF-Token": csrf})
    assert sale.status_code == 201
    sale_id = client.get("/api/sales").get_json()["sales"][0]["id"]
    detail = client.get(f"/api/sales/{sale_id}").get_json()
    item_id = detail["items"][0]["id"]
    returned = client.post(f"/api/sales/{sale_id}/returns", json={
        "items": [{"sale_item_id": item_id, "quantity": 1}],
        "reason": "Customer return", "restock": False
    }, headers={"X-CSRF-Token": csrf})
    assert returned.status_code == 201
    assert returned.get_json()["refund_cents"] == 250
    excessive = client.post(f"/api/sales/{sale_id}/returns", json={
        "items": [{"sale_item_id": item_id, "quantity": 3}], "restock": True
    }, headers={"X-CSRF-Token": csrf})
    assert excessive.status_code == 409
    assert client.get("/api/products").get_json()["products"][0]["quantity"] == 2


def test_local_app_shell_and_ten_minute_brand_display():
    root = Path(__file__).resolve().parents[1]
    html = (root / "templates" / "index.html").read_text(encoding="utf-8")
    js = (root / "static" / "app.js").read_text(encoding="utf-8")
    css = (root / "static" / "app.css").read_text(encoding="utf-8")
    assert 'src="/static/app.js"' in html
    assert 'href="/static/app.css"' in html
    assert 'src="/static/jsbarcode.min.js"' in html
    assert "https://" not in html and "http://" not in html
    assert 'id="idleDisplay"' in html
    assert "Developed by" in html and "Sanjar Osmanov" in html
    assert "10*60*1000" in js
    assert "initIdleDisplay();" in js
    assert ".idle-display.active" in css


def test_idle_brand_is_confirmed_developer_name_and_runtime_is_local():
    root = Path(__file__).resolve().parents[1]
    html = (root / "templates" / "index.html").read_text(encoding="utf-8")
    js = (root / "static" / "app.js").read_text(encoding="utf-8")
    assert "Developed by <strong>Sanjar Osmanov</strong>" in html
    assert "Developed by <strong>Drake</strong>" not in html
    assert "https://" not in html and "http://" not in html
    assert "https://" not in js and "http://" not in js
    assert "fetch(" in js  # same-origin local API requests only


def test_weekly_backup_is_outside_live_data_and_verified(tmp_path, monkeypatch):
    client = fresh_client(tmp_path)
    setup_admin(client)
    backup_dir = tmp_path / "separate-backups"
    monkeypatch.setattr(hasapla, "BACKUP_DIR", backup_dir)
    folder = hasapla.create_verified_backup()
    assert folder.parent == backup_dir
    assert folder.parent != hasapla.BASE_DIR
    assert hasapla.verify_backup_folder(folder)
    assert (folder / "hasapla.sqlite3").is_file()
    assert (folder / "config.json").is_file()
    assert (folder / "manifest.json").is_file()


def test_backup_retention_keeps_two_verified_backups(tmp_path, monkeypatch):
    client = fresh_client(tmp_path)
    setup_admin(client)
    backup_dir = tmp_path / "retention-backups"
    monkeypatch.setattr(hasapla, "BACKUP_DIR", backup_dir)
    backup_dir.mkdir()
    old = hasapla.create_verified_backup()
    second = hasapla.create_verified_backup()
    third = hasapla.create_verified_backup()
    import os
    old_time = (date.today() - timedelta(days=45)).strftime("%Y%m%d-%H%M%S")
    old_path = backup_dir / ("hasapla-weekly-" + old_time)
    old.rename(old_path)
    import time
    old_epoch = time.time() - 45 * 24 * 60 * 60
    os.utime(old_path, (old_epoch, old_epoch))
    hasapla.prune_verified_backups()
    remaining = [p for p in backup_dir.glob("hasapla-weekly-*") if p.is_dir()]
    assert len(remaining) >= 2
    assert all(hasapla.verify_backup_folder(p) for p in remaining)


def test_backup_cleanup_pauses_when_business_rows_regress(tmp_path, monkeypatch):
    client = fresh_client(tmp_path)
    setup_admin(client)
    backup_dir = tmp_path / "loss-detection-backups"
    monkeypatch.setattr(hasapla, "BACKUP_DIR", backup_dir)
    backup_dir.mkdir()
    first = hasapla.create_verified_backup()
    old_epoch = __import__("time").time() - 45 * 24 * 60 * 60
    import os
    os.utime(first, (old_epoch, old_epoch))
    with hasapla.connect() as con:
        con.execute("DELETE FROM audit_log")
    second = hasapla.create_verified_backup()
    import json
    manifest = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["retention_safe"] is False
    assert "audit_log" in manifest["row_count_regressions"]
    hasapla.prune_verified_backups()
    assert first.exists()
