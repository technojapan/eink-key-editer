"""E-Ink スマート・キーホルダー向けプロトコルおよび転送シーケンスの単体テスト。"""

from __future__ import annotations

import unittest
from typing import Callable, List, Optional

from src.einky_protocol import (
    COLOR_MAPPING,
    INFO_COMMAND,
    POLL_COMMAND,
    REFRESH_COMMAND,
    EinkyProfile,
    build_packets,
    encode_pixels,
    literal_lzo,
    parse_info_safe,
    poll_busy,
    require_ack,
    safe_error,
    validate_info,
)
from src.einky_transfer import run_transfer


def _hex(s: str) -> bytes:
    return bytes.fromhex(s)


def _sample_info() -> bytearray:
    # 合成・C1伏せ済みのテスト用フィクスチャ（実機C1ではない）
    return bytearray(
        _hex(
            "A0 07 F0 07 60 00 F0 00 F0 "
            "A1 07 01 FF FF FF FF FF FF "
            "B1 01 21 B2 01 14 B3 01 00 "
            "C0 04 20 1E A0 01 "
            "C1 04 00 00 00 00 "
            "D1 07 01 20 00 00 00 00 00 "
            "E0 0E 46 E0 00 80 01 81 02 83 03 82 05 86 07 85 "
            "90 00"
        )
    )


class TestEinkyProtocol(unittest.TestCase):
    def test_strict_info_and_opaque_c1(self) -> None:
        info = bytes(_sample_info())
        self.assertEqual(len(info), 66)
        profile = validate_info(info)
        self.assertEqual(profile.width, 240)
        self.assertEqual(profile.height, 240)
        self.assertEqual(dict(profile.channels), COLOR_MAPPING)

        # C1 を変更しても受理される
        changed = _sample_info()
        for i in range(35, 39):
            changed[i] = 0xAA
        self.assertEqual(profile, validate_info(bytes(changed)))

        # parse_info_safe は C1 の実値を出力しない
        parsed = parse_info_safe(bytes(changed))
        self.assertTrue(parsed["compatible"])
        c1_entry = [t for t in parsed["tlvs"] if t["tag"] == "C1"][0]
        self.assertNotIn("AA", str(c1_entry["value"]))
        self.assertIn("REDACTED", str(c1_entry["value"]))

    def test_rejects_guard_mutation_truncation_duplicate_unknown(self) -> None:
        guard_indices = [2, 3, 4, 5, 6, 7, 8, 29, 30, 31, 32, 41, 42, 43, 44, 45, 46, 47] + list(range(50, 64))
        for idx in guard_indices:
            mutated = _sample_info()
            mutated[idx] ^= 1
            with self.assertRaises(ValueError):
                validate_info(bytes(mutated))

        base = bytes(_sample_info())
        for n in range(66):
            with self.assertRaises(ValueError):
                validate_info(base[:n])
        with self.assertRaises(ValueError):
            validate_info(base + b"\x00")

        for idx in [1, 10, 19, 22, 25, 28, 34, 40, 49]:
            mutated = _sample_info()
            mutated[idx] = (mutated[idx] + 1) & 0xFF
            with self.assertRaises(ValueError):
                validate_info(bytes(mutated))

        dup = _sample_info()
        dup[21] = 0xB1
        with self.assertRaises(ValueError):
            validate_info(bytes(dup))

        unk = _sample_info()
        unk[21] = 0xB4
        with self.assertRaises(ValueError):
            validate_info(bytes(unk))

        bad_sw = _sample_info()
        bad_sw[64] = 0x69
        with self.assertRaises(RuntimeError):
            validate_info(bytes(bad_sw))

    def test_encode_colors_and_scan_order(self) -> None:
        profile = validate_info(bytes(_sample_info()))
        for cid, nibble in COLOR_MAPPING.items():
            encoded = encode_pixels([cid] * 57600, profile)
            self.assertEqual(len(encoded), 4)
            expected_byte = nibble * 17
            self.assertTrue(all(len(buf) == 7200 and all(b == expected_byte for b in buf) for buf in encoded))

        pixels = [1] * 57600
        pixels[0] = 0
        pixels[239] = 2
        pixels[57360] = 5
        pixels[57599] = 7
        pixels[238] = 3
        pixels[237] = 5
        pixels[236] = 7
        pixels[479] = 7
        pixels[478] = 2
        for q in range(1, 4):
            prev_row = (q * 60 - 1) * 240
            next_row = q * 60 * 240
            pixels[prev_row + 1] = 2
            pixels[prev_row] = 3
            pixels[next_row + 239] = 5
            pixels[next_row + 238] = 7

        out = encode_pixels(pixels, profile)
        self.assertEqual(out[0][0], 0x32)
        self.assertEqual(out[0][1], 0x65)
        self.assertEqual(out[0][119], 0x10)
        self.assertEqual(out[0][120], 0x53)
        for q in range(1, 4):
            self.assertEqual(out[q - 1][-1], 0x32)
            self.assertEqual(out[q][0], 0x65)
        self.assertEqual(out[3][59 * 120], 0x51)
        self.assertEqual(out[3][-1], 0x16)

        with self.assertRaises(ValueError):
            encode_pixels([1] * 10, profile)
        with self.assertRaises(ValueError):
            encode_pixels(pixels, EinkyProfile(239, 240, COLOR_MAPPING))

    def test_literal_lzo_boundaries(self) -> None:
        for n in [4, 18, 19, 238, 239, 273, 274, 528, 1200, 2000]:
            raw = bytes((i * 37 + n) & 0xFF for i in range(n))
            enc = literal_lzo(raw)
            if enc[0] > 17:
                cursor = 1
                dec_len = enc[0] - 17
            else:
                cursor = 1
                dec_len = 18
                while enc[cursor] == 0:
                    dec_len += 255
                    cursor += 1
                dec_len += enc[cursor]
                cursor += 1
            self.assertEqual(dec_len, n)
            self.assertEqual(enc[cursor : cursor + n], raw)
            self.assertEqual(enc[cursor + n :], b"\x11\x00\x00")
            if n == 2000:
                self.assertEqual(len(enc), 2012)
                self.assertEqual(enc[:9], bytes([0, 0, 0, 0, 0, 0, 0, 0, 0xC5]))
            if n == 1200:
                self.assertEqual(len(enc), 1209)
                self.assertEqual(enc[:6], bytes([0, 0, 0, 0, 0, 0xA2]))

        for bad_n in [0, 1, 2, 3, 2001]:
            with self.assertRaises(ValueError):
                literal_lzo(bytes(bad_n))

    def test_packet_framing(self) -> None:
        buffers = [bytes((i + b) & 0xFF for i in range(7200)) for b in range(4)]
        pkts = build_packets(buffers)
        self.assertEqual(len(pkts), 128)
        idx = 0
        for region in range(4):
            for block in range(4):
                count = 5 if block == 3 else 9
                joined = bytearray()
                for frag in range(count):
                    pkt = pkts[idx]
                    idx += 1
                    self.assertEqual(pkt[0], 0xF0)
                    self.assertEqual(pkt[1], 0xD3)
                    self.assertEqual(pkt[2], region)
                    self.assertEqual(pkt[3], 1 if frag == count - 1 else 0)
                    self.assertEqual(pkt[4], len(pkt) - 5)
                    self.assertEqual(pkt[5], block)
                    self.assertEqual(pkt[6], frag)
                    self.assertTrue(8 <= len(pkt) <= 257)
                    joined.extend(pkt[7:])
                raw = buffers[region][block * 2000 : min(block * 2000 + 2000, 7200)]
                self.assertEqual(bytes(joined), literal_lzo(raw))

    def test_ack_poll_and_safe_error(self) -> None:
        require_ack(b"\x90\x00", "test")
        for bad in [b"\x90", b"\x69\x82", b"\x00\x90\x00", b"\x90\x00\x00"]:
            with self.assertRaises(RuntimeError):
                require_ack(bad, "test")
        self.assertFalse(poll_busy(b"\x00\x90\x00"))
        self.assertTrue(poll_busy(b"\x01\x90\x00"))
        for bad in [b"\x90\x00", b"\x02\x90\x00", b"\x01\x69\x82", b""]:
            with self.assertRaises(RuntimeError):
                poll_busy(bad)

        self.assertNotIn("secret", safe_error(IOError("secret device id")))
        self.assertEqual(safe_error(ValueError("INFOガードが一致しません")), "INFOガードが一致しません")

    def test_full_transfer_sequence(self) -> None:
        clock = 0
        polls = 0
        commands: List[bytes] = []
        sleeps: List[int] = []
        budgets: List[int] = []
        messages: List[str] = []

        def exchange(cmd: bytes) -> bytes:
            nonlocal polls
            commands.append(cmd)
            ins = cmd[1]
            if ins == 0xD1:
                return bytes(_sample_info())
            if ins == 0xDE:
                polls += 1
                return b"\x01\x90\x00" if polls == 1 else b"\x00\x90\x00"
            return b"\x90\x00"

        def sleep_fn(ms: int) -> None:
            nonlocal clock
            sleeps.append(ms)
            clock += ms

        run_transfer(
            color_ids=[1] * 57600,
            exchange=exchange,
            cancelled=lambda: False,
            progress=lambda msg, cur, tot: messages.append(msg),
            now_ms=lambda: clock,
            sleep_ms=sleep_fn,
            before_exchange=lambda rem: budgets.append(rem),
        )

        self.assertEqual(len(commands), 132)
        self.assertEqual(commands[0], INFO_COMMAND)
        self.assertEqual(commands[129], REFRESH_COMMAND)
        self.assertEqual(commands[130], POLL_COMMAND)
        self.assertEqual(commands[131], POLL_COMMAND)
        self.assertEqual(clock, 3750)
        self.assertTrue(all(1 <= s <= 50 for s in sleeps))
        self.assertEqual(budgets[0], 150000)
        self.assertEqual(budgets[130], 87000)
        self.assertEqual(budgets[131], 86250)
        self.assertIn("実画面を確認してください", messages[-1])


if __name__ == "__main__":
    unittest.main()
