"""Serve only the light map over a random private-LAN URL, for up to 60 minutes."""

import ipaddress, secrets, socket, subprocess, sys, tempfile, time, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from datetime import datetime, timedelta

root = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(root / "vendor"))
import segno


def lan_address():
    candidates = []
    if sys.platform == "darwin":
        for interface in ("en0", "en1", "en2", "en3", "en4", "en5", "en6", "en7"):
            result = subprocess.run(
                ["/usr/sbin/ipconfig", "getifaddr", interface],
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                candidates.append(result.stdout.strip())
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            candidates.append(sock.getsockname()[0])
        candidates += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    for candidate in candidates:
        if candidate and any(
            ipaddress.ip_address(candidate) in ipaddress.ip_network(net)
            for net in ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"]
        ):
            return candidate
    raise SystemExit("未找到局域网 IPv4 地址，请将电脑与手机连接同一 Wi-Fi 后重试。")


def main():
    host = lan_address()
    route = "/" + secrets.token_urlsafe(18)
    page = (root / "viewer.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            if (
                not ipaddress.ip_address(self.client_address[0]).is_private
                or urlsplit(self.path).path != route
            ):
                self.send_error(404)
                return False
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            return True

        def do_GET(self):
            if self.do_HEAD():
                try:
                    self.wfile.write(page)
                except (ConnectionResetError, BrokenPipeError):
                    pass

    with (
        ThreadingHTTPServer((host, 0), Handler) as server,
        tempfile.TemporaryDirectory() as temp,
    ):
        url = "http://" + host + ":" + str(server.server_port) + route
        qr = segno.make_qr(url, error="m")
        expires = (datetime.now() + timedelta(hours=1)).strftime("%H:%M")
        print("iPhone 和电脑连接同一 Wi-Fi，用相机扫码后在 Safari 打开。")
        print(url, flush=True)
        print(
            "只提供轻量地图，保持本窗口打开。按 Ctrl+C 停止，或等待 "
            + expires
            + " 自动停止。",
            flush=True,
        )
        if "--qr" in sys.argv:
            qr.save(sys.argv[sys.argv.index("--qr") + 1], scale=7)
        else:
            html = Path(temp) / "Leeds.html"
            html.write_text(
                f"""<!doctype html><html lang="zh"><meta charset="utf-8"><title>Leeds 3D · iPhone</title>
            <style>body{{font:16px system-ui;text-align:center;background:#eef5f3;color:#173d38}}main{{margin:7vh auto;width: min(490px,90%);padding:25px;border-radius:25px;background:white}}img{{width:265px}}a{{color:#176353;overflow-wrap:anywhere;font:14px monospace}}p{{line-height:1.8}}small{{color:#54766d}}</style>
            <main><h1>利兹 3D · 手机地图</h1><p>手机与电脑连接同一 Wi-Fi<br>用 iPhone 相机扫码，在 Safari 打开</p>
            <img src="{qr.svg_data_uri()}" alt="手机扫码"><p><a href="{url}">{url}</a></p>
            <small>请保持终端运行，链接在 {expires} 失效。<br>单指旋转 · 双指缩放和平移 · 点选建筑</small></main>""",
                encoding="utf8",
            )
            webbrowser.open(html.as_uri())
        server.timeout = 1
        until = time.monotonic() + 3600
        try:
            while time.monotonic() < until:
                server.handle_request()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
