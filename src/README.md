# File Transfer TCP vs UDP — PBL 2 Jaringan Komputer (Kelompok 5)

## Deskripsi Singkat

Aplikasi **File Transfer (Application Layer)** berbasis Python 3 dan Tkinter untuk membandingkan kinerja protokol Transport Layer **TCP (`socket.SOCK_STREAM`)** dan **UDP (`socket.SOCK_DGRAM`)** dengan beban kerja (*workload*) identik, verifikasi integritas berkas **SHA-256**, dukungan pemilihan antarmuka **LAN / Wi-Fi**, serta pengamatan paket menggunakan **Wireshark**.

- **Mata Kuliah:** Jaringan Komputer — Program Studi Teknik Informatika, FILKOM Universitas Brawijaya (2026)
- **Dosen Pengampu:** Reza Andria Siregar, S.T., M.Kom.

## Anggota Kelompok 5

| No | Nama | NIM |
| :---: | :--- | :---: |
| 1 | MUHAMMAD REYHAN SETYA ARDIANSYAH | 255150207111052 |
| 2 | MUHAMMAD ZAKI ARIF EFENDI | 255150207111066 |
| 3 | ARIQ DWI ANUGRAH | 255150207111053 |
| 4 | RAFI ANANTA ADI | 255150201111032 |
| 5 | DIKARDO SIAHAAN | 255150200111040 |
| 6 | ACHMAD HUJAIRI | 255150200111042 |

## Struktur Kode Program (`src/`)

```text
src/
├── protocol.py         # Header aplikasi 8 B, deteksi interface LAN/Wi-Fi, SHA-256, & ekspor CSV
├── tcp_core.py         # Core socket TCP (SOCK_STREAM)
├── udp_core.py         # Core socket UDP (SOCK_DGRAM)
├── gui_app.py          # Antarmuka grafis (Tkinter bawaan Python, tanpa pip install)
├── cli.py              # Alternatif eksekusi via terminal (CLI)
├── generate_file.py    # Pembuat berkas uji deterministik (100 KB, 1 MB, 5 MB, 10 MB)
├── generate_charts.py  # Pembuat grafik perbandingan performa dari CSV
└── README.md           # Panduan singkat ini
```

> **Kebutuhan Sistem:** Hanya memerlukan **Python 3.10+** (tanpa instalasi pustaka eksternal).

---

## Cara Penggunaan

### Mode GUI (Direkomendasikan)
Jalankan perintah berikut di terminal/PowerShell pada kedua laptop (Laptop A = Server, Laptop B = Client):

```powershell
python src/gui_app.py
```

1. Hubungkan kedua laptop pada segmen jaringan yang sama (**Wi-Fi Hotspot HP** atau **Kabel LAN Ethernet**).
2. Klik **Refresh Interface** di kanan atas aplikasi, lalu pilih interface **`[Wi-Fi]`** atau **`[LAN]`** di dropdown kedua laptop.
3. **Sesi TCP (Port `5001`):** Jalankan **Server TCP** di Laptop A → mulai capture Wireshark → kirim file uji (misal `test_10MB.bin`) dari Tab **Client** Laptop B → ekspor paket `tcp.port == 5001` sebagai `capture_tcp.pcapng`.
4. **Sesi UDP (Port `5002`):** Hentikan Server TCP → jalankan **Server UDP** di Laptop A → mulai capture Wireshark baru → kirim file uji yang sama persis dari Tab **Client** Laptop B → ekspor paket `udp.port == 5002` sebagai `capture_udp.pcapng`.
5. Hasil pengujian otomatis tercatat di `results/test_results.csv`.

### Mode CLI (Opsional)

```powershell
python src/generate_file.py
python src/cli.py server --proto tcp --port 5001
python src/cli.py client --proto tcp --host <IP_SERVER> --file test_files/test_10MB.bin
python src/cli.py server --proto udp --port 5002
python src/cli.py client --proto udp --host <IP_SERVER> --file test_files/test_10MB.bin --delay-us 0
```

## Filter Wireshark

- **Trafik TCP:** `tcp.port == 5001`
- **3-Way Handshake & Termination:** `tcp.port == 5001 && (tcp.flags.syn == 1 || tcp.flags.fin == 1)`
- **Retransmission & Duplicate ACK:** `tcp.port == 5001 && (tcp.analysis.retransmission || tcp.analysis.duplicate_ack)`
- **Trafik UDP:** `udp.port == 5002`
