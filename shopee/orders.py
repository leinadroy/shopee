import csv
import time
from dataclasses import dataclass, field
from datetime import datetime

DAY = 86400
WINDOW = 15 * DAY  # batas rentang waktu get_order_list
OVERLAP = 600  # tarik ulang 10 menit terakhir supaya tidak ada yang terlewat
DETAIL_BATCH = 50  # batas get_order_detail
DEFAULT_DAYS = 15

# Data pribadi pembeli (nama, telepon, alamat) sengaja tidak diminta.
OPTIONAL_FIELDS = "item_list,total_amount,pay_time,payment_method,shipping_carrier,cancel_by,cancel_reason"


@dataclass
class SyncResult:
    count: int = 0
    warnings: list = field(default_factory=list)


def _order_numbers(client, start, end, result):
    cursor = ""
    while True:
        data = client.get("/api/v2/order/get_order_list", {
            "time_range_field": "update_time",
            "time_from": start,
            "time_to": end,
            "page_size": 100,
            "cursor": cursor,
            "request_order_status_pending": "true",
        })
        if data.get("warning"):
            result.warnings.append(str(data["warning"]))
        page = data["response"]
        yield from (order["order_sn"] for order in page["order_list"])
        if not page.get("more"):
            return
        if not page.get("next_cursor") or page["next_cursor"] == cursor:
            raise RuntimeError("Shopee menandai masih ada halaman lagi, tapi cursor tidak maju.")
        cursor = page["next_cursor"]


def sync(client, store, days=None, now=None):
    """Tarik order yang dibuat/berubah sejak sinkron terakhir, atau `days` hari terakhir."""
    now = now or int(time.time())
    shop_id = client.shop_id()
    last = store.synced_to(shop_id)
    starts = []
    if last is not None:
        starts.append(last - OVERLAP)
    if days is not None or last is None:
        starts.append(now - (days or DEFAULT_DAYS) * DAY)
    # Ambil yang paling awal supaya --days kecil tidak meninggalkan celah.
    start = min(starts)

    result = SyncResult()
    numbers = {}  # dict = unik dan tetap berurutan
    while start <= now:
        end = min(start + WINDOW - 1, now)
        numbers.update(dict.fromkeys(_order_numbers(client, start, end, result)))
        start = end + 1

    numbers = list(numbers)
    for i in range(0, len(numbers), DETAIL_BATCH):
        batch = numbers[i:i + DETAIL_BATCH]
        data = client.get("/api/v2/order/get_order_detail", {
            "order_sn_list": ",".join(batch),
            "response_optional_fields": OPTIONAL_FIELDS,
            "request_order_status_pending": "true",
        })
        orders = data["response"]["order_list"]
        store.save_orders(shop_id, orders)
        result.count += len(orders)
        missing = set(batch) - {order["order_sn"] for order in orders}
        if missing:
            result.warnings.append("Detail tidak dikembalikan untuk: " + ", ".join(sorted(missing)))

    # Kalau hasilnya mungkin tidak lengkap, jangan majukan penanda: sinkron
    # berikutnya akan mengulang rentang yang sama.
    if not result.warnings:
        store.save_synced_to(shop_id, now)
    return result


def _local(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S") if timestamp else ""


def export_csv(store, folder):
    """Dua file terpisah, supaya total order tidak terhitung dobel per barang."""
    folder.mkdir(parents=True, exist_ok=True)
    queries = {
        "orders.csv": (
            "SELECT order_sn, order_status, create_time, pay_time, ship_by_date, update_time, currency, "
            "total_amount, cod, payment_method, shipping_carrier, cancel_by, cancel_reason "
            "FROM orders ORDER BY create_time DESC, order_sn"
        ),
        "order_items.csv": (
            "SELECT i.order_sn, o.order_status, o.create_time, i.sku, i.item_name, i.model_name, "
            "i.quantity, i.original_price, i.discounted_price "
            "FROM order_items i JOIN orders o USING (order_sn) "
            "ORDER BY o.create_time DESC, i.order_sn, i.line"
        ),
    }
    paths = []
    for name, query in queries.items():
        cursor = store.db.execute(query)
        header = [column[0] for column in cursor.description]
        path = folder / name
        with path.open("w", newline="", encoding="utf-8-sig") as file:  # BOM supaya Excel benar
            writer = csv.writer(file)
            writer.writerow(header)
            for row in cursor:
                writer.writerow([
                    _local(value) if column.endswith(("_time", "_date")) else value
                    for column, value in zip(header, row)
                ])
        paths.append(path)
    return paths
