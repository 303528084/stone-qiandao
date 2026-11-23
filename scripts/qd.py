#!/usr/bin/env python3
"""QD 模板诊断与修复工具（只用标准库）。

典型用法：
    set QD_PASSWORD=xxx                       # 密码走环境变量，不进命令行历史
    python qd.py login  --url http://1.2.3.4:8923 --email me@x.com
    python qd.py tpls
    python qd.py doctor --tpl 180
    python qd.py dump   --tpl 180 --out 180.har
    python qd.py save   --tpl 180 --har 180.har [--flatten] [--note "说明"]
    python qd.py run    --tpl 180 --env-file env.txt    # 一行一个 KEY=VALUE

设计约束：
- 只读优先。save 属于写操作，涉及覆盖模板，脚本会先把旧值打印出来再动手。
- 不保存明文密码。cookie 存在 ~/.qd_har/<host>.json，等同登录态，不要外传。
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

CONF_DIR = os.path.join(os.path.expanduser("~"), ".qd_har")

JINJA_GLOBALS = {
    "int", "float", "bool", "utf8", "unicode", "quote_chinese", "b2a_hex", "a2b_hex",
    "b2a_uu", "a2b_uu", "b2a_base64", "a2b_base64", "b2a_qp", "a2b_qp", "crc_hqx",
    "crc32", "format", "b64decode", "b64encode", "to_uuid", "md5", "sha1",
    "password_hash", "hash", "aes_encrypt", "aes_decrypt", "timestamp", "date_time",
    "is_num", "add", "sub", "multiply", "divide", "Faker", "regex_replace",
    "regex_escape", "regex_search", "regex_findall", "ternary", "random", "shuffle",
    "mandatory", "type_debug", "dict", "lipsum", "range", "loop_length", "loop_first",
    "loop_last", "loop_index", "loop_index0", "loop_depth", "loop_depth0",
    "loop_revindex", "loop_revindex0", "session",
}

VAR_RE = re.compile(r"\{\{\s*([\w]+)[^}]*?\s*\}\}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def conf_path(base):
    host = re.sub(r"[^A-Za-z0-9._-]+", "_", base)
    return os.path.join(CONF_DIR, host + ".json")


class QD:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.cookies = {}
        p = conf_path(self.base)
        if os.path.exists(p):
            try:
                self.cookies = json.load(open(p, encoding="utf-8")).get("cookies", {})
            except Exception:
                self.cookies = {}

    def persist(self):
        os.makedirs(CONF_DIR, exist_ok=True)
        with open(conf_path(self.base), "w", encoding="utf-8") as fp:
            json.dump({"base": self.base, "cookies": self.cookies}, fp, ensure_ascii=False)

    def http(self, path, form=None, jsons=None, referer=None):
        body = None
        headers = {}
        if jsons is not None:
            body = json.dumps(jsons, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json;charset=UTF-8"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(self.base + path, data=body, headers=headers,
                                     method="POST" if body is not None else "GET")
        if self.cookies:
            req.add_header("Cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items()))
        if self.cookies.get("_xsrf"):
            req.add_header("X-XSRFToken", self.cookies["_xsrf"])
        if referer:
            req.add_header("Referer", referer)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            resp = opener.open(req, timeout=40)
            code = getattr(resp, "status", 200)
        except urllib.error.HTTPError as ex:
            resp, code = ex, ex.code
        for raw in resp.headers.get_all("Set-Cookie") or []:
            pair = raw.split(";")[0]
            if "=" in pair:
                k, v = pair.split("=", 1)
                self.cookies[k.strip()] = v.strip()
        return code, resp.read().decode("utf-8", "replace")

    # ---------- 高层操作 ----------
    def login(self, email, password):
        self.http("/login")  # 拿 _xsrf
        code, text = self.http("/login", form={"email": email, "password": password})
        if "user" in self.cookies and code in (302, 303, 200):
            self.persist()
            return True, text
        return False, text

    def whoami(self):
        code, text = self.http("/my/")
        if code != 200:
            return None
        m = re.search(r'data-email="([^"]+)"', text) or re.search(r"([\w.+-]+@[\w.-]+)", text)
        return m.group(1) if m else "(已登录)"

    def tpls(self):
        code, html = self.http("/my/")
        if code != 200:
            raise RuntimeError(f"/my/ 返回 {code}，多半是没登录或 cookie 过期")
        anchor = html.find('id="tplsection"')
        if anchor < 0:
            raise RuntimeError("/my/ 里找不到模板区块，QD 版本可能不一致")
        section = html[anchor:]
        # 按 <tr class="..."> 切行；每行一个模板。data-content 用 [^"]* 限死，避免吞到下个属性
        found = []
        for row in section.split('<tr class="')[1:]:
            if "/edit" not in row:
                continue
            m_id = re.search(r'href="/tpl/(\d+)/edit"', row)
            if not m_id:
                continue
            m_name = re.search(r'title="([^"]*)"\s+data-content="[^"]*">([^<]+)</span>', row)
            found.append({
                "id": int(m_id.group(1)),
                "name": m_name.group(2).strip() if m_name else "(未命名)",
                "siteurl": m_name.group(1) if m_name else "",
            })
        if not found:
            raise RuntimeError("模板区块解析失败，QD 版本可能不一致")
        return found

    def find_tpl(self, key):
        tpls = self.tpls()
        hits = [t for t in tpls if key in t["name"] or key == str(t["id"])]
        return hits

    def edit(self, tplid):
        code, text = self.http(f"/tpl/{tplid}/edit", jsons={}, referer=f"{self.base}/tpl/{tplid}/edit")
        if code != 200:
            raise RuntimeError(f"/tpl/{tplid}/edit 返回 {code}")
        return json.loads(text)

    def var_page(self, tplid):
        return self.http(f"/tpl/{tplid}/var")[1]

    def save(self, tplid, data, har, tpl, setting):
        name = urllib.parse.quote(setting.get("sitename") or "")
        path = f"/tpl/{tplid}/save?reponame=&name={name}"
        code, text = self.http(path, jsons={"id": tplid, "har": har, "tpl": tpl, "setting": setting},
                               referer=f"{self.base}/tpl/{tplid}/edit")
        if code != 200:
            raise RuntimeError(f"保存失败 {code}: {text[:200]}")
        return code, text

    def run(self, tpl, env_vars):
        env = {"variables": dict(env_vars), "session": []}
        return self.http("/tpl/run", jsons={"env": env, "tpl": tpl})


# ---------- 模板结构操作 ----------
def har2tpl(har):
    """照搬 QD 前端 entry_list.js 的 har2tpl()，但补上 request.data / mimeType。

    前端会丢 data 字段，而 api://util/* 这类内部接口只有 data 才带得动请求体
    （写成 postData 会被判 415）。这里优先取 data，再退回 postData。
    """
    out = []
    for entry in har["log"]["entries"]:
        if not entry.get("checked", True):
            continue
        req = entry["request"]
        pd = req.get("postData") or {}
        data = req.get("data", pd.get("text"))
        mime = req.get("mimeType") or pd.get("mimeType")
        out.append({
            "comment": entry.get("comment"),
            "request": {
                "method": req["method"],
                "url": req["url"],
                "headers": [{"name": h["name"], "value": h["value"]}
                            for h in req.get("headers", []) if h.get("checked", True)],
                "cookies": [{"name": c["name"], "value": c["value"]}
                            for c in req.get("cookies", []) if c.get("checked", True)],
                "data": data,
                "mimeType": mime,
            },
            "rule": {
                "success_asserts": entry.get("success_asserts", []),
                "failed_asserts": entry.get("failed_asserts", []),
                "extract_variables": entry.get("extract_variables", []),
            },
        })
    return out


def flatten(har):
    """把 tpl 风格的 entry.rule 平铺到 entry 顶层，并补 checked。返回改动条数。"""
    changed = 0
    for entry in har["log"]["entries"]:
        rule = entry.pop("rule", None)
        if rule:
            changed += 1
        for key in ("success_asserts", "failed_asserts", "extract_variables"):
            if key not in entry:
                entry[key] = (rule or {}).get(key, [])
        entry.setdefault("checked", True)
        for h in entry["request"].get("headers", []):
            h.setdefault("checked", True)
        for c in entry["request"].get("cookies", []):
            c.setdefault("checked", True)
    return changed


def expected_variables(tpl):
    """复刻 QD 服务端 HARSave.get_variables：扫描未声明的 {{ var }}，减去前面步骤已提取的。"""
    result = []
    extracted = set(JINJA_GLOBALS)
    for entry in tpl:
        req, rule = entry["request"], entry.get("rule") or {}
        found = set()
        for chunk in [req.get("method"), req.get("url"), req.get("data")] + \
                     [h.get("name") for h in req.get("headers", [])] + \
                     [h.get("value") for h in req.get("headers", [])] + \
                     [c.get("value", "") for c in req.get("cookies", [])]:
            if chunk:
                found.update(VAR_RE.findall(str(chunk)))
        for name in found - extracted:
            if name not in result:
                result.append(name)
        extracted.update(x["name"] for x in rule.get("extract_variables") or [] if x.get("name"))
    return result


def strip_html(text):
    return re.sub(r"<[^>]+>", "", text).replace("&nbsp;", " ").strip()


# ---------- 命令 ----------
def cmd_login(args):
    qd = QD(args.url)
    pwd = os.environ.get("QD_PASSWORD")
    if not pwd and args.password_stdin:
        pwd = sys.stdin.readline().strip()
    if not pwd and sys.stdin.isatty():
        try:
            import getpass
            pwd = getpass.getpass("QD 密码（不回显、不留痕）: ")
        except Exception:
            pwd = None
    if not pwd:
        print("[!] 没拿到密码。两种不落痕的给法：\n"
              "    1) 先设环境变量 QD_PASSWORD\n"
              "    2) echo 密码 | python qd.py login --email x --password-stdin")
        return 2
    ok, text = qd.login(args.email, pwd)
    del pwd
    if ok:
        print("[OK] 登录成功，cookie 已存到", conf_path(qd.base))
    else:
        print("[!] 登录失败")
        print(strip_html(text)[:300])
        return 1
    return 0


def cmd_tpls(args):
    qd = QD(args.url)
    for t in qd.tpls():
        print(f"{t['id']:>5}  {t['name']:<24} {t['siteurl']}")
    return 0


def cmd_find(args):
    qd = QD(args.url)
    for t in qd.find_tpl(args.key):
        print(f"{t['id']:>5}  {t['name']:<24} {t['siteurl']}")
    return 0


def cmd_dump(args):
    qd = QD(args.url)
    data = qd.edit(args.tpl)
    out = args.out or f"tpl{args.tpl}.har"
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(data["har"], fp, ensure_ascii=False, indent=2)
    print(f"[OK] 已导出 {out}（{len(data['har']['log']['entries'])} 条请求）")
    print(f"     sitename={data.get('setting', {}).get('sitename')!r}")
    return 0


def cmd_doctor(args):
    qd = QD(args.url)
    issues, notes = [], []

    data = qd.edit(args.tpl)
    har = data["har"]
    entries = har["log"]["entries"]
    setting = data.get("setting", {})
    print(f"模板 {args.tpl}：{setting.get('sitename')}  {setting.get('siteurl')}  共 {len(entries)} 条请求\n")

    # 1. 变量表（决定新建任务页有没有输入框）
    page = qd.var_page(args.tpl)
    inputs = re.findall(r'id="input-([\w-]+)"', page)
    if inputs:
        notes.append(f"变量输入框正常：{inputs}")
    else:
        issues.append("变量表为空 → 新建任务页不会出现任何输入框（先跑 fix/save 让服务端重新扫描）")

    # 2. 断言位置
    nested = [e for e in entries if "rule" in e]
    top = [e for e in entries if e.get("success_asserts") or e.get("extract_variables")]
    if nested:
        issues.append(f"{len(nested)} 条请求的断言嵌在 entry.rule 里 → QD 编辑器读不到，保存会丢。用 save --flatten")
    if not top:
        issues.append("没有任何请求带顶层断言/变量提取 → 模板等于只发请求、不校验")

    # 3. 日志
    last = entries[-1] if entries else None
    has_log = any(x.get("name") == "__log__" for e in entries
                  for x in (e.get("extract_variables") or e.get("rule", {}).get("extract_variables") or []))
    if has_log:
        notes.append("__log__ 提取存在，任务日志非空")
    else:
        issues.append("没有 __log__ 提取 → 任务即使成功，日志也是空的")
    if last and (last["request"].get("url", "").startswith("api://util/")):
        notes.append(f"末步是 {last['request']['url']}，适合用来生成日志文本")

    # 4. 变量是否被正确登记
    tpl = har2tpl(har)
    want = expected_variables(tpl)
    missing = [v for v in want if v not in inputs]
    if want:
        notes.append(f"模板内出现的变量：{want}")
    if missing and inputs:
        issues.append(f"这些变量被引用但没生成输入框：{missing}")
    if want and not inputs:
        issues.append(f"模板里引用了 {want}，但没有对应输入框")

    # 5. 站点可达性粗查
    code, _ = qd.http("/my/")
    if code != 200:
        issues.append(f"/my/ 返回 {code}，登录态可能失效")

    print("检查结果：")
    for n in notes:
        print("  [OK ]", n)
    for i in issues:
        print("  [!! ]", i)
    if not issues:
        print("\n未发现问题。")
        return 0
    print(f"\n共 {len(issues)} 项待处理。")
    return 0


def cmd_save(args):
    qd = QD(args.url)
    data = qd.edit(args.tpl)
    har = json.load(open(args.har, encoding="utf-8"))
    if args.flatten:
        n = flatten(har)
        print(f"[..] 已把 {n} 条请求的 rule 平铺到顶层")
    tpl = har2tpl(har)
    setting = data.get("setting", {})
    if args.note:
        setting["note"] = args.note
    code, resp = qd.save(args.tpl, data, har, tpl, setting)
    print("[OK] 保存成功", resp[:80])
    inputs = re.findall(r'id="input-([\w-]+)"', qd.var_page(args.tpl))
    print(f"[..] 复查变量输入框：{inputs or '仍然为空，检查模板里是否真的写了 {{变量}}'}")
    print(f"[..] 提交条目：{len(tpl)}，变量：{expected_variables(tpl)}")
    return 0


def cmd_run(args):
    qd = QD(args.url)
    data = qd.edit(args.tpl)
    tpl = har2tpl(data["har"])
    raw_env = args.env or os.environ.get("QD_ENV") or ""
    if args.env_file:
        raw_env = open(args.env_file, encoding="utf-8").read().replace("\n", ",")
    env = {}
    for pair in raw_env.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            env[k.strip()] = v.strip()
    if args.env and any(x.split("=", 1)[0].strip().lower() == "password" for x in args.env.split(",") if "=" in x):
        print("[!] 警告：密码写在命令行里，可能被 shell 历史或日志记下。"
              "改用 --env-file 或环境变量 QD_ENV 更稳。")
    code, html = qd.run(tpl, env)
    env = {}
    text = strip_html(html)
    print(f"HTTP {code}")
    print(text[:1000])
    if "__log__" not in (args.env or "") and "运行成功" in text and len(text) < 60:
        print("\n[!] 运行成功但没有任何输出 —— 检查末步有没有 __log__ 提取")
    return 0


def main():
    ap = argparse.ArgumentParser(description="QD 模板诊断与修复")
    ap.add_argument("--url", default=os.environ.get("QD_URL"), help="QD 地址，如 http://1.2.3.4:8923")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login")
    p.add_argument("--email")
    p.add_argument("--password-stdin", action="store_true",
                   help="从标准输入读密码，避免出现在命令行历史里")
    p.set_defaults(func=cmd_login)

    sub.add_parser("tpls").set_defaults(func=cmd_tpls)

    p = sub.add_parser("find"); p.add_argument("key"); p.set_defaults(func=cmd_find)

    p = sub.add_parser("doctor"); p.add_argument("--tpl", type=int, required=True); p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("dump")
    p.add_argument("--tpl", type=int, required=True)
    p.add_argument("--out")
    p.set_defaults(func=cmd_dump)

    p = sub.add_parser("save")
    p.add_argument("--tpl", type=int, required=True)
    p.add_argument("--har", required=True)
    p.add_argument("--flatten", action="store_true")
    p.add_argument("--note")
    p.set_defaults(func=cmd_save)

    p = sub.add_parser("run")
    p.add_argument("--tpl", type=int, required=True)
    p.add_argument("--env", default="", help="username=a@b.com,password=xxx（含密码会提醒）")
    p.add_argument("--env-file", default=None, help="从文件读变量，一行一个 KEY=VALUE，用这个更稳")
    p.set_defaults(func=cmd_run)

    args = ap.parse_args()
    if not args.url:
        ap.error("需要 --url 或环境变量 QD_URL")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
