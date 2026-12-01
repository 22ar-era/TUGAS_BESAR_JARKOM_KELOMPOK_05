"""
protocol.py
Definisi protokol Application Layer yang identik untuk TCP (SOCK_STREAM)
dan UDP (SOCK_DGRAM), beserta struktur metrik performa dan utilitas jaringan.
"""

from dataclasses import dataclass, asdict
import csv
import datetime
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import sys
from typing import Dict, Any, List, Tuple

# Default port & parameter pengujian
DEFAULT_TCP_PORT = 5001
DEFAULT_UDP_PORT = 5002
DEFAULT_CHUNK_SIZE = 1024  # Byte payload per paket (aman di bawah MTU 1500)

# Tipe pesan Application Layer (1 byte)
MSG_START = 0x01    # Metadata file (JSON)
MSG_DATA = 0x02     # Potongan data file (chunk)
MSG_END = 0x03      # Penanda akhir pengiriman
MSG_SUMMARY = 0x04  # Laporan hasil penerimaan dari server ke client
MSG_PING = 0x05     # Probe pengukuran RTT (Client -> Server)
MSG_PONG = 0x06     # Balasan probe RTT (Server -> Client)

# Format Header Application Layer untuk paket DATA:
# !  = Network byte order (Big-Endian)
# B  = msg_type (1 byte)
# I  = seq_num (4 bytes, unsigned int)
# H  = payload_len (2 bytes, unsigned short)
# B  = reserved/flags (1 byte)
# Total Header Aplikasi = 8 bytes
DATA_HEADER_FMT = "!BIHB"
DATA_HEADER_SIZE = struct.calcsize(DATA_HEADER_FMT)  # 8 bytes

# Format Header Pesan Kontrol (START, END, SUMMARY, PING, PONG):
# B = msg_type (1 byte)
# I = payload_len (4 bytes)
CTRL_HEADER_FMT = "!BI"
CTRL_HEADER_SIZE = struct.calcsize(CTRL_HEADER_FMT)  # 5 bytes

# Ukuran header standar jaringan (untuk estimasi overhead)
IPV4_HEADER_BYTES = 20
TCP_HEADER_BYTES = 20   # Minimum TCP header (tanpa options)
UDP_HEADER_BYTES = 8


@dataclass
class TransferMetrics:
    timestamp: str
    protocol: str               # "TCP" atau "UDP"
    role: str                   # "CLIENT" atau "SERVER"
    peer_ip: str
    port: int
    filename: str
    expected_bytes: int
    transferred_bytes: int
    chunk_size: int
    expected_chunks: int
    received_chunks: int
    lost_chunks: int
    duplicate_chunks: int
    out_of_order_chunks: int
    packet_loss_pct: float
    duration_sec: float
    throughput_kbps: float
    throughput_mbps: float
    connect_rtt_ms: float       # Khusus TCP (waktu 3-Way Handshake); 0 untuk UDP
    expected_sha256: str
    actual_sha256: str
    integrity_ok: bool
    transport_header_bytes: int
    header_overhead_pct: float
    udp_delay_us: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def pack_ctrl_message(msg_type: int, payload_dict: Dict[str, Any]) -> bytes:
    """Membungkus pesan kontrol (JSON) dengan header 5 byte."""
    raw = json.dumps(payload_dict).encode("utf-8")
    return struct.pack(CTRL_HEADER_FMT, msg_type, len(raw)) + raw


def unpack_ctrl_payload(raw_bytes: bytes) -> Dict[str, Any]:
    """Membaca payload JSON dari pesan kontrol."""
    if not raw_bytes:
        return {}
    return json.loads(raw_bytes.decode("utf-8"))


def pack_data_chunk(seq_num: int, payload: bytes, flags: int = 0) -> bytes:
    """Membungkus 1 chunk data dengan header aplikasi 8 byte."""
    header = struct.pack(DATA_HEADER_FMT, MSG_DATA, seq_num, len(payload), flags)
    return header + payload


def unpack_data_chunk(packet: bytes) -> Tuple[int, int, bytes]:
    """Memisahkan header aplikasi 8 byte dan payload dari paket DATA."""
    msg_type, seq_num, payload_len, _flags = struct.unpack(
        DATA_HEADER_FMT, packet[:DATA_HEADER_SIZE]
    )
    if msg_type != MSG_DATA:
        raise ValueError(f"Expected MSG_DATA ({MSG_DATA}), got {msg_type}")
    payload = packet[DATA_HEADER_SIZE : DATA_HEADER_SIZE + payload_len]
    return seq_num, payload_len, payload


def compute_sha256(filepath: str, chunk_size: int = 65536) -> str:
    """Menghitung hash SHA-256 berkas untuk verifikasi integritas data."""
    sha = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            sha.update(buf)
    return sha.hexdigest()


def calculate_overhead_pct(protocol: str, chunk_size: int) -> Tuple[int, float]:
    """
    Menghitung estimasi overhead header per paket data:
    Overhead = IPv4 (20B) + Transport (TCP 20B / UDP 8B) + App Header (8B)
    """
    transport_hdr = TCP_HEADER_BYTES if protocol.upper() == "TCP" else UDP_HEADER_BYTES
    total_header = IPV4_HEADER_BYTES + transport_hdr + DATA_HEADER_SIZE
    total_packet = total_header + max(chunk_size, 1)
    overhead_pct = (total_header / total_packet) * 100.0
    return transport_hdr, round(overhead_pct, 2)


def list_local_ipv4_interfaces() -> List[Dict[str, str]]:
    """
    Mendeteksi daftar interface jaringan IPv4 aktif (LAN Ethernet, Wi-Fi, dll.)
    menggunakan `ipconfig` di Windows atau fallback `socket.getaddrinfo`.
    Mengembalikan list dict: [{"kind": "LAN"|"Wi-Fi"|"Virtual"|"Other", "name": ..., "ip": ..., "label": ...}]
    diurutkan: LAN -> Wi-Fi -> Other -> Virtual.
    """
    interfaces: List[Dict[str, str]] = []
    seen_ips = set()

    if sys.platform.startswith("win"):
        try:
            out = subprocess.check_output(
                ["ipconfig"], text=True, encoding="utf-8", errors="ignore",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=5,
            )
            current_adapter = ""
            current_type = "Other"
            for raw_line in out.splitlines():
                line = raw_line.rstrip()
                if line and not line.startswith(" ") and line.endswith(":"):
                    header = line[:-1].strip()
                    lower = header.lower()
                    if any(v in lower for v in ("vmware", "virtualbox", "vethernet", "hyper-v", "wsl", "tailscale", "zerotier", "loopback")):
                        current_type = "Virtual"
                    elif "wireless" in lower or "wi-fi" in lower or "wifi" in lower:
                        current_type = "Wi-Fi"
                    elif "ethernet" in lower:
                        current_type = "LAN"
                    else:
                        current_type = "Other"
                    # Bersihkan prefix adapter agar ringkas di dropdown
                    clean_name = re.sub(r"^(Ethernet adapter|Wireless LAN adapter)\s+", "", header, flags=re.IGNORECASE)
                    current_adapter = clean_name
                elif "ipv4" in line.lower() and ":" in line:
                    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line.split(":", 1)[1])
                    if m:
                        ip = m.group(1)
                        if ip not in seen_ips and not ip.startswith("127."):
                            seen_ips.add(ip)
                            interfaces.append({
                                "kind": current_type,
                                "name": current_adapter or current_type,
                                "ip": ip,
                                "label": f"[{current_type}] {current_adapter} ({ip})",
                            })
        except Exception:
            pass

    # Fallback jika bukan Windows atau ipconfig tidak mengembalikan hasil
    if not interfaces:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in seen_ips and not ip.startswith("127."):
                    seen_ips.add(ip)
                    interfaces.append({
                        "kind": "Other",
                        "name": "Local Interface",
                        "ip": ip,
                        "label": f"[NET] Local Interface ({ip})",
                    })
        except OSError:
            pass

    order = {"LAN": 0, "Wi-Fi": 1, "Other": 2, "Virtual": 3}
    interfaces.sort(key=lambda item: (order.get(item["kind"], 9), item["name"]))
    return interfaces


def get_local_ip() -> str:
    """Mendeteksi IP lokal utama (memprioritaskan LAN Ethernet / Wi-Fi)."""
    ifaces = list_local_ipv4_interfaces()
    for preferred in ("LAN", "Wi-Fi", "Other"):
        for item in ifaces:
            if item["kind"] == preferred and not item["ip"].startswith("169.254."):
                return item["ip"]

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        s.close()


def now_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def append_metrics_to_csv(csv_path: str, metrics: TransferMetrics) -> None:
    """Menyimpan metrik pengujian ke file CSV untuk pengolahan grafik Bab IV."""
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    data = metrics.to_dict()
    file_exists = os.path.isfile(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(data.keys()))
        if not file_exists:
            writer.writeheader()
        writer.writerow(data)
