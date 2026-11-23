#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""站点体检：判断这个站能不能做成 QD 可重放的 HAR 模板。

判定只看「脚本能不能过」这一件事：
  200 且无挑战特征            → 可做
  200 但带挑战/盾特征          → 谨慎，多半只挡部分接口
  403/503 且带挑战特征         → 不可做，只有真浏览器能过
  200 但内容像登录页           → 待确认，得带登录态再测

用法：
  python sitecheck.py --url https://example.com
  python sitecheck.py --url https://example.com --har capture.har   # 复用抓包里的 cookie/UA
"""
import argparse
import json
import os
import re
import sys
from urllib.parse import urlsplit

SIGNS = {
    "腾讯云 EdgeOne / 滑动验证": ("eo-log-uuid", "eo-cache-status", "滑动验证", "yanzheng_huadong"),
    "Cloudflare 盾": ("just a moment", "cf-challenge", "cf-mitigated", "__cf_bm", "cf_chl"),
    "极验滑块": ("geetest", "gt.js", "gt4.js"),
    "hCaptcha": ("hcaptcha.com", "h-captcha"),
    "reCAPTCHA": ("recaptcha/api", "g-recaptcha"),
    "阿里云盾": ("aliyun_waf", "_____tmd_____", "punish"),
    "Akamai": ("akamai", "_abck"),
    "瑞数(动态混淆)": ("rump", "rs-referer", "__jsl"),
}
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36")


def from_har(path):
    har = json.load(open(path, encoding="utf-8"))
    cookie, ua = "", None
    for e in har["log"]["entries"]:
        if e["response"].get("status") != 200:
            continue
        for h in e["request"].get("headers", []):
            n = h["name"].lower()
            if n == "cookie" and len(h["value"]) > len(cookie):
                cookie = h["value"]
            elif n == "user-agent" and not ua:
                ua = h["value"]
    return cookie, ua


def fetch(url, headers):
    """优先 curl_cffi（可模拟 Chrome 指纹），没有就退回 urllib"""
    try:
        from curl_cffi import requests as creq
        r = creq.get(url, headers=headers or None, impersonate="chrome",
                     timeout=25, allow_redirects=True, verify=False)
        return r.status_code, r.text or "", r.url, dict(r.headers), "curl_cffi(chrome)"
    except ImportError:
        pass
    import ssl
    import urllib.request
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=25, context=ctx) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore"), resp.geturl(), dict(resp.headers), "urllib(不校验证书)"
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore"), url, dict(e.headers), "urllib"
    except Exception as e:
        return 0, "[请求失败] %s: %s" % (type(e).__name__, e), url, {}, "urllib"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--har", default=None, help="从已有抓包里取 cookie / UA")
    args = ap.parse_args()

    headers = {"User-Agent": DEFAULT_UA}
    if args.har and os.path.exists(args.har):
        ck, ua = from_har(args.har)
        if ck:
            headers["Cookie"] = ck
        if ua:
            headers["User-Agent"] = ua
        print("[i] 复用抓包：cookie %d 项，UA %s" % (
            len([c for c in ck.split(";") if c.strip()]), "有" if ua else "默认"))

    code, body, final, rhdr, how = fetch(args.url, headers)
    print("\nURL: %s" % args.url)
    print("HTTP: %s   长度: %d   最终地址: %s   方式: %s" % (code, len(body), final, how))

    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    if m:
        print("标题: %s" % " ".join(m.group(1).split())[:80])

    low = body.lower()
    hlow = " ".join("%s:%s" % (k, v) for k, v in rhdr.items()).lower()
    hits = [name for name, keys in SIGNS.items()
            if any(k.lower() in low or k.lower() in hlow for k in keys)]
    print("\n挑战特征: %s" % ("、".join(hits) if hits else "未发现"))

    login_like = any(k in low for k in ("loginsubmit", "signin", "login-form", "请输入用户名", "action=login"))
    print("\n【判定】", end="")
    if code in (403, 503) and hits:
        print("不可做 —— 被 %s 拦，脚本重放过不去" % "、".join(hits))
    elif code == 200 and not hits:
        if login_like and not headers.get("Cookie"):
            print("待确认 —— 像登录页，带登录态再测")
        elif login_like and headers.get("Cookie"):
            print("待确认 —— 带 cookie 仍是登录页，cookie 可能失效")
        else:
            print("可做 —— 200 且无挑战，适合做 HAR 模板")
    elif code == 0:
        print("连不上 —— 检查网络 / 是否需要代理 / 是否内网")
    elif hits:
        print("谨慎 —— %s 且带 %s 特征，看是否只挡部分接口" % (code, "、".join(hits)))
    else:
        print("待人工判断 —— %s，无明显特征" % code)


if __name__ == "__main__":
    main()
