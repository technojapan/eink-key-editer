"""E-Ink スマート・キーホルダー (1.54インチ 6色モデル) 向け転送シーケンス実行モジュール。"""

from __future__ import annotations

import time
from typing import Callable, Optional, Sequence

from .einky_protocol import (
    INFO_COMMAND,
    POLL_COMMAND,
    REFRESH_COMMAND,
    build_packets,
    encode_pixels,
    poll_busy,
    require_ack,
    validate_info,
)

TOTAL_TIMEOUT_MS = 150_000
POLL_TIMEOUT_MS = 90_000
INITIAL_POLL_WAIT_MS = 3_000
POLL_INTERVAL_MS = 750


def default_now_ms() -> int:
    """単調増加時計からミリ秒を取得する。"""
    return time.monotonic_ns() // 1_000_000


def default_sleep_ms(ms: int) -> None:
    """指定ミリ秒スリープする。"""
    time.sleep(ms / 1000.0)


def run_transfer(
    color_ids: Sequence[int],
    exchange: Callable[[bytes], bytes],
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[str, int, int], None] = lambda msg, cur, total: None,
    now_ms: Callable[[], int] = default_now_ms,
    sleep_ms: Callable[[int], None] = default_sleep_ms,
    before_exchange: Callable[[int], None] = lambda remaining_ms: None,
    packet_delay_ms: int = 0,
    block_delay_ms: int = 0,
    max_fragment_size: int = 250,
    packet_retries: int = 0,
    retry_delay_ms: int = 150,
) -> None:
    """画像データ (240x240 論理色ID配列) をタグへ1回だけ転送する。

    Args:
        color_ids: 57,600要素の論理色ID列 (0, 1, 2, 3, 5, 7)
        exchange: APDUコマンドを送り応答バイト列を返す関数
        cancelled: 中断要求時に True を返す関数
        progress: (メッセージ, 現在ステップ, 総ステップ) を通知するコールバック
        now_ms: 現在時刻 (ms) を返す関数
        sleep_ms: 指定ミリ秒待機する関数
        before_exchange: 各APDU送信前に残り予算時間 (ms) を通知する関数
    """
    start = now_ms()
    poll_start: Optional[int] = None

    def check_active() -> None:
        if cancelled():
            raise IOError("転送を中止しました")
        now = now_ms()
        if now - start >= TOTAL_TIMEOUT_MS:
            raise IOError("転送の総制限時間を超えました")
        if poll_start is not None and now - poll_start >= POLL_TIMEOUT_MS:
            raise IOError("更新待ちの制限時間を超えました")

    def send(command: bytes) -> bytes:
        check_active()
        now = now_ms()
        remaining = TOTAL_TIMEOUT_MS - (now - start)
        if poll_start is not None:
            remaining = min(remaining, POLL_TIMEOUT_MS - (now - poll_start))
        before_exchange(remaining)
        check_active()
        response = exchange(command)
        check_active()
        return response

    def wait_for(ms: int) -> None:
        wait_start = now_ms()
        while True:
            check_active()
            remaining = ms - (now_ms() - wait_start)
            if remaining <= 0:
                return
            sleep_ms(min(50, remaining))

    check_active()
    progress("機器情報を再取得して照合しています", 0, 130)
    profile = validate_info(send(INFO_COMMAND))
    check_active()

    packets = build_packets(encode_pixels(color_ids, profile), max_fragment_size=max_fragment_size)
    total_packets = len(packets)
    total_retries = 0
    for idx, packet in enumerate(packets):
        detail = f"pkt={idx + 1}/{total_packets} r={packet[2]} b={packet[5]} f={packet[6]} last={packet[3]} len={len(packet)}"
        attempt = 0
        while True:
            resp = send(packet)
            if resp == b"\x90\x00":
                break
            if resp in (b"\x6f\x00", b"\x69\x85") and attempt < packet_retries:
                attempt += 1
                total_retries += 1
                sw_hex = resp.hex(" ").upper()
                progress(
                    f"画像転送 {idx + 1}/{total_packets}（{sw_hex} 再試行 {attempt}/{packet_retries}）",
                    idx,
                    total_packets + 2,
                )
                wait_for(retry_delay_ms)
                continue
            require_ack(resp, "画像転送", detail=f"{detail}, retries={total_retries}")
        progress(f"画像転送 {idx + 1}/{total_packets}", idx + 1, total_packets + 2)
        if packet[3] == 1 and block_delay_ms > 0:
            wait_for(block_delay_ms)
        elif packet_delay_ms > 0:
            wait_for(packet_delay_ms)

    progress("画面更新要求を送信しています", total_packets + 1, total_packets + 2)
    if block_delay_ms > 0:
        wait_for(max(300, block_delay_ms))
    refresh_attempt = 0
    while True:
        refresh_resp = send(REFRESH_COMMAND)
        if refresh_resp == b"\x90\x00":
            break
        if refresh_resp in (b"\x6f\x00", b"\x69\x85") and refresh_attempt < packet_retries:
            refresh_attempt += 1
            progress(
                f"画面更新要求を再試行しています ({refresh_attempt}/{packet_retries})",
                total_packets + 1,
                total_packets + 2,
            )
            wait_for(max(200, retry_delay_ms))
            continue
        require_ack(refresh_resp, "更新要求")

    poll_start = now_ms()
    progress(
        "今キーホルダーの画像書き換え中です。点滅しているのは正常な動作です。完了まで絶対に触らないでください",
        total_packets + 1,
        total_packets + 2,
    )
    wait_for(INITIAL_POLL_WAIT_MS)
    poll_6f_errors = 0
    while True:
        poll_resp = send(POLL_COMMAND)
        if poll_resp == b"\x6f\x00" and packet_retries > 0 and poll_6f_errors < 10:
            poll_6f_errors += 1
            wait_for(POLL_INTERVAL_MS)
            continue
        if not poll_busy(poll_resp):
            break
        poll_6f_errors = 0
        wait_for(POLL_INTERVAL_MS)
    check_active()
    progress(
        "書き換えが完了しました、キーホルダーをリーダーから離しても大丈夫です。",
        total_packets + 2,
        total_packets + 2,
    )
