"""PaSoRi RC-S300 + Einky キーホルダー実機診断スクリプト。

リーダーとキーホルダーが届いたら、まずこのスクリプトを実行して
機器情報 (00 D1 00 00 00) の応答と適合性を確認してください。
※ 読み取り専用コマンドのみ送信するため、現在の画面表示は書き換わりません。
"""

from __future__ import annotations

import sys
from src.einky_protocol import INFO_COMMAND, parse_info_safe
from src.pcsc import PCSCCardSession, PCSCError, is_pasori_rc_s300, list_readers


def main() -> int:
    print("=== E-Ink key editer 実機診断ツール (読み取り専用) ===")
    try:
        readers = list_readers()
    except Exception as exc:
        print(f"[エラー] リーダー一覧の取得に失敗しました: {exc}")
        return 1

    if not readers:
        print("[未検出] PC/SC NFCリーダーが見つかりません。")
        print("  - PaSoRi RC-S300 をPC本体のUSBポートに直挿ししてください。")
        print("  - Windowsのデバイスマネージャーでスマートカードリーダーとして認識されているか確認してください。")
        return 1

    print(f"検出されたリーダー ({len(readers)}台):")
    selected = readers[0]
    for idx, name in enumerate(readers):
        mark = " [推奨]" if is_pasori_rc_s300(name) else ""
        print(f"  [{idx}] {name}{mark}")
        if is_pasori_rc_s300(name):
            selected = name

    print(f"\n使用リーダー: {selected}")
    print("キーホルダーをリーダーの下にあわせて置いた状態で読み取りを試行します...")

    try:
        with PCSCCardSession(selected, exclusive=True) as session:
            proto_name = {1: "T=0", 2: "T=1 (ISO-DEP)"}.get(session.active_protocol, str(session.active_protocol))
            _, atr = session.get_atr()
            print(f"接続成功! プロトコル: {proto_name} / ATR: {atr.hex(' ').upper()}")

            # 念のため UID (PC/SC 疑似APDU FF CA 00 00 00) は表示せず、機器情報コマンドのみ送信
            print("機器情報コマンド (00 D1 00 00 00) を送信中...")
            reply = session.transmit(INFO_COMMAND)
            info = parse_info_safe(reply)

            print(f"応答長: {info['length']} bytes / SW: {info['sw']}")
            print("TLV 解析結果 (C1 は保護のため自動マスク):")
            for tlv in info["tlvs"]:
                guard_str = ""
                if tlv["guard_match"] is True:
                    guard_str = " [一致]"
                elif tlv["guard_match"] is False:
                    guard_str = " [不一致]"
                print(f"  Tag {tlv['tag']} (len={tlv['length']:2d}): {tlv['value']}{guard_str}")

            if info["compatible"]:
                print("\n[OK] 対応する E-Ink スマート・キーホルダー (240x240・6色モデル) として認識されました！")
                print("このまま `python server.py` を起動してブラウザから画像転送できます。")
                return 0
            else:
                print(f"\n[注意] 適合チェックに一致しませんでした: {info['error']}")
                print("別モデルまたは別ファームウェアの可能性があります（書き込みは行われません）。")
                return 2
    except PCSCError as exc:
        print(f"\n[通信エラー] {exc}")
        return 1
    except Exception as exc:
        print(f"\n[予期しないエラー] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
