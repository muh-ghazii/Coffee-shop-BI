# Black Box Testing Dashboard BI Marcapada

Draf bahan laporan. Usulan letak: ringkasan di Subbab 3.11 Pengujian Sistem (tambah satu
baris pada Tabel 3.8), tabel rincian di Bab IV, dan tangkapan layar di Lampiran.
Seluruh angka berasal dari eksekusi 10 Desember 2026. Berkas bukti:

| Berkas | Isi |
|---|---|
| `reports/evidence/blackbox_dashboard_putaran1.json` / `.md` | Putaran 1, sebelum perbaikan (20 kasus) |
| `reports/evidence/blackbox_dashboard.json` / `.md` | Putaran 2, sesudah perbaikan (22 kasus) |
| `reports/figures/blackbox/*.jpg` | Tangkapan layar uji manual di browser |
| `scripts/blackbox_dashboard.py` | Skrip pengujian (dapat dijalankan ulang) |

## 1. Tujuan dan ruang lingkup

Black box testing menguji dashboard dari sudut pandang pengguna: penguji hanya memberi
input lewat elemen yang terlihat (filter Cabang, Rentang tanggal, Kategori produk, dan
pilihan tab), lalu membandingkan output yang tampil (KPI, grafik, tabel, teks insight,
pesan) dengan hasil yang diharapkan. Struktur kode tidak dipakai untuk menentukan lulus
atau gagal. Pengujian ini melengkapi unit test (white box) pada `tests/test_core.py`.

Objek uji: `dashboard/app.py` (Streamlit) yang terhubung ke PostgreSQL dengan role
`bi_reader`, dijalankan melalui Docker Compose di laptop pengembang (Windows 11, Docker
Desktop, engine 29.2.1).

## 2. Metode

- **Teknik perancangan kasus:** *equivalence partitioning* (EP), yaitu membagi input ke
  dalam kelas yang diperlakukan sama (satu cabang, sebagian cabang, semua cabang), dan
  *boundary value analysis* (BVA), yaitu menguji nilai batas (tanggal pertama 01-01-2023,
  tanggal terakhir 30-06-2023, filter kosong, tanggal di luar rentang data).
- **Oracle (sumber nilai harapan):** query terpisah langsung ke tabel fakta atomik
  `dw.fact_sales` beserta dimensinya, serta tabel `ml.*` dan `ops.*`. Dashboard membaca
  view `mart`, sehingga kecocokan angka sekaligus menguji kebenaran lapisan mart dan
  logika tampilan.
- **Eksekusi:** kasus otomatis dijalankan dengan `streamlit.testing.v1.AppTest`, yang
  menjalankan dashboard dan mengubah widget seperti pengguna. BB-18 diuji manual di
  browser karena validasi ketik pada komponen kalender hanya terjadi di sisi browser.
  Beberapa kasus juga diulang manual di browser sebagai bukti visual.
- **Kriteria lulus:** hasil aktual sama dengan hasil yang diharapkan dan tidak ada
  exception yang tampil.
- **Dua putaran:** putaran 1 menemukan cacat, cacat diperbaiki, lalu putaran 2 menjalankan
  ulang seluruh kasus (uji regresi) ditambah kasus baru untuk perilaku yang diubah.

Perintah reproduksi (dari folder repositori, layanan Compose aktif):

```bash
docker compose run --rm --no-deps -v "$PWD:/work" -w /work -e PYTHONPATH=/work/src \
  dashboard python scripts/blackbox_dashboard.py
```

## 3. Putaran 1 (sebelum perbaikan)

**20 kasus: 18 berhasil, 2 gagal.**

| ID | Skenario | Hasil yang diharapkan | Hasil aktual | Status |
|---|---|---|---|---|
| BB-12 | Pilih kategori Coffee saja, lalu lihat KPI | Total pendapatan berubah menjadi pendapatan Coffee | Total pendapatan tetap Rp6,99 M (semua kategori) | **Gagal** |
| BB-16 | Pilih cabang Banjarmasin saja, lalu baca insight | Insight tidak lagi menyatakan porsi tiap cabang ±33% | Teks "porsi pendapatan tiap cabang ±33%" tetap tampil, padahal donat menunjukkan Banjarmasin 100% | **Gagal** |

Kasus lain berhasil. Catatan kegunaan dari putaran 1: saat semua cabang dikosongkan
(BB-04) dashboard tidak memberi pesan apa pun dan hanya menampilkan KPI Rp0, dan saat
rentang tanggal belum lengkap (BB-08) dashboard diam-diam kembali ke seluruh periode.

Saat membaca kode untuk memperbaiki BB-16, ditemukan satu cacat laten: teks "transaksi
naik X%" ternyata memakai angka pertumbuhan **pendapatan**. BB-19 lolos pada putaran 1
hanya karena pada filter bawaan kedua angka kebetulan sama-sama dibulatkan menjadi 104%
(pendapatan 103,8%, transaksi 104,18%). Untuk satu cabang, misalnya Banjarmasin, versi lama
akan menulis 105% (pertumbuhan pendapatan 104,7%), padahal pertumbuhan transaksinya
105,71% (dibulatkan 106%). Kasus BB-21 ditambahkan untuk menutup celah ini.

## 4. Perbaikan

| Cacat | Perbaikan pada `dashboard/app.py` |
|---|---|
| BB-12: filter kategori tidak memengaruhi KPI | Jika sebagian kategori dipilih, angka harian dihitung ulang dari `mart.product_daily` (grain produk–cabang–hari) untuk kategori terpilih, sehingga KPI, tren mingguan, donat, dan pola hari ikut terfilter. Keterangan ditampilkan bahwa pola per jam dan prakiraan tetap mencakup semua kategori, karena data per jam tidak dipisah per kategori. |
| BB-16: insight porsi cabang ditulis tetap di kode | Porsi dihitung dari data terfilter. Jika selisih porsi terbesar dan terkecil ≤ 5 poin, ditampilkan "Cabang seimbang"; jika lebih, "Cabang tidak seimbang". Jika hanya satu cabang dipilih, insight meminta pengguna memilih dua cabang atau lebih. |
| Laten: "transaksi naik" memakai pertumbuhan pendapatan | Dihitung dari jumlah transaksi bulan pertama dan terakhir. Jika rentang kurang dari dua bulan, insight menyatakan bahwa pertumbuhan belum dapat dihitung. |
| Kegunaan BB-04, BB-11, BB-08 | Muncul peringatan "Pilih minimal satu cabang/kategori" dan halaman berhenti dirender; muncul info bila rentang tanggal belum lengkap. |

## 5. Putaran 2 (sesudah perbaikan)

**22 kasus: 22 berhasil, 0 gagal.** Harapan BB-04, BB-08, BB-11, BB-12, BB-16, dan BB-17
diperketat sesuai perilaku baru; BB-21 dan BB-22 adalah kasus baru.

| ID | Fitur | Skenario | Teknik | Input | Hasil yang diharapkan | Hasil aktual | Status |
|---|---|---|---|---|---|---|---|
| BB-01 | Halaman utama | Membuka dashboard dengan filter bawaan | EP | 3 cabang; 01-01-2023 s.d. 30-06-2023; 9 kategori | Judul, 5 tab, dan 5 KPI tampil; KPI sama dengan DWH | 5 tab; Rp6,99 M; 149.116 transaksi; 214.470 unit; Rp46.864/transaksi; pertumbuhan 103,8%; sama dengan oracle | Berhasil |
| BB-02 | Filter cabang | Memilih satu cabang | EP | Banjarmasin | KPI dan donat hanya Banjarmasin | Rp2,37 M; 50.735 transaksi; donat hanya Banjarmasin; sama dengan oracle | Berhasil |
| BB-03 | Filter cabang | Memilih dua cabang | EP | Banjarbaru, Kotabaru | KPI gabungan dua cabang | Rp4,62 M; 98.381 transaksi; sama dengan oracle | Berhasil |
| BB-04 | Filter cabang | Mengosongkan semua cabang | BVA | (kosong) | Tidak error; muncul pesan memilih minimal satu cabang | Muncul peringatan "Pilih minimal satu cabang…"; KPI dan grafik tidak ditampilkan | Berhasil |
| BB-05 | Filter tanggal | Satu hari, batas bawah | BVA | 01-01-2023 s.d. 01-01-2023 | KPI = penjualan 1 Januari | Rp25,1 jt; 550 transaksi; sama dengan oracle | Berhasil |
| BB-06 | Filter tanggal | Satu hari, batas atas | BVA | 30-06-2023 s.d. 30-06-2023 | KPI = penjualan 30 Juni | Rp54,8 jt; 1.095 transaksi; sama dengan oracle | Berhasil |
| BB-07 | Filter tanggal | Satu bulan di tengah periode | EP | 01-03-2023 s.d. 31-03-2023 | KPI = penjualan Maret | Rp988,3 jt; 21.229 transaksi; sama dengan oracle | Berhasil |
| BB-08 | Filter tanggal | Baru memilih tanggal awal | EP | 01-03-2023 s.d. (kosong) | Tidak error; ada info rentang belum lengkap | Muncul info "Rentang tanggal belum lengkap…"; sementara tampil seluruh periode | Berhasil |
| BB-09 | Filter kategori | Satu kategori pada grafik produk | EP | Coffee | Grafik kategori dan 10 produk teratas hanya Coffee | Hanya Coffee | Berhasil |
| BB-10 | Filter kategori | Dua kategori pada grafik produk | EP | Tea, Bakery | Grafik hanya Tea dan Bakery | Hanya Tea dan Bakery | Berhasil |
| BB-11 | Filter kategori | Mengosongkan semua kategori | BVA | (kosong) | Tidak error; muncul pesan memilih minimal satu kategori | Muncul peringatan "Pilih minimal satu kategori…" | Berhasil |
| BB-12 | Filter kategori | KPI mengikuti filter kategori | EP | Coffee | Lima KPI = penjualan Coffee di DWH | Rp2,70 M; 58.416 transaksi; 89.250 unit; Rp46.212/transaksi; pertumbuhan 107,3%; sama dengan oracle | Berhasil |
| BB-13 | Tab Prakiraan & Staf | Model terpilih dan metrik (XGBoost) | EP | Filter bawaan | Nama model dan WAPE sama dengan `ml.model_registry` | M5 xgboost rasio; WAPE 24,3%; MAE 9,17; R² 0,801; sama dengan oracle | Berhasil |
| BB-14 | Tab Prakiraan & Staf | Rekomendasi barista satu cabang | EP | Kotabaru | Tabel hanya kolom Kotabaru | Hanya kolom Kotabaru | Berhasil |
| BB-15 | Tab Kesehatan Data | Jumlah run dan % cek kualitas | EP | Filter bawaan | Sama dengan tabel `ops` | 3 run; 100,0% lulus; sama dengan oracle | Berhasil |
| BB-16 | Insight | Insight mengikuti cabang terpilih | EP | Banjarmasin | Tidak menyatakan ±33%; menyebut hanya satu cabang dipilih | Insight "Perbandingan cabang: hanya satu cabang dipilih…" | Berhasil |
| BB-17 | Kombinasi filter | Tiga filter pada batas atas | BVA | Banjarbaru; 30-06-2023; Bakery | KPI = penjualan Bakery Banjarbaru 30 Juni | Rp2,0 jt; 54 transaksi; 57 unit; sama dengan oracle | Berhasil |
| BB-18 | Filter tanggal | Mengetik tanggal di luar rentang (manual) | BVA | 01-12-2022 s.d. 30-06-2023 | Input ditolak; tidak error | Input ditolak; rentang tetap 01-01-2023 s.d. 30-06-2023 | Berhasil |
| BB-19 | Insight | Angka "transaksi naik", filter bawaan | EP | Filter bawaan | Sama dengan pertumbuhan transaksi Jan→Jun | 104% (oracle 104,18%) | Berhasil |
| BB-20 | Tab Produk & Segmen | Segmentasi produk (K-Means) | EP | Filter bawaan | Grafik dan tabel sesuai `ml.product_cluster` | 3 segmen, 80 produk, tabel 3 baris; sama dengan oracle | Berhasil |
| BB-21 | Insight | Angka "transaksi naik", satu cabang (baru) | EP | Banjarmasin | Sama dengan pertumbuhan transaksi Banjarmasin | 106% (oracle 105,71%) | Berhasil |
| BB-22 | Insight | Porsi pendapatan tiap cabang (baru) | EP | Filter bawaan | Sama dengan perhitungan dari DWH | Banjarmasin 33,8%, Banjarbaru 33,2%, Kotabaru 32,9%; sama dengan oracle | Berhasil |

## 6. Keterbatasan

- AppTest menjalankan skrip dashboard tanpa merender grafik di browser. Tampilan visual
  diverifikasi terpisah dengan tangkapan layar (BB-01, BB-04 sebelum/sesudah, BB-13,
  BB-16/21 sebelum/sesudah, BB-18, BB-20).
- Oracle memakai database yang sama dengan dashboard. Pengujian ini membuktikan konsistensi
  tampilan dengan DWH, bukan kebenaran data sumber (yang sudah diuji melalui validasi DW dan
  cek kualitas data).
- Black box testing ini tidak mencakup uji performa dan uji penerimaan pengguna (kuesioner).
- Tangkapan layar diambil pada lebar jendela 800 px. Untuk lampiran sebaiknya diambil ulang
  dalam layar penuh.
