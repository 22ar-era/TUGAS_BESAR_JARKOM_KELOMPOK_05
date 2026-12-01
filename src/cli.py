"""
cli.py
Alternatif antarmuka baris perintah (CLI) untuk menjalankan Server/Client TCP & UDP
tanpa GUI (berguna untuk pengujian otomatis atau terminal).
"""

import argparse
import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from protocol import DEFAULT_CHUNK_SIZE, DEFAULT_TCP_PORT, DEFAULT_UDP_PORT, append_metrics_to_csv
from tcp_core import TCPFileServer, measure_rtt_tcp, send_file_tcp
from udp_core import UDPFileServer, measure_rtt_udp, send_file_udp


def main() -> None:
    parser = argparse.ArgumentParser(description="CLI File Transfer TCP vs UDP (PBL 2 Jarkom)")
    parser.add_argument("role", choices=["server", "client", "rtt"], help="Mode eksekusi")
    parser.add_argument("--proto", choices=["tcp", "udp"], required=True, help="Protokol transport")
    parser.add_argument("--host", default="127.0.0.1", help="IP server tujuan (client) atau bind IP (server)")
    parser.add_argument("--port", type=int, default=0, help="Port (default: 5001 TCP, 5002 UDP)")
    parser.add_argument("--file", default="", help="Path file yang akan dikirim (mode client)")
    parser.add_argument("--save-dir", default="received_files", help="Folder simpan (mode server)")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="Ukuran chunk (byte)")
    parser.add_argument("--delay-us", type=int, default=0, help="Pacing delay UDP dalam mikrodetik")
    parser.add_argument("--source-ip", default="", help="IP interface lokal keluar (LAN / Wi-Fi) untuk bind client")
    parser.add_argument("--csv", default="results/test_results.csv", help="File output metrik CSV")
    args = parser.parse_args()

    port = args.port or (DEFAULT_TCP_PORT if args.proto == "tcp" else DEFAULT_UDP_PORT)

    if args.role == "server":
        bind_host = "0.0.0.0" if args.host == "127.0.0.1" else args.host
        if args.proto == "tcp":
            srv = TCPFileServer(host=bind_host, port=port, save_dir=args.save_dir, on_log=print)
        else:
            srv = UDPFileServer(host=bind_host, port=port, save_dir=args.save_dir, on_log=print)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            srv.stop()

    elif args.role == "client":
        if not args.file:
            parser.error("--file wajib diisi pada mode client.")
        if args.proto == "tcp":
            m = send_file_tcp(args.host, port, args.file, chunk_size=args.chunk_size, source_ip=args.source_ip, on_log=print)
        else:
            m = send_file_udp(
                args.host, port, args.file, chunk_size=args.chunk_size, delay_us=args.delay_us, source_ip=args.source_ip, on_log=print
            )
        append_metrics_to_csv(args.csv, m)
        print(f"[CSV] Metrik tersimpan ke {args.csv}")

    elif args.role == "rtt":
        if args.proto == "tcp":
            res = measure_rtt_tcp(args.host, port, count=5, source_ip=args.source_ip, on_log=print)
        else:
            res = measure_rtt_udp(args.host, port, count=5, source_ip=args.source_ip, on_log=print)
        print(f"[RESULT] {res}")


if __name__ == "__main__":
    main()
