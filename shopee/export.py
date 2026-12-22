import csv
from datetime import datetime


def _local(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S") if timestamp else ""


def export_csv(store, folder):
    """Order dan barangnya dipisah, supaya total order tidak terhitung dobel per barang."""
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
        "products.csv": (  # satu baris per varian
            "SELECT p.item_id, m.model_id, p.item_name, m.model_name, m.sku, p.item_status, m.model_status, "
            "m.currency, m.original_price, m.current_price, m.available_stock, m.reserved_stock, "
            "m.seller_stock, m.shopee_stock, p.category_id, p.create_time, p.update_time "
            "FROM products p LEFT JOIN product_models m USING (item_id) "
            "ORDER BY p.item_name, p.item_id, m.model_id"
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
