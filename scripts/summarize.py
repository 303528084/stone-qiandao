#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把抓包 HAR 压成可读清单，供逆向接口用。

输出三样东西：
  1. 逐条请求：方法 / URL / 状态 / 请求体 / 响应体片段
  2. 认证链路：哪个响应发了 token、这个 token 后来被哪几条请求带上
  3. 候选接口：登录、签到、用户信息等高概率目标

用法：
  python summarize.py site.har
  python summarize.py site.har --out site.txt --limit-resp 600 --only-api
"""
import argparse
import json
import re
import sys
from urllib.parse import urlsplit

TOKEN_KEY_RE = re.compile(r"(token|jwt|session|sid|auth|ticket|cookie|secret|key)$", re.I)
SKIP_HOST_SUFFIX = ("google-analytics.com", "googletagmanager.com", "doubleclick.net",
                    "gstatic.com", "fonts.googleapis.com", "cloudflare.com", "jsdelivr.net")
LOGIN_RE = re.compile(r"(login|signin|sign_in|auth|passport|token|session)", re.I)
CHECKIN_RE = re.compile(r"(sign|checkin|check_in|qiandao|daily|attendance|clock)", re.I)

# 出现在输出里必须打码的字段名
SECRET_KEYS = ("password", "passwd", "pwd", "token", "access_token", "refresh_token",
               "secret", "api_key", "apikey", "authorization", "cookie", "sid",
               "session", "sessionid", "signature", "sig", "jwt", "ticket", "csrf")


def mask_text(s):
    """打印前把密码/token/cookie 值打码。结构保留，长度保留，值不留。"""
    if not s:
        return s
    pat = "|".join(re.escape(k) for k in SECRET_KEYS)
    s = re.sub(r'("(%s)"\s*:\s*")[^"]*(")' % pat, r"\1***\3", s, flags=re.I)
    # 表单/查询串形态：password=xxx&token=yyy（Discuz 一类站点全走这种）
    form_pat = "|".join(re.escape(k) for k in SECRET_KEYS if "-" not in k)
    s = re.sub(r"((?:^|[&;\s])(?:%s)=)([^&\s]+)" % form_pat, r"\1***", s, flags=re.I)
    return s


def mask_header(name, value):
    if not value:
        return value
    lname = name.lower()
    if lname == "authorization":
        scheme = value.split(" ")[0] if " " in value else ""
        return (scheme + " ***") if scheme else "***"
    if lname == "cookie":
        pairs = [p.split("=")[0].strip() + "=***" for p in value.split(";") if p.strip()]
        return "; ".join(pairs)
    if lname == "set-cookie":
        return value.split("=")[0] + "=***"
    if lname in SECRET_KEYS:
        return "***"
    return value


def host_of(url):
    try:
        return urlsplit(url).netloc
    except Exception:
        return ""


def path_of(url):
    try:
        parts = urlsplit(url)
        return parts.path + (("?" + parts.query) if parts.query else "")
    except Exception:
        return url


def header(e, name):
    for h in e["request"].get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return None


def resp_header(e, name):
    for h in e["response"].get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return None


def body_text(e):
    return ((e["request"].get("postData") or {}).get("text") or "").strip()


def resp_text(e):
    t = ((e["response"].get("content") or {}).get("text") or "").strip()
    if (e["response"].get("content") or {}).get("encoding") == "base64":
        return "[base64 内容，已略]"
    return t


def flat(s, n):
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= n else s[:n] + " …(+%d)" % (len(s) - n)


def extract_tokens(resp, depth=0):
    """从响应 JSON 里挖出像凭证的字段"""
    out = []
    if depth > 3:
        return out
    if isinstance(resp, dict):
        for k, v in resp.items():
            if isinstance(v, str) and len(v) >= 16 and TOKEN_KEY_RE.search(str(k)):
                out.append((k, v))
            elif isinstance(v, (dict, list)):
                out.extend(extract_tokens(v, depth + 1))
    elif isinstance(resp, list):
        for v in resp[:5]:
            out.extend(extract_tokens(v, depth + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("har")
    ap.add_argument("--out", default=None)
    ap.add_argument("--limit-req", type=int, default=300)
    ap.add_argument("--limit-resp", type=int, default=500)
    ap.add_argument("--only-api", action="store_true", help="只留 json / form 接口，去掉 HTML 页面")
    args = ap.parse_args()

    har = json.load(open(args.har, encoding="utf-8"))
    entries = har["log"]["entries"]

    picked = []
    for i, e in enumerate(entries, 1):
        url = e["request"]["url"]
        h = host_of(url)
        if any(h.endswith(s) for s in SKIP_HOST_SUFFIX):
            continue
        mime = (e["response"].get("content") or {}).get("mimeType", "")
        if args.only_api and "html" in mime.lower():
            continue
        picked.append((i, e))

    lines = []
    lines.append("共 %d 条，展示 %d 条" % (len(entries), len(picked)))
    lines.append("=" * 78)

    tokens = []          # (来源序号, 字段名, 值)
    api_hits = {"登录候选": [], "签到候选": []}

    for i, e in picked:
        url = e["request"]["url"]
        path = path_of(url)
        if LOGIN_RE.search(path):
            api_hits["登录候选"].append((i, e["request"]["method"], path))
        if CHECKIN_RE.search(path):
            api_hits["签到候选"].append((i, e["request"]["method"], path))

        lines.append("[%d] %s %s  →  %s  %s" % (
            i, e["request"]["method"], path,
            e["response"].get("status"), (e["response"].get("content") or {}).get("mimeType", "")))

        auth = header(e, "Authorization")
        cookie = header(e, "Cookie")
        ctype = header(e, "Content-Type")
        marks = []
        if auth:
            marks.append("Authorization: " + mask_header("Authorization", auth))
        if cookie:
            marks.append("Cookie: %d 项（值已打码）" % (len([c for c in cookie.split(";") if c.strip()])))
        if ctype:
            marks.append("Content-Type: " + ctype.split(";")[0])
        if marks:
            lines.append("     " + " | ".join(marks))

        rb = body_text(e)
        if rb:
            lines.append("     req: " + flat(mask_text(rb), args.limit_req))

        sc = resp_header(e, "Set-Cookie")
        if sc:
            lines.append("     set-cookie: " + mask_header("Set-Cookie", sc))

        rt = resp_text(e)
        if rt:
            lines.append("     resp: " + flat(mask_text(rt), args.limit_resp))
            try:
                for name, val in extract_tokens(json.loads(rt)):
                    tokens.append((i, name, val))
            except Exception:
                pass
        lines.append("")

    if tokens:
        lines.append("=" * 78)
        lines.append("候选凭证（响应里发出的）")
        for src, name, val in tokens:
            users = []
            for j, e2 in picked:
                if j <= src:
                    continue
                blob = json.dumps(e2["request"], ensure_ascii=False)
                if val and val in blob:
                    users.append(str(j))
            lines.append("  第%d条 %-16s 长度%d%s" % (
                src, name, len(val),
                "→ 被第 %s 条使用" % "、".join(users) if users else "（后续未见使用，可能放在后续响应里）"))

    lines.append("")
    lines.append("=" * 78)
    lines.append("目标候选")
    for k, v in api_hits.items():
        lines.append("  %s：%s" % (k, "、".join("[%d]%s %s" % (i, m, p) for i, m, p in v) or "无"))

    text = "\n".join(lines)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(text)
        print("[OK] 已写 %s（%d 行）" % (args.out, len(lines)))
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
