# Catatan Shopee Open Platform (API v2)

Sumber: https://open.shopee.com (dibaca 2026-12-22). Ringkasan, bukan salinan. Cek halaman resmi sebelum mengandalkan detail; Shopee mengubah API hampir tiap minggu.

## 1. Akun dan app

| Tipe akun | Untuk | App yang bisa dibuat |
|---|---|---|
| Individual Seller | Toko sendiri, tanpa badan usaha | Seller In-house System |
| Registered Business Seller | Toko sendiri, badan usaha | Seller In-house System |
| Third-party Partner (ISV) | Melayani toko seller lain | ERP, Product, Order, Accounting, Marketing |

- Syarat seller Indonesia: Mall Seller, ATAU Managed Seller, ATAU minimal 30 order dalam 30 hari terakhir.
- Review akun Indonesia: seller 7 hari kerja, ISV 14 hari kerja.
- Alur: daftar -> profil disetujui -> Create App (dapat Test Partner ID + Key) -> uji sandbox -> Go Live (review 24 jam) -> Live Partner ID + Key.
- Maksimal 10 app per akun. Status app harus `Online` untuk produksi.
- Izin API berbeda per tipe app; lihat "API Permissions" di tiap halaman endpoint.

## 2. Host

| Lingkungan | API | Otorisasi seller |
|---|---|---|
| Produksi (global/ID) | `https://partner.shopeemobile.com` | `https://open.shopee.com/auth` |
| Sandbox (global/ID) | `https://openplatform.sandbox.test-stable.shopee.sg` | `https://open.sandbox.test-stable.shopee.com/auth` |

China dan Brasil punya host sendiri. Kredensial Test hanya untuk sandbox, Live hanya untuk produksi.

## 3. Otorisasi dan token

1. Arahkan seller ke `/auth?partner_id=..&auth_type=seller&redirect_uri=..&response_type=code&state=..`. Domain `redirect_uri` harus cocok dengan yang didaftarkan di Console.
2. Seller setuju -> redirect membawa `code` + `shop_id` (atau `main_account_id`). `code` sekali pakai, kedaluwarsa 10 menit.
3. `POST /api/v2/auth/token/get`, body `code`, `partner_id`, `shop_id` -> `access_token`, `refresh_token`, `expire_in`.
4. `POST /api/v2/auth/access_token/get`, body `refresh_token`, `partner_id`, `shop_id` -> pasangan token baru.

| Item | Masa berlaku |
|---|---|
| access_token | 4 jam (yang lama masih hidup 5 menit setelah refresh) |
| refresh_token | 30 hari, **sekali pakai** per shop/merchant |
| Otorisasi seller | maksimal 365 hari, lalu seller harus otorisasi ulang |
| timestamp / sign | 5 menit |

Implikasi: simpan token per `shop_id`; simpan refresh_token baru secara atomik; kunci (lock) proses refresh supaya dua proses tidak memakai token yang sama.

Setelah otorisasi main account, token awal sama untuk semua toko; refresh pertama per toko menghasilkan token terpisah.

## 4. Signature

`sign = hex lowercase HMAC-SHA256(key = partner_key, message = base_string)`

| Jenis API | base_string (digabung tanpa pemisah) |
|---|---|
| Public (termasuk token) | `partner_id + path + timestamp` |
| Shop | `partner_id + path + timestamp + access_token + shop_id` |
| Merchant (hanya cross-border) | `partner_id + path + timestamp + access_token + merchant_id` |

`path` tanpa host, mis. `/api/v2/shop/get_shop_info`. Body dan parameter lain tidak ikut ditandatangani. Parameter umum (`partner_id`, `timestamp`, `sign`, `access_token`, `shop_id`) selalu di query string, juga untuk POST.

Respons umum: `request_id`, `error` (kosong = sukses), `message`, biasanya `response`. Selalu cek `error` dan log `request_id`.

Error penting: `error_sign`, `invalid_acceess_token` (ejaan asli Shopee), `error_rate_limit`, `error_limit` (kuota harian, reset 00:00 UTC+8), `source_ip_undeclared`, `error_partner_key_expired`, `error_api_permission`. Angka rate limit tidak ditemukan di halaman yang dibaca; pakai backoff.

## 5. Order -> kirim -> resi

Order bisa berisi beberapa package; package adalah unit pengiriman.

Status order: `UNPAID` -> `READY_TO_SHIP` -> `PROCESSED` -> `SHIPPED` -> `TO_CONFIRM_RECEIVE` -> `COMPLETED`. Cabang: `PENDING`, `RETRY_SHIP`, `IN_CANCEL`, `CANCELLED`, `TO_RETURN`.

1. `GET order/get_order_list`: `time_range_field` (create_time/update_time), rentang maks 15 hari, `page_size` 1-100, `cursor`.
2. `GET order/get_order_detail`: `order_sn_list` maks 50. Banyak field hanya muncul bila diminta lewat `response_optional_fields`.
3. `POST order/search_package_list`: disarankan untuk daftar siap kirim (`package_status=2`).
4. `GET logistics/get_shipping_parameter` -> `info_needed` menentukan pickup / dropoff / non_integrated.
5. `POST logistics/ship_order`, atau `mass_ship_order` (maks 50 package, channel dan gudang sama).
6. `GET logistics/get_tracking_number`: nomor resi bisa terlambat muncul; pakai push code 4.
7. Cetak resi (alur baru): `get_shipping_document_parameter` -> `create_shipping_document_job` (maks 600 package) -> `get_shipping_document_job_status` -> `download_shipping_document_job_filelink` (link 30 menit).

Jangan pakai alur lama `create_shipping_document` / `download_shipping_document` untuk kode baru; migrasi diminta selesai Q2 2027.

## 6. Produk, stok, harga

- Daftar: `product/get_item_list` (maks 100/halaman) -> `get_item_base_info` (maks 50 item) -> `get_model_list` untuk varian.
- `update_stock` dan `update_price`: satu `item_id` per panggilan, 1-50 model. `model_id` 0 = tanpa varian.
- Hanya `seller_stock` yang bisa diubah; stok gudang Shopee tidak. Stok tidak boleh di bawah reserved stock.
- Indonesia: harga bilangan bulat; `original_price` adalah harga sebelum pajak (`inflated_price_*` = termasuk pajak); rasio harga varian termahal/termurah maks 7x. Harga tidak bisa diubah saat ikut promo tertentu.
- Buat produk: unggah gambar (`media_space/upload_image`, maks 10MB, JPG/PNG) -> kategori leaf -> atribut wajib -> brand -> channel logistik -> `add_item` -> `init_tier_variation`.

## 7. Keuangan

`payment/get_escrow_detail` (rincian per order), `get_escrow_list` (dana yang dilepas per periode, maks 100/halaman), `get_wallet_transaction_list` (mutasi saldo, rentang maks 15 hari), `get_income_*`.

## 8. Push (webhook)

- Verifikasi: header `Authorization` = HMAC-SHA256(partner_key, `callback_url + "|" + raw_body`). Pakai body mentah, jangan JSON yang diserialisasi ulang.
- Balas 2xx dengan body kosong dalam 3 detik; proses di antrean.
- Retry (order_status dan reserved_stock): 300, 1800, 10800 detik. Urutan tidak dijamin dan bisa duplikat, jadi handler harus idempoten.
- Jika >600 push dalam 6 jam dan sukses <70%: email peringatan; <30%: langganan dimatikan.
- Push hanya sinyal; ambil data final lewat API. Pesan gagal: `push/get_lost_push_message` + `confirm_consumed_lost_push_message`.

| Code | Peristiwa | Code | Peristiwa |
|---|---|---|---|
| 1 | Toko diotorisasi | 12 | Otorisasi segera habis (H-7) |
| 2 | Otorisasi dicabut | 15 | Status dokumen resi |
| 3 | Status order | 16 | Pelanggaran item |
| 4 | Nomor resi | 22 | Harga item berubah |
| 7 | Promosi item | 28 | Penalti toko |
| 8 | Reserved stock | 29 | Update retur |
| 9 | Update promosi | 30 | Status fulfillment package |
| 10 | Chat | 47 | Info package |

## 9. Data pembeli (PII)

- Nama, telepon, email, alamat **dimasking secara default**.
- Untuk membukanya: aktifkan PII Necessity Declaration di Console dan daftarkan IP server. Setelah ON, hanya IP terdaftar yang bisa memanggil OpenAPI, jadi server butuh IP statis.
- Laporan penetration test: menurut Developer Guide wajib untuk ISV yang melayani TH, MY, SG, VN, PH serta CNCB/HKCB; Indonesia tidak disebut. Namun pengumuman 2026-10-16 menulis syarat ini untuk ISV secara umum. Konfirmasi ke Shopee bila jadi ISV.

## 10. Perubahan terbaru

- Sejak 2026-11-02: saat campaign, `get_order_list` / `search_package_list` bisa basi dan mengembalikan `warning`; pakai `order/get_shipment_list`.
- 2026-12-04: `order/download_seller_invoice_doc` untuk Mart/Outlet Indonesia.
- Sejak 2026-12-14: tiket lewat email ditutup; lewat AI Assistant lalu form tiket.

## 11. Peta modul (jumlah endpoint)

Product 65, Logistics 50, AMS/afiliasi 36, GlobalProduct 33, Ads 25, Livestream 25, Order 23, Video 18, FirstMile 18, Payment 18, Returns 15, Add-On Deal 14, Discount 12, FBS 12, ShopFlashSale 11, BrandPortal 11, Bundle Deal 10, Shop 9, ShopCategory 7, Merchant 6, MediaSpace 6, Media 6, Voucher 6, Follow Prize 6, AccountHealth 6, Public 6, SBS 6, Buybox 5 (BR), TopPicks 4, Push 4, Installation 2, BusinessInsights 1 (BR).

Chat API disebut tersedia untuk Seller In-house System, tetapi tidak ada di daftar modul publik.

## 12. Tautan

- Auth: https://open.shopee.com/developer-guide/20
- API calls + sign: https://open.shopee.com/developer-guide/16
- Push: https://open.shopee.com/developer-guide/18
- Order: https://open.shopee.com/developer-guide/229
- Stok/harga: https://open.shopee.com/developer-guide/223
- Sandbox v2: https://open.shopee.com/developer-guide/644
- Definisi status: https://open.shopee.com/developer-guide/31
- Referensi endpoint: `https://open.shopee.com/documents/v2/<nama_api>?module=<id>&type=1`
- Pengumuman: https://open.shopee.com/announcements
