"""Tes terhadap server Shopee tiruan lokal yang memeriksa signature dan batas API."""
import contextlib
import csv
import hashlib
import hmac
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from shopee import export, orders, products
from shopee.__main__ import show_products
from shopee.client import Client, ShopeeError
from shopee.config import Config
from shopee.store import Store

KEY = "test-key"
PARTNER = 1000
SHOP = 777
NOW = int(time.time())


class FakeShopee(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.lock = threading.Lock()
        self.access, self.refresh = "access-0", "refresh-0"
        self.refresh_count = 0
        self.orders = {}
        self.products, self.models = {}, {}
        self.gone = set()
        self.fail_next = []
        self.warning = ""
        self.hidden = set()
        self.calls = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, status=200):
        raw = json.dumps({"error": "", "message": "", "request_id": "r1", **data}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def signed(self, path, q):
        base = q["partner_id"] + path + q["timestamp"] + q.get("access_token", "") + q.get("shop_id", "")
        return q["sign"] == hmac.new(KEY.encode(), base.encode(), hashlib.sha256).hexdigest()

    def do_POST(self):
        s, url = self.server, urlsplit(self.path)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.signed(url.path, dict(parse_qsl(url.query))):
            return self.reply({"error": "error_sign", "message": "Wrong sign."}, 403)
        with s.lock:
            if url.path.endswith("/auth/token/get"):
                ok = body == {"code": "abc", "shop_id": SHOP, "partner_id": PARTNER}
            else:
                ok = body["refresh_token"] == s.refresh  # sekali pakai
                s.refresh_count += ok
            if not ok:
                return self.reply({"error": "error_auth", "message": "Invalid code or refresh_token"}, 403)
            n = s.refresh_count
            s.access, s.refresh = f"access-{n}", f"refresh-{n}"
            self.reply({"access_token": s.access, "refresh_token": s.refresh, "expire_in": 14400})

    def do_GET(self):
        s, url = self.server, urlsplit(self.path)
        q = dict(parse_qsl(url.query))
        s.calls.append((url.path, q))
        if not self.signed(url.path, q):
            return self.reply({"error": "error_sign", "message": "Wrong sign."}, 403)
        if q["access_token"] != s.access:
            return self.reply({"error": "invalid_acceess_token", "message": "Invalid access_token"}, 403)
        if s.fail_next:
            return self.reply({"error": s.fail_next.pop(0), "message": "x"}, 429)
        if url.path.endswith("get_order_list"):
            start, end, size = int(q["time_from"]), int(q["time_to"]), int(q["page_size"])
            if end - start > 15 * 86400 or size > 100:
                return self.reply({"error": "error_param", "message": "range"})
            found = [sn for sn, o in s.orders.items() if start <= o["update_time"] <= end]
            at = int(q.get("cursor") or 0)
            more = at + size < len(found)
            self.reply({"warning": s.warning, "response": {
                "order_list": [{"order_sn": sn} for sn in found[at:at + size]],
                "more": more, "next_cursor": str(at + size) if more else "",
            }})
        elif url.path.endswith("get_item_list"):
            statuses = [v for k, v in parse_qsl(url.query) if k == "item_status"]
            found = [p for p in s.products.values() if p["item_status"] in statuses]
            at, size = int(q["offset"]), int(q["page_size"])
            more = at + size < len(found)
            self.reply({"response": {
                "item": [{"item_id": p["item_id"]} for p in found[at:at + size]],
                "has_next_page": more, "next_offset": at + size if more else 0,
            }})
        elif url.path.endswith("get_item_base_info"):
            wanted = [int(i) for i in q["item_id_list"].split(",")]
            if len(wanted) > 50:
                return self.reply({"error": "error_param", "message": "limit"})
            self.reply({"response": {"item_list": [s.products[i] for i in wanted if i not in s.hidden]}})
        elif url.path.endswith("get_model_list"):
            if int(q["item_id"]) in s.gone:
                return self.reply({"error": "error_item_not_found", "message": "Product not found"})
            self.reply({"response": s.models[int(q["item_id"])]})
        else:
            wanted = q["order_sn_list"].split(",")
            if len(wanted) > 50:
                return self.reply({"error": "error_param", "message": "limit"})
            self.reply({"response": {"order_list": [s.orders[sn] for sn in wanted if sn not in s.hidden]}})


def order(sn, updated, status="READY_TO_SHIP", items=1):
    return {
        "order_sn": sn, "order_status": status, "create_time": updated, "update_time": updated,
        "currency": "IDR", "total_amount": 50000, "cod": False,
        "item_list": [
            {"item_id": 1, "model_id": i, "item_name": "Kaos é", "model_name": f"M{i}", "item_sku": "INDUK",
             "model_sku": f"SKU{i}" if i else "", "model_quantity_purchased": 2,
             "model_original_price": 30000, "model_discounted_price": 25000}
            for i in range(items)
        ],
    }


def priced(price, stock):
    return {
        "price_info": [{"currency": "IDR", "original_price": price + 1000, "current_price": price}],
        "stock_info_v2": {
            "summary_info": {"total_reserved_stock": 1, "total_available_stock": stock},
            "seller_stock": [{"location_id": "IDZ", "stock": stock}, {"location_id": "IDY", "stock": 2}],
            "shopee_stock": [{"location_id": "IDG", "stock": "-"}, {"location_id": "IDM", "stock": "3"}],
        },
    }


def product(item_id, status="NORMAL", has_model=False, **extra):
    return {"item_id": item_id, "item_name": f"Produk {item_id}", "item_sku": f"P{item_id}",
            "item_status": status, "has_model": has_model, **({} if has_model else priced(10000, 5)), **extra}


VARIANTS = {
    "tier_variation": [
        {"name": "Warna", "option_list": [{"option": "Merah"}, {"option": "Biru"}]},
        {"name": "Ukuran", "option_list": [{"option": "M"}, {"option": "L"}]},
    ],
    "model": [
        {"model_id": 11, "tier_index": [0, 1], "model_sku": "MRH-L", "model_status": "MODEL_NORMAL", **priced(20000, 7)},
        {"model_id": 12, "tier_index": [1, 0], "model_sku": "", "model_status": "MODEL_UNAVAILABLE", **priced(21000, 0)},
    ],
}


class ShopeeTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeShopee()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = Config(PARTNER, KEY, "https://toko.test/cb",
                             f"http://127.0.0.1:{self.server.server_port}", "https://auth.test/auth",
                             self.dir / "t.db")
        self.store = Store(self.config.db_path)
        self.sleeps = []
        self.client = Client(self.config, self.store, self.sleeps.append)
        self.store.save_token(SHOP, "access-0", "refresh-0", NOW + 14400)

    def tearDown(self):
        self.store.close()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def add(self, *items):
        self.server.orders.update({o["order_sn"]: o for o in items})

    def count(self, table="orders"):
        return self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_login(self):
        self.store.db.execute("DELETE FROM token")
        self.assertEqual(self.client.login(f"https://toko.test/cb?code=abc&shop_id={SHOP}"), SHOP)
        self.assertEqual(self.store.token()["refresh_token"], "refresh-0")
        with self.assertRaises(ShopeeError):
            self.client.login("https://toko.test/cb?code=abc&main_account_id=5")

    def test_not_logged_in(self):
        self.store.db.execute("DELETE FROM token")
        with self.assertRaisesRegex(ShopeeError, "belum terhubung"):
            orders.sync(self.client, self.store)

    def test_pagination_batches_and_long_range(self):
        self.add(*(order(f"A{i}", NOW - 100) for i in range(230)))
        self.add(order("LAMA", NOW - 40 * 86400), order("TERLALU_LAMA", NOW - 60 * 86400))
        result = orders.sync(self.client, self.store, days=45, now=NOW)
        self.assertEqual((result.count, result.warnings, self.count()), (231, [], 231))

    def test_window_boundaries_have_no_gap(self):
        start = NOW - 45 * 86400
        edges = [start, start + 15 * 86400 - 1, start + 15 * 86400, start + 30 * 86400 - 1, start + 30 * 86400, NOW]
        self.add(*(order(f"E{i}", t) for i, t in enumerate(edges)))
        self.assertEqual(orders.sync(self.client, self.store, days=45, now=NOW).count, len(edges))

    def test_resync_updates_without_duplicates(self):
        self.add(order("A", NOW - 100, items=3), order("B", NOW - 5000))
        orders.sync(self.client, self.store, now=NOW)
        self.add(order("A", NOW + 50, "SHIPPED", items=2))
        self.assertEqual(orders.sync(self.client, self.store, now=NOW + 100).count, 1)
        self.assertEqual((self.count(), self.count("order_items")), (2, 3))
        status = self.store.db.execute("SELECT order_status FROM orders WHERE order_sn='A'").fetchone()[0]
        self.assertEqual(status, "SHIPPED")

    def test_small_days_does_not_skip_gap(self):
        orders.sync(self.client, self.store, now=NOW - 10 * 86400)
        self.add(order("CELAH", NOW - 5 * 86400))
        self.assertEqual(orders.sync(self.client, self.store, days=1, now=NOW).count, 1)

    def test_incomplete_result_does_not_advance(self):
        self.add(order("A", NOW - 100), order("B", NOW - 100))
        self.server.warning = "Search result might be outdated"
        self.assertTrue(orders.sync(self.client, self.store, now=NOW).warnings)
        self.assertIsNone(self.store.synced_to(SHOP))
        self.server.warning, self.server.hidden = "", {"B"}
        self.assertIn("B", orders.sync(self.client, self.store, now=NOW).warnings[0])
        self.assertIsNone(self.store.synced_to(SHOP))

    def test_expiring_token_is_refreshed_and_saved(self):
        self.store.save_token(SHOP, "access-0", "refresh-0", NOW + 10)
        orders.sync(self.client, self.store, now=NOW)
        self.assertEqual(self.store.token()["refresh_token"], "refresh-1")

    def test_rejected_token_is_refreshed_once(self):
        self.store.save_token(SHOP, "basi", "refresh-0", NOW + 14400)
        orders.sync(self.client, self.store, now=NOW)
        self.assertEqual(self.server.refresh_count, 1)

    def test_concurrent_refresh_uses_token_once(self):
        self.store.save_token(SHOP, "access-0", "refresh-0", 0)
        errors, barrier = [], threading.Barrier(5)

        def work():
            store = Store(self.config.db_path)
            try:
                barrier.wait()
                Client(self.config, store).shop_id()
            except Exception as error:
                errors.append(error)
            finally:
                store.close()

        threads = [threading.Thread(target=work) for _ in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((errors, self.server.refresh_count), ([], 1))

    def test_retry_then_give_up(self):
        self.server.fail_next = ["error_rate_limit", "error_server"]
        orders.sync(self.client, self.store, now=NOW)
        self.assertEqual(self.sleeps, [2, 4])
        self.server.fail_next = ["error_rate_limit"] * 4
        with self.assertRaises(ShopeeError):
            orders.sync(self.client, self.store, now=NOW)
        self.server.fail_next = ["error_limit"]  # kuota harian: jangan diulang
        self.sleeps.clear()
        with self.assertRaises(ShopeeError):
            orders.sync(self.client, self.store, now=NOW)
        self.assertEqual(self.sleeps, [])

    def test_no_buyer_personal_data_requested(self):
        self.add(order("A", NOW - 100))
        orders.sync(self.client, self.store, now=NOW)
        fields = next(q for p, q in self.server.calls if p.endswith("detail"))["response_optional_fields"]
        for name in ("recipient_address", "buyer_username", "dropshipper_phone"):
            self.assertNotIn(name, fields)

    def test_export(self):
        self.add(order("A", NOW - 100, items=2))
        orders.sync(self.client, self.store, now=NOW)
        paths = export.export_csv(self.store, self.dir / "export")
        rows = [self.read_csv(p) for p in paths]
        self.assertEqual([len(r) for r in rows], [1, 2, 0])
        self.assertEqual(float(rows[0][0]["total_amount"]), 50000)
        self.assertEqual([r["sku"] for r in rows[1]], ["INDUK", "SKU1"])
        self.assertEqual(rows[1][0]["item_name"], "Kaos é")

    def read_csv(self, path):
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))

    def add_products(self, *items):
        self.server.products.update({p["item_id"]: p for p in items})

    def models(self):
        return [dict(r) for r in self.store.db.execute("SELECT * FROM product_models ORDER BY item_id, model_id")]

    def test_products_pagination_and_status(self):
        self.add_products(*(product(i) for i in range(1, 231)))
        self.add_products(product(900, "UNLIST"), product(901, "SELLER_DELETE"))
        result = products.sync(self.client, self.store)
        self.assertEqual((result.products, result.warnings), (231, []))
        self.assertEqual((self.count("products"), self.count("product_models")), (231, 231))

    def test_product_variants_price_and_stock(self):
        self.add_products(product(1), product(2, has_model=True))
        self.server.models[2] = VARIANTS
        products.sync(self.client, self.store)
        plain, red, blue = self.models()
        self.assertEqual((plain["model_id"], plain["sku"], plain["current_price"]), (0, "P1", 10000))
        self.assertEqual((red["model_name"], red["sku"], red["original_price"]), ("Merah, L", "MRH-L", 21000))
        self.assertEqual((blue["model_name"], blue["sku"]), ("Biru, M", "P2"))
        self.assertEqual(
            [red[k] for k in ("available_stock", "reserved_stock", "seller_stock", "shopee_stock")], [7, 1, 9, 3])

    def test_products_resync_replaces_and_removes(self):
        self.add_products(product(1), product(2, has_model=True))
        self.server.models[2] = VARIANTS
        products.sync(self.client, self.store)
        del self.server.products[1]
        self.server.models[2] = {**VARIANTS, "model": VARIANTS["model"][:1]}
        products.sync(self.client, self.store)
        self.assertEqual([(m["item_id"], m["model_id"]) for m in self.models()], [(2, 11)])

    def test_products_keep_old_data_when_incomplete_or_failed(self):
        self.add_products(product(1), product(2), product(3, has_model=True))
        self.server.models[3] = VARIANTS
        products.sync(self.client, self.store)
        self.server.hidden, self.server.gone = {1}, {3}
        self.assertIn("1, 3", products.sync(self.client, self.store).warnings[0])
        self.assertEqual((self.count("products"), self.count("product_models")), (3, 4))
        self.server.fail_next = ["error_limit"]
        with self.assertRaises(ShopeeError):
            products.sync(self.client, self.store)
        self.assertEqual(self.count("products"), 3)

    def test_products_empty_shop(self):
        self.assertEqual(products.sync(self.client, self.store).products, 0)

    def test_products_export_and_display(self):
        self.add_products(product(1, item_name="Kaos \U0001f455"), product(2, has_model=True), product(3, has_model=True))
        self.server.models[2] = VARIANTS
        self.server.models[3] = {"tier_variation": [], "model": []}  # tetap harus muncul
        products.sync(self.client, self.store)
        rows = self.read_csv(export.export_csv(self.store, self.dir / "export")[2])
        self.assertEqual([r["item_id"] for r in rows], ["1", "2", "2", "3"])
        self.assertEqual((rows[1]["model_name"], rows[1]["available_stock"]), ("Merah, L", "7"))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            show_products(self.store, limit=2)
        self.assertIn("20,000", output.getvalue())
        self.assertIn("2 baris lagi", output.getvalue())
        print(output.getvalue().encode("ascii", "replace").decode())


if __name__ == "__main__":
    unittest.main()
