"""
generate_charts.py
1. Membuat diagram skematik topologi jaringan (2 Laptop via Hotspot HP) -> docs/topologi_jaringan.png
2. Membuat grafik perbandingan Header Overhead teoritis (TCP vs UDP) -> docs/grafik_overhead_header.png
3. Jika results/test_results.csv sudah tersedia (setelah uji 2 laptop), otomatis membuat
   grafik hasil eksperimen nyata: Throughput, Durasi Transfer, dan Packet Loss -> docs/grafik_performa_eksperimen.png
"""

import csv
import os
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs")
RESULTS_CSV = os.path.join(PROJECT_ROOT, "results", "test_results.csv")


def draw_topology_diagram(
    output_path: str,
    ap_ip: str = "10.95.218.1/24",
    server_ip: str = "10.95.218.76/24",
    client_ip: str = "10.95.218.xxx/24",
    subnet_label: str = "Segmen LAN Wi-Fi Hotspot HP: 10.95.218.0/24 (255.255.255.0)",
) -> str:
    """Menggambar diagram skematik topologi jaringan (Opsi 1: LAN/Wi-Fi 2 Laptop via Hotspot HP)."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    fig, ax = plt.subplots(figsize=(11, 6.2), dpi=200)
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 6.2)
    ax.axis("off")

    # Background segment box
    seg_box = patches.FancyBboxPatch(
        (0.35, 0.35), 10.3, 5.15,
        boxstyle="round,pad=0.12,rounding_size=0.2",
        facecolor="#F4F8FC", edgecolor="#1B365D", linewidth=1.6, linestyle="--"
    )
    ax.add_patch(seg_box)

    ax.text(
        5.5, 5.82,
        "TOPOLOGI JARINGAN PENGUJIAN — OPSI 1 (LAN / Wi-Fi 2 PERANGKAT FISIK)",
        ha="center", va="center", fontsize=12.5, fontweight="bold", color="#1B365D"
    )
    ax.text(
        5.5, 5.22,
        subnet_label,
        ha="center", va="center", fontsize=10, fontweight="bold", color="#2B5B84",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#E3EEF8", edgecolor="#2B5B84", lw=1)
    )

    # Central Node: Hotspot HP (Access Point & Gateway)
    ap_box = patches.FancyBboxPatch(
        (4.05, 3.25), 2.9, 1.45,
        boxstyle="round,pad=0.08,rounding_size=0.15",
        facecolor="#FFF8E1", edgecolor="#D97706", linewidth=2.0
    )
    ax.add_patch(ap_box)
    ax.text(5.5, 4.35, "Smartphone Mobile Hotspot", ha="center", va="center", fontsize=10.5, fontweight="bold", color="#92400E")
    ax.text(5.5, 4.00, "Wireless AP / DHCP Server / Gateway", ha="center", va="center", fontsize=8.8, color="#78350F")
    ax.text(5.5, 3.62, f"Interface: wlan0 (AP)\nGateway IP: {ap_ip}", ha="center", va="center", fontsize=8.8, family="monospace", color="#1F2937")

    # Left Node: Laptop A (Server)
    srv_box = patches.FancyBboxPatch(
        (0.65, 0.75), 3.45, 2.05,
        boxstyle="round,pad=0.08,rounding_size=0.15",
        facecolor="#E8F5E9", edgecolor="#1B5E20", linewidth=2.0
    )
    ax.add_patch(srv_box)
    ax.text(2.375, 2.52, "LAPTOP A — SERVER (Penerima)", ha="center", va="center", fontsize=10.2, fontweight="bold", color="#1B5E20")
    ax.text(
        2.375, 1.65,
        f"Interface : Wi-Fi (IEEE 802.11)\n"
        f"IP Address: {server_ip}\n"
        f"TCP Socket: SOCK_STREAM (Port 5001)\n"
        f"UDP Socket: SOCK_DGRAM  (Port 5002)\n"
        f"Aplikasi  : gui_app.py (Server Mode)",
        ha="center", va="center", fontsize=8.4, family="monospace", color="#111827", linespacing=1.45
    )

    # Right Node: Laptop B (Client + Wireshark)
    cli_box = patches.FancyBboxPatch(
        (6.9, 0.75), 3.45, 2.05,
        boxstyle="round,pad=0.08,rounding_size=0.15",
        facecolor="#E3F2FD", edgecolor="#0D47A1", linewidth=2.0
    )
    ax.add_patch(cli_box)
    ax.text(8.625, 2.52, "LAPTOP B — CLIENT (Pengirim)", ha="center", va="center", fontsize=10.2, fontweight="bold", color="#0D47A1")
    ax.text(
        8.625, 1.65,
        f"Interface : Wi-Fi (IEEE 802.11)\n"
        f"IP Address: {client_ip}\n"
        f"Target TCP: Port 5001 (capture_tcp)\n"
        f"Target UDP: Port 5002 (capture_udp)\n"
        f"Aplikasi  : gui_app.py (Client Mode)",
        ha="center", va="center", fontsize=8.4, family="monospace", color="#111827", linespacing=1.45
    )

    # Wireshark Capture Badge
    ws_box = patches.FancyBboxPatch(
        (4.40, 0.78), 2.20, 0.85,
        boxstyle="round,pad=0.06,rounding_size=0.12",
        facecolor="#EDE9FE", edgecolor="#5B21B6", linewidth=1.6
    )
    ax.add_patch(ws_box)
    ax.text(5.5, 1.38, "Wireshark Packet Capture", ha="center", va="center", fontsize=8.8, fontweight="bold", color="#4C1D95")
    ax.text(5.5, 1.03, "Interface: Wi-Fi\ntcp.port==5001 | udp.port==5002", ha="center", va="center", fontsize=7.6, family="monospace", color="#3B0764")

    # Connection lines (Wi-Fi links)
    ax.annotate(
        "", xy=(2.4, 2.84), xytext=(4.35, 3.65),
        arrowprops=dict(arrowstyle="<->", color="#1B5E20", lw=2.2)
    )
    ax.text(3.05, 3.48, "Wi-Fi 802.11", fontsize=8.5, fontweight="bold", color="#1B5E20", rotation=22)

    ax.annotate(
        "", xy=(8.6, 2.84), xytext=(6.65, 3.65),
        arrowprops=dict(arrowstyle="<->", color="#0D47A1", lw=2.2)
    )
    ax.text(7.25, 3.48, "Wi-Fi 802.11", fontsize=8.5, fontweight="bold", color="#0D47A1", rotation=-22)

    # Logical traffic arrow from Client (right) -> Server (left)
    ax.annotate(
        "", xy=(4.20, 2.05), xytext=(6.80, 2.05),
        arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=2.0, linestyle="--")
    )
    ax.text(
        5.5, 2.24, "Aliran Data File Transfer\n(TCP Stream / UDP Datagram)",
        ha="center", va="center", fontsize=8.2, fontweight="bold", color="#991B1B"
    )

    # Tap line to Wireshark
    ax.plot([5.5, 5.5], [1.65, 2.02], color="#5B21B6", lw=1.6, linestyle=":")

    # Footer note
    ax.text(
        5.5, 0.14,
        "*IP Server aktual dari hasil pengujian: 10.95.218.76 (sesuaikan IP Client & Gateway bila subnet Hotspot berubah).",
        ha="center", va="center", fontsize=8.0, style="italic", color="#4B5563"
    )

    plt.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path


def draw_overhead_chart(output_path: str) -> str:
    """Membuat grafik perbandingan persentase Header Overhead TCP vs UDP pada berbagai ukuran chunk."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    chunks = [256, 512, 1024, 1400]
    # Header = IPv4 (20B) + Transport (TCP 20B / TCP+Options 32B / UDP 8B) + App Header (8B)
    tcp_min_oh = [(20 + 20 + 8) / (20 + 20 + 8 + c) * 100 for c in chunks]
    tcp_opt_oh = [(20 + 32 + 8) / (20 + 32 + 8 + c) * 100 for c in chunks]
    udp_oh = [(20 + 8 + 8) / (20 + 8 + 8 + c) * 100 for c in chunks]

    x = list(range(len(chunks)))
    width = 0.25

    fig, ax = plt.subplots(figsize=(8.6, 4.4), dpi=180)
    b1 = ax.bar([i - width for i in x], tcp_min_oh, width, label="TCP Minimum (IPv4 20B + TCP 20B + App 8B = 48B)", color="#1D4ED8")
    b2 = ax.bar(x, tcp_opt_oh, width, label="TCP + Options (IPv4 20B + TCP 32B + App 8B = 60B)", color="#60A5FA")
    b3 = ax.bar([i + width for i in x], udp_oh, width, label="UDP (IPv4 20B + UDP 8B + App 8B = 36B)", color="#15803D")

    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.2f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3), textcoords="offset points",
                ha="center", va="bottom", fontsize=8
            )

    ax.set_xticks(x)
    ax.set_xticklabels([f"{c} B" for c in chunks], fontsize=9.5)
    ax.set_xlabel("Ukuran Payload Aplikasi per Chunk (Byte)", fontsize=10, fontweight="bold")
    ax.set_ylabel("Overhead Header per Paket (%)", fontsize=10, fontweight="bold")
    ax.set_title("Perbandingan Overhead Header TCP vs UDP Berdasarkan Ukuran Chunk", fontsize=11.5, fontweight="bold", color="#1B365D")
    ax.grid(axis="y", linestyle="--", alpha=0.45)
    ax.set_ylim(0, max(tcp_opt_oh) * 1.22)
    ax.legend(fontsize=8.2, loc="upper right")

    plt.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path


def draw_experiment_charts_from_csv(csv_path: str, output_path: str) -> str:
    """
    Membaca results/test_results.csv (role == CLIENT) dan membuat grafik perbandingan
    Throughput (Mbps), Durasi Transfer (detik), dan Packet Loss (%) antara TCP dan UDP.
    """
    if not os.path.isfile(csv_path):
        raise FileNotFoundError(f"CSV belum ditemukan: {csv_path}")

    grouped = defaultdict(lambda: {"TCP": [], "UDP": []})
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("role", "").upper() != "CLIENT":
                continue
            # Lewati sesi percobaan ketika server belum aktif (tidak menerima summary)
            if row.get("actual_sha256", "").startswith("(tidak menerima"):
                continue
            fname = row["filename"]
            proto = row["protocol"].upper()
            if proto in ("TCP", "UDP"):
                grouped[fname][proto].append({
                    "throughput_mbps": float(row["throughput_mbps"]),
                    "duration_sec": float(row["duration_sec"]),
                    "packet_loss_pct": float(row["packet_loss_pct"]),
                })

    if not grouped:
        raise ValueError("Belum ada data CLIENT di results/test_results.csv.")

    files = list(grouped.keys())
    x = list(range(len(files)))
    width = 0.34

    def avg(items, key):
        return sum(d[key] for d in items) / len(items) if items else 0.0

    tcp_tp = [avg(grouped[fn]["TCP"], "throughput_mbps") for fn in files]
    udp_tp = [avg(grouped[fn]["UDP"], "throughput_mbps") for fn in files]
    tcp_dur = [avg(grouped[fn]["TCP"], "duration_sec") for fn in files]
    udp_dur = [avg(grouped[fn]["UDP"], "duration_sec") for fn in files]
    tcp_loss = [avg(grouped[fn]["TCP"], "packet_loss_pct") for fn in files]
    udp_loss = [avg(grouped[fn]["UDP"], "packet_loss_pct") for fn in files]

    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.3), dpi=180)
    panels = [
        (axes[0], tcp_tp, udp_tp, "Throughput Efektif (Mbps)", "Mbps"),
        (axes[1], tcp_dur, udp_dur, "Durasi Transfer (Detik)", "Detik"),
        (axes[2], tcp_loss, udp_loss, "Packet Loss (%)", "%"),
    ]

    for ax, t_vals, u_vals, title, ylabel in panels:
        b1 = ax.bar([i - width / 2 for i in x], t_vals, width, label="TCP (SOCK_STREAM)", color="#1D4ED8")
        b2 = ax.bar([i + width / 2 for i in x], u_vals, width, label="UDP (SOCK_DGRAM)", color="#15803D")
        for bars in (b1, b2):
            for bar in bars:
                h = bar.get_height()
                ax.annotate(
                    f"{h:.2f}",
                    xy=(bar.get_x() + bar.get_width() / 2, h),
                    xytext=(0, 3), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8
                )
        ax.set_xticks(x)
        ax.set_xticklabels(files, rotation=15, ha="right", fontsize=8.5)
        ax.set_title(title, fontsize=10.5, fontweight="bold", color="#1B365D")
        ax.set_ylabel(ylabel, fontsize=9)
        max_v = max(t_vals + u_vals) if (t_vals + u_vals) else 1.0
        if ylabel == "%":
            ax.set_ylim(0, max(max_v * 1.3, 10.0))
        else:
            ax.set_ylim(0, max(max_v * 1.32, 0.1))
        ax.grid(axis="y", linestyle="--", alpha=0.45)
        ax.legend(fontsize=8, loc="upper right")

    fig.suptitle("Perbandingan Kinerja Aktual File Transfer: TCP vs UDP", fontsize=12.5, fontweight="bold", color="#1B365D")
    plt.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    fig.savefig(output_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path


if __name__ == "__main__":
    topo_out = draw_topology_diagram(os.path.join(DOCS_DIR, "topologi_jaringan.png"))
    print(f"[OK] Diagram topologi dibuat: {topo_out}")

    oh_out = draw_overhead_chart(os.path.join(DOCS_DIR, "grafik_overhead_header.png"))
    print(f"[OK] Grafik overhead dibuat: {oh_out}")

    if os.path.isfile(RESULTS_CSV):
        try:
            exp_out = draw_experiment_charts_from_csv(RESULTS_CSV, os.path.join(DOCS_DIR, "grafik_performa_eksperimen.png"))
            print(f"[OK] Grafik eksperimen dibuat: {exp_out}")
        except Exception as exc:
            print(f"[INFO] Grafik eksperimen dilewati: {exc}")
    else:
        print(f"[INFO] {RESULTS_CSV} belum ada. Jalankan pengujian dulu, lalu jalankan skrip ini lagi untuk membuat grafik performa aktual.")
