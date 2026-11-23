#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实浏览器 + CDP 抓包 → 标准 HAR 1.2

要点：必须用真实浏览器，脚本重放打不过 EdgeOne / Cloudflare 这类挑战页。

用法：
  python capture.py --url "https://站点/登录" --out site.har --duration 180
  python capture.py --url "..." --stop-file stop.flag      # 后台跑，文件出现即收尾
  python capture.py --attach --port 9222                   # 已开调试端口，只挂上去录

无人值守场景（Agent 调用）优先用 --stop-file：先起后台进程，用户操作完由 Agent 建文件收工。
"""
import argparse
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

SKIP_MIME = ("image/", "font/", "video/", "audio/")
SKIP_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
            ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp4", ".mp3", ".css", ".map")
TEXT_MIME = ("text/", "application/json", "application/javascript", "application/xml",
             "application/x-www-form-urlencoded", "application/x-ndjson")


def ensure_websocket():
    try:
        import websocket  # noqa
        return websocket
    except ImportError:
        pass
    print("[..] 缺 websocket-client，自动安装…", file=sys.stderr)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "websocket-client"],
                   check=False)
    import websocket  # noqa
    return websocket


def _win_registry_path(exe_name):
    """Windows 注册表 App Paths 兜底，装到非默认目录的浏览器也能找到"""
    try:
        import winreg
    except ImportError:
        return []
    keys = [r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % exe_name,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\%s" % exe_name]
    out = []
    for k in keys:
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, k) as key:
                    p = winreg.QueryValue(key, None)
                    if p and os.path.exists(p):
                        out.append(p)
            except OSError:
                continue
    return out


def browser_candidates():
    """返回 [(路径, 名称)]，按「手机端/桌面端最常用」排序，但都能用"""
    system = platform.system()
    out = []
    if system == "Windows":
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        out = [
            (pf + r"\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
            (pf86 + r"\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
            (local + r"\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
            (pf + r"\Google\Chrome\Application\chrome.exe", "Chrome"),
            (pf86 + r"\Google\Chrome\Application\chrome.exe", "Chrome"),
            (local + r"\Google\Chrome\Application\chrome.exe", "Chrome"),
            (pf + r"\Microsoft\Edge\Application\msedge.exe", "Edge"),
            (pf86 + r"\Microsoft\Edge\Application\msedge.exe", "Edge"),
            (pf + r"\Vivaldi\Application\vivaldi.exe", "Vivaldi"),
            (local + r"\Vivaldi\Application\vivaldi.exe", "Vivaldi"),
            (pf + r"\Opera\launcher.exe", "Opera"),
            (local + r"\Programs\Opera\launcher.exe", "Opera"),
            (pf + r"\Chromium\Application\chrome.exe", "Chromium"),
            (local + r"\Chromium\Application\chrome.exe", "Chromium"),
            (local + r"\Yandex\YandexBrowser\Application\browser.exe", "Yandex"),
            (local + r"\Arc\Application\Arc.exe", "Arc"),
        ]
        for exe, name in (("chrome.exe", "Chrome"), ("brave.exe", "Brave"),
                          ("msedge.exe", "Edge"), ("vivaldi.exe", "Vivaldi"),
                          ("opera.exe", "Opera")):
            out += [(p, name) for p in _win_registry_path(exe)]
    elif system == "Darwin":
        apps = [("Brave Browser", "Brave"), ("Google Chrome", "Chrome"),
                ("Microsoft Edge", "Edge"), ("Vivaldi", "Vivaldi"),
                ("Opera", "Opera"), ("Chromium", "Chromium")]
        for app, name in apps:
            for base in ("/Applications", os.path.expanduser("~/Applications")):
                out.append((os.path.join(base, app + ".app/Contents/MacOS", app), name))
        out += [("/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary", "Chrome Canary")]
    else:
        out = [("/usr/bin/brave-browser", "Brave"),
               ("/usr/bin/google-chrome", "Chrome"),
               ("/usr/bin/google-chrome-stable", "Chrome"),
               ("/usr/bin/chromium", "Chromium"),
               ("/usr/bin/chromium-browser", "Chromium"),
               ("/usr/bin/microsoft-edge", "Edge"),
               ("/usr/bin/vivaldi", "Vivaldi"),
               ("/usr/bin/opera", "Opera"),
               ("/snap/bin/chromium", "Chromium(snap)"),
               ("/var/lib/flatpak/exports/bin/com.google.Chrome", "Chrome(flatpak)"),
               ("/var/lib/flatpak/exports/bin/org.chromium.Chromium", "Chromium(flatpak)")]
    # 去重（同一路径可能被多处命中）
    uniq, seen = [], set()
    for p, n in out:
        p = os.path.expandvars(p) if p else p
        if p and p not in seen:
            seen.add(p)
            uniq.append((p, n))
    return uniq


def find_browser(explicit=None):
    """返回 (路径, 名称)。优先级：--browser > 环境变量 QD_BROWSER > 自动发现"""
    if explicit and os.path.exists(explicit):
        return explicit, os.path.basename(explicit)
    env = os.environ.get("QD_BROWSER")
    if env and os.path.exists(env):
        return env, os.path.basename(env)
    for path, name in browser_candidates():
        if os.path.exists(path):
            return path, name
    return None, None


def http_json(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def port_alive(port):
    try:
        http_json("http://127.0.0.1:%d/json/version" % port)
        return True
    except Exception:
        return False


def close_port(port):
    """按调试端口关掉残留的抓包窗口（`--close` 用）。不需要进程号：
    直接连 CDP Browser.close，脚本被中断、进程号早忘了也能收窗。"""
    if not port_alive(port):
        return False, "端口 %d 没在监听，没有残留窗口" % port
    websocket = ensure_websocket()
    try:
        info = http_json("http://127.0.0.1:%d/json/version" % port)
        ws_url = info.get("webSocketDebuggerUrl") or ""
        if not ws_url:
            return False, "端口 %d 有响应但拿不到 ws 地址" % port
        ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=8)
        try:
            ws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
            time.sleep(1.0)
        finally:
            try:
                ws.close()
            except Exception:
                pass
        t0 = time.time()
        while time.time() - t0 < 10:
            if not port_alive(port):
                return True, "已关闭端口 %d 的浏览器" % port
            time.sleep(0.5)
        return False, "发了 Browser.close 但端口 %d 仍在监听" % port
    except Exception as exc:
        return False, "收窗失败：%s" % exc


def clear_restore_tabs(profile):
    """清掉上次异常退出留下的会话文件，避免复用时把旧标签页一起恢复出来。"""
    import shutil
    for name in ("Sessions", "Current Session", "Current Tabs", "Last Session", "Last Tabs"):
        p = os.path.join(profile, name)
        try:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)
        except Exception:
            pass


def _parse_proxy(purl):
    """把 http://user:pass@host:port 拆成 (host, port, auth_b64 or None)"""
    u = urlsplit(purl if "://" in purl else "http://" + purl)
    user = u.username or ""
    pwd = u.password or ""
    auth = None
    if user:
        import base64
        auth = "Basic " + base64.b64encode(("%s:%s" % (user, pwd)).encode()).decode()
    return (u.hostname, u.port or 8080, auth)


def start_auth_proxy(purl):
    """带账号密码的上游代理不能直接喂给浏览器（Chrome/Brave 会弹框），
    这里起一个本地无认证中继：浏览器连 127.0.0.1:<随机端口>，中继替你加 Proxy-Authorization。
    返回本地端口；失败返回 None。"""
    import socket
    import threading

    up_host, up_port, auth = _parse_proxy(purl)
    if not up_host:
        return None

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(64)
    local_port = srv.getsockname()[1]

    def pipe(a, b):
        try:
            while True:
                data = a.recv(65536)
                if not data:
                    break
                b.sendall(data)
        except Exception:
            pass
        finally:
            for s in (a, b):
                try:
                    s.close()
                except Exception:
                    pass

    def handle(client):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = client.recv(4096)
                if not chunk:
                    client.close()
                    return
                head += chunk
                if len(head) > 65536:
                    break
            first = head.split(b"\r\n")[0].decode("latin-1", "ignore")
            method, target, _ = (first.split(" ") + ["", ""])[:3]

            up = socket.create_connection((up_host, up_port), timeout=30)
            if method.upper() == "CONNECT":
                req = "CONNECT %s HTTP/1.1\r\nHost: %s\r\n" % (target, target)
                if auth:
                    req += "Proxy-Authorization: %s\r\n" % auth
                req += "\r\n"
                up.sendall(req.encode())
                resp = b""
                while b"\r\n\r\n" not in resp:
                    d = up.recv(4096)
                    if not d:
                        break
                    resp += d
                code = resp.split(b" ")[1] if b" " in resp else b"000"
                if not code.startswith(b"2"):
                    client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    up.close(); client.close(); return
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                threading.Thread(target=pipe, args=(client, up), daemon=True).start()
                threading.Thread(target=pipe, args=(up, client), daemon=True).start()
            else:
                lines = head.split(b"\r\n")
                rebuilt = [lines[0]]
                for ln in lines[1:]:
                    low = ln.lower()
                    if low.startswith(b"proxy-connection") or low.startswith(b"proxy-authorization"):
                        continue
                    rebuilt.append(ln)
                rebuilt = [x for x in rebuilt if x != b""]
                if auth:
                    rebuilt.append(("Proxy-Authorization: %s" % auth).encode())
                up.sendall(b"\r\n".join(rebuilt) + b"\r\n\r\n")
                threading.Thread(target=pipe, args=(up, client), daemon=True).start()
                threading.Thread(target=pipe, args=(client, up), daemon=True).start()
        except Exception as e:
            print("[!] 代理中继异常:", e, file=sys.stderr)
            try:
                client.close()
            except Exception:
                pass

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except Exception:
                return
            threading.Thread(target=handle, args=(c,), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    print("[i] 代理中继已启动：127.0.0.1:%d -> %s:%d" % (local_port, up_host, up_port))
    return local_port


def launch(exe, port, profile, url, proxy=None):
    os.makedirs(profile, exist_ok=True)
    clear_restore_tabs(profile)
    args = [exe,
            "--remote-debugging-port=%d" % port,
            "--user-data-dir=%s" % profile,
            "--no-first-run", "--no-default-browser-check",
            "--disable-session-crashed-bubble"]
    if proxy:
        args.append("--proxy-server=%s" % proxy)
        args.append("--proxy-bypass-list=<-loopback>")
    args.append(url)
    proc = subprocess.Popen(args, close_fds=True)
    t0 = time.time()
    while time.time() - t0 < 30:
        if port_alive(port):
            return proc
        time.sleep(0.4)
    return False


def pick_page(port):
    pages = http_json("http://127.0.0.1:%d/json/list" % port)
    for p in pages:
        if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
            return p
    return http_json("http://127.0.0.1:%d/json/new?about:blank" % port, "PUT")


def iso_from_walltime(wt):
    if not wt:
        wt = time.time()
    return datetime.fromtimestamp(wt, tz=timezone.utc).astimezone().isoformat(timespec="milliseconds")


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.nid = 0
        self.events = []

    def send(self, method, params=None):
        self.nid += 1
        self.ws.send(json.dumps({"id": self.nid, "method": method, "params": params or {}}))
        return self.nid

    def recv(self, timeout):
        self.ws.settimeout(timeout)
        try:
            return json.loads(self.ws.recv())
        except Exception:
            return None

    def call(self, method, params=None, timeout=6):
        rid = self.send(method, params)
        t0 = time.time()
        while time.time() - t0 < timeout:
            msg = self.recv(0.3)
            if msg is None:
                continue
            if msg.get("id") == rid:
                return msg
            if "method" in msg:
                self.events.append(msg)
        return None


class Recorder:
    def __init__(self, cdp):
        self.cdp = cdp
        self.req = {}
        self.extra_headers = {}
        self.bodies = {}

    def on_request(self, p):
        r = p["request"]
        self.req[p["requestId"]] = {
            "startedDateTime": iso_from_walltime(p.get("wallTime")),
            "t_start": p.get("timestamp") or time.time(),
            "type": p.get("type"),
            "method": r.get("method"),
            "url": r.get("url"),
            "headers": r.get("headers") or {},
            "postData": r.get("postData"),
            "status": None, "statusText": "", "respHeaders": {}, "mimeType": "",
            "t_resp": None, "t_done": None, "encodedLen": 0,
        }

    def on_extra(self, p):
        rid = p.get("requestId")
        if rid and p.get("headers"):
            self.extra_headers[rid] = p["headers"]

    def on_response(self, p):
        e = self.req.get(p.get("requestId"))
        if not e:
            return
        resp = p.get("response") or {}
        e["status"] = resp.get("status")
        e["statusText"] = resp.get("statusText") or ""
        e["respHeaders"] = resp.get("headers") or {}
        e["mimeType"] = resp.get("mimeType") or ""
        e["t_resp"] = p.get("timestamp")

    def on_finished(self, p):
        rid = p.get("requestId")
        e = self.req.get(rid)
        if not e:
            return
        e["t_done"] = p.get("timestamp")
        e["encodedLen"] = p.get("encodedDataLength") or 0
        if self._is_text(e) and e["encodedLen"] < 4 * 1024 * 1024:
            self._fetch_body(rid)

    def _is_text(self, e):
        return any((e.get("mimeType") or "").lower().startswith(t) for t in TEXT_MIME)

    def _fetch_body(self, rid):
        res = self.cdp.call("Network.getResponseBody", {"requestId": rid})
        if res and "result" in res:
            self.bodies[rid] = (res["result"].get("body") or "",
                                bool(res["result"].get("base64Encoded")))

    def keep(self, e, keep_all=False, only_text=False):
        if keep_all:
            return True
        u = (e.get("url") or "").lower()
        if not e.get("status"):
            return False
        if only_text and not self._is_text(e):
            return False
        if any((e.get("mimeType") or "").lower().startswith(s) for s in SKIP_MIME):
            return False
        if u.split("?")[0].endswith(SKIP_EXT):
            return False
        if e.get("type") in ("Image", "Font", "Media"):
            return False
        return True

    def build(self, keep_all=False, only_text=False):
        entries = []
        for rid, e in self.req.items():
            if not e.get("url") or not self.keep(e, keep_all, only_text):
                continue
            hdrs = self.extra_headers.get(rid) or e["headers"]
            request = {
                "method": e["method"], "url": e["url"], "httpVersion": "HTTP/1.1",
                "headers": [{"name": k, "value": str(v)} for k, v in hdrs.items()],
                "queryString": [{"name": k, "value": v} for k, v in parse_qsl(urlsplit(e["url"]).query)],
                "cookies": [], "headersSize": -1, "bodySize": -1,
            }
            if e.get("postData"):
                request["postData"] = {
                    "mimeType": e["headers"].get("Content-Type") or "application/octet-stream",
                    "text": e["postData"],
                }
            body_text, b64 = self.bodies.get(rid, ("", False))
            content = {"size": len(body_text.encode("utf-8", "ignore")),
                       "mimeType": e.get("mimeType") or ""}
            if body_text:
                content["text"] = body_text
                if b64:
                    content["encoding"] = "base64"
            t_end = e.get("t_done") or e.get("t_resp") or e.get("t_start")
            total = max(0, (t_end - e["t_start"]) * 1000) if e["t_start"] else 0
            entries.append({
                "startedDateTime": e["startedDateTime"],
                "time": round(total, 2),
                "request": request,
                "response": {
                    "status": e.get("status") or 0,
                    "statusText": e.get("statusText") or "",
                    "httpVersion": "HTTP/1.1",
                    "headers": [{"name": k, "value": str(v)} for k, v in (e["respHeaders"] or {}).items()],
                    "cookies": [], "content": content, "redirectURL": "",
                    "headersSize": -1, "bodySize": e.get("encodedLen") or -1,
                },
                "cache": {},
                "timings": {"send": 0, "wait": round(total, 2), "receive": 0},
                "_resourceType": (e.get("type") or "").lower(),
            })
        entries.sort(key=lambda x: x["startedDateTime"])
        return {"log": {"version": "1.2",
                        "creator": {"name": "qd-har capture", "version": "1.1"},
                        "browser": {"name": "real-browser", "version": ""},
                        "pages": [], "entries": entries}}


def close_browser(cdp, proc, timeout=8):
    """录完关窗。先走 CDP Browser.close（干净退出），再兜底杀进程。
    只关闭本脚本自己启动的那个实例；--attach 复用别人实例时不调用。"""
    if cdp:
        try:
            cdp.send("Browser.close")
        except Exception:
            pass
    if proc:
        try:
            proc.wait(timeout=timeout)
            return True
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=5)
            return True
        except Exception:
            pass
        try:
            proc.kill()
            return True
        except Exception:
            return False
    return False


def main():
    ap = argparse.ArgumentParser(description="真实浏览器 CDP 抓包")
    ap.add_argument("--url", default="about:blank")
    ap.add_argument("--out", default=None)
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--browser", default=None, help="浏览器可执行文件路径；默认自动发现 Brave/Chrome/Edge/Vivaldi/Opera/Chromium")
    ap.add_argument("--detect", action="store_true", help="只列出本机找到的浏览器，不抓包")
    ap.add_argument("--close", action="store_true", help="收窗：按 --port 关掉残留的抓包窗口（中断后忘了关时用）")
    ap.add_argument("--profile", default=None, help="调试用独立配置目录")
    ap.add_argument("--attach", action="store_true", help="端口已开，只挂上去录")
    ap.add_argument("--duration", type=int, default=0, help="录多久自动停（秒），0 表示只靠 stop-file/Ctrl+C")
    ap.add_argument("--stop-file", default=None, help="该文件出现即收工（后台运行时用）")
    ap.add_argument("--keep-open", action="store_true", help="录完不关浏览器（默认会关）")
    ap.add_argument("--keep-all", action="store_true", help="连图片字体一起留")
    ap.add_argument("--proxy", default=None,
                    help="抓包浏览器走代理。支持带账号：http://user:pass@host:port（自动起本地中继，免浏览器弹认证框）")
    ap.add_argument("--no-sanitize", action="store_true", help="不自动脱敏（默认会抹密码/token/cookie 值）")
    ap.add_argument("--only-text", action="store_true", help="只留文本类响应，默认已经剔图剔字体")
    args = ap.parse_args()

    if args.detect:
        found = [(p, n) for p, n in browser_candidates() if os.path.exists(p)]
        if not found:
            print("没找到任何 Chromium 系浏览器。用 --browser 指定路径。")
        for p, n in found:
            print("  %-8s %s" % (n, p))
        print("\n环境变量 QD_BROWSER 可覆盖默认选择。")
        return

    if args.close:
        ok, msg = close_port(args.port)
        print(("[√] " if ok else "[!] ") + msg)
        return

    websocket = ensure_websocket()

    proc = None
    if not args.attach:
        if port_alive(args.port):
            print("[i] 端口 %d 已在监听，复用当前实例" % args.port)
        else:
            exe, name = find_browser(args.browser)
            if not exe:
                sys.exit("[x] 没找到 Chromium 系浏览器（Brave/Chrome/Edge/Vivaldi/Opera/Chromium）。\n"
                         "    用 --browser 指定路径，或设环境变量 QD_BROWSER，或先跑 --detect 看看有哪些。")
            profile = args.profile or os.path.join(os.getcwd(), ".capture-profile")
            print("[i] 使用浏览器：%s（%s）" % (name, exe))
            proxy_port = None
            proxy_arg = None
            if args.proxy:
                pu = urlsplit(args.proxy if "://" in args.proxy else "http://" + args.proxy)
                if pu.username:
                    proxy_port = start_auth_proxy(args.proxy)
                    if not proxy_port:
                        sys.exit("[x] 代理中继启动失败，检查 --proxy 写法（http://user:pass@host:port）")
                    proxy_arg = "http://127.0.0.1:%d" % proxy_port
                else:
                    proxy_arg = "http://%s:%d" % (pu.hostname, pu.port or 8080)
                    print("[i] 浏览器代理指向 %s" % proxy_arg)
            proc = launch(exe, args.port, profile, args.url, proxy=proxy_arg)
            if not proc:
                sys.exit("[x] 调试端口没起来：可能被占用 / 被策略禁用 / 需要图形界面。"
                         "\n    退路：用户手动启动浏览器加 --remote-debugging-port，然后 --attach。")
    else:
        if not port_alive(args.port):
            sys.exit("[x] 端口 %d 没有监听，去掉 --attach 让脚本自己启动浏览器。" % args.port)

    page = pick_page(args.port)
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], suppress_origin=True,
                                     max_size=64 * 1024 * 1024, timeout=10)
    cdp = CDP(ws)
    rec = Recorder(cdp)
    cdp.send("Network.enable")
    cdp.send("Page.enable")

    # 开窗必收窗：不管中途抛异常、被 Ctrl+C 还是走完流程，退出时都要关掉自己开的窗口。
    if not args.attach and not args.keep_open and proc:
        import atexit

        def _atexit_close():
            try:
                close_browser(None, proc)
            except Exception:
                pass

        atexit.register(_atexit_close)

    # 挂载晚于页面打开会漏掉首个文档请求，非 attach 时补一次重导航
    if not args.attach and args.url and args.url != "about:blank":
        cdp.send("Page.navigate", {"url": args.url})
        time.sleep(1.0)

    print("[i] 开始录制：%s" % page.get("url"))
    print("[i] 这个窗口可以正常操作；操作完按 Ctrl+C，或建 stop-file，或等 --duration 到期")

    t0 = time.time()
    try:
        while True:
            if args.duration and time.time() - t0 >= args.duration:
                print("[i] 时长到，收尾")
                break
            if args.stop_file and os.path.exists(args.stop_file):
                print("[i] 收到 stop-file，收尾")
                break
            msg = cdp.recv(0.2)
            if not msg:
                continue
            m = msg.get("method")
            p = msg.get("params") or {}
            if m == "Network.requestWillBeSent":
                rec.on_request(p)
            elif m == "Network.requestWillBeSentExtraInfo":
                rec.on_extra(p)
            elif m == "Network.responseReceived":
                rec.on_response(p)
            elif m == "Network.loadingFinished":
                rec.on_finished(p)
    except KeyboardInterrupt:
        print("\n[i] 收到中断，收尾中…")

    for rid, e in list(rec.req.items()):
        if rid not in rec.bodies and (e.get("status") or 0) and rec._is_text(e):
            rec._fetch_body(rid)

    har = rec.build(args.keep_all, args.only_text)

    out = args.out or os.path.join(os.getcwd(), "capture_%s.har" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(har, f, ensure_ascii=False, indent=2)

    # 落盘即脱敏：密码 / token / cookie 值不出这个文件
    if not args.no_sanitize:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import sanitize as _sz
            har, stats = _sz.process(har)
            with open(out, "w", encoding="utf-8") as f:
                json.dump(har, f, ensure_ascii=False, indent=2)
            if stats:
                print("[i] 已自动脱敏：%s" % "，".join("%s×%d" % (k, v) for k, v in sorted(stats.items())))
            else:
                print("[i] 已自动脱敏：未发现敏感字段")
        except Exception as exc:
            print("[!] 自动脱敏失败（%s），手动跑 scripts/sanitize.py \"%s\"" % (exc, out))

    # 录完立刻关窗：只关本脚本自己启动的实例，--attach 不动别人的浏览器
    if not args.attach and not args.keep_open:
        if close_browser(cdp, proc):
            print("[i] 抓包窗口已关闭")
        else:
            print("[!] 窗口没能自动关闭，手动关掉即可（或跑 --keep-open 明确表示留着）")

    entries = har["log"]["entries"]
    hosts = {}
    for e in entries:
        hosts[urlsplit(e["request"]["url"]).netloc] = hosts.get(urlsplit(e["request"]["url"]).netloc, 0) + 1
    print("[√] 录制 %d 条，保留 %d 条" % (len(rec.req), len(entries)))
    for h, n in sorted(hosts.items(), key=lambda x: -x[1])[:6]:
        print("    %-40s %d" % (h, n))
    print("[√] HAR：%s" % out)
    print("[i] 下一步：python summarize.py \"%s\"（把 HAR 压成可读清单再逆向）" % out)


if __name__ == "__main__":
    main()
