# -*- coding: utf-8 -*-
"""本地中转：接收浏览器抓到的微信文章正文，落盘到 data/inbox/wechat/。
仅监听 127.0.0.1:8099，供 ingest_wechat_links 后续解析使用。
POST /save?name=<文件名>  body=正文纯文本
GET  /ping -> ok
"""
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "inbox", "wechat")


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        self.send_response(200)
        self._cors()
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        q = parse_qs(urlparse(self.path).query)
        name = (q.get("name") or ["untitled"])[0]
        name = re.sub(r"[\\/:*?\"<>|\s]+", "_", unquote(name))[:80] or "untitled"
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "ignore")
        os.makedirs(ROOT, exist_ok=True)
        path = os.path.join(ROOT, name + ".txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(('{"ok":true,"bytes":%d,"path":%r}' % (len(body), path)).encode())


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    os.makedirs(ROOT, exist_ok=True)
    print("sink listening on 127.0.0.1:%d -> %s" % (port, ROOT), flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
