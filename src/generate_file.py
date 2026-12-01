"""
generate_file.py
Utilitas pembuat berkas uji (test files) dengan ukuran deterministik
agar pengujian TCP dan UDP menggunakan beban kerja (workload) yang identik.
"""

import argparse
import os
import random
from protocol import compute_sha256


def generate_test_file(output_path: str, size_kb: int, mode: str = "binary", seed: int = 42) -> tuple[str, str]:
    """
    Membuat berkas uji dengan ukuran tepat `size_kb` KB.
    mode:
      - 'binary': data biner pseudo-acak deterministik (tidak mudah terkompresi)
      - 'text'  : baris teks terstruktur dengan nomor baris (mudah diamati jika korup)
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    target_bytes = size_kb * 1024
    rng = random.Random(seed)

    with open(output_path, "wb") as f:
        written = 0
        if mode == "text":
            line_no = 1
            while written < target_bytes:
                line = f"[LINE-{line_no:06d}] PBL2-JARKOM TCP vs UDP File Transfer Workload Test Data.\n".encode("utf-8")
                remaining = target_bytes - written
                if len(line) > remaining:
                    f.write(line[:remaining])
                    written += remaining
                else:
                    f.write(line)
                    written += len(line)
                    line_no += 1
        else:
            block_size = 65536
            while written < target_bytes:
                to_write = min(block_size, target_bytes - written)
                f.write(rng.randbytes(to_write))
                written += to_write

    sha256 = compute_sha256(output_path)
    return output_path, sha256


def generate_default_suite(base_dir: str) -> list[tuple[str, int, str]]:
    """Membuat paket file uji standar: 100 KB (teks), 1 MB, 5 MB, dan 10 MB (biner)."""
    specs = [
        ("test_100KB.txt", 100, "text"),
        ("test_1MB.bin", 1024, "binary"),
        ("test_5MB.bin", 5 * 1024, "binary"),
        ("test_10MB.bin", 10 * 1024, "binary"),
    ]
    results = []
    for name, size_kb, mode in specs:
        path = os.path.join(base_dir, name)
        _, sha = generate_test_file(path, size_kb=size_kb, mode=mode)
        results.append((path, size_kb, sha))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generator file uji untuk PBL 2 Jarkom (TCP vs UDP)")
    parser.add_argument("--out-dir", default="test_files", help="Direktori tujuan file uji")
    parser.add_argument("--size-kb", type=int, default=0, help="Buat 1 file dengan ukuran tertentu (KB). Kosongkan untuk paket default.")
    parser.add_argument("--mode", choices=["binary", "text"], default="binary", help="Jenis isi berkas")
    args = parser.parse_args()

    if args.size_kb > 0:
        ext = "txt" if args.mode == "text" else "bin"
        out_path = os.path.join(args.out_dir, f"test_{args.size_kb}KB.{ext}")
        path, sha = generate_test_file(out_path, args.size_kb, mode=args.mode)
        print(f"[OK] Dibuat: {path} ({args.size_kb} KB) | SHA-256: {sha[:16]}...")
    else:
        for path, size_kb, sha in generate_default_suite(args.out_dir):
            print(f"[OK] Dibuat: {path} ({size_kb} KB) | SHA-256: {sha[:16]}...")
