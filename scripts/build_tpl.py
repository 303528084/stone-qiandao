#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 spec.json 生成 QD 能直接吃的 HAR（断言在 entry 顶层）。

spec 形状：
{
  "sitename": "某站每日签到",
  "siteurl": "https://example.com",
  "note": "说明，会显示在新建任务页顶部",
  "keep_cookie": false,                // 默认丢掉抓包里的 Cookie，避免脏 cookie 顶掉登录
  "steps": [
    {"comment": "登录拿 token",
     "method": "POST",
     "url": "https://example.com/api/login",
     "headers": {"Content-Type": "application/json"},
     "body": "{\"username\":\"{{username}}\",\"password\":\"{{password}}\"}",
     "asserts": [{"re": "200|201", "from": "status"}],
     "fail": [{"re": "401", "from": "status"}],
     "extract": [{"name": "token", "re": "\"token\":\"([^\"]+)\"", "from": "content"}]}
  ],
  "log": {"text": "签到结果｜余额：{{balance}}",
          "assert": {"re": "\"状态\": \"200\"", "from": "content"},
          "re": "\"转换后\": \"(.*?)\""}
}

用法：
  python build_tpl.py spec.json --out site.har [--tpl-out site.json] [--check]
"""
import argparse
import json
import re
import sys
from urllib.parse import quote

JINJA_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)(?:\s*([(}|\]}:])|\}\})")


def jinja_names(text):
    """取 {{变量}} 里的变量名，跳过 {{ urlencode(x) }} 这类函数调用"""
    out = []
    for m in JINJA_RE.finditer(text):
        if m.group(2) == "(":
            continue
        out.append(m.group(1))
    return out


def make_entry(step, keep_cookie=False):
    headers = []
    for k, v in (step.get("headers") or {}).items():
        # 只有"抓包留下的真实 Cookie"才丢；写成 {{cookie}} 的是有意为之的登录载体，要留
        if not keep_cookie and k.lower() == "cookie" and "{{" not in str(v):
            continue
        headers.append({"name": k, "value": v, "checked": True})
    req = {"method": step.get("method", "GET").upper(),
           "url": step["url"],
           "headers": headers,
           # 有些站（WAF 挑战、Discuz）必须让 CookieJar 自己管 cookie，
           # 显式 Cookie 头会覆盖掉服务端刚下发的新 cookie，导致无限挑战。
           "cookies": step.get("cookies") or [],
           "headersSize": -1,
           "bodySize": -1}
    body = step.get("body")
    if body:
        req["postData"] = {"mimeType": (step.get("body_mime") or
                                        next((v for k, v in (step.get("headers") or {}).items()
                                              if k.lower() == "content-type"),
                                             "application/x-www-form-urlencoded")),
                           "text": body}
    # api:// 这类内部接口要的是 data+mimeType，不是 postData（否则回 415）
    if step.get("form_data") is not None:
        req["data"] = step["form_data"]
        req["mimeType"] = (step.get("form_mime")
                           or next((v for k, v in (step.get("headers") or {}).items()
                                    if k.lower() == "content-type"),
                                   "application/x-www-form-urlencoded"))
        req.pop("postData", None)
    return {
        "comment": step.get("comment", ""),
        "checked": step.get("checked", True),
        "request": req,
        "success_asserts": step.get("asserts") or [{"re": "200", "from": "status"}],
        "failed_asserts": step.get("fail") or [],
        "extract_variables": step.get("extract") or [],
        "response": {"status": 0, "statusText": "", "httpVersion": "HTTP/1.1",
                     "headers": [], "cookies": [],
                     "content": {"size": 0, "mimeType": ""},
                     "redirectURL": "", "headersSize": -1, "bodySize": -1},
        "cache": {}, "timings": {"send": 0, "wait": 0, "receive": 0},
    }


def log_step(log):
    text = log["text"]
    # 中文转 \uXXXX：body 全是 ASCII，{{变量}} 才能被 Jinja 正常渲染（先渲染再表单解码）
    text_ascii = text.encode("unicode_escape").decode("ascii")
    data = "html_unescape=false&content=" + quote(text_ascii, safe="{}")
    return {
        "comment": "输出可读日志",
        "checked": True,
        "request": {"method": "POST", "url": "api://util/unicode",
                    "headers": [{"name": "Content-Type",
                                 "value": "application/x-www-form-urlencoded", "checked": True}],
                    "cookies": [], "headersSize": -1, "bodySize": -1,
                    # api:// 内部接口认 data+mimeType，写 postData 会收到 415 / 空 body
                    "data": data, "mimeType": "application/x-www-form-urlencoded"},
        "success_asserts": [log.get("assert") or {"re": "\"状态\": \"200\"", "from": "content"}],
        "failed_asserts": [],
        "extract_variables": [{"name": "__log__",
                               "re": log.get("re") or "\"转换后\": \"(.*?)\"",
                               "from": "content"}],
        "response": {"status": 0, "statusText": "", "httpVersion": "HTTP/1.1",
                     "headers": [], "cookies": [],
                     "content": {"size": 0, "mimeType": ""},
                     "redirectURL": "", "headersSize": -1, "bodySize": -1},
        "cache": {}, "timings": {"send": 0, "wait": 0, "receive": 0},
    }


def to_tpl(entry):
    """HAR entry → tpl 字段格式，供 --tpl-out 用"""
    req = entry["request"]
    return {
        "comment": entry["comment"],
        "request": {
            "method": req["method"], "url": req["url"],
            "headers": [{"name": h["name"], "value": h["value"]} for h in req["headers"] if h.get("checked", True)],
            "cookies": req.get("cookies") or [],
            "data": req.get("data") or (req.get("postData") or {}).get("text", ""),
            "mimeType": req.get("mimeType") or (req.get("postData") or {}).get("mimeType", ""),
        },
        "rule": {"success_asserts": entry["success_asserts"],
                 "failed_asserts": entry["failed_asserts"],
                 "extract_variables": entry["extract_variables"]},
    }


def extracted_names(entries):
    names = set()
    for e in entries:
        for v in e.get("extract_variables") or []:
            if v.get("name"):
                names.add(v["name"])
    return names


def declared_vars(entries):
    seen = []
    for e in entries:
        blob = json.dumps(e["request"], ensure_ascii=False)
        for name in jinja_names(blob):
            if name not in seen:
                seen.append(name)
    ext = extracted_names(entries)
    # 提取来的不算用户输入
    return [v for v in seen if v not in ext]


def check(har):
    errs = []
    for i, e in enumerate(har["log"]["entries"], 1):
        if "rule" in e:
            errs.append("第%d条 断言还在 rule 里，QD 编辑器会丢" % i)
        if not e.get("checked"):
            errs.append("第%d条 checked 不是 true" % i)
        for h in e["request"]["headers"]:
            if "checked" not in h:
                errs.append("第%d条 头 %s 缺 checked 字段" % (i, h["name"]))
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tpl-out", default=None, help="另存一份 tpl 数组格式")
    ap.add_argument("--check", action="store_true", help="生成后自检")
    args = ap.parse_args()

    spec = json.load(open(args.spec, encoding="utf-8"))
    steps = spec.get("steps") or []
    if not steps:
        sys.exit("[x] spec 里没有 steps")

    entries = [make_entry(s, spec.get("keep_cookie", False)) for s in steps]
    log = spec.get("log")
    if log:
        entries.append(log_step(log))

    har = {"log": {"version": "1.2",
                   "creator": {"name": "qd-har build", "version": "1.1"},
                   "browser": {"name": "spec", "version": ""},
                   "pages": [],
                   "entries": entries}}
    json.dump(har, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[OK] 生成 %s（%d 步%s）" % (
        args.out, len(entries), "，含日志步" if log else "，无日志步 —— QD 里日志会是空的"))

    if args.tpl_out:
        tpl = [to_tpl(e) for e in entries]
        json.dump(tpl, open(args.tpl_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("[OK] 另存 tpl 格式 %s" % args.tpl_out)

    vars_ = declared_vars(entries)
    print("[i] 用户需填的变量：%s" % (", ".join(vars_) or "（无，模板不含 {{}}）"))
    if log:
        ext = extracted_names(entries) - {"__log__"}
        log_vars = []
        for name in jinja_names(log["text"]):
            if name not in log_vars:
                log_vars.append(name)
        missing = [v for v in log_vars if v not in ext and v not in vars_]
        print("[i] 日志里用到的变量：%s" % (", ".join(log_vars) or "无"))
        if missing:
            print("[!] 这些变量既没被提取也不是用户输入，日志里会是空：%s" % ", ".join(missing))
        elif log_vars:
            print("[i] 变量来源都对得上（提取或用户填入）")

    if args.check:
        errs = check(har)
        if errs:
            print("[!] 自检问题：")
            for e in errs:
                print("    - " + e)
        else:
            print("[OK] 自检通过：断言在顶层、checked 齐全")


if __name__ == "__main__":
    main()

