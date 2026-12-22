"""Windows 標準 winscard.dll を使った PC/SC (CCID) 通信ラッパー。

外部ライブラリ (pyscard 等) を使わず、PaSoRi RC-S300 等の PC/SC リーダーと
ISO 14443-4 (T=1 / ISO-DEP) APDU 通信を行う。
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_ubyte, c_uint32, c_void_p, c_wchar_p
import sys
from typing import List, Optional, Tuple


# PC/SC 定数
SCARD_SCOPE_USER = 0
SCARD_SHARE_EXCLUSIVE = 1
SCARD_SHARE_SHARED = 2
SCARD_PROTOCOL_T0 = 0x00000001
SCARD_PROTOCOL_T1 = 0x00000002
SCARD_LEAVE_CARD = 0
SCARD_RESET_CARD = 1
SCARD_UNPOWER_CARD = 2

# SCardGetStatusChange 用状態フラグ
SCARD_STATE_UNAWARE = 0x00000000
SCARD_STATE_UNAVAILABLE = 0x00000008
SCARD_STATE_EMPTY = 0x00000010
SCARD_STATE_PRESENT = 0x00000020
SCARD_STATE_INUSE = 0x00000100
SCARD_STATE_MUTE = 0x00000200

SCARD_S_SUCCESS = 0x00000000
SCARD_E_NO_READERS_AVAILABLE = 0x8010002E
SCARD_E_NO_SMARTCARD = 0x8010000C
SCARD_W_REMOVED_CARD = 0x80100069
SCARD_W_UNRESPONSIVE_CARD = 0x80100066
SCARD_W_UNPOWERED_CARD = 0x80100067
SCARD_E_SHARING_VIOLATION = 0x8010000B
SCARD_E_NO_SERVICE = 0x8010001D
SCARD_E_TIMEOUT = 0x8010000A

ERROR_MESSAGES = {
    SCARD_E_NO_READERS_AVAILABLE: "PC/SC NFCリーダーが見つかりません（RC-S300をUSB接続してください）",
    SCARD_E_NO_SMARTCARD: "リーダー上にNFCタグ（キーホルダー）が検出されません",
    SCARD_W_REMOVED_CARD: "通信中にNFCタグが離れました（書き換え完了まで動かさないでください）",
    SCARD_W_UNRESPONSIVE_CARD: "NFCタグから応答がありません（キーホルダーをリーダーの下にあわせて置き直してください）",
    SCARD_W_UNPOWERED_CARD: "NFCタグへの給電が不足しています（PC本体のUSBポートに直挿ししてください）",
    SCARD_E_SHARING_VIOLATION: "他のアプリがNFCリーダーを使用中です",
    SCARD_E_NO_SERVICE: "WindowsのSmart Cardサービスが停止しています",
    SCARD_E_TIMEOUT: "NFC通信がタイムアウトしました",
}


class SCARD_IO_REQUEST(Structure):
    _fields_ = [
        ("dwProtocol", c_uint32),
        ("cbPciLength", c_uint32),
    ]


class SCARD_READERSTATEW(Structure):
    _fields_ = [
        ("szReader", c_wchar_p),
        ("pvUserData", c_void_p),
        ("dwCurrentState", c_uint32),
        ("dwEventState", c_uint32),
        ("cbAtr", c_uint32),
        ("rgbAtr", c_ubyte * 36),
    ]


class PCSCError(IOError):
    """PC/SC API 呼び出し失敗時の例外。"""

    def __init__(self, code: int, action: str) -> None:
        self.code = code & 0xFFFFFFFF
        detail = ERROR_MESSAGES.get(self.code, f"PC/SCエラー (0x{self.code:08X})")
        super().__init__(f"{action}: {detail}")


def _load_winscard() -> ctypes.WinDLL:
    if sys.platform != "win32":
        raise RuntimeError("winscard.dll は Windows 環境専用です")
    dll = ctypes.WinDLL("winscard")

    dll.SCardEstablishContext.argtypes = [c_uint32, c_void_p, c_void_p, POINTER(c_void_p)]
    dll.SCardEstablishContext.restype = c_uint32

    dll.SCardReleaseContext.argtypes = [c_void_p]
    dll.SCardReleaseContext.restype = c_uint32

    dll.SCardListReadersW.argtypes = [c_void_p, c_wchar_p, c_void_p, POINTER(c_uint32)]
    dll.SCardListReadersW.restype = c_uint32

    dll.SCardConnectW.argtypes = [
        c_void_p,
        c_wchar_p,
        c_uint32,
        c_uint32,
        POINTER(c_void_p),
        POINTER(c_uint32),
    ]
    dll.SCardConnectW.restype = c_uint32

    dll.SCardDisconnect.argtypes = [c_void_p, c_uint32]
    dll.SCardDisconnect.restype = c_uint32

    dll.SCardReconnect.argtypes = [
        c_void_p,
        c_uint32,
        c_uint32,
        c_uint32,
        POINTER(c_uint32),
    ]
    dll.SCardReconnect.restype = c_uint32

    dll.SCardBeginTransaction.argtypes = [c_void_p]
    dll.SCardBeginTransaction.restype = c_uint32

    dll.SCardEndTransaction.argtypes = [c_void_p, c_uint32]
    dll.SCardEndTransaction.restype = c_uint32

    dll.SCardTransmit.argtypes = [
        c_void_p,
        POINTER(SCARD_IO_REQUEST),
        POINTER(c_ubyte),
        c_uint32,
        POINTER(SCARD_IO_REQUEST),
        POINTER(c_ubyte),
        POINTER(c_uint32),
    ]
    dll.SCardTransmit.restype = c_uint32

    dll.SCardStatusW.argtypes = [
        c_void_p,
        c_void_p,
        POINTER(c_uint32),
        POINTER(c_uint32),
        POINTER(c_uint32),
        POINTER(c_ubyte),
        POINTER(c_uint32),
    ]
    dll.SCardStatusW.restype = c_uint32

    dll.SCardGetStatusChangeW.argtypes = [
        c_void_p,
        c_uint32,
        POINTER(SCARD_READERSTATEW),
        c_uint32,
    ]
    dll.SCardGetStatusChangeW.restype = c_uint32

    return dll


def list_readers() -> List[str]:
    """接続中の PC/SC NFC リーダー名一覧を返す。"""
    dll = _load_winscard()
    h_ctx = c_void_p()
    rv = dll.SCardEstablishContext(SCARD_SCOPE_USER, None, None, byref(h_ctx))
    if rv != SCARD_S_SUCCESS:
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_SERVICE:
            return []
        raise PCSCError(rv, "コンテキスト確立")

    try:
        buf_len = c_uint32(0)
        rv = dll.SCardListReadersW(h_ctx, None, None, byref(buf_len))
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_READERS_AVAILABLE:
            return []
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "リーダー一覧取得")

        buf = ctypes.create_unicode_buffer(buf_len.value)
        rv = dll.SCardListReadersW(h_ctx, None, buf, byref(buf_len))
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_READERS_AVAILABLE:
            return []
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "リーダー一覧取得")

        raw = ctypes.wstring_at(buf, buf_len.value)
        return [name for name in raw.split("\x00") if name]
    finally:
        dll.SCardReleaseContext(h_ctx)


class PCSCCardSession:
    """単一の PC/SC カード接続セッション（with 文で安全に解放）。"""

    def __init__(
        self,
        reader_name: str,
        exclusive: bool = True,
        disconnect_disposition: int = SCARD_LEAVE_CARD,
    ) -> None:
        self.reader_name = reader_name
        self.exclusive = exclusive
        self.disconnect_disposition = disconnect_disposition
        self._dll = _load_winscard()
        self._h_ctx = c_void_p()
        self._h_card = c_void_p()
        self._in_transaction = False
        self._share_mode = SCARD_SHARE_EXCLUSIVE if exclusive else SCARD_SHARE_SHARED
        self.active_protocol: int = 0

    def __enter__(self) -> "PCSCCardSession":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # RC-S300 で SCARD_RESET_CARD を使うとカード認識状態が不安定になるため常に LEAVE を使う
        self.close(disposition=self.disconnect_disposition)

    def connect(self) -> None:
        rv = self._dll.SCardEstablishContext(SCARD_SCOPE_USER, None, None, byref(self._h_ctx))
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "PC/SCコンテキスト確立")

        share_mode = SCARD_SHARE_EXCLUSIVE if self.exclusive else SCARD_SHARE_SHARED
        active_proto = c_uint32(0)
        rv = self._dll.SCardConnectW(
            self._h_ctx,
            self.reader_name,
            share_mode,
            SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
            byref(self._h_card),
            byref(active_proto),
        )
        # PaSoRi 4.0 常駐ソフトと競合した場合は SHARED + トランザクションロックへフォールバック
        if (rv & 0xFFFFFFFF) == SCARD_E_SHARING_VIOLATION and share_mode == SCARD_SHARE_EXCLUSIVE:
            rv = self._dll.SCardConnectW(
                self._h_ctx,
                self.reader_name,
                SCARD_SHARE_SHARED,
                SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
                byref(self._h_card),
                byref(active_proto),
            )
            if rv == SCARD_S_SUCCESS:
                self._share_mode = SCARD_SHARE_SHARED
                tr_rv = self._dll.SCardBeginTransaction(self._h_card)
                if tr_rv == SCARD_S_SUCCESS:
                    self._in_transaction = True

        if rv != SCARD_S_SUCCESS:
            self._release_context()
            raise PCSCError(rv, "NFCタグ接続")
        self.active_protocol = active_proto.value

    def reconnect(self, unpower: bool = True) -> None:
        """カードをソフト的に再初期化（RFリセット）して再接続する。"""
        if not self._h_card:
            raise IOError("接続セッションが無効です")
        init_mode = SCARD_UNPOWER_CARD if unpower else SCARD_RESET_CARD
        active_proto = c_uint32(0)
        rv = self._dll.SCardReconnect(
            self._h_card,
            self._share_mode,
            SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
            init_mode,
            byref(active_proto),
        )
        if rv != SCARD_S_SUCCESS and unpower:
            # UNPOWER 非対応ドライバの場合は RESET で再試行
            rv = self._dll.SCardReconnect(
                self._h_card,
                self._share_mode,
                SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
                SCARD_RESET_CARD,
                byref(active_proto),
            )
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "NFCタグ再初期化")
        self.active_protocol = active_proto.value

    def get_atr(self) -> Tuple[int, bytes]:
        """現在のカード状態と ATR バイト列を返す。"""
        reader_len = c_uint32(256)
        reader_buf = ctypes.create_unicode_buffer(256)
        state = c_uint32(0)
        proto = c_uint32(0)
        atr_buf = (c_ubyte * 64)()
        atr_len = c_uint32(64)
        rv = self._dll.SCardStatusW(
            self._h_card,
            reader_buf,
            byref(reader_len),
            byref(state),
            byref(proto),
            atr_buf,
            byref(atr_len),
        )
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "カード状態取得")
        return state.value, bytes(atr_buf[: atr_len.value])

    def transmit(self, apdu: bytes, recv_buffer_size: int = 512) -> bytes:
        """生 APDU を送信し、応答バイト列（データ + SW1 SW2）を返す。"""
        if not self._h_card:
            raise IOError("接続セッションが無効です")

        send_pci = SCARD_IO_REQUEST(
            dwProtocol=self.active_protocol or SCARD_PROTOCOL_T1,
            cbPciLength=ctypes.sizeof(SCARD_IO_REQUEST),
        )
        send_buf = (c_ubyte * len(apdu))(*apdu)
        recv_buf = (c_ubyte * recv_buffer_size)()
        recv_len = c_uint32(recv_buffer_size)

        rv = self._dll.SCardTransmit(
            self._h_card,
            byref(send_pci),
            send_buf,
            len(apdu),
            None,
            recv_buf,
            byref(recv_len),
        )
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "APDU送受信")
        return bytes(recv_buf[: recv_len.value])

    def close(self, disposition: int = SCARD_LEAVE_CARD) -> None:
        if self._h_card:
            try:
                if self._in_transaction:
                    try:
                        self._dll.SCardEndTransaction(self._h_card, SCARD_LEAVE_CARD)
                    finally:
                        self._in_transaction = False
                self._dll.SCardDisconnect(self._h_card, disposition)
            finally:
                self._h_card = c_void_p()
        self._release_context()

    def _release_context(self) -> None:
        if self._h_ctx:
            try:
                self._dll.SCardReleaseContext(self._h_ctx)
            finally:
                self._h_ctx = c_void_p()


def is_pasori_rc_s300(reader_name: str) -> bool:
    """リーダー名から Sony RC-S300 らしさを判定する補助関数。"""
    upper = reader_name.upper()
    return "RC-S300" in upper or "SONY" in upper or "PASORI" in upper


def get_reader_card_state(reader_name: str) -> dict:
    """APDU送信やロックを行わず、リーダー上のタグ認識状態を非破壊で確認する。"""
    dll = _load_winscard()
    h_ctx = c_void_p()
    rv = dll.SCardEstablishContext(SCARD_SCOPE_USER, None, None, byref(h_ctx))
    if rv != SCARD_S_SUCCESS:
        return {
            "reader_ok": False,
            "tag_ok": False,
            "tag_status": "service_stopped",
            "detail": "WindowsのSmart Cardサービスに接続できません",
        }
    try:
        rs = SCARD_READERSTATEW()
        rs.szReader = reader_name
        rs.dwCurrentState = SCARD_STATE_UNAWARE
        rv = dll.SCardGetStatusChangeW(h_ctx, 0, byref(rs), 1)
        if rv != SCARD_S_SUCCESS:
            return {
                "reader_ok": False,
                "tag_ok": False,
                "tag_status": "reader_error",
                "detail": "リーダーの状態を取得できません（USB接続を確認してください）",
            }
        ev = rs.dwEventState
        if ev & SCARD_STATE_UNAVAILABLE:
            return {
                "reader_ok": False,
                "tag_ok": False,
                "tag_status": "unavailable",
                "detail": "リーダーが利用できません（USBを挿し直してください）",
            }
        present = bool(ev & SCARD_STATE_PRESENT)
        mute = bool(ev & SCARD_STATE_MUTE)
        if present and not mute:
            return {
                "reader_ok": True,
                "tag_ok": True,
                "tag_status": "present",
                "detail": "キーホルダーを認識しています（そのまま転送できます）",
            }
        if present and mute:
            return {
                "reader_ok": True,
                "tag_ok": False,
                "tag_status": "mute",
                "detail": "置かれていますが応答が不安定です（名刺・厚紙を1〜3枚挟んで位置を調整してください）",
            }
        return {
            "reader_ok": True,
            "tag_ok": False,
            "tag_status": "empty",
            "detail": "キーホルダーが認識されていません（リーダーの下にあわせて置いてください）",
        }
    finally:
        dll.SCardReleaseContext(h_ctx)
