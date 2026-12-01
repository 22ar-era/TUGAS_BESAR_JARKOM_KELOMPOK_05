"""
gui_app.py
Antarmuka grafis (GUI) berbasis Tkinter untuk Aplikasi File Transfer TCP vs UDP.
Logika socket dipisahkan ke tcp_core.py dan udp_core.py agar kode inti tetap bersih
untuk dokumentasi (Bab II) dan proses transfer berjalan di background thread.
"""

import os
import re
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Dict, List, Optional

# Pastikan import modul lokal berjalan baik dari direktori manapun
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from generate_file import generate_default_suite
from protocol import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_TCP_PORT,
    DEFAULT_UDP_PORT,
    TransferMetrics,
    append_metrics_to_csv,
    list_local_ipv4_interfaces,
)
from tcp_core import TCPFileServer, measure_rtt_tcp, send_file_tcp
from udp_core import UDPFileServer, measure_rtt_udp, send_file_udp


def _extract_ip_from_choice(choice: str, default: str = "") -> str:
    """Mengambil alamat IPv4 dari teks pilihan Combobox interface."""
    text = (choice or "").strip()
    if not text or text.startswith("Auto"):
        return ""
    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", text)
    if m:
        return m.group(1)
    return text or default


class FileTransferApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PBL 2 Jarkom — File Transfer TCP (SOCK_STREAM) vs UDP (SOCK_DGRAM)")
        self.root.geometry("920x700")
        self.root.minsize(840, 640)

        self.results_csv = os.path.join(PROJECT_ROOT, "results", "test_results.csv")
        self.default_save_dir = os.path.join(PROJECT_ROOT, "received_files")
        self.default_test_dir = os.path.join(PROJECT_ROOT, "test_files")

        # State server & daftar interface
        self.server_instance: Optional[object] = None
        self.server_thread: Optional[threading.Thread] = None
        self.client_busy = False
        self.interfaces: List[Dict[str, str]] = []

        self._setup_style()
        self._build_header()
        self._build_tabs()
        self._refresh_interfaces(initial=True)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_style(self) -> None:
        style = ttk.Style()
        available = style.theme_names()
        if "vista" in available:
            style.theme_use("vista")
        elif "clam" in available:
            style.theme_use("clam")

        style.configure("Title.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("SubTitle.TLabel", font=("Segoe UI", 9), foreground="#444444")
        style.configure("MetricKey.TLabel", font=("Segoe UI", 9, "bold"), foreground="#333333")
        style.configure("MetricVal.TLabel", font=("Consolas", 10))
        style.configure("Valid.TLabel", font=("Segoe UI", 10, "bold"), foreground="#137333")
        style.configure("Corrupt.TLabel", font=("Segoe UI", 10, "bold"), foreground="#c5221f")
        style.configure("StatusOn.TLabel", font=("Segoe UI", 9, "bold"), foreground="#137333")
        style.configure("StatusOff.TLabel", font=("Segoe UI", 9, "bold"), foreground="#666666")

    def _build_header(self) -> None:
        header = ttk.Frame(self.root, padding=(12, 10, 12, 6))
        header.pack(fill=tk.X)

        left = ttk.Frame(header)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(left, text="File Transfer Benchmark — TCP vs UDP", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            left,
            text="Project Based Learning 2 • Jaringan Komputer (Application Layer & Transport Layer)",
            style="SubTitle.TLabel",
        ).pack(anchor=tk.W)

        right = ttk.Frame(header)
        right.pack(side=tk.RIGHT)
        self.local_ip_var = tk.StringVar(value="Mendeteksi interface...")
        ttk.Label(right, textvariable=self.local_ip_var, font=("Consolas", 9, "bold")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(right, text="Refresh Interface", command=self._refresh_interfaces).pack(side=tk.LEFT)

        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=12)

    def _refresh_interfaces(self, initial: bool = False) -> None:
        self.interfaces = list_local_ipv4_interfaces()

        lan_ip = next((i["ip"] for i in self.interfaces if i["kind"] == "LAN"), "-")
        wifi_ip = next((i["ip"] for i in self.interfaces if i["kind"] == "Wi-Fi"), "-")
        self.local_ip_var.set(f"LAN: {lan_ip}  |  Wi-Fi: {wifi_ip}")

        iface_labels = [i["label"] for i in self.interfaces]
        client_values = iface_labels + ["Auto (Routing OS)"]
        server_values = iface_labels + ["[ALL] Semua Interface (0.0.0.0)"]

        if hasattr(self, "client_iface_combo"):
            prev_c = self.client_iface_var.get()
            self.client_iface_combo["values"] = client_values
            if initial or prev_c not in client_values:
                # Prioritaskan LAN jika tersedia, lalu Wi-Fi, lalu Auto
                default_c = next((i["label"] for i in self.interfaces if i["kind"] in ("LAN", "Wi-Fi")), "Auto (Routing OS)")
                self.client_iface_var.set(default_c)

        if hasattr(self, "server_iface_combo"):
            prev_s = self.server_host_var.get()
            self.server_iface_combo["values"] = server_values
            if initial or prev_s not in server_values:
                default_s = next((i["label"] for i in self.interfaces if i["kind"] in ("LAN", "Wi-Fi")), "[ALL] Semua Interface (0.0.0.0)")
                self.server_host_var.set(default_s)

    def _build_tabs(self) -> None:
        self.notebook = ttk.Notebook(self.root, padding=10)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self.tab_client = ttk.Frame(self.notebook, padding=10)
        self.tab_server = ttk.Frame(self.notebook, padding=10)
        self.tab_guide = ttk.Frame(self.notebook, padding=10)

        self.notebook.add(self.tab_client, text="  Client (Pengirim)  ")
        self.notebook.add(self.tab_server, text="  Server (Penerima)  ")
        self.notebook.add(self.tab_guide, text="  Panduan Wireshark & Topologi  ")

        self._build_client_tab()
        self._build_server_tab()
        self._build_guide_tab()

    # =========================================================================
    # TAB 1: CLIENT (PENGIRIM)
    # =========================================================================
    def _build_client_tab(self) -> None:
        cfg = ttk.LabelFrame(self.tab_client, text="Konfigurasi Pengiriman", padding=10)
        cfg.pack(fill=tk.X)

        # Row 0: Protokol
        ttk.Label(cfg, text="Protokol Transport:").grid(row=0, column=0, sticky=tk.W, pady=4)
        self.client_proto_var = tk.StringVar(value="TCP")
        proto_frame = ttk.Frame(cfg)
        proto_frame.grid(row=0, column=1, columnspan=3, sticky=tk.W, pady=4)
        ttk.Radiobutton(
            proto_frame, text="TCP (SOCK_STREAM)", variable=self.client_proto_var, value="TCP",
            command=self._on_client_proto_change
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            proto_frame, text="UDP (SOCK_DGRAM)", variable=self.client_proto_var, value="UDP",
            command=self._on_client_proto_change
        ).pack(side=tk.LEFT)

        # Row 1: Pilih Interface Keluar (LAN / Wi-Fi)
        ttk.Label(cfg, text="Interface (LAN / Wi-Fi):").grid(row=1, column=0, sticky=tk.W, pady=4)
        self.client_iface_var = tk.StringVar(value="Auto (Routing OS)")
        self.client_iface_combo = ttk.Combobox(
            cfg, textvariable=self.client_iface_var, values=["Auto (Routing OS)"], width=42, state="readonly"
        )
        self.client_iface_combo.grid(row=1, column=1, columnspan=3, sticky=tk.W, pady=4)

        # Row 2: Server IP & Port
        ttk.Label(cfg, text="IP Server Tujuan:").grid(row=2, column=0, sticky=tk.W, pady=4)
        self.client_ip_var = tk.StringVar(value="192.168.50.1")
        ttk.Entry(cfg, textvariable=self.client_ip_var, width=24).grid(row=2, column=1, sticky=tk.W, padx=(0, 16), pady=4)

        ttk.Label(cfg, text="Port Server:").grid(row=2, column=2, sticky=tk.W, pady=4)
        self.client_port_var = tk.StringVar(value=str(DEFAULT_TCP_PORT))
        ttk.Entry(cfg, textvariable=self.client_port_var, width=10).grid(row=2, column=3, sticky=tk.W, pady=4)

        # Row 3: Chunk Size & UDP Pacing Delay
        ttk.Label(cfg, text="Ukuran Chunk (Byte):").grid(row=3, column=0, sticky=tk.W, pady=4)
        self.chunk_size_var = tk.StringVar(value=str(DEFAULT_CHUNK_SIZE))
        ttk.Combobox(
            cfg, textvariable=self.chunk_size_var, values=["512", "1024", "1400"], width=12, state="readonly"
        ).grid(row=3, column=1, sticky=tk.W, pady=4)

        ttk.Label(cfg, text="UDP Delay (µs):").grid(row=3, column=2, sticky=tk.W, pady=4)
        self.udp_delay_var = tk.StringVar(value="0")
        self.udp_delay_combo = ttk.Combobox(
            cfg, textvariable=self.udp_delay_var, values=["0", "100", "250", "500", "1000"], width=10
        )
        self.udp_delay_combo.grid(row=3, column=3, sticky=tk.W, pady=4)
        self.udp_delay_combo.configure(state="disabled")

        # Row 4: File Picker
        ttk.Label(cfg, text="File yang Dikirim:").grid(row=4, column=0, sticky=tk.W, pady=4)
        self.client_file_var = tk.StringVar(value="")
        file_row = ttk.Frame(cfg)
        file_row.grid(row=4, column=1, columnspan=4, sticky=tk.EW, pady=4)
        cfg.columnconfigure(4, weight=1)

        ttk.Entry(file_row, textvariable=self.client_file_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        ttk.Button(file_row, text="Pilih File...", command=self._browse_file).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(file_row, text="Buat File Uji (100KB–10MB)", command=self._generate_suite_ui).pack(side=tk.LEFT)

        # Action buttons
        actions = ttk.Frame(self.tab_client, padding=(0, 8))
        actions.pack(fill=tk.X)
        self.btn_send = ttk.Button(actions, text="Kirim File", command=self._start_send_file)
        self.btn_send.pack(side=tk.LEFT, padx=(0, 8))
        self.btn_rtt = ttk.Button(actions, text="Uji RTT (5x Probe)", command=self._start_rtt_probe)
        self.btn_rtt.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text="Bersihkan Log", command=lambda: self._clear_log(self.client_log)).pack(side=tk.RIGHT)

        # Progress bar
        prog_frame = ttk.Frame(self.tab_client)
        prog_frame.pack(fill=tk.X, pady=(0, 8))
        self.client_progress = ttk.Progressbar(prog_frame, mode="determinate")
        self.client_progress.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.client_prog_label = ttk.Label(prog_frame, text="0%", width=8, anchor=tk.E)
        self.client_prog_label.pack(side=tk.RIGHT)

        # Metrics Summary Panel
        self.client_metric_vars = self._build_metrics_panel(self.tab_client, "Hasil Metrik Pengujian Terakhir (Tersimpan Otomatis ke CSV)")

        # Log Console
        log_frame = ttk.LabelFrame(self.tab_client, text="Log Aktivitas Client", padding=6)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self.client_log = scrolledtext.ScrolledText(log_frame, height=10, font=("Consolas", 9), state=tk.DISABLED)
        self.client_log.pack(fill=tk.BOTH, expand=True)

    def _on_client_proto_change(self) -> None:
        if self.client_proto_var.get() == "TCP":
            self.client_port_var.set(str(DEFAULT_TCP_PORT))
            self.udp_delay_combo.configure(state="disabled")
        else:
            self.client_port_var.set(str(DEFAULT_UDP_PORT))
            self.udp_delay_combo.configure(state="normal")

    def _browse_file(self) -> None:
        initial = self.default_test_dir if os.path.isdir(self.default_test_dir) else PROJECT_ROOT
        path = filedialog.askopenfilename(title="Pilih File untuk Dikirim", initialdir=initial)
        if path:
            self.client_file_var.set(path)

    def _generate_suite_ui(self) -> None:
        try:
            files = generate_default_suite(self.default_test_dir)
            self._append_log(self.client_log, f"[GENERATOR] Berhasil membuat {len(files)} file uji di: {self.default_test_dir}")
            for path, size_kb, sha in files:
                self._append_log(self.client_log, f"  - {os.path.basename(path)} ({size_kb} KB) | SHA-256: {sha[:16]}...")
            if files and not self.client_file_var.get():
                self.client_file_var.set(files[1][0])  # Pilih test_1MB.bin secara default
            messagebox.showinfo(
                "File Uji Siap",
                f"4 file uji (100 KB, 1 MB, 5 MB, 10 MB) berhasil dibuat di:\n{self.default_test_dir}",
            )
        except Exception as exc:
            messagebox.showerror("Gagal Membuat File Uji", str(exc))

    def _start_send_file(self) -> None:
        if self.client_busy:
            return
        filepath = self.client_file_var.get().strip()
        if not filepath or not os.path.isfile(filepath):
            messagebox.showwarning("File Belum Dipilih", "Silakan pilih berkas yang akan dikirim terlebih dahulu.")
            return

        server_ip = self.client_ip_var.get().strip()
        source_ip = _extract_ip_from_choice(self.client_iface_var.get(), default="")
        try:
            port = int(self.client_port_var.get().strip())
            chunk_size = int(self.chunk_size_var.get().strip())
            delay_us = int(self.udp_delay_var.get().strip()) if self.client_proto_var.get() == "UDP" else 0
        except ValueError:
            messagebox.showerror("Input Tidak Valid", "Port, Chunk Size, dan UDP Delay harus berupa angka bulat.")
            return

        proto = self.client_proto_var.get()
        self.client_busy = True
        self.btn_send.configure(state=tk.DISABLED)
        self.btn_rtt.configure(state=tk.DISABLED)
        self._update_progress(self.client_progress, self.client_prog_label, 0, 1)

        def worker() -> None:
            try:
                if proto == "TCP":
                    metrics = send_file_tcp(
                        server_ip=server_ip,
                        port=port,
                        filepath=filepath,
                        chunk_size=chunk_size,
                        source_ip=source_ip,
                        on_log=lambda m: self.root.after(0, self._append_log, self.client_log, m),
                        on_progress=lambda cur, tot: self.root.after(
                            0, self._update_progress, self.client_progress, self.client_prog_label, cur, tot
                        ),
                    )
                else:
                    metrics = send_file_udp(
                        server_ip=server_ip,
                        port=port,
                        filepath=filepath,
                        chunk_size=chunk_size,
                        delay_us=delay_us,
                        source_ip=source_ip,
                        on_log=lambda m: self.root.after(0, self._append_log, self.client_log, m),
                        on_progress=lambda cur, tot: self.root.after(
                            0, self._update_progress, self.client_progress, self.client_prog_label, cur, tot
                        ),
                    )

                append_metrics_to_csv(self.results_csv, metrics)
                self.root.after(0, self._display_metrics, self.client_metric_vars, metrics)
                self.root.after(
                    0, self._append_log, self.client_log, f"[CSV] Hasil dicatat ke {self.results_csv}"
                )
            except Exception as exc:
                self.root.after(0, self._append_log, self.client_log, f"[ERROR] {exc}")
                self.root.after(0, messagebox.showerror, "Pengiriman Gagal", str(exc))
            finally:
                def unlock() -> None:
                    self.client_busy = False
                    self.btn_send.configure(state=tk.NORMAL)
                    self.btn_rtt.configure(state=tk.NORMAL)
                self.root.after(0, unlock)

        threading.Thread(target=worker, daemon=True).start()

    def _start_rtt_probe(self) -> None:
        if self.client_busy:
            return
        server_ip = self.client_ip_var.get().strip()
        source_ip = _extract_ip_from_choice(self.client_iface_var.get(), default="")
        try:
            port = int(self.client_port_var.get().strip())
        except ValueError:
            messagebox.showerror("Input Tidak Valid", "Port harus berupa angka.")
            return

        proto = self.client_proto_var.get()
        self.client_busy = True
        self.btn_send.configure(state=tk.DISABLED)
        self.btn_rtt.configure(state=tk.DISABLED)

        def worker() -> None:
            try:
                if proto == "TCP":
                    res = measure_rtt_tcp(
                        server_ip, port, count=5, source_ip=source_ip,
                        on_log=lambda m: self.root.after(0, self._append_log, self.client_log, m)
                    )
                else:
                    res = measure_rtt_udp(
                        server_ip, port, count=5, source_ip=source_ip,
                        on_log=lambda m: self.root.after(0, self._append_log, self.client_log, m)
                    )
                summary = (
                    f"[{proto} RTT SUMMARY] Min: {res['min_ms']} ms | Avg: {res['avg_ms']} ms | "
                    f"Max: {res['max_ms']} ms | Lost: {res['lost']}/5"
                )
                self.root.after(0, self._append_log, self.client_log, summary)
                self.root.after(
                    0,
                    self.client_metric_vars["rtt"].set,
                    f"Avg {res['avg_ms']} ms (Min {res['min_ms']} / Max {res['max_ms']})",
                )
            except Exception as exc:
                self.root.after(0, self._append_log, self.client_log, f"[RTT ERROR] {exc}")
                self.root.after(0, messagebox.showerror, "Uji RTT Gagal", str(exc))
            finally:
                def unlock() -> None:
                    self.client_busy = False
                    self.btn_send.configure(state=tk.NORMAL)
                    self.btn_rtt.configure(state=tk.NORMAL)
                self.root.after(0, unlock)

        threading.Thread(target=worker, daemon=True).start()

    # =========================================================================
    # TAB 2: SERVER (PENERIMA)
    # =========================================================================
    def _build_server_tab(self) -> None:
        cfg = ttk.LabelFrame(self.tab_server, text="Konfigurasi Server Penerima", padding=10)
        cfg.pack(fill=tk.X)

        ttk.Label(cfg, text="Protokol Transport:").grid(row=0, column=0, sticky=tk.W, pady=4)
        self.server_proto_var = tk.StringVar(value="TCP")
        proto_frame = ttk.Frame(cfg)
        proto_frame.grid(row=0, column=1, columnspan=3, sticky=tk.W, pady=4)
        ttk.Radiobutton(
            proto_frame, text="TCP (SOCK_STREAM)", variable=self.server_proto_var, value="TCP",
            command=self._on_server_proto_change
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            proto_frame, text="UDP (SOCK_DGRAM)", variable=self.server_proto_var, value="UDP",
            command=self._on_server_proto_change
        ).pack(side=tk.LEFT)

        ttk.Label(cfg, text="Interface Listen (LAN / Wi-Fi):").grid(row=1, column=0, sticky=tk.W, pady=4)
        self.server_host_var = tk.StringVar(value="[ALL] Semua Interface (0.0.0.0)")
        self.server_iface_combo = ttk.Combobox(
            cfg, textvariable=self.server_host_var, values=["[ALL] Semua Interface (0.0.0.0)"], width=36
        )
        self.server_iface_combo.grid(row=1, column=1, sticky=tk.W, padx=(0, 16), pady=4)

        ttk.Label(cfg, text="Listen Port:").grid(row=1, column=2, sticky=tk.W, pady=4)
        self.server_port_var = tk.StringVar(value=str(DEFAULT_TCP_PORT))
        ttk.Entry(cfg, textvariable=self.server_port_var, width=10).grid(row=1, column=3, sticky=tk.W, pady=4)

        ttk.Label(cfg, text="Folder Simpan File:").grid(row=2, column=0, sticky=tk.W, pady=4)
        self.server_dir_var = tk.StringVar(value=self.default_save_dir)
        dir_row = ttk.Frame(cfg)
        dir_row.grid(row=2, column=1, columnspan=4, sticky=tk.EW, pady=4)
        cfg.columnconfigure(4, weight=1)
        ttk.Entry(dir_row, textvariable=self.server_dir_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        ttk.Button(dir_row, text="Pilih Folder...", command=self._browse_save_dir).pack(side=tk.LEFT)

        actions = ttk.Frame(self.tab_server, padding=(0, 8))
        actions.pack(fill=tk.X)
        self.btn_start_srv = ttk.Button(actions, text="Jalankan Server", command=self._start_server)
        self.btn_start_srv.pack(side=tk.LEFT, padx=(0, 8))
        self.btn_stop_srv = ttk.Button(actions, text="Hentikan Server", command=self._stop_server, state=tk.DISABLED)
        self.btn_stop_srv.pack(side=tk.LEFT, padx=(0, 14))
        self.server_status_var = tk.StringVar(value="Status: BERHENTI")
        self.server_status_lbl = ttk.Label(actions, textvariable=self.server_status_var, style="StatusOff.TLabel")
        self.server_status_lbl.pack(side=tk.LEFT)
        ttk.Button(actions, text="Bersihkan Log", command=lambda: self._clear_log(self.server_log)).pack(side=tk.RIGHT)

        prog_frame = ttk.Frame(self.tab_server)
        prog_frame.pack(fill=tk.X, pady=(0, 8))
        self.server_progress = ttk.Progressbar(prog_frame, mode="determinate")
        self.server_progress.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.server_prog_label = ttk.Label(prog_frame, text="0%", width=8, anchor=tk.E)
        self.server_prog_label.pack(side=tk.RIGHT)

        self.server_metric_vars = self._build_metrics_panel(self.tab_server, "Metrik Penerimaan Berkas Terakhir")

        log_frame = ttk.LabelFrame(self.tab_server, text="Log Aktivitas Server", padding=6)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self.server_log = scrolledtext.ScrolledText(log_frame, height=10, font=("Consolas", 9), state=tk.DISABLED)
        self.server_log.pack(fill=tk.BOTH, expand=True)

    def _on_server_proto_change(self) -> None:
        if self.server_proto_var.get() == "TCP":
            self.server_port_var.set(str(DEFAULT_TCP_PORT))
        else:
            self.server_port_var.set(str(DEFAULT_UDP_PORT))

    def _browse_save_dir(self) -> None:
        d = filedialog.askdirectory(title="Pilih Folder Penyimpanan Server", initialdir=self.server_dir_var.get())
        if d:
            self.server_dir_var.set(d)

    def _start_server(self) -> None:
        if self.server_instance is not None:
            return
        host = _extract_ip_from_choice(self.server_host_var.get(), default="0.0.0.0") or "0.0.0.0"
        save_dir = self.server_dir_var.get().strip() or self.default_save_dir
        try:
            port = int(self.server_port_var.get().strip())
        except ValueError:
            messagebox.showerror("Port Tidak Valid", "Port harus berupa angka bulat.")
            return

        proto = self.server_proto_var.get()

        def on_complete(metrics: TransferMetrics) -> None:
            append_metrics_to_csv(self.results_csv, metrics)
            self.root.after(0, self._display_metrics, self.server_metric_vars, metrics)

        if proto == "TCP":
            self.server_instance = TCPFileServer(
                host=host,
                port=port,
                save_dir=save_dir,
                on_log=lambda m: self.root.after(0, self._append_log, self.server_log, m),
                on_progress=lambda cur, tot: self.root.after(
                    0, self._update_progress, self.server_progress, self.server_prog_label, cur, tot
                ),
                on_complete=on_complete,
            )
        else:
            self.server_instance = UDPFileServer(
                host=host,
                port=port,
                save_dir=save_dir,
                on_log=lambda m: self.root.after(0, self._append_log, self.server_log, m),
                on_progress=lambda cur, tot: self.root.after(
                    0, self._update_progress, self.server_progress, self.server_prog_label, cur, tot
                ),
                on_complete=on_complete,
            )

        self.btn_start_srv.configure(state=tk.DISABLED)
        self.btn_stop_srv.configure(state=tk.NORMAL)
        self.server_status_var.set(f"Status: AKTIF ({proto} {host}:{port})")
        self.server_status_lbl.configure(style="StatusOn.TLabel")

        def run_server() -> None:
            try:
                self.server_instance.serve_forever()
            except Exception as exc:
                self.root.after(0, self._append_log, self.server_log, f"[SERVER ERROR] {exc}")
                self.root.after(0, messagebox.showerror, "Server Error", str(exc))
            finally:
                def reset_ui() -> None:
                    self.server_instance = None
                    self.btn_start_srv.configure(state=tk.NORMAL)
                    self.btn_stop_srv.configure(state=tk.DISABLED)
                    self.server_status_var.set("Status: BERHENTI")
                    self.server_status_lbl.configure(style="StatusOff.TLabel")
                self.root.after(0, reset_ui)

        self.server_thread = threading.Thread(target=run_server, daemon=True)
        self.server_thread.start()

    def _stop_server(self) -> None:
        if self.server_instance is not None:
            self.server_instance.stop()

    # =========================================================================
    # TAB 3: PANDUAN WIRESHARK & TOPOLOGI HOTSPOT HP
    # =========================================================================
    def _build_guide_tab(self) -> None:
        guide_text = """\
PANDUAN PENGUJIAN 2 LAPTOP (KABEL LAN / Wi-Fi) & CAPTURE WIRESHARK
========================================================================

1. PILIH MODE TOPOLOGI & INTERFACE DI APLIKASI
   A. MODE KABEL LAN LANGSUNG (ETHERNET — Point-to-Point):
      - Colok kabel LAN langsung antara Laptop A dan Laptop B.
      - Buka ncpa.cpl -> Ethernet -> Properties -> IPv4 -> Set IP Statis:
          * Laptop A (Server): IP 192.168.50.1  | Subnet 255.255.255.0 (Gateway kosong)
          * Laptop B (Client): IP 192.168.50.2  | Subnet 255.255.255.0 (Gateway kosong)
      - Klik "Refresh Interface" di pojok kanan atas aplikasi, lalu pilih [LAN] Ethernet
        di dropdown Interface (Server & Client). Isi IP Server Tujuan: 192.168.50.1.
      - Di Wireshark: pilih interface Ethernet!

   B. MODE Wi-Fi / HOTSPOT HP:
      - Hubungkan Laptop A dan Laptop B ke Hotspot HP yang sama.
      - Klik "Refresh Interface", lalu pilih [Wi-Fi] pada dropdown Interface (Server & Client).
      - Isi IP Server Tujuan sesuai IP Wi-Fi Laptop A.
      - Di Wireshark: pilih interface Wi-Fi!

   C. FIREWALL WINDOWS (Laptop A / Server):
      - Jika ping atau transfer diblokir (sering terjadi pada profil Public Network LAN),
        buka PowerShell (Run as Administrator) di Laptop Server lalu jalankan:
          New-NetFirewallRule -DisplayName "PBL2-TCP-5001" -Direction Inbound -Protocol TCP -LocalPort 5001 -Action Allow
          New-NetFirewallRule -DisplayName "PBL2-UDP-5002" -Direction Inbound -Protocol UDP -LocalPort 5002 -Action Allow
          New-NetFirewallRule -DisplayName "PBL2-ICMP-Ping" -Direction Inbound -Protocol ICMPv4 -IcmpType 8 -Action Allow

2. FILTER WIRESHARK YANG WAJIB DIGUNAKAN (Bab III)
   - Filter saat uji TCP:
       tcp.port == 5001
   - Filter melihat 3-Way Handshake & Termination (TCP):
       tcp.port == 5001 && (tcp.flags.syn == 1 || tcp.flags.fin == 1)
   - Filter melihat Retransmission / Packet Loss (TCP):
       tcp.port == 5001 && tcp.analysis.retransmission
   - Filter saat uji UDP:
       udp.port == 5002

3. SKENARIO PENGUJIAN APPLE-TO-APPLE (Bab III & IV)
   - Klik "Buat File Uji (100KB–10MB)" di Tab Client.
   - Uji 1 (TCP): Jalankan Server TCP (port 5001) di Laptop A, mulai capture Wireshark
     (simpan sebagai capture_tcp.pcapng), lalu kirim file (misal 1 MB / 5 MB) dari Laptop B.
   - Uji 2 (UDP): Hentikan Server TCP, ganti ke Server UDP (port 5002) di Laptop A,
     mulai capture Wireshark baru (simpan sebagai capture_udp.pcapng), kirim FILE YANG SAMA.
   - Gunakan tombol "Uji RTT (5x Probe)" pada TCP dan UDP untuk data RTT aplikasi.
   - Semua hasil otomatis tersimpan di folder:  results/test_results.csv
"""
        box = scrolledtext.ScrolledText(self.tab_guide, font=("Consolas", 10), wrap=tk.WORD)
        box.pack(fill=tk.BOTH, expand=True)
        box.insert(tk.END, guide_text)
        box.configure(state=tk.DISABLED)

    # =========================================================================
    # SHARED HELPERS
    # =========================================================================
    def _build_metrics_panel(self, parent: ttk.Frame, title: str) -> dict:
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.pack(fill=tk.X)

        vars_dict = {
            "proto": tk.StringVar(value="-"),
            "duration": tk.StringVar(value="-"),
            "throughput": tk.StringVar(value="-"),
            "rtt": tk.StringVar(value="-"),
            "loss": tk.StringVar(value="-"),
            "overhead": tk.StringVar(value="-"),
            "integrity": tk.StringVar(value="-"),
            "sha": tk.StringVar(value="-"),
        }

        fields = [
            ("Protokol / File:", "proto", 0, 0),
            ("Durasi Transfer:", "duration", 0, 2),
            ("Throughput Efektif:", "throughput", 1, 0),
            ("RTT / Handshake:", "rtt", 1, 2),
            ("Packet Loss / OOO:", "loss", 2, 0),
            ("Est. Header Overhead:", "overhead", 2, 2),
            ("Integritas Data:", "integrity", 3, 0),
            ("SHA-256 Diterima:", "sha", 3, 2),
        ]

        integrity_lbl = None
        for label_text, key, r, c in fields:
            ttk.Label(frame, text=label_text, style="MetricKey.TLabel").grid(row=r, column=c, sticky=tk.W, padx=(0, 6), pady=2)
            lbl = ttk.Label(frame, textvariable=vars_dict[key], style="MetricVal.TLabel")
            lbl.grid(row=r, column=c + 1, sticky=tk.W, padx=(0, 20), pady=2)
            if key == "integrity":
                integrity_lbl = lbl

        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(3, weight=1)
        vars_dict["_integrity_lbl"] = integrity_lbl
        return vars_dict

    def _display_metrics(self, mv: dict, m: TransferMetrics) -> None:
        mv["proto"].set(f"{m.protocol} | {m.filename} ({m.expected_bytes:,} B)")
        mv["duration"].set(f"{m.duration_sec:.4f} detik")
        mv["throughput"].set(f"{m.throughput_mbps:.3f} Mbps ({m.throughput_kbps:.1f} KB/s)")
        if m.protocol == "TCP" and m.connect_rtt_ms > 0:
            mv["rtt"].set(f"Handshake {m.connect_rtt_ms:.2f} ms")
        elif m.protocol == "UDP":
            mv["rtt"].set("0 ms (Connectionless)")
        mv["loss"].set(
            f"{m.lost_chunks}/{m.expected_chunks} ({m.packet_loss_pct:.2f}%) | OOO: {m.out_of_order_chunks}"
        )
        mv["overhead"].set(f"{m.transport_header_bytes} B transport ({m.header_overhead_pct:.2f}% total/pkt)")
        mv["sha"].set(f"{m.actual_sha256[:24]}..." if len(m.actual_sha256) > 24 else m.actual_sha256)

        lbl = mv["_integrity_lbl"]
        if m.integrity_ok:
            mv["integrity"].set("UTUH (VALID — SHA-256 Cocok)")
            lbl.configure(style="Valid.TLabel")
        else:
            mv["integrity"].set("RUSAK (CORRUPT — Data Hilang/Beda)")
            lbl.configure(style="Corrupt.TLabel")

    def _update_progress(self, bar: ttk.Progressbar, label: ttk.Label, current: int, total: int) -> None:
        pct = min(max((current / max(total, 1)) * 100.0, 0.0), 100.0)
        bar["value"] = pct
        label.configure(text=f"{pct:.0f}%")

    def _append_log(self, widget: scrolledtext.ScrolledText, text: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.insert(tk.END, text + "\n")
        widget.see(tk.END)
        widget.configure(state=tk.DISABLED)

    def _clear_log(self, widget: scrolledtext.ScrolledText) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.configure(state=tk.DISABLED)

    def _on_close(self) -> None:
        self._stop_server()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    FileTransferApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
