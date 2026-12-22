from dataclasses import dataclass, field

from .client import ShopeeError

PAGE_SIZE = 100  # batas get_item_list
INFO_BATCH = 50  # batas get_item_base_info
STATUSES = ["NORMAL", "UNLIST", "BANNED", "REVIEWING"]  # tanpa produk yang sudah dihapus


@dataclass
class ProductResult:
    products: int = 0
    warnings: list = field(default_factory=list)


def _item_ids(client):
    ids = {}  # dict = unik dan tetap berurutan
    offset = 0
    while True:
        page = client.get("/api/v2/product/get_item_list", {
            "offset": offset, "page_size": PAGE_SIZE, "item_status": STATUSES,
        })["response"]
        ids.update(dict.fromkeys(item["item_id"] for item in page.get("item") or []))
        if not page.get("has_next_page"):
            return list(ids)
        if page["next_offset"] <= offset:
            raise RuntimeError("Shopee menandai masih ada halaman lagi, tapi offset tidak maju.")
        offset = page["next_offset"]


def _total(stocks):
    # Dokumentasi menyebut stok gudang Shopee bisa berupa string, mis. "-".
    return sum(int(s["stock"]) for s in stocks or [] if str(s.get("stock", "")).isdigit())


def _row(source, model_id, name, sku, status):
    """Bentuk seragam untuk varian maupun produk tanpa varian."""
    price = (source.get("price_info") or [{}])[0]
    stock = source.get("stock_info_v2") or {}
    summary = stock.get("summary_info") or {}
    return {
        "model_id": model_id,
        "model_name": name,
        "sku": sku,
        "model_status": status,
        "currency": price.get("currency"),
        "original_price": price.get("original_price"),
        "current_price": price.get("current_price"),
        "available_stock": summary.get("total_available_stock"),
        "reserved_stock": summary.get("total_reserved_stock"),
        "seller_stock": _total(stock.get("seller_stock")),
        "shopee_stock": _total(stock.get("shopee_stock")),
    }


def _models(client, item):
    if not item.get("has_model"):
        return [_row(item, 0, "", item.get("item_sku"), None)]
    data = client.get("/api/v2/product/get_model_list", {"item_id": item["item_id"]})["response"]
    tiers = data.get("tier_variation") or []
    rows = []
    for model in data.get("model") or []:
        options = [
            tier["option_list"][index]["option"]
            for tier, index in zip(tiers, model.get("tier_index") or [])
        ]
        rows.append(_row(
            model, model["model_id"], ", ".join(options),
            model.get("model_sku") or item.get("item_sku"), model.get("model_status"),
        ))
    return rows


def sync(client, store, progress=lambda done, total: None):
    """Tarik keadaan terkini semua produk; produk yang sudah tidak ada ikut dihapus dari database."""
    shop_id = client.shop_id()
    ids = _item_ids(client)
    result = ProductResult()
    products = []
    for i in range(0, len(ids), INFO_BATCH):
        batch = ids[i:i + INFO_BATCH]
        data = client.get("/api/v2/product/get_item_base_info", {
            "item_id_list": ",".join(map(str, batch)),
        })
        items = data["response"].get("item_list") or []
        missing = set(batch) - {item["item_id"] for item in items}
        for item in items:
            try:
                products.append((item, _models(client, item)))
            except ShopeeError as error:
                if error.code != "error_item_not_found":
                    raise
                missing.add(item["item_id"])
        if missing:
            result.warnings.append(
                "Detail tidak dikembalikan untuk produk: " + ", ".join(map(str, sorted(missing)))
            )
        progress(min(i + INFO_BATCH, len(ids)), len(ids))

    # Disimpan sekaligus di akhir: kalau gagal di tengah, data lama tetap utuh.
    store.save_products(shop_id, ids, products)
    result.products = len(products)
    return result
