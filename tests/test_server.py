"""ローカルWebサーバー (server.py) のエンドツーエンド動作確認テスト。"""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

from server import AppRequestHandler, build_error_guide


class TestLocalServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), AppRequestHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_static_ui_and_mock_api_flow(self) -> None:
        # 1. HTML配信
        with urllib.request.urlopen(f"{self.base_url}/") as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("E-Ink key editer", html)

        # 2. ステータス・リーダー一覧取得
        with urllib.request.urlopen(f"{self.base_url}/api/status") as resp:
            self.assertEqual(resp.status, 200)
            st = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(st["ok"])
        self.assertGreaterEqual(len(st["readers"]), 1)
        mock_reader = [r["name"] for r in st["readers"] if r["mock"]][0]

        # 2.5 事前チェック (/api/preflight)
        q = urllib.parse.urlencode({"reader": mock_reader})
        with urllib.request.urlopen(f"{self.base_url}/api/preflight?{q}") as resp:
            self.assertEqual(resp.status, 200)
            pre = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(pre["mock"])
        self.assertTrue(pre["reader_ok"])
        self.assertTrue(pre["tag_ok"])

        # エラーガイド生成チェック
        g6f = build_error_guide("画像転送: 厳密な9000応答ではありません [rx=6F 00 (2B)]")
        self.assertIn("電波", g6f["title"])
        self.assertGreaterEqual(len(g6f["steps"]), 2)
        g69 = build_error_guide("INFO応答長が一致しません 69 85")
        self.assertIn("リセット", g69["title"])

        # 3. 機器情報確認 (読み取り専用プローブ)
        req_probe = urllib.request.Request(
            f"{self.base_url}/api/probe",
            data=json.dumps({"reader": mock_reader}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_probe) as resp:
            self.assertEqual(resp.status, 200)
            probe = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(probe["compatible"])
        self.assertEqual(probe["sw"], "90 00")

        # 4. モック転送の開始・進捗確認・中断
        req_tr = urllib.request.Request(
            f"{self.base_url}/api/transfer",
            data=json.dumps({"reader": mock_reader, "color_ids": [1] * 57600}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_tr) as resp:
            self.assertEqual(resp.status, 202)
            tr = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(tr["ok"])

        time.sleep(0.25)
        with urllib.request.urlopen(f"{self.base_url}/api/transfer/status") as resp:
            progress = json.loads(resp.read().decode("utf-8"))
        self.assertIn(progress["state"], ("running", "done"))
        self.assertGreater(progress["current"], 0)

        # 中断APIの確認
        req_cancel = urllib.request.Request(
            f"{self.base_url}/api/transfer/cancel",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_cancel) as resp:
            self.assertEqual(resp.status, 200)


if __name__ == "__main__":
    unittest.main()
