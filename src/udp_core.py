"""
udp_core.py
Implementasi File Transfer & RTT Probe menggunakan protokol Transport UDP
(socket.SOCK_DGRAM — connectionless, best-effort, tanpa handshake & tanpa retransmission).
"""

import math
import os
import socket
import struct
import threading
import time
from typing import Callable, Optional, Dict, Any

from protocol import (
    CTRL_HEADER_FMT,
    CTRL_HEADER_SIZE,
    DATA_HEADER_SIZE,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_UDP_PORT,
    MSG_DATA,
    MSG_END,
    MSG_PING,
    MSG_PONG,
    MSG_START,
    MSG_SUMMARY,
    TransferMetrics,
    calculate_overhead_pct,
    compute_sha256,
    now_iso,
    pack_ctrl_message,
    pack_data_chunk,
    unpack_ctrl_payload,
    unpack_data_chunk,
)

LogCallback = Optional[Callable[[str], None]]
ProgressCallback = Optional[Callable[[int, int], None]]
CompleteCallback = Optional[Callable[[TransferMetrics], None]]

UDP_MAX_DATAGRAM = 65535
UDP_INACTIVITY_TIMEOUT_SEC = 2.5  # Fallback selesai jika paket END hilang


def _accurate_delay_us(delay_us: int) -> None:
    """Delay akurat skala mikrodetik (menghindari granularitas 15ms time.sleep di Windows)."""
    if delay_us <= 0:
        return
    if delay_us >= 15000:
        time.sleep(delay_us / 1_000_000.0)
        return
    target = time.perf_counter() + (delay_us / 1_000_000.0)
    while time.perf_counter() < target:
        pass


class UDPFileServer:
    """Server penerima berkas berbasis UDP (SOCK_DGRAM — Connectionless)."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_UDP_PORT,
        save_dir: str = "received_files",
        on_log: LogCallback = None,
        on_progress: ProgressCallback = None,
        on_complete: CompleteCallback = None,
    ):
        self.host = host
        self.port = port
        self.save_dir = save_dir
        self.on_log = on_log
        self.on_progress = on_progress
        self.on_complete = on_complete
        self._stop_event = threading.Event()
        self._sock: Optional[socket.socket] = None

    def _log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass

    def serve_forever(self) -> None:
        """Menjalankan UDP server (panggil di background thread untuk GUI)."""
        os.makedirs(self.save_dir, exist_ok=True)

        # Inisialisasi Socket UDP (SOCK_DGRAM)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Perbesar buffer penerima OS (2 MB) agar stabil pada transfer LAN/Wi-Fi
        try:
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024)
        except OSError:
            pass

        self._sock.bind((self.host, self.port))
        self._sock.settimeout(0.5)

        self._log(f"[UDP SERVER] Listening di {self.host}:{self.port} (SOCK_DGRAM — Connectionless)...")

        session: Optional[Dict[str, Any]] = None

        try:
            while not self._stop_event.is_set():
                try:
                    packet, addr = self._sock.recvfrom(UDP_MAX_DATAGRAM)
                except socket.timeout:
                    # Jika ada sesi aktif yang diam > timeout (kemungkinan paket END hilang), finalisasi
                    if session is not None:
                        idle = time.perf_counter() - session["last_activity"]
                        if idle >= UDP_INACTIVITY_TIMEOUT_SEC:
                            self._log("[UDP SERVER] Timeout inaktivitas tercapai (paket END tidak tiba) — memfinalisasi sesi.")
                            self._finalize_session(session)
                            session = None
                    continue
                except OSError:
                    break

                if not packet:
                    continue

                msg_type = packet[0]

                # 1. Probe RTT (PING -> PONG)
                if msg_type == MSG_PING:
                    _, plen = struct.unpack(CTRL_HEADER_FMT, packet[:CTRL_HEADER_SIZE])
                    payload = unpack_ctrl_payload(packet[CTRL_HEADER_SIZE : CTRL_HEADER_SIZE + plen])
                    self._sock.sendto(pack_ctrl_message(MSG_PONG, payload), addr)
                    continue

                # 2. Metadata START (awal sesi pengiriman baru)
                if msg_type == MSG_START:
                    if session is not None:
                        self._finalize_session(session)
                        session = None

                    _, plen = struct.unpack(CTRL_HEADER_FMT, packet[:CTRL_HEADER_SIZE])
                    meta = unpack_ctrl_payload(packet[CTRL_HEADER_SIZE : CTRL_HEADER_SIZE + plen])

                    filename = os.path.basename(meta["filename"])
                    expected_bytes = int(meta["filesize"])
                    chunk_size = int(meta["chunk_size"])
                    expected_chunks = int(meta["total_chunks"])
                    expected_sha256 = str(meta["sha256"])
                    udp_delay_us = int(meta.get("udp_delay_us", 0))

                    save_path = os.path.join(self.save_dir, f"udp_{filename}")
                    # Pre-alokasi berkas seukuran expected_bytes agar chunk hilang terlihat jelas sebagai lubang (0x00)
                    file_handle = open(save_path, "wb")
                    if expected_bytes > 0:
                        file_handle.truncate(expected_bytes)

                    session = {
                        "addr": addr,
                        "filename": filename,
                        "save_path": save_path,
                        "file_handle": file_handle,
                        "expected_bytes": expected_bytes,
                        "chunk_size": chunk_size,
                        "expected_chunks": expected_chunks,
                        "expected_sha256": expected_sha256,
                        "udp_delay_us": udp_delay_us,
                        "received_seqs": set(),
                        "received_bytes": 0,
                        "duplicate_chunks": 0,
                        "out_of_order_chunks": 0,
                        "max_seq_seen": -1,
                        "t_start": None,
                        "t_last_data": None,
                        "last_activity": time.perf_counter(),
                        "last_ui_update": 0.0,
                    }

                    self._log(
                        f"[UDP SERVER] Datagram START dari {addr[0]}:{addr[1]} -> '{filename}' "
                        f"({expected_bytes:,} bytes, {expected_chunks} chunk @ {chunk_size} B)"
                    )
                    continue

                # 3. Paket DATA
                if msg_type == MSG_DATA and session is not None:
                    now = time.perf_counter()
                    if session["t_start"] is None:
                        session["t_start"] = now
                    session["t_last_data"] = now
                    session["last_activity"] = now

                    seq_num, _plen, payload = unpack_data_chunk(packet)
                    if seq_num in session["received_seqs"]:
                        session["duplicate_chunks"] += 1
                    else:
                        if seq_num < session["max_seq_seen"]:
                            session["out_of_order_chunks"] += 1
                        else:
                            session["max_seq_seen"] = seq_num

                        session["received_seqs"].add(seq_num)
                        session["received_bytes"] += len(payload)

                        # Tulis di offset sesuai nomor urut
                        offset = seq_num * session["chunk_size"]
                        session["file_handle"].seek(offset)
                        session["file_handle"].write(payload)

                    if self.on_progress and (
                        now - session["last_ui_update"] >= 0.05
                        or len(session["received_seqs"]) == session["expected_chunks"]
                    ):
                        self.on_progress(session["received_bytes"], max(session["expected_bytes"], 1))
                        session["last_ui_update"] = now
                    continue

                # 4. Paket END (akhir pengiriman)
                if msg_type == MSG_END and session is not None:
                    self._finalize_session(session)
                    session = None
                    continue

        finally:
            if session is not None:
                try:
                    session["file_handle"].close()
                except OSError:
                    pass
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
                    pass
            self._log("[UDP SERVER] Server dihentikan.")

    def _finalize_session(self, session: Dict[str, Any]) -> None:
        """Menutup berkas, menghitung metrik loss & integritas, lalu mengirim SUMMARY."""
        session["file_handle"].close()

        expected_bytes = session["expected_bytes"]
        received_bytes = session["received_bytes"]
        expected_chunks = session["expected_chunks"]
        received_chunks = len(session["received_seqs"])
        lost_chunks = max(expected_chunks - received_chunks, 0)
        loss_pct = (lost_chunks / expected_chunks * 100.0) if expected_chunks > 0 else 0.0

        if session["t_start"] is not None and session["t_last_data"] is not None:
            duration = max(session["t_last_data"] - session["t_start"], 1e-6)
        else:
            duration = 1e-6

        if self.on_progress:
            self.on_progress(received_bytes, max(expected_bytes, 1))

        actual_sha256 = compute_sha256(session["save_path"])
        integrity_ok = (
            actual_sha256 == session["expected_sha256"]
            and received_bytes == expected_bytes
            and lost_chunks == 0
        )

        throughput_kbps = (received_bytes / 1024.0) / duration
        throughput_mbps = (received_bytes * 8.0) / (duration * 1_000_000.0)
        transport_hdr, overhead_pct = calculate_overhead_pct("UDP", session["chunk_size"])

        metrics = TransferMetrics(
            timestamp=now_iso(),
            protocol="UDP",
            role="SERVER",
            peer_ip=session["addr"][0],
            port=self.port,
            filename=session["filename"],
            expected_bytes=expected_bytes,
            transferred_bytes=received_bytes,
            chunk_size=session["chunk_size"],
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            lost_chunks=lost_chunks,
            duplicate_chunks=session["duplicate_chunks"],
            out_of_order_chunks=session["out_of_order_chunks"],
            packet_loss_pct=round(loss_pct, 2),
            duration_sec=round(duration, 4),
            throughput_kbps=round(throughput_kbps, 2),
            throughput_mbps=round(throughput_mbps, 4),
            connect_rtt_ms=0.0,  # UDP connectionless: tidak ada 3-Way Handshake
            expected_sha256=session["expected_sha256"],
            actual_sha256=actual_sha256,
            integrity_ok=integrity_ok,
            transport_header_bytes=transport_hdr,
            header_overhead_pct=overhead_pct,
            udp_delay_us=session["udp_delay_us"],
        )

        # Kirim SUMMARY kembali ke client (3x agar toleran terhadap drop)
        if self._sock:
            summary_pkt = pack_ctrl_message(MSG_SUMMARY, metrics.to_dict())
            for _ in range(3):
                try:
                    self._sock.sendto(summary_pkt, session["addr"])
                except OSError:
                    break
                time.sleep(0.02)

        status_str = "UTUH (VALID)" if integrity_ok else "RUSAK (CORRUPT)"
        self._log(
            f"[UDP SERVER] Selesai! '{session['save_path']}' | Diterima: {received_chunks}/{expected_chunks} chunk "
            f"(Loss: {lost_chunks} / {loss_pct:.2f}%, Out-of-Order: {session['out_of_order_chunks']}) | "
            f"Throughput: {throughput_mbps:.3f} Mbps | Integritas: {status_str}"
        )

        if self.on_complete:
            self.on_complete(metrics)


def send_file_udp(
    server_ip: str,
    port: int,
    filepath: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    delay_us: int = 0,
    source_ip: str = "",
    on_log: LogCallback = None,
    on_progress: ProgressCallback = None,
) -> TransferMetrics:
    """
    Mengirim satu berkas ke UDPFileServer menggunakan socket.SOCK_DGRAM.
    Transmisi murni connectionless (tanpa handshake, tanpa ACK per paket).
    """
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"Berkas tidak ditemukan: {filepath}")

    filename = os.path.basename(filepath)
    filesize = os.path.getsize(filepath)
    total_chunks = math.ceil(filesize / chunk_size) if filesize > 0 else 0
    expected_sha256 = compute_sha256(filepath)
    server_addr = (server_ip, port)

    log(
        f"[UDP CLIENT] Menyiapkan '{filename}' ({filesize:,} bytes, {total_chunks} chunk @ {chunk_size} B, "
        f"pacing={delay_us} us)"
    )
    log(f"[UDP CLIENT] SHA-256 sumber: {expected_sha256[:20]}... (Mode Connectionless — tanpa Handshake)")

    # Inisialisasi Socket UDP (SOCK_DGRAM)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(4.0)
    if source_ip and source_ip not in ("0.0.0.0", "AUTO"):
        sock.bind((source_ip, 0))
        log(f"[UDP CLIENT] Bind ke interface lokal: {source_ip}")

    try:
        # 1. Kirim Datagram START langsung tanpa 3-Way Handshake
        start_meta = {
            "filename": filename,
            "filesize": filesize,
            "chunk_size": chunk_size,
            "total_chunks": total_chunks,
            "sha256": expected_sha256,
            "udp_delay_us": delay_us,
        }
        sock.sendto(pack_ctrl_message(MSG_START, start_meta), server_addr)
        # Jeda singkat 15 ms agar server selesai membuat berkas tujuan sebelum burst DATA
        time.sleep(0.015)

        # 2. Kirim seluruh datagram DATA secara one-way (pure UDP)
        sent_bytes = 0
        last_ui_update = 0.0
        t_start = time.perf_counter()

        with open(filepath, "rb") as f:
            for seq_num in range(total_chunks):
                chunk = f.read(chunk_size)
                sock.sendto(pack_data_chunk(seq_num, chunk), server_addr)
                sent_bytes += len(chunk)

                if delay_us > 0:
                    _accurate_delay_us(delay_us)

                now = time.perf_counter()
                if on_progress and (now - last_ui_update >= 0.05 or seq_num == total_chunks - 1):
                    on_progress(sent_bytes, max(filesize, 1))
                    last_ui_update = now

        t_send_end = time.perf_counter()
        send_duration = max(t_send_end - t_start, 1e-6)

        # 3. Kirim Datagram END (3x dengan jeda 30 ms agar server segera finalisasi)
        end_pkt = pack_ctrl_message(MSG_END, {"total_chunks": total_chunks})
        for _ in range(3):
            sock.sendto(end_pkt, server_addr)
            time.sleep(0.03)

        if on_progress:
            on_progress(sent_bytes, max(filesize, 1))

        # 4. Tunggu laporan SUMMARY dari Server (opsional — jika hilang, tetap kembalikan estimasi lokal)
        server_summary: Optional[Dict[str, Any]] = None
        try:
            while True:
                pkt, _ = sock.recvfrom(UDP_MAX_DATAGRAM)
                if pkt and pkt[0] == MSG_SUMMARY:
                    _, plen = struct.unpack(CTRL_HEADER_FMT, pkt[:CTRL_HEADER_SIZE])
                    server_summary = unpack_ctrl_payload(pkt[CTRL_HEADER_SIZE : CTRL_HEADER_SIZE + plen])
                    break
        except socket.timeout:
            log("[UDP CLIENT][INFO] Paket SUMMARY dari server tidak diterima (timeout). Cek layar Server untuk hasil lengkap.")

        transport_hdr, overhead_pct = calculate_overhead_pct("UDP", chunk_size)

        if server_summary is not None:
            recv_bytes = int(server_summary["transferred_bytes"])
            recv_chunks = int(server_summary["received_chunks"])
            lost_chunks = int(server_summary["lost_chunks"])
            dup_chunks = int(server_summary["duplicate_chunks"])
            ooo_chunks = int(server_summary["out_of_order_chunks"])
            loss_pct = float(server_summary["packet_loss_pct"])
            actual_sha256 = str(server_summary["actual_sha256"])
            integrity_ok = bool(server_summary["integrity_ok"])
            # Throughput efektif berbasis byte yang benar-benar sampai di server
            eff_duration = max(float(server_summary["duration_sec"]), send_duration)
            throughput_kbps = (recv_bytes / 1024.0) / eff_duration
            throughput_mbps = (recv_bytes * 8.0) / (eff_duration * 1_000_000.0)
        else:
            recv_bytes = 0
            recv_chunks = 0
            lost_chunks = total_chunks
            dup_chunks = 0
            ooo_chunks = 0
            loss_pct = 100.0
            actual_sha256 = "(tidak menerima summary)"
            integrity_ok = False
            eff_duration = send_duration
            throughput_kbps = (sent_bytes / 1024.0) / send_duration
            throughput_mbps = (sent_bytes * 8.0) / (send_duration * 1_000_000.0)

        metrics = TransferMetrics(
            timestamp=now_iso(),
            protocol="UDP",
            role="CLIENT",
            peer_ip=server_ip,
            port=port,
            filename=filename,
            expected_bytes=filesize,
            transferred_bytes=recv_bytes,
            chunk_size=chunk_size,
            expected_chunks=total_chunks,
            received_chunks=recv_chunks,
            lost_chunks=lost_chunks,
            duplicate_chunks=dup_chunks,
            out_of_order_chunks=ooo_chunks,
            packet_loss_pct=round(loss_pct, 2),
            duration_sec=round(eff_duration, 4),
            throughput_kbps=round(throughput_kbps, 2),
            throughput_mbps=round(throughput_mbps, 4),
            connect_rtt_ms=0.0,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            integrity_ok=integrity_ok,
            transport_header_bytes=transport_hdr,
            header_overhead_pct=overhead_pct,
            udp_delay_us=delay_us,
        )

        status_str = "UTUH (VALID)" if metrics.integrity_ok else "RUSAK (CORRUPT)"
        log(
            f"[UDP CLIENT] Selesai! Waktu kirim: {send_duration:.4f} s | "
            f"Throughput Efektif: {metrics.throughput_mbps:.3f} Mbps ({metrics.throughput_kbps:.1f} KB/s) | "
            f"Packet Loss: {metrics.lost_chunks}/{metrics.expected_chunks} ({metrics.packet_loss_pct:.2f}%) | "
            f"Integritas: {status_str}"
        )
        return metrics
    finally:
        sock.close()


def measure_rtt_udp(
    server_ip: str,
    port: int,
    count: int = 5,
    source_ip: str = "",
    on_log: LogCallback = None,
) -> Dict[str, Any]:
    """Mengukur RTT (Round-Trip Time) aplikasi di atas UDP sebanyak `count` kali."""
    rtts = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2.0)
    if source_ip and source_ip not in ("0.0.0.0", "AUTO"):
        sock.bind((source_ip, 0))
    server_addr = (server_ip, port)

    try:
        for i in range(1, count + 1):
            t0 = time.perf_counter()
            sock.sendto(pack_ctrl_message(MSG_PING, {"seq": i}), server_addr)
            try:
                pkt, _ = sock.recvfrom(UDP_MAX_DATAGRAM)
                if pkt and pkt[0] == MSG_PONG:
                    rtt_ms = (time.perf_counter() - t0) * 1000.0
                    rtts.append(rtt_ms)
                    if on_log:
                        on_log(f"[UDP RTT] Probe #{i}: {rtt_ms:.3f} ms")
            except socket.timeout:
                if on_log:
                    on_log(f"[UDP RTT] Probe #{i}: TIMEOUT (paket hilang)")
            time.sleep(0.05)

        return {
            "protocol": "UDP",
            "handshake_ms": 0.0,
            "samples_ms": [round(x, 3) for x in rtts],
            "min_ms": round(min(rtts), 3) if rtts else 0.0,
            "avg_ms": round(sum(rtts) / len(rtts), 3) if rtts else 0.0,
            "max_ms": round(max(rtts), 3) if rtts else 0.0,
            "lost": count - len(rtts),
        }
    finally:
        sock.close()
