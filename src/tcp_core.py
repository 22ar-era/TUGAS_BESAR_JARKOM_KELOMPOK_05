"""
tcp_core.py
Implementasi File Transfer & RTT Probe menggunakan protokol Transport TCP
(socket.SOCK_STREAM — connection-oriented, reliable, ordered byte stream).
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
    DATA_HEADER_FMT,
    DATA_HEADER_SIZE,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_TCP_PORT,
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
)

LogCallback = Optional[Callable[[str], None]]
ProgressCallback = Optional[Callable[[int, int], None]]
CompleteCallback = Optional[Callable[[TransferMetrics], None]]


def recv_exact(conn: socket.socket, num_bytes: int) -> bytes:
    """Membaca tepat `num_bytes` byte dari stream TCP (mengatasi partial recv)."""
    chunks = bytearray()
    while len(chunks) < num_bytes:
        data = conn.recv(num_bytes - len(chunks))
        if not data:
            raise ConnectionError("Koneksi TCP terputus sebelum seluruh data diterima.")
        chunks.extend(data)
    return bytes(chunks)


class TCPFileServer:
    """Server penerima berkas berbasis TCP (SOCK_STREAM)."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_TCP_PORT,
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
        """Menjalankan TCP server (panggil di background thread untuk GUI)."""
        os.makedirs(self.save_dir, exist_ok=True)

        # Inisialisasi Socket TCP (SOCK_STREAM)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(5)
        self._sock.settimeout(0.5)

        self._log(f"[TCP SERVER] Listening di {self.host}:{self.port} (SOCK_STREAM)...")

        try:
            while not self._stop_event.is_set():
                try:
                    conn, addr = self._sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break

                self._log(f"[TCP SERVER] Koneksi diterima dari {addr[0]}:{addr[1]} (3-Way Handshake selesai)")
                try:
                    self._handle_client(conn, addr)
                except Exception as exc:
                    self._log(f"[TCP SERVER][ERROR] {exc}")
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass
                    self._log(f"[TCP SERVER] Koneksi dengan {addr[0]}:{addr[1]} ditutup (FIN/ACK).")
        finally:
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
                    pass
            self._log("[TCP SERVER] Server dihentikan.")

    def _handle_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        conn.settimeout(30.0)

        # Baca tipe pesan pertama (1 byte)
        first_byte = recv_exact(conn, 1)
        msg_type = first_byte[0]

        if msg_type == MSG_PING:
            self._handle_ping_session(conn, first_byte)
            return

        if msg_type != MSG_START:
            raise ValueError(f"Pesan awal tidak valid: {msg_type}")

        # Sisa header kontrol (4 byte panjang JSON)
        length_bytes = recv_exact(conn, CTRL_HEADER_SIZE - 1)
        (payload_len,) = struct.unpack("!I", length_bytes)
        meta = unpack_ctrl_payload(recv_exact(conn, payload_len))

        filename = os.path.basename(meta["filename"])
        expected_bytes = int(meta["filesize"])
        chunk_size = int(meta["chunk_size"])
        expected_chunks = int(meta["total_chunks"])
        expected_sha256 = str(meta["sha256"])

        save_path = os.path.join(self.save_dir, f"tcp_{filename}")
        self._log(
            f"[TCP SERVER] Mulai terima '{filename}' ({expected_bytes:,} bytes, "
            f"{expected_chunks} chunk @ {chunk_size} B)"
        )

        received_bytes = 0
        received_chunks = 0
        last_ui_update = 0.0
        t_start = time.perf_counter()

        with open(save_path, "wb") as f:
            while True:
                type_byte = recv_exact(conn, 1)[0]
                if type_byte == MSG_DATA:
                    rest_hdr = recv_exact(conn, DATA_HEADER_SIZE - 1)
                    _seq_num, data_len, _flags = struct.unpack("!IHB", rest_hdr)
                    payload = recv_exact(conn, data_len) if data_len > 0 else b""
                    f.write(payload)
                    received_bytes += len(payload)
                    received_chunks += 1

                    now = time.perf_counter()
                    if self.on_progress and (now - last_ui_update >= 0.05 or received_chunks == expected_chunks):
                        self.on_progress(received_bytes, max(expected_bytes, 1))
                        last_ui_update = now

                elif type_byte == MSG_END:
                    end_len_bytes = recv_exact(conn, CTRL_HEADER_SIZE - 1)
                    (end_len,) = struct.unpack("!I", end_len_bytes)
                    if end_len > 0:
                        _ = recv_exact(conn, end_len)
                    break
                else:
                    raise ValueError(f"Tipe pesan tidak dikenal dalam sesi TCP: {type_byte}")

        t_end = time.perf_counter()
        duration = max(t_end - t_start, 1e-6)

        if self.on_progress:
            self.on_progress(received_bytes, max(expected_bytes, 1))

        actual_sha256 = compute_sha256(save_path)
        integrity_ok = (actual_sha256 == expected_sha256) and (received_bytes == expected_bytes)

        throughput_kbps = (received_bytes / 1024.0) / duration
        throughput_mbps = (received_bytes * 8.0) / (duration * 1_000_000.0)
        lost_chunks = max(expected_chunks - received_chunks, 0)
        loss_pct = (lost_chunks / expected_chunks * 100.0) if expected_chunks > 0 else 0.0
        transport_hdr, overhead_pct = calculate_overhead_pct("TCP", chunk_size)

        metrics = TransferMetrics(
            timestamp=now_iso(),
            protocol="TCP",
            role="SERVER",
            peer_ip=addr[0],
            port=self.port,
            filename=filename,
            expected_bytes=expected_bytes,
            transferred_bytes=received_bytes,
            chunk_size=chunk_size,
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            lost_chunks=lost_chunks,
            duplicate_chunks=0,
            out_of_order_chunks=0,
            packet_loss_pct=round(loss_pct, 2),
            duration_sec=round(duration, 4),
            throughput_kbps=round(throughput_kbps, 2),
            throughput_mbps=round(throughput_mbps, 4),
            connect_rtt_ms=0.0,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            integrity_ok=integrity_ok,
            transport_header_bytes=transport_hdr,
            header_overhead_pct=overhead_pct,
        )

        # Kirim laporan ringkasan penerimaan kembali ke Client
        conn.sendall(pack_ctrl_message(MSG_SUMMARY, metrics.to_dict()))

        status_str = "UTUH (VALID)" if integrity_ok else "RUSAK (CORRUPT)"
        self._log(
            f"[TCP SERVER] Selesai! Disimpan ke '{save_path}' | Durasi: {duration:.4f} s | "
            f"Throughput: {throughput_mbps:.3f} Mbps ({throughput_kbps:.1f} KB/s) | "
            f"Integritas: {status_str}"
        )

        if self.on_complete:
            self.on_complete(metrics)

    def _handle_ping_session(self, conn: socket.socket, first_byte: bytes) -> None:
        """Membalas probe MSG_PING dengan MSG_PONG untuk pengukuran RTT aplikasi."""
        while True:
            rest = recv_exact(conn, CTRL_HEADER_SIZE - 1)
            (plen,) = struct.unpack("!I", rest)
            payload = unpack_ctrl_payload(recv_exact(conn, plen))
            conn.sendall(pack_ctrl_message(MSG_PONG, payload))
            try:
                nxt = conn.recv(1)
                if not nxt or nxt[0] != MSG_PING:
                    break
            except socket.timeout:
                break


def send_file_tcp(
    server_ip: str,
    port: int,
    filepath: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    source_ip: str = "",
    on_log: LogCallback = None,
    on_progress: ProgressCallback = None,
) -> TransferMetrics:
    """Mengirim satu berkas ke TCPFileServer menggunakan socket.SOCK_STREAM."""
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"Berkas tidak ditemukan: {filepath}")

    filename = os.path.basename(filepath)
    filesize = os.path.getsize(filepath)
    total_chunks = math.ceil(filesize / chunk_size) if filesize > 0 else 0
    expected_sha256 = compute_sha256(filepath)

    log(f"[TCP CLIENT] Menyiapkan '{filename}' ({filesize:,} bytes, {total_chunks} chunk @ {chunk_size} B)")
    log(f"[TCP CLIENT] SHA-256 sumber: {expected_sha256[:20]}...")

    # Inisialisasi Socket TCP (SOCK_STREAM)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(30.0)
    if source_ip and source_ip not in ("0.0.0.0", "AUTO"):
        sock.bind((source_ip, 0))
        log(f"[TCP CLIENT] Bind ke interface lokal: {source_ip}")

    try:
        # 1. Connection Setup (3-Way Handshake: SYN -> SYN-ACK -> ACK)
        t_conn0 = time.perf_counter()
        sock.connect((server_ip, port))
        connect_rtt_ms = (time.perf_counter() - t_conn0) * 1000.0
        log(f"[TCP CLIENT] Terhubung ke {server_ip}:{port} | Waktu 3-Way Handshake: {connect_rtt_ms:.2f} ms")

        # 2. Kirim Metadata START
        start_meta = {
            "filename": filename,
            "filesize": filesize,
            "chunk_size": chunk_size,
            "total_chunks": total_chunks,
            "sha256": expected_sha256,
        }
        sock.sendall(pack_ctrl_message(MSG_START, start_meta))

        # 3. Kirim seluruh chunk data secara streaming
        sent_bytes = 0
        last_ui_update = 0.0
        t_start = time.perf_counter()

        with open(filepath, "rb") as f:
            for seq_num in range(total_chunks):
                chunk = f.read(chunk_size)
                sock.sendall(pack_data_chunk(seq_num, chunk))
                sent_bytes += len(chunk)

                now = time.perf_counter()
                if on_progress and (now - last_ui_update >= 0.05 or seq_num == total_chunks - 1):
                    on_progress(sent_bytes, max(filesize, 1))
                    last_ui_update = now

        # 4. Kirim Penanda Akhir (END)
        sock.sendall(pack_ctrl_message(MSG_END, {"total_chunks": total_chunks}))

        # 5. Terima Summary verifikasi dari Server
        hdr = recv_exact(sock, CTRL_HEADER_SIZE)
        msg_type, plen = struct.unpack(CTRL_HEADER_FMT, hdr)
        if msg_type != MSG_SUMMARY:
            raise ValueError(f"Mengharapkan MSG_SUMMARY, menerima {msg_type}")
        server_summary: Dict[str, Any] = unpack_ctrl_payload(recv_exact(sock, plen))

        t_end = time.perf_counter()
        client_duration = max(t_end - t_start, 1e-6)

        if on_progress:
            on_progress(sent_bytes, max(filesize, 1))

        # Gabungkan metrik verifikasi server dengan waktu client & handshake RTT
        throughput_kbps = (sent_bytes / 1024.0) / client_duration
        throughput_mbps = (sent_bytes * 8.0) / (client_duration * 1_000_000.0)
        transport_hdr, overhead_pct = calculate_overhead_pct("TCP", chunk_size)

        metrics = TransferMetrics(
            timestamp=now_iso(),
            protocol="TCP",
            role="CLIENT",
            peer_ip=server_ip,
            port=port,
            filename=filename,
            expected_bytes=filesize,
            transferred_bytes=int(server_summary.get("transferred_bytes", sent_bytes)),
            chunk_size=chunk_size,
            expected_chunks=total_chunks,
            received_chunks=int(server_summary.get("received_chunks", total_chunks)),
            lost_chunks=int(server_summary.get("lost_chunks", 0)),
            duplicate_chunks=int(server_summary.get("duplicate_chunks", 0)),
            out_of_order_chunks=int(server_summary.get("out_of_order_chunks", 0)),
            packet_loss_pct=float(server_summary.get("packet_loss_pct", 0.0)),
            duration_sec=round(client_duration, 4),
            throughput_kbps=round(throughput_kbps, 2),
            throughput_mbps=round(throughput_mbps, 4),
            connect_rtt_ms=round(connect_rtt_ms, 3),
            expected_sha256=expected_sha256,
            actual_sha256=str(server_summary.get("actual_sha256", "")),
            integrity_ok=bool(server_summary.get("integrity_ok", False)),
            transport_header_bytes=transport_hdr,
            header_overhead_pct=overhead_pct,
        )

        status_str = "UTUH (VALID)" if metrics.integrity_ok else "RUSAK (CORRUPT)"
        log(
            f"[TCP CLIENT] Selesai! Durasi: {metrics.duration_sec:.4f} s | "
            f"Throughput: {metrics.throughput_mbps:.3f} Mbps ({metrics.throughput_kbps:.1f} KB/s) | "
            f"Loss: {metrics.packet_loss_pct:.2f}% | Integritas: {status_str}"
        )
        return metrics
    finally:
        sock.close()


def measure_rtt_tcp(
    server_ip: str,
    port: int,
    count: int = 5,
    source_ip: str = "",
    on_log: LogCallback = None,
) -> Dict[str, Any]:
    """Mengukur RTT (Round-Trip Time) aplikasi di atas TCP sebanyak `count` kali."""
    rtts = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5.0)
    if source_ip and source_ip not in ("0.0.0.0", "AUTO"):
        sock.bind((source_ip, 0))
    try:
        t_c0 = time.perf_counter()
        sock.connect((server_ip, port))
        handshake_ms = (time.perf_counter() - t_c0) * 1000.0
        if on_log:
            on_log(f"[TCP RTT] 3-Way Handshake RTT: {handshake_ms:.3f} ms")

        for i in range(1, count + 1):
            t0 = time.perf_counter()
            sock.sendall(pack_ctrl_message(MSG_PING, {"seq": i}))
            hdr = recv_exact(sock, CTRL_HEADER_SIZE)
            mtype, plen = struct.unpack(CTRL_HEADER_FMT, hdr)
            if mtype == MSG_PONG:
                _ = recv_exact(sock, plen)
                rtt_ms = (time.perf_counter() - t0) * 1000.0
                rtts.append(rtt_ms)
                if on_log:
                    on_log(f"[TCP RTT] Probe #{i}: {rtt_ms:.3f} ms")
            time.sleep(0.05)

        return {
            "protocol": "TCP",
            "handshake_ms": round(handshake_ms, 3),
            "samples_ms": [round(x, 3) for x in rtts],
            "min_ms": round(min(rtts), 3) if rtts else 0.0,
            "avg_ms": round(sum(rtts) / len(rtts), 3) if rtts else 0.0,
            "max_ms": round(max(rtts), 3) if rtts else 0.0,
            "lost": count - len(rtts),
        }
    finally:
        sock.close()
