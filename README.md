# ERP PT Megah Abadi — Jewelry Manufacturing

Aplikasi web Enterprise Resource Planning (ERP) untuk manufaktur perhiasan berbasis **Flask** dan **MySQL**, dilengkapi autentikasi per role, pembatasan wewenang ketat antar-departemen, Dual-UoM (Gram & Pcs), kontrol kadar logam (‰) & susut produksi, *connection pooling*, serta tampilan *glassmorphism* (Dark & Light Mode).

## Modul Terintegrasi
1. **Inventory & Warehouse** — Saldo stok real-time (fisik, reservasi, tersedia), persetujuan MR -> PR, Goods Receipt & QC Kadar (±5‰), Goods Issue SPK, verifikasi susut produksi (toleransi 0.5%), dan buku mutasi stok.
2. **Production Planning** — Penerbitan SPK dengan cek BOM & reservasi otomatis, penarikan bahan baku, serta pelaporan Barang Jadi (FG) & scrap.
3. **Procurement** — Konversi Purchase Request otomatis dari gudang menjadi Purchase Order ke vendor.
4. **Sales & Distribution** — Cek Available-to-Promise (ATP), pembuatan Sales Order, pengiriman Surat Jalan, dan faktur penjualan.
5. **Finance & Accounting** — Buku jurnal umum otomatis lintas modul (GR/IR, Persediaan Bahan Baku, WIP, Barang Jadi, Scrap, Beban Susut, HPP, Piutang Usaha, dan Penjualan).

## Akun Demo Per Role
| Role | Username | Sandi Default | Wewenang Utama |
| :--- | :--- | :--- | :--- |
| Warehouse Supervisor | `spv_gudang` | `123456` | Approve MR -> PR, Approve Investigasi Susut |
| Warehouse Staff | `gudang1` | `123456` | Goods Receipt & QC Kadar, Goods Issue SPK |
| Production Staff | `produksi1` | `123456` | Rilis SPK Baru, Setor FG & Scrap |
| Purchasing Staff | `purchasing1` | `123456` | Konversi PR menjadi PO |
| Sales Staff | `sales1` | `123456` | Buat Sales Order, Kirim Barang & Faktur |
| Finance Staff | `finance1` | `123456` | Audit & Rekonsiliasi Buku Jurnal Umum |

## Menjalankan Secara Lokal
```bash
# 1. Salin template konfigurasi dan isi kredensial MySQL Anda
cp .env.example .env

# 2. Pasang dependensi
pip install -r requirements.txt

# 3. Jalankan server lokal
python run.py
```
Buka `http://127.0.0.1:5000` di browser.
