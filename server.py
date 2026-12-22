"""E-Ink key editer ローカルWebサーバー & PC/SC転送バックエンド。

外部パッケージ不要（Python標準ライブラリ + Windows標準 winscard.dll のみ）で動作する。
起動すると 127.0.0.1 にローカルサーバーを立て、既定のブラウザでUIを開く。
"""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse
import webbrowser

from src.einky_protocol import INFO_COMMAND, parse_info_safe, safe_error
from src.einky_transfer import run_transfer
from src.mock_transport import MOCK_READER_NAME, MockEinkySession
from src.pcsc import PCSCCardSession, get_reader_card_state, is_pasori_rc_s300, list_readers


def _resolve_web_dir() -> Path:
    """通常実行および PyInstaller バンドル実行の両方で web/ ディレクトリを解決する。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "web"


WEB_DIR = _resolve_web_dir()


def build_error_guide(raw_error: str) -> Dict[str, Any]:
    """エラー文字列から、誰にでも分かる原因と次回のやり直し手順を組み立てる。"""
    msg = raw_error or ""
    if "リーダーが見つかりません" in msg or "Smart Cardサービス" in msg:
        return {
            "title": "NFCリーダーが認識されていません",
            "cause": "PCがPaSoRiなどのNFCリーダーを検出できていません。",
            "steps": [
                "NFCリーダー（RC-S300等）をUSBハブではなく、PC本体のUSBポートに直挿ししてください。",
                "「再チェック / リーダー再検出」ボタンを押して、リーダー認識が「OK」になることを確認してください。",
            ],
            "raw": msg,
        }
    if "他のアプリ" in msg:
        return {
            "title": "他のアプリがNFCリーダーを使用中です",
            "cause": "別のアプリや常駐ソフトがリーダーを占有しています。",
            "steps": [
                "マイナンバー関連アプリや他のICカード読み取りソフトを閉じてください。",
                "2〜3秒待ってから、もう一度「キーホルダーへ転送する」を押してください。",
            ],
            "raw": msg,
        }
    if "検出されません" in msg or "離れました" in msg or "応答がありません" in msg or "給電が不足" in msg:
        return {
            "title": "キーホルダーとの通信が途切れました",
            "cause": "キーホルダーが認識範囲から外れたか、電波・給電が不安定になりました。",
            "steps": [
                "キーホルダーをリーダーから5cm以上しっかり離し、2〜3秒待ってください。",
                "キーホルダーはリーダーの下にあわせて置いてください（不安定な場合は名刺・厚紙を1〜数枚挟んで調整してください）。",
                "画面の「キーホルダー認識」が「OK」になってLED点滅が落ち着いたら、もう一度転送を押してください。",
                "それでも認識しない場合は、リーダーのUSBケーブルを一度抜き差ししてください。",
            ],
            "raw": msg,
        }
    if "69 85" in msg or "INFO応答長が一致しません" in msg:
        return {
            "title": "キーホルダーの内部状態がリセットされていません",
            "cause": "前回の通信状態がキーホルダーに残っているため、新しい転送を開始できませんでした。",
            "steps": [
                "キーホルダーをリーダーから一度しっかり離して、2〜3秒待ってください。",
                "もう一度リーダーに置き直し、「キーホルダー認識」が「OK」になったらそのまま転送を押してください。",
                "改善しない場合は、リーダーのUSBケーブルを一度抜き差ししてからやり直してください。",
            ],
            "raw": msg,
        }
    if "6F 00" in msg:
        return {
            "title": "転送の途中で電波が不安定になりました",
            "cause": "データ送信中または画面更新中に、給電や電波が一瞬途切れました。",
            "steps": [
                "キーホルダーをリーダーから一度離して2〜3秒待ち、置き直してください。",
                "キーホルダーはリーダーの下にあわせて置いてください（名刺・厚紙を1〜3枚挟むと安定しやすくなります）。",
                "リーダーの下に金属（金属机・ノートPC等）がある場合は本やノートを1冊敷き、PC本体のUSBポート直挿しで再試行してください。",
            ],
            "raw": msg,
        }
    if "INFOガード" in msg or "INFOタグ" in msg or "対応する画像寸法" in msg:
        return {
            "title": "対応していないキーホルダーの可能性があります",
            "cause": "Einky 1.54インチ（240×240・6色モデル）の仕様と一致しなかったため、安全のため中止しました。",
            "steps": [
                "お使いのキーホルダーが 1.54インチ・6色モデルであることを確認してください。",
                "対応モデルの場合は、一度離して置き直してから「機器情報を確認」で再チェックしてください。",
            ],
            "raw": msg,
        }
    if "中止しました" in msg or "中断" in msg:
        return {
            "title": "転送を中止しました",
            "cause": "ユーザー操作により転送が停止されました。",
            "steps": [
                "やり直す場合は、キーホルダーを一度離して2〜3秒待ってから置き直し、再度転送を押してください。",
            ],
            "raw": msg,
        }
    if "制限時間を超えました" in msg or "タイムアウト" in msg:
        return {
            "title": "通信がタイムアウトしました",
            "cause": "応答待ちが制限時間を超えました。",
            "steps": [
                "キーホルダーを一度離して2〜3秒待ってから置き直してください。",
                "置き位置や高さ（名刺を1〜2枚挟む）を調整し、「キーホルダー認識」が「OK」になってから再試行してください。",
            ],
            "raw": msg,
        }
    return {
        "title": "転送中にエラーが発生しました",
        "cause": "通信または処理の途中でエラーが発生しました。",
        "steps": [
            "キーホルダーをリーダーから一度離して2〜3秒待ち、置き直してください。",
            "「リーダー認識」「キーホルダー認識」がどちらも「OK」であることを確認してから、もう一度転送を押してください。",
            "繰り返し失敗する場合は、リーダーのUSBを一度抜き差ししてください。",
        ],
        "raw": msg,
    }


class TransferManager:
    """単一の転送ジョブを安全に排他管理する。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._state: Dict[str, Any] = {
            "state": "idle",
            "current": 0,
            "total": 130,
            "message": "待機中",
            "error": None,
            "error_guide": None,
        }

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def cancel(self) -> None:
        self._cancel_event.set()

    def start(self, reader_name: str, color_ids: List[int], transfer_profile: str = "fast_retry_250") -> None:
        with self._lock:
            if self._state["state"] == "running":
                raise RuntimeError("別の転送が進行中です")
            self._cancel_event.clear()
            self._state = {
                "state": "running",
                "current": 0,
                "total": 130,
                "message": "NFCリーダーへ接続しています...",
                "error": None,
                "error_guide": None,
            }

        thread = threading.Thread(
            target=self._worker,
            args=(reader_name, color_ids, transfer_profile),
            daemon=True,
        )
        thread.start()

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)

    def _worker(self, reader_name: str, color_ids: List[int], transfer_profile: str) -> None:
        # 250B固定（タグ側が250B単位前提のため）。(pkt_delay, blk_delay, retries, retry_delay)
        profiles = {
            "fast_retry_250": (0, 100, 8, 60),
            "standard_250": (10, 120, 8, 60),
            "slow_250": (25, 180, 8, 100),
        }
        pkt_delay, blk_delay, retries, retry_delay = profiles.get(transfer_profile, (0, 100, 8, 60))
        try:
            is_mock = reader_name.startswith("[MOCK]")
            session_ctx = (
                MockEinkySession()
                if is_mock
                else PCSCCardSession(reader_name, exclusive=True)
            )
            with session_ctx as session:
                mode_label = "MOCK" if is_mock else (
                    "SHARED+TX" if getattr(session, "_in_transaction", False) else "EXCLUSIVE"
                )
                self._update(message=f"接続完了 ({mode_label})。転送を開始します...")

                def exchange_direct(cmd: bytes) -> bytes:
                    return session.transmit(cmd)

                run_transfer(
                    color_ids=color_ids,
                    exchange=exchange_direct,
                    cancelled=self._cancel_event.is_set,
                    progress=lambda msg, cur, tot: self._update(
                        message=f"[{mode_label}] {msg}", current=cur, total=tot
                    ),
                    packet_delay_ms=0 if is_mock else pkt_delay,
                    block_delay_ms=0 if is_mock else blk_delay,
                    max_fragment_size=250,
                    packet_retries=0 if is_mock else retries,
                    retry_delay_ms=retry_delay,
                )
            with self._lock:
                final_total = self._state["total"]
            self._update(
                state="done",
                current=final_total,
                total=final_total,
                message="更新待ち終了候補。実物の表示を確認してください。",
                error=None,
                error_guide=None,
            )
        except Exception as exc:
            # 機器情報等の生データを含めない安全なエラーのみ返す
            msg = str(exc) if isinstance(exc, IOError) and "PC/SC" in str(exc) else safe_error(exc)
            if "リーダー" in str(exc) or "NFCタグ" in str(exc) or "Smart Card" in str(exc):
                msg = str(exc)
            self._update(
                state="error",
                message=msg,
                error=msg,
                error_guide=build_error_guide(msg),
            )


TRANSFER_MANAGER = TransferManager()


def _get_readers_payload() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    try:
        for name in list_readers():
            items.append({"name": name, "recommended": is_pasori_rc_s300(name), "mock": False})
    except Exception:
        pass
    # 実機がない間もすぐ試せるようモックリーダーを末尾に追加
    items.append({"name": MOCK_READER_NAME, "recommended": False, "mock": True})
    return items


class AppRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        # 転送ログに画像データが乗らないよう簡潔なアクセスログのみ
        pass

    def end_headers(self) -> None:
        # ブラウザが古い app.js / style.css をキャッシュしないよう全応答に no-store を付与
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 2_000_000:
            raise ValueError("リクエストサイズが不正です")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/status":
            self._send_json(
                HTTPStatus.OK,
                {"ok": True, "readers": _get_readers_payload()},
            )
            return
        if parsed.path == "/api/preflight":
            if TRANSFER_MANAGER.snapshot()["state"] == "running":
                self._send_json(HTTPStatus.OK, {"busy": True})
                return
            qs = parse_qs(parsed.query)
            reader_name = qs.get("reader", [""])[0]
            real_readers = []
            try:
                real_readers = list_readers()
            except Exception:
                real_readers = []

            if reader_name.startswith("[MOCK]"):
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "busy": False,
                        "mock": True,
                        "reader_ok": True,
                        "reader_detail": "仮想リーダー（テスト用）を選択中",
                        "tag_ok": True,
                        "tag_status": "present",
                        "tag_detail": "仮想キーホルダー認識中（実機なしでテスト可能）",
                        "readers": _get_readers_payload(),
                    },
                )
                return

            if not real_readers:
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "busy": False,
                        "mock": False,
                        "reader_ok": False,
                        "reader_detail": "NFCリーダーが見つかりません（RC-S300をPC本体のUSBに直挿ししてください）",
                        "tag_ok": False,
                        "tag_status": "no_reader",
                        "tag_detail": "リーダーが認識されると自動でチェックされます",
                        "readers": _get_readers_payload(),
                    },
                )
                return

            target = reader_name if reader_name in real_readers else real_readers[0]
            card = get_reader_card_state(target)
            self._send_json(
                HTTPStatus.OK,
                {
                    "busy": False,
                    "mock": False,
                    "reader_ok": bool(card["reader_ok"]),
                    "reader_detail": target if card["reader_ok"] else card["detail"],
                    "tag_ok": bool(card["tag_ok"]),
                    "tag_status": card["tag_status"],
                    "tag_detail": card["detail"],
                    "readers": _get_readers_payload(),
                },
            )
            return
        if parsed.path == "/api/transfer/status":
            self._send_json(HTTPStatus.OK, TRANSFER_MANAGER.snapshot())
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path == "/api/probe":
            try:
                body = self._read_json()
                reader_name = str(body.get("reader", ""))
                if not reader_name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "リーダーが選択されていません"})
                    return
                session_ctx = (
                    MockEinkySession()
                    if reader_name.startswith("[MOCK]")
                    else PCSCCardSession(reader_name, exclusive=True)
                )
                with session_ctx as session:
                    reply = session.transmit(INFO_COMMAND)
                info = parse_info_safe(reply)
                if not info.get("compatible"):
                    info["error_guide"] = build_error_guide(f"{info.get('error', '')} {info.get('sw', '')}")
                self._send_json(HTTPStatus.OK, info)
            except Exception as exc:
                msg = str(exc)
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": msg, "error_guide": build_error_guide(msg)},
                )
            return

        if self.path == "/api/transfer":
            try:
                body = self._read_json()
                reader_name = str(body.get("reader", ""))
                color_ids = body.get("color_ids")
                transfer_profile = str(body.get("transfer_profile", "fast_retry_250"))
                if not reader_name or not isinstance(color_ids, list) or len(color_ids) != 240 * 240:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "パラメータが不正です"})
                    return
                TRANSFER_MANAGER.start(reader_name, [int(x) for x in color_ids], transfer_profile=transfer_profile)
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if self.path == "/api/transfer/cancel":
            TRANSFER_MANAGER.cancel()
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="E-Ink key editer ローカルWebサーバー")
    parser.add_argument("--host", default="127.0.0.1", help="バインドホスト (既定: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="ポート番号 (既定: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="起動時にブラウザを自動で開かない")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), AppRequestHandler)
    url = f"http://{args.host}:{args.port}/"
    print(f"E-Ink key editer サーバーを起動しました: {url}")
    print("終了するには Ctrl+C を押してください。")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを終了します。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
