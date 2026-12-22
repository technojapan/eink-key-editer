"""実機到着前のテスト用 仮想 Einky タグ (モックトランスポート)。"""

from __future__ import annotations

import time
from typing import List


MOCK_READER_NAME = "[MOCK] 仮想 Einky 1.54インチ 6色タグ（実機なしテスト用）"

# 合成・C1=00000000 のダミー機器情報応答
MOCK_INFO_REPLY = bytes.fromhex(
    "A0 07 F0 07 60 00 F0 00 F0 "
    "A1 07 01 FF FF FF FF FF FF "
    "B1 01 21 B2 01 14 B3 01 00 "
    "C0 04 20 1E A0 01 "
    "C1 04 00 00 00 00 "
    "D1 07 01 20 00 00 00 00 00 "
    "E0 0E 46 E0 00 80 01 81 02 83 03 82 05 86 07 85 "
    "90 00"
)


class MockEinkySession:
    """実機なしでブラウザUIや転送シーケンスを検証するための仮想セッション。"""

    def __init__(self, packet_delay_ms: int = 8, busy_polls: int = 2) -> None:
        self.packet_delay_ms = packet_delay_ms
        self.busy_polls = busy_polls
        self.poll_count = 0
        self.received_packets: List[bytes] = []

    def __enter__(self) -> "MockEinkySession":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass

    def transmit(self, apdu: bytes) -> bytes:
        if len(apdu) < 2:
            return b"\x6F\x00"
        ins = apdu[1]
        if ins == 0xD1:
            return MOCK_INFO_REPLY
        if ins == 0xD3:
            self.received_packets.append(apdu)
            if self.packet_delay_ms > 0:
                time.sleep(self.packet_delay_ms / 1000.0)
            return b"\x90\x00"
        if ins == 0xD4:
            self.poll_count = 0
            return b"\x90\x00"
        if ins == 0xDE:
            self.poll_count += 1
            if self.poll_count <= self.busy_polls:
                return b"\x01\x90\x00"
            return b"\x00\x90\x00"
        return b"\x6D\x00"
