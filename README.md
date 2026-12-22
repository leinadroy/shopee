# Shopee: tarik order dan produk toko sendiri

Program baris perintah untuk menarik order dan daftar produk dari toko Shopee milik sendiri lewat [Shopee Open API v2](https://open.shopee.com/), menyimpannya ke SQLite, dan mengekspornya ke CSV.

Program ini hanya membaca data dan tidak mengubah apa pun di toko.

> **Status:** lulus tes terhadap server Shopee tiruan. Belum diuji ke sandbox atau toko asli.
>
> Proyek pribadi, tidak berafiliasi dengan Shopee.

## Fitur

- Menghubungkan toko lewat link otorisasi Shopee, dengan pembaruan token otomatis saat program dijalankan.
- Menarik order baru dan yang berubah sejak sinkron terakhir, tanpa data dobel.
- Menarik daftar produk beserta varian, SKU, harga, dan stok.
- Mengulang otomatis saat terkena rate limit atau gangguan server.
- Mengekspor ke CSV yang bisa dibuka di Excel.
- Tidak menarik nama, telepon, dan alamat pembeli.

## Kebutuhan

- Python 3.10 atau lebih baru, tanpa paket tambahan.
- Akun developer Shopee yang sudah disetujui, dengan app tipe **Seller In-house System**.

## Persiapan (sekali saja)

1. Salin `.env.example` menjadi `.env`, lalu isi:

   | Variabel | Isi |
   |---|---|
   | `SHOPEE_ENV` | `sandbox` (Test Partner ID/Key) atau `live` (Live Partner ID/Key) |
   | `SHOPEE_PARTNER_ID` | Partner ID dari Shopee Console |
   | `SHOPEE_PARTNER_KEY` | Partner Key dari Shopee Console |
   | `SHOPEE_REDIRECT_URL` | URL tujuan setelah otorisasi; domainnya harus sama dengan yang didaftarkan di Console |

2. Jalankan `python -m shopee login-url`, buka linknya, login dengan akun toko, lalu setujui.
3. Jalankan `python -m shopee login`, lalu tempel URL di address bar setelah redirect. URL berlaku 10 menit dan sekali pakai.

## Pemakaian

| Perintah | Fungsi |
|---|---|
| `python -m shopee orders` | Tarik order baru/berubah sejak sinkron terakhir (pertama kali: 15 hari) |
| `python -m shopee orders --days 90` | Tarik minimal 90 hari ke belakang |
| `python -m shopee products` | Tarik semua produk dan tampilkan 30 baris pertama |
| `python -m shopee export` | Tulis `export/orders.csv` (per order), `export/order_items.csv` (per barang), dan `export/products.csv` (per varian) |

`products` selalu mengambil keadaan terbaru semua produk. Produk yang sudah dihapus dari toko ikut hilang dari database.

Data tersimpan di `data/sandbox.db` atau `data/live.db`, sesuai `SHOPEE_ENV`.

Refresh token berlaku 30 hari. Kalau program tidak dijalankan selama itu, ulangi langkah 2 dan 3 di Persiapan.

## Keamanan

`.env` berisi Partner Key, dan `data/` berisi token toko yang tidak dienkripsi. Keduanya, juga `export/`, sudah masuk `.gitignore`. Jangan dibagikan. Kalau Partner Key bocor, reset lewat Shopee Console.

## Struktur

| Lokasi | Isi |
|---|---|
| `shopee/config.py` | Membaca `.env` dan memilih host sandbox/live |
| `shopee/client.py` | Signature, otorisasi, token, dan panggilan API |
| `shopee/orders.py` | Sinkron order |
| `shopee/products.py` | Sinkron produk, varian, harga, dan stok |
| `shopee/export.py` | Ekspor CSV |
| `shopee/store.py` | Database SQLite |
| `tests/` | Tes dengan server Shopee tiruan |
| `docs/shopee-open-api-notes.md` | [Catatan Shopee Open API](docs/shopee-open-api-notes.md) |

## Tes

```
python -m unittest
```
