import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS token (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    shop_id INTEGER NOT NULL,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_state (
    shop_id INTEGER PRIMARY KEY,
    orders_synced_to INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_sn TEXT PRIMARY KEY,
    shop_id INTEGER NOT NULL,
    order_status TEXT,
    create_time INTEGER,
    update_time INTEGER,
    pay_time INTEGER,
    ship_by_date INTEGER,
    currency TEXT,
    total_amount REAL,
    cod INTEGER,
    payment_method TEXT,
    shipping_carrier TEXT,
    cancel_by TEXT,
    cancel_reason TEXT
);
CREATE TABLE IF NOT EXISTS order_items (
    order_sn TEXT NOT NULL REFERENCES orders(order_sn),
    line INTEGER NOT NULL,
    item_id INTEGER,
    model_id INTEGER,
    item_name TEXT,
    model_name TEXT,
    sku TEXT,
    quantity INTEGER,
    original_price REAL,
    discounted_price REAL,
    PRIMARY KEY (order_sn, line)
);
"""

ORDER_FIELDS = (
    "order_sn", "order_status", "create_time", "update_time", "pay_time", "ship_by_date",
    "currency", "total_amount", "cod", "payment_method", "shipping_carrier",
    "cancel_by", "cancel_reason",
)


class Store:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=90, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        """Transaksi tulis; proses lain yang mau menulis akan menunggu."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def token(self):
        return self.db.execute("SELECT * FROM token").fetchone()

    def save_token(self, shop_id, access_token, refresh_token, expires_at):
        self.db.execute(
            "INSERT OR REPLACE INTO token VALUES (1, ?, ?, ?, ?)",
            (shop_id, access_token, refresh_token, expires_at),
        )

    def synced_to(self, shop_id):
        row = self.db.execute(
            "SELECT orders_synced_to FROM sync_state WHERE shop_id = ?", (shop_id,)
        ).fetchone()
        return row[0] if row else None

    def save_synced_to(self, shop_id, timestamp):
        self.db.execute("INSERT OR REPLACE INTO sync_state VALUES (?, ?)", (shop_id, timestamp))

    def save_orders(self, shop_id, orders):
        columns = ("shop_id",) + ORDER_FIELDS
        marks = ", ".join("?" * len(columns))
        updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c != "order_sn")
        with self.transaction():
            for order in orders:
                self.db.execute(
                    f"INSERT INTO orders ({', '.join(columns)}) VALUES ({marks}) "
                    f"ON CONFLICT(order_sn) DO UPDATE SET {updates}",
                    [shop_id] + [order.get(f) for f in ORDER_FIELDS],
                )
                self.db.execute("DELETE FROM order_items WHERE order_sn = ?", (order["order_sn"],))
                self.db.executemany(
                    "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            order["order_sn"], line, item.get("item_id"), item.get("model_id"),
                            item.get("item_name"), item.get("model_name"),
                            item.get("model_sku") or item.get("item_sku"),
                            item.get("model_quantity_purchased"),
                            item.get("model_original_price"), item.get("model_discounted_price"),
                        )
                        for line, item in enumerate(order.get("item_list") or [], 1)
                    ],
                )
