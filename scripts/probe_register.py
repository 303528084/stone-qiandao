#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""注册可行性预检：开抓包窗口之前，先确认这个站「能注册」。

判定：
  注册页 200 且含 passwd/email 表单，且不含「邀请码/注册已关闭/暂不开放」
      → 可注册
  注册页明确提示邀请码/关闭/需手机验证
      → 不可注册
用法：
  python probe_register.py https://a.com https://b.com ...
"""
import re
import sys
from urllib.parse import urlsplit, urljoin

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36")
BAD = ["邀请码", "邀请注册", "注册已关闭", "暂不开放注册", "关闭注册", "停止注册",
       "需要邀请", "仅限邀请", "注册功能已关闭", "邀请链接", "扫码注册", "APP 内注册"]
NEED_PHONE = ["手机验证", "手机号验证", "短信验证", "发送验证码"]
REG_PATHS = ["/member.php?mod=register", "/register", "/signup", "/user/register",
             "/index.php?m=user&a=register", "/account/register"]


def get(url):
    try:
        from curl_cffi import requests as creq
        r = creq.get(url, impersonate="chrome", timeout=12, allow_redirects=True, verify=False)
        return r.status_code, r.text or "", r.url
    except Exception as e:
        return None, str(e), url


def probe(base):
    code, body, final = get(base)
    if code is None:
        print("%-34s 打不开（%s）" % (base, str(body)[:60]))
        return
    title = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
    title = (title.group(1).strip() if title else "")[:28]
    discuz = "Discuz" in body
    line = "%-34s %s %s %s" % (base, code, ("Discuz" if discuz else "非Discuz"), title)
    print(line)

    found = None
    for p in REG_PATHS:
        c2, b2, f2 = get(urljoin(base, p))
        if c2 == 200 and ("passwd" in b2 or "password" in b2 or "email" in b2.lower()):
            found = (p, f2, b2)
            break
    if not found:
        print("    注册页：未找到可用注册表单（可能已关闭）")
        return

    p, f2, b2 = found
    bad = [w for w in BAD if w in b2]
    phone = [w for w in NEED_PHONE if w in b2]
    agree = "同意" in b2 or "agreebbrule" in b2 or "checkbox" in b2
    print("    注册页 %s → %s" % (p, f2[:80]))
    print("    拦截词：%s   需手机号：%s   有条款勾选：%s" % (bad or "无", phone or "无", agree))
    if bad:
        print("    【判定】不可注册（%s）" % "、".join(bad))
    elif phone:
        print("    【判定】可注册但需短信验证 —— 用户得能收到短信")
    else:
        print("    【判定】可注册")


if __name__ == "__main__":
    for u in sys.argv[1:]:
        probe(u.rstrip("/"))
        print("")
