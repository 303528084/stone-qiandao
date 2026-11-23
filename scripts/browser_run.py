#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真浏览器兜底执行：WAF 的 JS 挑战脚本算不出来时，让浏览器自己去解。

用法（cookie 从环境变量传，别写进命令行）：
  set QD_COOKIE=<登录后的完整 cookie 串>
  python browser_run.py --host https://www.52pojie.cn \
      --step "/home.php?mod=task&do=apply&id=2" \
      --step "/home.php?mod=task&do=draw&id=2" \
      --step "/home.php?mod=task&item=done" \
      --must-match "申请成功|已申请|领取成功|已经领取" --duration 45

流程：起独立 profile 的浏览器 → 注入 cookie → 访问站点首页让 WAF 自己解挑战
     → 在同一页面里 fetch 各步 URL（同源、带 cookie、已过挑战）→ 打印结果 → 关窗。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from capture import find_browser, http_json, port_alive, clear_restore_tabs, CDP  # noqa


def kill_tree(proc, profile):
    """先温柔关窗，再按 profile 路径兜底 taskkill。"""
    try:
        if proc and proc.poll() is None:
            proc.terminate()
            for _ in range(20):
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
    except Exception:
        pass
    ident = profile.replace("\\", "\\\\")
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter \"name='brave.exe' or name='chrome.exe' "
         "or name='msedge.exe' or name='vivaldi.exe'\" | Where-Object { $_.CommandLine -and "
         "$_.CommandLine.Contains('%s') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
         % ident],
        capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True, help="站点根，如 https://www.52pojie.cn")
    ap.add_argument("--step", action="append", default=[], help="要在页面里 fetch 的路径，可多次")
    ap.add_argument("--must-match", default="", help="判定成功的正则")
    ap.add_argument("--cookie", default=None, help="不推荐；优先用环境变量 QD_COOKIE")
    ap.add_argument("--port", type=int, default=9223)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--browser", default=None)
    ap.add_argument("--duration", type=int, default=45, help="最长存活秒数，到点自动关窗")
    ap.add_argument("--keep-open", action="store_true", help="调试用：不自动关窗")
    args = ap.parse_args()

    cookie = args.cookie or os.environ.get("QD_COOKIE", "")
    if not cookie:
        sys.exit("没拿到 cookie：设环境变量 QD_COOKIE，或用 --cookie（不推荐）")

    host = args.host.rstrip("/")
    domain = urlsplit(host).hostname
    # 配置目录必须落在临时目录，绝不能进 skill 目录（否则一打包就把整个浏览器 profile 塞进 zip）
    profile = args.profile or os.path.join(
        os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp", "qd-browser-profile")
    profile = os.path.abspath(profile)

    exe, name = find_browser(args.browser)
    if not exe:
        sys.exit("没找到 Chromium 系浏览器，用 --browser 指定路径")
    os.makedirs(profile, exist_ok=True)
    clear_restore_tabs(profile)

    proc = subprocess.Popen([exe, "--remote-debugging-port=%d" % args.port,
                             "--user-data-dir=%s" % profile,
                             "--no-first-run", "--no-default-browser-check",
                             "--disable-session-crashed-bubble", "about:blank"])
    t0 = time.time()
    while time.time() - t0 < 30 and not port_alive(args.port):
        time.sleep(0.4)
    if not port_alive(args.port):
        kill_tree(proc, profile)
        sys.exit("浏览器起来了但调试端口 %d 不通" % args.port)

    pages = http_json("http://127.0.0.1:%d/json/list" % args.port)
    page = next((p for p in pages if p.get("type") == "page"), None)
    if not page:
        sys.exit("没有可用页面")

    import websocket
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10,
                                     suppress_origin=True)
    cdp = CDP(ws)
    cdp.call("Network.enable")
    cdp.call("Page.enable")

    # 注入 cookie（跳过 WAF 的临时 cookie，让服务端自己发）
    ok = 0
    for part in cookie.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip().startswith("wzws"):
            continue
        r = cdp.call("Network.setCookie", {"name": k.strip(), "value": v.strip(),
                                           "domain": "." + domain, "path": "/",
                                           "secure": True, "httpOnly": False})
        if r and "result" in r:
            ok += 1
    print("[√] 注入 cookie %d 条" % ok)

    # 先访问站点，等 WAF 的 JS 自己把挑战解掉
    def wait_challenge(max_wait=25):
        """轮询页面，直到正文里不再出现 WAF 挑战标记。"""
        t0 = time.time()
        while time.time() - t0 < max_wait:
            r = cdp.call("Runtime.evaluate",
                         {"expression": "document.documentElement.innerHTML.slice(0,2000)",
                          "returnByValue": True}, timeout=10)
            html = ((r or {}).get("result", {}).get("result") or {}).get("value") or ""
            if "wzws-waf-cgi" not in html and "Please enable JavaScript" not in html:
                return True
            time.sleep(1.5)
        return False

    def page_text(expr="document.body ? document.body.innerText : ''"):
        r = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True}, timeout=15)
        return ((r or {}).get("result", {}).get("result") or {}).get("value") or ""

    cdp.call("Page.navigate", {"url": host + "/"})
    time.sleep(3)
    print("[i] 首页挑战已解：%s" % wait_challenge())

    results = []
    for step in args.step:
        cdp.call("Page.navigate", {"url": host + step})
        time.sleep(2)
        wait_challenge()
        txt = re.sub(r"\s+", " ", page_text())[:900]
        results.append((step, txt))
        print("\n[%s] %s" % (step, txt or "（空）"))

    matched = False
    if args.must_match:
        for step, body in results:
            m = re.search(args.must_match, body or "")
            if m:
                matched = True
                print("\n[√] 命中判定：%s（%s）" % (m.group(0), step))
                break
        if not matched:
            print("\n[!] 没命中判定正则 %r" % args.must_match)

    try:
        ws.close()
    except Exception:
        pass
    if not args.keep_open:
        kill_tree(proc, profile)
        print("[√] 浏览器已关闭")
    sys.exit(0 if matched else 2)


if __name__ == "__main__":
    main()
