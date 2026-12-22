import argparse
import sys

from . import config, export, orders, products
from .client import Client, ShopeeError
from .store import Store


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("minimal 1")
    return number


def report(warnings):
    for warning in warnings:
        print(f"PERINGATAN: {warning}", file=sys.stderr)
    if warnings:
        print("Hasil mungkin belum lengkap; jalankan lagi nanti.", file=sys.stderr)
        return 2
    return 0


def show_products(store, limit=30):
    rows = store.db.execute(
        "SELECT p.item_name, p.item_status, m.* FROM products p "
        "LEFT JOIN product_models m USING (item_id) ORDER BY p.item_name, p.item_id, m.model_id"
    ).fetchall()
    line = "{:<36.36}  {:<18.18}  {:<16.16}  {:>12}  {:>6}  {}"
    print(line.format("PRODUK", "VARIAN", "SKU", "HARGA", "STOK", "STATUS"))
    for row in rows[:limit]:
        price, stock = row["current_price"], row["available_stock"]
        print(line.format(
            row["item_name"] or "", row["model_name"] or "-", row["sku"] or "-",
            "-" if price is None else f"{price:,.0f}", "-" if stock is None else stock, row["item_status"] or "",
        ))
    if len(rows) > limit:
        print(f"... dan {len(rows) - limit} baris lagi. Daftar lengkap: python -m shopee export")


def main():
    # Nama produk bisa berisi emoji yang tidak dikenal terminal Windows.
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="python -m shopee")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("login-url", help="buat link untuk menghubungkan toko")
    commands.add_parser("login", help="simpan token dari URL hasil redirect")
    sync = commands.add_parser("orders", help="tarik order terbaru")
    sync.add_argument("--days", type=positive, help="tarik minimal N hari ke belakang")
    commands.add_parser("products", help="tarik dan tampilkan daftar produk")
    commands.add_parser("export", help="simpan order dan produk ke CSV")
    args = parser.parse_args()

    store = None
    try:
        settings = config.load()
        store = Store(settings.db_path)
        client = Client(settings, store)
        if args.command == "login-url":
            print("Buka link ini, login dengan akun toko, lalu setujui:\n")
            print(client.login_url())
            print("\nSetelah itu jalankan: python -m shopee login")
        elif args.command == "login":
            # Lewat input, bukan argumen: tanda & di URL merusak perintah shell.
            shop_id = client.login(input("Tempel URL lengkap setelah redirect: "))
            print(f"Toko {shop_id} terhubung.")
        elif args.command == "orders":
            result = orders.sync(client, store, args.days)
            print(f"{result.count} order disimpan ke {settings.db_path}")
            return report(result.warnings)
        elif args.command == "products":
            result = products.sync(client, store, lambda done, total: print(
                f"{done}/{total} produk dibaca", file=sys.stderr
            ))
            show_products(store)
            print(f"\n{result.products} produk disimpan ke {settings.db_path}")
            return report(result.warnings)
        elif args.command == "export":
            for path in export.export_csv(store, config.ROOT / "export"):
                print(path)
    except (config.ConfigError, ShopeeError) as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 1
    except PermissionError as error:
        print(f"Gagal menulis {error.filename}. Tutup dulu file itu kalau sedang dibuka di Excel.", file=sys.stderr)
        return 1
    finally:
        if store:
            store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
