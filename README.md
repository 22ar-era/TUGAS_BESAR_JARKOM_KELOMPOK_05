# PBL 2 Jaringan Komputer — File Transfer TCP vs UDP (Kelompok 5)

## Deskripsi Singkat

Proyek ini merupakan implementasi dan evaluasi kinerja layanan **File Transfer (Application Layer)** yang dijalankan di atas dua protokol Transport Layer berbeda, yaitu **TCP (`socket.SOCK_STREAM`)** dan **UDP (`socket.SOCK_DGRAM`)**, menggunakan beban kerja (*workload*) dan struktur header aplikasi yang identik.

Aplikasi dibangun menggunakan **Python 3** (100% *standard library*, tanpa instalasi pustaka eksternal) dengan antarmuka grafis **Tkinter**, pemisahan modul inti socket (`tcp_core.py` & `udp_core.py`), fitur pemilihan antarmuka jaringan (**LAN Ethernet** / **Wi-Fi**), verifikasi integritas berkas otomatis berbasis **SHA-256**, pencatatan metrik ke CSV, serta pengujian paket secara *apple-to-apple* menggunakan **Wireshark**.

- **Mata Kuliah:** Jaringan Komputer (Proyek Akhir : Project Based Learning 2)
- **Dosen Pengampu:** Reza Andria Siregar, S.T., M.Kom.
- **Institusi:** Program Studi Teknik Informatika, Fakultas Ilmu Komputer, Universitas Brawijaya (2026)

---

## Anggota Kelompok 5

| No | Nama | NIM |
| :---: | :--- | :---: |
| 1 | MUHAMMAD REYHAN SETYA ARDIANSYAH | 255150207111052 |
| 2 | MUHAMMAD ZAKI ARIF EFENDI | 255150207111066 |
| 3 | ARIQ DWI ANUGRAH | 255150207111053 |
| 4 | RAFI ANANTA ADI | 255150201111032 |
| 5 | DIKARDO SIAHAAN | 255150200111040 |
| 6 | ACHMAD HUJAIRI | 255150200111042 |

---

## Struktur Proyek

```text
TUGAS_BESAR_JARKOM_KELOMPOK_05/
├── README.md                  # Dokumentasi utama repositori
├── src/
│   ├── protocol.py            # Header aplikasi 8 B, deteksi interface LAN/Wi-Fi, SHA-256, & CSV
│   ├── tcp_core.py            # Implementasi Server, Client, & RTT Probe TCP (SOCK_STREAM)
│   ├── udp_core.py            # Implementasi Server, Client, & RTT Probe UDP (SOCK_DGRAM)
│   ├── gui_app.py             # Aplikasi GUI berbasis Tkinter (Client, Server, & Panduan)
│   ├── cli.py                 # Alternatif eksekusi melalui terminal (CLI)
│   ├── generate_file.py       # Pembuat berkas uji deterministik (100 KB, 1 MB, 5 MB, 10 MB)
│   ├── generate_charts.py     # Generator diagram & grafik perbandingan performa
│   └── README.md              # Panduan singkat di dalam folder src/
├── results/
│   └── test_results.csv       # Catatan data metrik pengujian aktual
└── docs/
    ├── topologi_pbl2_jarkom.drawio
    ├── grafik_overhead_header.png
    └── grafik_performa_eksperimen.png
```

---

## Cara Penggunaan

### Prasyarat
- **Python 3.10+** (tidak memerlukan `pip install` karena seluruh modul berasal dari *standard library* Python).
- **Wireshark** (untuk pengamatan dan perekaman trafik paket `.pcapng`).

### 1. Menjalankan Aplikasi (Mode GUI — Direkomendasikan)
Salin proyek ini ke kedua perangkat (**Laptop A** sebagai Server dan **Laptop B** sebagai Client), lalu jalankan di terminal/PowerShell masing-masing:

```powershell
python src/gui_app.py
```

### 2. Langkah Pengujian 2 Laptop (Wi-Fi Hotspot HP atau Kabel LAN)
1. **Hubungkan kedua laptop** ke jaringan yang sama (Wi-Fi Mobile Hotspot smartphone atau kabel LAN Ethernet dengan IP statis pada subnet yang sama).
2. Di pojok kanan atas aplikasi, klik **Refresh Interface**, lalu pilih antarmuka **`[Wi-Fi]`** atau **`[LAN]`** pada dropdown **Interface** di kedua laptop.
3. *(Khusus Laptop A / Server)* Jika Windows Firewall memblokir koneksi masuk, izinkan Python atau buka port **TCP `5001`** dan **UDP `5002`**.
4. **Siapkan berkas uji:** Pada Tab **Client** di Laptop B, klik **"Buat File Uji (100KB–10MB)"**.
5. **Uji TCP (`SOCK_STREAM`, Port `5001`):**
   - Laptop A (Tab **Server**): Pilih **TCP** → klik **Jalankan Server**.
   - Laptop B (**Wireshark**): Mulai capture pada interface `Wi-Fi` / `Ethernet`.
   - Laptop B (Tab **Client**): Pilih **TCP** → isi **IP Server Tujuan** → pilih berkas (misal `test_10MB.bin`) → klik **Kirim File**.
   - Hentikan Wireshark, filter `tcp.port == 5001`, lalu ekspor (*Export Specified Packets → Displayed*) sebagai `capture_tcp.pcapng`.
6. **Uji UDP (`SOCK_DGRAM`, Port `5002`):**
   - Laptop A: Klik **Hentikan Server** → ganti ke **UDP** (port `5002`) → klik **Jalankan Server**.
   - Laptop B: Mulai capture Wireshark baru → pilih **UDP** (delay `0 µs`) & berkas yang sama persis → klik **Kirim File**.
   - Hentikan Wireshark, filter `udp.port == 5002`, lalu ekspor sebagai `capture_udp.pcapng`.
7. Seluruh hasil pengukuran (durasi, throughput, packet loss, handshake RTT, dan status SHA-256) otomatis tersimpan di `results/test_results.csv`.

### 3. Menjalankan Aplikasi (Mode CLI — Opsional)

```powershell
# Buat file uji (100 KB, 1 MB, 5 MB, 10 MB)
python src/generate_file.py

# Jalankan Server (Laptop A)
python src/cli.py server --proto tcp --port 5001
python src/cli.py server --proto udp --port 5002

# Kirim File (Laptop B)
python src/cli.py client --proto tcp --host <IP_SERVER> --file test_files/test_10MB.bin
python src/cli.py client --proto udp --host <IP_SERVER> --file test_files/test_10MB.bin --delay-us 0

# Uji RTT (5x Probe)
python src/cli.py rtt --proto tcp --host <IP_SERVER>
python src/cli.py rtt --proto udp --host <IP_SERVER>
```


---

## Filter Wireshark yang Digunakan

| Tujuan Pengamatan | Display Filter Wireshark |
| :--- | :--- |
| Seluruh trafik TCP aplikasi | `tcp.port == 5001` |
| 3-Way Handshake & 4-Way Termination | `tcp.port == 5001 && (tcp.flags.syn == 1 \|\| tcp.flags.fin == 1)` |
| Deteksi Retransmission & Duplicate ACK | `tcp.port == 5001 && (tcp.analysis.retransmission \|\| tcp.analysis.duplicate_ack)` |
| Seluruh trafik UDP aplikasi | `udp.port == 5002` |

---

## Ringkasan Hasil Pengujian (`test_10MB.bin`)

Pengujian dilakukan pada topologi **2 Laptop via Mobile Hotspot Wi-Fi (`10.60.176.173` → `10.60.176.200`)** menggunakan berkas uji identik **`test_10MB.bin`** (`10.485.760 B`, `10.240 chunk @ 1024 B`):

| Skenario Pengujian | Durasi | Throughput Efektif | Handshake | Packet Loss | Integritas (SHA-256) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **TCP (`SOCK_STREAM`, Port 5001)** | `10,8228 s` | `7,7508 Mbps` (`946,15 KB/s`) | `81,62 ms` | `0 / 10.240 (0,00%)` | **UTUH (VALID)** |
| **UDP Stabil (`SOCK_DGRAM`, Port 5002)** | `8,5346 s` | `9,8290 Mbps` (`1.199,83 KB/s`) | `0 ms` | `0 / 10.240 (0,00%)` | **UTUH (VALID)** |
| **UDP Terjadi Loss (`SOCK_DGRAM`, Port 5002)** | `12,4265 s` | `6,7315 Mbps` (`821,71 KB/s`) | `0 ms` | `29 / 10.240 (0,28%)` | **RUSAK (CORRUPT)** |

### Visualisasi Grafik

![Perbandingan Overhead Header TCP vs UDP](docs/grafik_overhead_header.png)

![Perbandingan Kinerja Aktual File Transfer TCP vs UDP](docs/grafik_performa_eksperimen.png)

