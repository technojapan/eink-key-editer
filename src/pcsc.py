"""Windows / macOS 自動判別の PC/SC ファサードモジュール。"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    from .pcsc_win import (
        PCSCCardSession,
        PCSCError,
        get_reader_card_state,
        is_pasori_rc_s300,
        list_readers,
    )
elif sys.platform == "darwin":
    from .pcsc_mac import (
        PCSCCardSession,
        PCSCError,
        get_reader_card_state,
        is_pasori_rc_s300,
        list_readers,
    )
else:
    class PCSCError(IOError):
        """未対応OS向けスタブ例外。"""

    class PCSCCardSession:  # type: ignore[no-redef]
        def __init__(self, reader_name: str, exclusive: bool = True, **kwargs) -> None:
            raise RuntimeError(f"現在のOS ({sys.platform}) はPC/SCネイティブ通信に未対応です（Windows / macOS対応）")

    def list_readers():
        return []

    def is_pasori_rc_s300(reader_name: str) -> bool:
        upper = reader_name.upper()
        return "RC-S300" in upper or "SONY" in upper or "PASORI" in upper

    def get_reader_card_state(reader_name: str) -> dict:
        return {
            "reader_ok": False,
            "tag_ok": False,
            "tag_status": "unsupported_os",
            "detail": f"現在のOS ({sys.platform}) はPC/SCネイティブ通信に未対応です",
        }

__all__ = [
    "PCSCCardSession",
    "PCSCError",
    "get_reader_card_state",
    "is_pasori_rc_s300",
    "list_readers",
]
