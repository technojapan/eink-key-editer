"""E-Ink スマート・キーホルダー (1.54インチ 240x240 6色モデル) 向け NFC プロトコル実装。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence, Tuple


INFO_COMMAND: bytes = bytes([0x00, 0xD1, 0x00, 0x00, 0x00])
REFRESH_COMMAND: bytes = bytes([0xF0, 0xD4, 0x85, 0x80, 0x00])
POLL_COMMAND: bytes = bytes([0xF0, 0xDE, 0x00, 0x00, 0x01])

# アプリ論理色ID -> wire 4bitコード
COLOR_MAPPING: Dict[int, int] = {
    0: 0,  # 黒
    1: 1,  # 白
    2: 3,  # 赤
    3: 2,  # 黄
    5: 6,  # 緑
    7: 5,  # 青
}

# アプリ論理色ID -> プレビューRGB (R, G, B)
PALETTE_RGB: Dict[int, Tuple[int, int, int]] = {
    0: (0x00, 0x00, 0x00),  # 黒
    1: (0xFF, 0xFF, 0xFF),  # 白
    2: (0xFF, 0x00, 0x00),  # 赤
    3: (0xFF, 0xFF, 0x00),  # 黄
    5: (0x00, 0xA0, 0x40),  # 緑
    7: (0x00, 0x50, 0xFF),  # 青
}

INFO_TLV_LENGTHS: Dict[int, int] = {
    0xA0: 7,
    0xA1: 7,
    0xB1: 1,
    0xB2: 1,
    0xB3: 1,
    0xC0: 4,
    0xC1: 4,
    0xD1: 7,
    0xE0: 14,
}

INFO_TLV_GUARDS: Dict[int, bytes] = {
    0xA0: bytes([0xF0, 0x07, 0x60, 0x00, 0xF0, 0x00, 0xF0]),
    0xC0: bytes([0x20, 0x1E, 0xA0, 0x01]),
    0xD1: bytes([0x01, 0x20, 0x00, 0x00, 0x00, 0x00, 0x00]),
    0xE0: bytes([0x46, 0xE0, 0x00, 0x80, 0x01, 0x81, 0x02, 0x83, 0x03, 0x82, 0x05, 0x86, 0x07, 0x85]),
}

ALLOWED_SAFE_ERRORS = frozenset(
    {
        "INFO応答長が一致しません",
        "INFO TLVが途切れています",
        "INFOタグが重複しています",
        "INFOタグ構造が一致しません",
        "INFOガードが一致しません",
        "INFOタグ集合が一致しません",
        "対応する画像寸法・色コードではありません",
        "画像画素数が一致しません",
        "未対応の色IDです",
        "LZOブロック長が範囲外です",
        "転送バッファ寸法が一致しません",
        "更新状態応答の形式が不正です",
        "転送を中止しました",
        "転送の総制限時間を超えました",
        "更新待ちの制限時間を超えました",
        "転送待機が中断されました",
        "接続が変わりました",
        "操作を中断しました",
        "接続セッションが無効です",
        "INFO: 厳密な9000応答ではありません",
        "画像転送: 厳密な9000応答ではありません",
        "更新要求: 厳密な9000応答ではありません",
        "更新状態: 厳密な9000応答ではありません",
    }
)


@dataclass(frozen=True)
class EinkyProfile:
    """検証済みの Einky デバイスプロファイル。"""

    width: int
    height: int
    channels: Mapping[int, int]


def require_ack(response: bytes, stage: str, detail: str = "") -> None:
    """応答が厳密に 90 00 の2バイトであることを検証する。"""
    if response != b"\x90\x00":
        # 応答自体は短いステータスワード想定（最大8バイトまでhex表示、生データは制限）
        rx_hex = response[:8].hex(" ").upper() if response else "<EMPTY>"
        suffix = f" [{detail}, rx={rx_hex} ({len(response)}B)]" if detail else f" [rx={rx_hex} ({len(response)}B)]"
        raise RuntimeError(f"{stage}: 厳密な9000応答ではありません{suffix}")


def validate_info(reply: bytes) -> EinkyProfile:
    """機器情報 (00 D1 00 00 00) の応答を厳密に検証しプロファイルを返す。"""
    if len(reply) != 66:
        raise ValueError("INFO応答長が一致しません")
    require_ack(reply[64:66], "INFO")

    seen = set()
    pos = 0
    while pos < 64:
        if pos + 2 > 64:
            raise ValueError("INFO TLVが途切れています")
        tag = reply[pos]
        length = reply[pos + 1]
        pos += 2
        if tag in seen:
            raise ValueError("INFOタグが重複しています")
        seen.add(tag)
        if INFO_TLV_LENGTHS.get(tag) != length or pos + length > 64:
            raise ValueError("INFOタグ構造が一致しません")
        expected = INFO_TLV_GUARDS.get(tag)
        if expected is not None and reply[pos : pos + length] != expected:
            raise ValueError("INFOガードが一致しません")
        # C1 は個体識別子候補のため値制限もログ出力も行わない
        pos += length

    if pos != 64 or seen != set(INFO_TLV_LENGTHS.keys()):
        raise ValueError("INFOタグ集合が一致しません")

    return EinkyProfile(width=240, height=240, channels=dict(COLOR_MAPPING))


def parse_info_safe(reply: bytes) -> Dict[str, object]:
    """診断表示用に機器情報応答を解析する（機密候補 C1 は自動マスク）。"""
    result: Dict[str, object] = {
        "length": len(reply),
        "sw": reply[-2:].hex(" ").upper() if len(reply) >= 2 else "",
        "compatible": False,
        "error": None,
        "tlvs": [],
    }
    try:
        profile = validate_info(reply)
        result["compatible"] = True
        result["width"] = profile.width
        result["height"] = profile.height
    except Exception as exc:
        result["error"] = safe_error(exc)

    # 応答が2バイト以上あれば可能な範囲でTLVをダンプ（C1は伏せる）
    body = reply[:-2] if len(reply) >= 2 else reply
    pos = 0
    tlvs: List[Dict[str, object]] = []
    while pos + 2 <= len(body):
        tag = body[pos]
        length = body[pos + 1]
        pos += 2
        if pos + length > len(body):
            tlvs.append({"tag": f"{tag:02X}", "length": length, "value": "<TRUNCATED>"})
            break
        val = body[pos : pos + length]
        pos += length
        if tag == 0xC1:
            display_val = f"<REDACTED {length} bytes>"
        else:
            display_val = val.hex(" ").upper()
        guard = INFO_TLV_GUARDS.get(tag)
        tlvs.append(
            {
                "tag": f"{tag:02X}",
                "length": length,
                "value": display_val,
                "guard_match": (val == guard) if guard is not None else None,
            }
        )
    result["tlvs"] = tlvs
    return result


def encode_pixels(color_ids: Sequence[int], profile: EinkyProfile) -> List[bytes]:
    """240x240 の論理色ID配列を 4つの 7,200バイト領域へパッキングする。

    入力は左上原点の row-major。wire 出力は上から下、各行は右から左へ走査し、
    先に走査した画素を上位 nibble、次を下位 nibble に格納する。
    """
    if profile.width != 240 or profile.height != 240 or dict(profile.channels) != COLOR_MAPPING:
        raise ValueError("対応する画像寸法・色コードではありません")
    if len(color_ids) != 240 * 240:
        raise ValueError("画像画素数が一致しません")

    packed = bytearray(28800)
    out_idx = 0
    width = profile.width
    for y in range(profile.height):
        row_start = y * width
        for x in range(width - 1, -1, -2):
            hi = COLOR_MAPPING.get(color_ids[row_start + x])
            lo = COLOR_MAPPING.get(color_ids[row_start + x - 1])
            if hi is None or lo is None:
                raise ValueError("未対応の色IDです")
            packed[out_idx] = (hi << 4) | lo
            out_idx += 1

    raw_bytes = bytes(packed)
    return [raw_bytes[i * 7200 : (i + 1) * 7200] for i in range(4)]


def literal_lzo(data: bytes) -> bytes:
    """4〜2,000バイトのデータを LZO1X literal-only 形式でラップする。"""
    n = len(data)
    if n < 4 or n > 2000:
        raise ValueError("LZOブロック長が範囲外です")

    out = bytearray()
    if n <= 238:
        out.append(17 + n)
    else:
        out.append(0)
        remaining = n - 18
        while remaining > 255:
            out.append(0)
            remaining -= 255
        out.append(remaining)
    out.extend(data)
    out.extend(b"\x11\x00\x00")
    return bytes(out)


def build_packets(buffers: Sequence[bytes], max_fragment_size: int = 250) -> List[bytes]:
    """4つの7,200バイト領域から F0 D3 画像断片 APDU を生成する。

    既定の max_fragment_size=250 では128パケットになる。
    RFが不安定なリーダー向けに 120B や 60B へ縮小して送信することも可能。
    """
    if len(buffers) != 4 or any(len(b) != 7200 for b in buffers):
        raise ValueError("転送バッファ寸法が一致しません")
    if not (1 <= max_fragment_size <= 250):
        raise ValueError("断片サイズが範囲外です")

    packets: List[bytes] = []
    for region_idx, buf in enumerate(buffers):
        for block_idx in range(4):
            start = block_idx * 2000
            chunk = buf[start : min(start + 2000, len(buf))]
            compressed = literal_lzo(chunk)
            offset = 0
            fragment = 0
            while offset < len(compressed):
                end = min(offset + max_fragment_size, len(compressed))
                data_part = compressed[offset:end]
                is_last = 1 if end == len(compressed) else 0
                lc = len(data_part) + 2
                header = bytes([0xF0, 0xD3, region_idx, is_last, lc, block_idx, fragment])
                packets.append(header + data_part)
                offset = end
                fragment += 1
    return packets


def poll_busy(response: bytes) -> bool:
    """状態確認 (F0 DE 00 00 01) の応答を検証し、busy なら True、idle 候補なら False を返す。"""
    if len(response) != 3 or response[0] not in (0, 1):
        raise RuntimeError("更新状態応答の形式が不正です")
    require_ack(response[1:3], "更新状態")
    return response[0] == 1


def safe_error(error: Exception) -> str:
    """機器の生データを含まない安全なエラーメッセージのみを返す。"""
    msg = str(error)
    if msg in ALLOWED_SAFE_ERRORS:
        return msg
    # パケット番号・短いSW診断付きの固定フォーマットエラーは許可（C1等の機密は含まない）
    for prefix in (
        "INFO: 厳密な9000応答ではありません",
        "画像転送: 厳密な9000応答ではありません",
        "更新要求: 厳密な9000応答ではありません",
        "更新状態: 厳密な9000応答ではありません",
        "更新状態応答の形式が不正です",
    ):
        if msg.startswith(prefix):
            return msg
    return "通信または処理エラー（詳細の生データは非記録）"
