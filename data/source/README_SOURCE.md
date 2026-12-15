# Sumber data POS Coffee Shop Marcapada

| Item | Nilai |
|---|---|
| Sumber | Ekspor transaksi sistem POS (kasir) tiga cabang Coffee Shop Marcapada, Kalimantan Selatan |
| Berkas | `pos_marcapada_2023H1.csv` (13,7 MB, 149.116 baris, 11 kolom) |
| SHA-256 | `5b44174f199d2aa740657500e4d9ce6bd2ed4668f48676352c1bd44dbad77362` |
| Periode | 1 Januari – 30 Juni 2023 (181 hari) |
| Cabang | `store_id` 1 = Banjarmasin, 2 = Banjarbaru, 3 = Kotabaru |
| Mata uang | Rupiah (`unit_price` = harga satuan per item) |
| Format tanggal / jam | `YYYY-MM-DD` / `H:mm:ss` (WITA) |

## Kolom

| Kolom | Arti |
|---|---|
| transaction_id | Nomor transaksi POS |
| transaction_date, transaction_time | Tanggal dan jam transaksi |
| transaction_qty | Jumlah item |
| store_id, store_location | Kode dan lokasi cabang di sistem POS |
| product_id, product_category, product_type, product_detail | Identitas dan klasifikasi produk |
| unit_price | Harga satuan (Rupiah) |

## Pemakaian di pipeline
Berkas ini adalah ekspor histori POS. `python -m marcapada.cli export-pos` memecahnya menjadi
berkas harian per cabang (`POS_<KODE>_<YYYYMMDD>.csv`) di landing zone, meniru ekspor malam hari kasir.
Pipeline kemudian menerapkan aturan TR-01..TR-12, termasuk TR-09 (harga Rupiah dibulatkan ke Rp100)
dan TR-10 (pemetaan `store_id` ke kode cabang master `MCP-BJM/BJB/KTB`).

Verifikasi lineage: gabungan 543 berkas POS harian identik dengan berkas histori
(`python -m marcapada.cli verify-split`) dan total pendapatan DWH = total `qty × unit_price` berkas
histori, Rp6.988.123.300 (`scripts/validate_dw.py`, query V05).
