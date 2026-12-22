import argparse
import sys

from . import config, orders
from .client import Client, ShopeeError
from .store import Store


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("minimal 1")
    return number


def main():
    parser = argparse.ArgumentParser(prog="python -m shopee")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("login-url", help="buat link untuk menghubungkan toko")
    commands.add_parser("login", help="simpan token dari URL hasil redirect")
    sync = commands.add_parser("orders", help="tarik order terbaru")
    sync.add_argument("--days", type=positive, help="tarik minimal N hari ke belakang")
    commands.add_parser("export", help="simpan order ke CSV")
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
            for warning in result.warnings:
                print(f"PERINGATAN: {warning}", file=sys.stderr)
            if result.warnings:
                print("Hasil mungkin belum lengkap; jalankan lagi nanti.", file=sys.stderr)
                return 2
        elif args.command == "export":
            for path in orders.export_csv(store, config.ROOT / "export"):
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
