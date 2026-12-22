"""macOS 標準 PCSC.framework を使った PC/SC (CCID) 通信ラッパー。

外部ライブラリ (pyscard 等) を使わず、PaSoRi RC-S300 等の PC/SC リーダーと
ISO 14443-4 (T=1 / ISO-DEP) APDU 通信を行う。
Apple の <PCSC/wintypes.h> / <PCSC/pcsclite.h> ABI (DWORD=uint32, SCARDCONTEXT=int32,
MAX_ATR_SIZE=33, #pragma pack(1)) に準拠。
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_char_p, c_int32, c_ubyte, c_uint32, c_void_p
import sys
from typing import List, Tuple


# PC/SC 定数
SCARD_SCOPE_USER = 0
SCARD_SCOPE_SYSTEM = 2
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

MAX_ATR_SIZE = 33
PCSC_FRAMEWORK_PATH = "/System/Library/Frameworks/PCSC.framework/PCSC"

ERROR_MESSAGES = {
    SCARD_E_NO_READERS_AVAILABLE: "PC/SC NFCリーダーが見つかりません（RC-S300をUSB接続してください）",
    SCARD_E_NO_SMARTCARD: "リーダー上にNFCタグ（キーホルダー）が検出されません",
    SCARD_W_REMOVED_CARD: "通信中にNFCタグが離れました（書き換え完了まで動かさないでください）",
    SCARD_W_UNRESPONSIVE_CARD: "NFCタグから応答がありません（キーホルダーをリーダーの下にあわせて置き直してください）",
    SCARD_W_UNPOWERED_CARD: "NFCタグへの給電が不足しています（Mac本体のUSBポートに直挿ししてください）",
    SCARD_E_SHARING_VIOLATION: "他のアプリがNFCリーダーを使用中です",
    SCARD_E_NO_SERVICE: "macOSのPC/SCサービスに接続できません",
    SCARD_E_TIMEOUT: "NFC通信がタイムアウトしました",
}


class SCARD_IO_REQUEST(Structure):
    _pack_ = 1
    _fields_ = [
        ("dwProtocol", c_uint32),
        ("cbPciLength", c_uint32),
    ]


class SCARD_READERSTATE(Structure):
    _pack_ = 1
    _fields_ = [
        ("szReader", c_char_p),
        ("pvUserData", c_void_p),
        ("dwCurrentState", c_uint32),
        ("dwEventState", c_uint32),
        ("cbAtr", c_uint32),
        ("rgbAtr", c_ubyte * MAX_ATR_SIZE),
    ]


class PCSCError(IOError):
    """PC/SC API 呼び出し失敗時の例外。"""

    def __init__(self, code: int, action: str) -> None:
        self.code = code & 0xFFFFFFFF
        detail = ERROR_MESSAGES.get(self.code, f"PC/SCエラー (0x{self.code:08X})")
        super().__init__(f"{action}: {detail}")


def _load_pcsc() -> ctypes.CDLL:
    if sys.platform != "darwin":
        raise RuntimeError("PCSC.framework は macOS 環境専用です")
    lib = ctypes.CDLL(PCSC_FRAMEWORK_PATH)

    lib.SCardEstablishContext.argtypes = [c_uint32, c_void_p, c_void_p, POINTER(c_int32)]
    lib.SCardEstablishContext.restype = c_int32

    lib.SCardReleaseContext.argtypes = [c_int32]
    lib.SCardReleaseContext.restype = c_int32

    lib.SCardListReaders.argtypes = [c_int32, c_char_p, c_void_p, POINTER(c_uint32)]
    lib.SCardListReaders.restype = c_int32

    lib.SCardConnect.argtypes = [
        c_int32,
        c_char_p,
        c_uint32,
        c_uint32,
        POINTER(c_int32),
        POINTER(c_uint32),
    ]
    lib.SCardConnect.restype = c_int32

    lib.SCardDisconnect.argtypes = [c_int32, c_uint32]
    lib.SCardDisconnect.restype = c_int32

    lib.SCardBeginTransaction.argtypes = [c_int32]
    lib.SCardBeginTransaction.restype = c_int32

    lib.SCardEndTransaction.argtypes = [c_int32, c_uint32]
    lib.SCardEndTransaction.restype = c_int32

    lib.SCardTransmit.argtypes = [
        c_int32,
        POINTER(SCARD_IO_REQUEST),
        POINTER(c_ubyte),
        c_uint32,
        POINTER(SCARD_IO_REQUEST),
        POINTER(c_ubyte),
        POINTER(c_uint32),
    ]
    lib.SCardTransmit.restype = c_int32

    lib.SCardStatus.argtypes = [
        c_int32,
        c_void_p,
        POINTER(c_uint32),
        POINTER(c_uint32),
        POINTER(c_uint32),
        POINTER(c_ubyte),
        POINTER(c_uint32),
    ]
    lib.SCardStatus.restype = c_int32

    lib.SCardGetStatusChange.argtypes = [
        c_int32,
        c_uint32,
        POINTER(SCARD_READERSTATE),
        c_uint32,
    ]
    lib.SCardGetStatusChange.restype = c_int32

    return lib


def list_readers() -> List[str]:
    """接続中の PC/SC NFC リーダー名一覧を返す。"""
    lib = _load_pcsc()
    h_ctx = c_int32(0)
    rv = lib.SCardEstablishContext(SCARD_SCOPE_SYSTEM, None, None, byref(h_ctx))
    if rv != SCARD_S_SUCCESS:
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_SERVICE:
            return []
        raise PCSCError(rv, "コンテキスト確立")

    try:
        buf_len = c_uint32(0)
        rv = lib.SCardListReaders(h_ctx, None, None, byref(buf_len))
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_READERS_AVAILABLE or buf_len.value == 0:
            return []
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "リーダー一覧取得")

        buf = ctypes.create_string_buffer(buf_len.value)
        rv = lib.SCardListReaders(h_ctx, None, buf, byref(buf_len))
        if (rv & 0xFFFFFFFF) == SCARD_E_NO_READERS_AVAILABLE:
            return []
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "リーダー一覧取得")

        raw = buf.raw[: buf_len.value]
        return [part.decode("utf-8", errors="replace") for part in raw.split(b"\x00") if part]
    finally:
        lib.SCardReleaseContext(h_ctx)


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
        self._lib = _load_pcsc()
        self._h_ctx = c_int32(0)
        self._h_card = c_int32(0)
        self._in_transaction = False
        self.active_protocol: int = 0

    def __enter__(self) -> "PCSCCardSession":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close(disposition=self.disconnect_disposition)

    def connect(self) -> None:
        rv = self._lib.SCardEstablishContext(SCARD_SCOPE_SYSTEM, None, None, byref(self._h_ctx))
        if rv != SCARD_S_SUCCESS:
            raise PCSCError(rv, "PC/SCコンテキスト確立")

        reader_bytes = self.reader_name.encode("utf-8")
        share_mode = SCARD_SHARE_EXCLUSIVE if self.exclusive else SCARD_SHARE_SHARED
        active_proto = c_uint32(0)
        rv = self._lib.SCardConnect(
            self._h_ctx,
            reader_bytes,
            share_mode,
            SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
            byref(self._h_card),
            byref(active_proto),
        )
        if (rv & 0xFFFFFFFF) == SCARD_E_SHARING_VIOLATION and share_mode == SCARD_SHARE_EXCLUSIVE:
            rv = self._lib.SCardConnect(
                self._h_ctx,
                reader_bytes,
                SCARD_SHARE_SHARED,
                SCARD_PROTOCOL_T1 | SCARD_PROTOCOL_T0,
                byref(self._h_card),
                byref(active_proto),
            )
            if rv == SCARD_S_SUCCESS:
                tr_rv = self._lib.SCardBeginTransaction(self._h_card)
                if tr_rv == SCARD_S_SUCCESS:
                    self._in_transaction = True

        if rv != SCARD_S_SUCCESS:
            self._release_context()
            raise PCSCError(rv, "NFCタグ接続")
        self.active_protocol = active_proto.value

    def get_atr(self) -> Tuple[int, bytes]:
        """現在のカード状態と ATR バイト列を返す。"""
        reader_len = c_uint32(256)
        reader_buf = ctypes.create_string_buffer(256)
        state = c_uint32(0)
        proto = c_uint32(0)
        atr_buf = (c_ubyte * MAX_ATR_SIZE)()
        atr_len = c_uint32(MAX_ATR_SIZE)
        rv = self._lib.SCardStatus(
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
        if not self._h_card.value:
            raise IOError("接続セッションが無効です")

        proto = self.active_protocol or SCARD_PROTOCOL_T1
        pci_symbol = "g_rgSCardT0Pci" if proto == SCARD_PROTOCOL_T0 else "g_rgSCardT1Pci"
        try:
            send_pci = SCARD_IO_REQUEST.in_dll(self._lib, pci_symbol)
        except ValueError:
            send_pci = SCARD_IO_REQUEST(dwProtocol=proto, cbPciLength=ctypes.sizeof(SCARD_IO_REQUEST))

        send_buf = (c_ubyte * len(apdu))(*apdu)
        recv_buf = (c_ubyte * recv_buffer_size)()
        recv_len = c_uint32(recv_buffer_size)

        rv = self._lib.SCardTransmit(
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
        if self._h_card.value:
            try:
                if self._in_transaction:
                    try:
                        self._lib.SCardEndTransaction(self._h_card, SCARD_LEAVE_CARD)
                    finally:
                        self._in_transaction = False
                self._lib.SCardDisconnect(self._h_card, disposition)
            finally:
                self._h_card = c_int32(0)
        self._release_context()

    def _release_context(self) -> None:
        if self._h_ctx.value:
            try:
                self._lib.SCardReleaseContext(self._h_ctx)
            finally:
                self._h_ctx = c_int32(0)


def is_pasori_rc_s300(reader_name: str) -> bool:
    """リーダー名から Sony RC-S300 らしさを判定する補助関数。"""
    upper = reader_name.upper()
    return "RC-S300" in upper or "SONY" in upper or "PASORI" in upper


def get_reader_card_state(reader_name: str) -> dict:
    """APDU送信やロックを行わず、リーダー上のタグ認識状態を非破壊で確認する。"""
    lib = _load_pcsc()
    h_ctx = c_int32(0)
    rv = lib.SCardEstablishContext(SCARD_SCOPE_SYSTEM, None, None, byref(h_ctx))
    if rv != SCARD_S_SUCCESS:
        return {
            "reader_ok": False,
            "tag_ok": False,
            "tag_status": "service_stopped",
            "detail": "macOSのPC/SCサービスに接続できません",
        }
    try:
        reader_bytes = reader_name.encode("utf-8")
        rs = SCARD_READERSTATE()
        rs.szReader = reader_bytes
        rs.dwCurrentState = SCARD_STATE_UNAWARE
        rv = lib.SCardGetStatusChange(h_ctx, 0, byref(rs), 1)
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
                "detail": "置かれていますが応答が不安定です（リーダーの下にあわせて位置・高さを調整してください）",
            }
        return {
            "reader_ok": True,
            "tag_ok": False,
            "tag_status": "empty",
            "detail": "キーホルダーが認識されていません（リーダーの下にあわせて置いてください）",
        }
    finally:
        lib.SCardReleaseContext(h_ctx)
