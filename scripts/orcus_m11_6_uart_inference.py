#!/usr/bin/env python3
"""ULX3S-85F UART loader/runner for an ORCUS v2 compiled M8 package.

Requires pyserial. This transports only weight/token ingress, initialization,
descriptors and final output reads; the RTL top-level has no host KV port.
"""
from __future__ import annotations
import argparse
import json
import struct
import sys
import time
from pathlib import Path

import serial

SYNC = 0xA5
CMD_DESCRIPTOR = 0x01
CMD_MEM_WRITE = 0x02
CMD_MEM_READ = 0x03
CMD_INIT_WORD = 0x04
CMD_POLL = 0x05


def read_exact(port: serial.Serial, count: int, timeout_s: float = 5.0) -> bytes:
    deadline = time.monotonic() + timeout_s
    chunks = bytearray()
    while len(chunks) < count and time.monotonic() < deadline:
        part = port.read(count - len(chunks))
        if part:
            chunks.extend(part)
    if len(chunks) != count:
        raise TimeoutError(f"UART response timeout: expected {count} bytes, got {len(chunks)}")
    return bytes(chunks)


def send_command(port: serial.Serial, command: int, payload: bytes = b"") -> None:
    port.write(bytes((SYNC, command)) + payload)
    port.flush()


def expect_ack(port: serial.Serial, expected: int) -> None:
    actual = read_exact(port, 1)[0]
    if actual != expected:
        raise RuntimeError(f"board NACK/invalid response: expected 0x{expected:02x}, got 0x{actual:02x}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True, help="USB serial device, e.g. COM5 or /dev/ttyUSB0")
    parser.add_argument("--package", required=True, type=Path, help="JSON exported from compile_m8_block_descriptors_v2")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--poll-interval", type=float, default=0.05)
    args = parser.parse_args()
    package = json.loads(args.package.read_text(encoding="utf-8"))

    descriptors = package.get("descriptor_words")
    host_words = package.get("host_memory_words")
    init_words = package.get("bank1_init")
    if not isinstance(descriptors, list) or not isinstance(host_words, list) or not isinstance(init_words, list):
        raise ValueError("package must contain descriptor_words, host_memory_words and bank1_init")

    with serial.Serial(args.port, args.baud, timeout=args.timeout, write_timeout=args.timeout) as port:
        time.sleep(0.15)
        port.reset_input_buffer()
        for address, word in host_words:
            send_command(port, CMD_MEM_WRITE, struct.pack("<QI", int(address), int(word)))
            expect_ack(port, 0x82)
        for global_word, word in init_words:
            if not 0 <= int(global_word) < 2048:
                raise ValueError(f"Bank-1 initialization word outside 11-bit SRAM map: {global_word}")
            send_command(port, CMD_INIT_WORD, struct.pack("<HI", int(global_word), int(word)))
            expect_ack(port, 0x84)

        for index, descriptor_word in enumerate(descriptors):
            payload = int(descriptor_word).to_bytes(40, "little")
            send_command(port, CMD_DESCRIPTOR, payload)
            expect_ack(port, 0x81)
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                send_command(port, CMD_POLL)
                marker = read_exact(port, 1)[0]
                if marker == 0x01:
                    record = int.from_bytes(read_exact(port, 8), "little")
                    print(f"descriptor[{index}] completion=0x{record:016x}")
                    break
                if marker != 0x00:
                    raise RuntimeError(f"unexpected completion marker 0x{marker:02x}")
                time.sleep(args.poll_interval)
            else:
                raise TimeoutError(f"descriptor[{index}] completion timed out")
        expected_words = [int(word) for pair in package.get("expected_output_words", []) for word in pair]
        output_base = int(package.get("output_iova_base", 0x400000))
        observed_words = []
        for index, expected in enumerate(expected_words):
            send_command(port, CMD_MEM_READ, struct.pack("<Q", output_base + index * 4))
            response = read_exact(port, 5)
            if response[0] != 0x83:
                raise RuntimeError(f"output read {index} failed with marker 0x{response[0]:02x}")
            actual = struct.unpack("<I", response[1:])[0]
            observed_words.append(actual)
            if actual != expected:
                raise AssertionError(
                    f"output word {index} mismatch: expected 0x{expected:08x}, got 0x{actual:08x}"
                )
        print(f"UART live inference output matched {len(observed_words)} packed words.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
