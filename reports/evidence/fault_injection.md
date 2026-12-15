| Kode | Skenario | Perilaku diharapkan | Hasil |
|---|---|---|---|
| F1 | API cuaca gagal (HTTP 404) | retry 3x dengan backoff 1-2-4 dtk, task DEGRADED, alert WARNING, run tidak gagal | LULUS |
| F2 | Database tidak dapat dihubungi (port salah/DB mati) | get_engine mencoba 3x (jeda 1-2-4 dtk) lalu ConnectionError; di Airflow task di-retry 2x lalu FAILED + alert | LULUS |
| F3 | Berkas corrupt (biner acak) & header salah | berkas dipindah ke quarantine/, manifest QUARANTINED, DWH tidak berubah | LULUS |
| F4 | Batch dengan 30% baris invalid | quality gate FAIL, load DWH dihentikan, alert CRITICAL, berkas ditahan | LULUS |
| F5 | Batch dengan 2% harga negatif | gate LULUS, 2% baris ke ops.quarantine_row (TR-06), sisanya dimuat | LULUS |
| F6 | Proses load crash sebelum COMMIT | transaksi ROLLBACK (DWH utuh), berkas tetap INGESTED, re-run memuat data tanpa duplikasi | LULUS |
| F7 | Berkas POS yang sama dikirim ulang | checksum SHA-256 sudah ada -> manifest DUPLICATE, DWH tidak berubah | LULUS |
| F8 | 5 transaksi duplikat di dalam berkas | duplikat dikarantina (TR-07), unique key fact_sales terjaga | LULUS |