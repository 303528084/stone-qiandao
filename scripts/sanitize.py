#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HAR 脱敏：递归抹掉密码、token、cookie 值，保留结构与字段名。

用法：
  python sanitize.py site.har
  python sanitize.py site.har --dry-run     # 只看会抹多少，不写回
"""
import argparse
import json
import os
import re
import sys

SENSITIVE_KEYS = {
    "password", "passwd", "pwd", "access_token", "refresh_token", "token",
    "secret", "api_key", "apikey", "authorization", "cookie", "set-cookie",
    "csrf", "csrf_token", "xsrf", "x-csrf-token", "x-xsrf-token",
    "session", "sessionid", "sid", "auth", "signature", "sig", "jwt", "ticket",
}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.\w+")
# 表单/查询串形态：password=xxx&token=yyy（Discuz 一类站点全走这种，JSON 正则抓不到）
FORM_KEYS = sorted(k for k in SENSITIVE_KEYS if "-" not in k)
FORM_RE = re.compile(
    r"(?i)((?:^|[&;\s])(?:%s)=)([^&\s]+)" % "|".join(re.escape(k) for k in FORM_KEYS))


def redact_obj(o, stats):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k.lower() in SENSITIVE_KEYS and isinstance(v, str) and v:
                out[k] = "REDACTED"
                stats[k.lower()] = stats.get(k.lower(), 0) + 1
            elif isinstance(v, str) and EMAIL_RE.fullmatch(v):
                out[k] = "REDACTED_EMAIL"
                stats["email"] = stats.get("email", 0) + 1
            else:
                out[k] = redact_obj(v, stats)
        return out
    if isinstance(o, list):
        return [redact_obj(x, stats) for x in o]
    return o


def redact_text(text, stats):
    if not text:
        return text
    try:
        return json.dumps(redact_obj(json.loads(text), stats), ensure_ascii=False)
    except Exception:
        t = text
        for k in SENSITIVE_KEYS:
            t = re.sub(r'("%s"\s*:\s*")[^"]*(")' % re.escape(k), r"\1REDACTED\2", t, flags=re.I)

        def _f(m):
            stats["form:" + m.group(1).strip("&; \t").rstrip("=").lower()] = \
                stats.get("form:" + m.group(1).strip("&; \t").rstrip("=").lower(), 0) + 1
            return m.group(1) + "REDACTED"

        t = FORM_RE.sub(_f, t)
        return EMAIL_RE.sub("REDACTED_EMAIL", t)


def process(har):
    stats = {}
    for e in har["log"]["entries"]:
        req = e.get("request", {})
        resp = e.get("response", {})
        for h in req.get("headers", []):
            if h["name"].lower() in SENSITIVE_KEYS | {"x-api-key"} and h.get("value"):
                h["value"] = "REDACTED"
                stats[h["name"].lower()] = stats.get(h["name"].lower(), 0) + 1
        pd = req.get("postData") or {}
        if pd.get("text"):
            pd["text"] = redact_text(pd["text"], stats)
        for h in resp.get("headers", []):
            if h["name"].lower() in SENSITIVE_KEYS | {"x-api-key"} and h.get("value"):
                h["value"] = "REDACTED"
                stats[h["name"].lower()] = stats.get(h["name"].lower(), 0) + 1
        ct = resp.get("content") or {}
        if ct.get("text"):
            ct["text"] = redact_text(ct["text"], stats)
        for c in (req.get("cookies") or []) + (resp.get("cookies") or []):
            if c.get("value"):
                c["value"] = "REDACTED"
                stats["cookie_value"] = stats.get("cookie_value", 0) + 1
        # URL 里的 query token
        url = req.get("url", "")
        if re.search(r"(token|key|sign|auth)=", url, re.I):
            req["url"] = re.sub(r"((?:token|key|sign|auth)=)[^&]*", r"\1REDACTED", url, flags=re.I)
            stats["url_param"] = stats.get("url_param", 0) + 1
    return har, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("har")
    ap.add_argument("--out", default=None, help="脱敏后另存，默认原地写回")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    p = os.path.abspath(args.har)
    if not os.path.exists(p):
        sys.exit("文件不存在: %s" % p)

    har = json.load(open(p, encoding="utf-8"))
    har, stats = process(har)
    print("处理: %s" % p)
    if not stats:
        print("  未发现需要脱敏的内容")
    for k in sorted(stats):
        print("  %-14s %d 处" % (k, stats[k]))

    if args.dry_run:
        print("  （dry-run，未写回）")
        return
    out = os.path.abspath(args.out) if args.out else p
    json.dump(har, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  已写 %s" % out)


if __name__ == "__main__":
    main()
