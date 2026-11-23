---
name: checkin-har-builder
description: 签到HAR生成器。你把一个要签到的网站链接丢给我，我亲手打开浏览器陪你登录一次，然后抓包、认出登录和签到接口、写出模板、导进 QD、试跑，最后给你一个每天自动签到的东西。用户说「这个网站能自动签到吗」「帮我做个签到脚本」「每天登录领积分怎么自动弄」「把这个站做成 HAR」时用；也说「QD 里模板跑不起来」「新建任务没有账号密码框」「任务日志是空的」时用。不用于单纯抓包取数据。
---

# 签到HAR生成器

一句话：**给个链接，换你一个不用再每天手动点的签到。**

你要做的只有一件事：在弹出的浏览器窗口里登录一次。剩下的——判断这站能不能做、抓包、认出接口、写模板、导入 QD、跑通、写日志——都在这里自动完成。

一条龙：体检 → 真实浏览器抓包 → 脱敏 → 逆向接口 → 生成模板 → 导入 QD → 试跑。

**唯一会让整条链路断掉的是「抓包」**：必须真浏览器，脚本重放打不过 EdgeOne / Cloudflare。抓不起来时走 §2 的退路，其余步骤照旧。

## 0. 先定边界

开工前问自己三件事，缺一件就先问用户：

1. 目标站点链接（登录页或签到页，给签到页更好）
2. 站点要账号还是 cookie
3. QD 实例地址（要直接导入才需要）

## 1. 体检（30 秒，别跳）

```bash
python scripts/sitecheck.py --url "https://目标站"
```

- **不可做**（403/503 + 挑战特征）→ 直接告诉用户这个站做不了，原因见 `references/pitfalls.md` §5，别浪费一小时调模板。
- **可做 / 待确认** → 继续。

## 1.2 注册可行性预检（实测最容易翻车的一关）

技术能抓包，也架不住用户**注册不上**。实测连续三站（爱快、烧饼、未来论）都是卡在注册：要邀请码、跳第三方云中心、注册页直接关闭。**开抓包窗口前先跑一次**：

```bash
python scripts/probe_register.py https://站点1 https://站点2
```

判读：

| 结果 | 处置 |
|---|---|
| 可注册（有 passwd/email 表单、无拦截词） | 开窗 |
| 可注册但需短信验证 | 先问用户手机能不能收码 |
| 不可注册（邀请码/关闭/跳 App） | 直接换站，别开窗 |
| 找不到注册表单 | 换站 |

一次可以连着测 5~6 个域，**挑出「注册页真开着」的那个再开窗**。Discuz 站注册页统一是 `/member.php?mod=register`，脚本会自己试。

## 1.5 业务门槛预检（省钱省时间，别跳）

能抓包 ≠ 能签到。有些站的签到/领取接口有**业务前置条件**，脚本技术上通、业务上被拒。抓完包、认出签到接口后，**立刻用抓包里的登录态裸打一次签到接口**（拿 HAR 里的 cookie，用 curl_cffi 发一次），读返回的 `message` / `code`：

| 返回 | 含义 | 处置 |
|---|---|---|
| `code: NEED_TOPUP` / 文案含「充值」「消费」 | 要充值记录才给签 | 先问用户充没充，没充就别做模板 |
| 文案含「等级」「积分不足」「未实名」「绑定手机」 | 门槛 | 同上 |
| `success: true` 或「已签到」 | 通 | 继续 |
| 文案含「登录」/ 401 | cookie 已失效 | 重抓 |

踩过的实例：mox 站签到接口对无充值记录的账号直接回 `签到需先有充值记录`，模板做出来每天都是这句失败日志。**这一步 30 秒，能省掉一整轮白做。**

同时看登录接口的前置：**点选验证码（一张图依次点 N 个点）QD 解不了**，见 `references/pitfalls.md` §9。遇到点选验证码 + 登录才有签到的站，只能走 cookie 模式，并检查 cookie 有效期够不够长。

## 2. 抓包

半自动模式，Agent 起进程，用户操作：

```bash
# 先看看这台机器装了什么 Chromium 系浏览器
python scripts/capture.py --detect

# 起后台录制（独立 profile，不影响用户日常浏览器）
python scripts/capture.py --url "https://目标站/login" --out site.har \
    --stop-file stop.flag --duration 300 --port 9222
```

浏览器是自动发现的，顺序 Brave → Chrome → Edge → Vivaldi → Opera → Chromium（Windows 还会查注册表，macOS 查 /Applications，Linux 查常见路径与 snap/flatpak）。要指定就加 `--browser <路径>` 或设环境变量 `QD_BROWSER`，**别在代码里写死某一个**。

然后**明确告诉用户**：窗口已弹出，请在里边登录、点到签到成功，完成后回一句「好了」，你建 stop-file 收工。

```bash
# 用户说好了之后
type nul > stop.flag          # Windows
touch stop.flag               # macOS/Linux
```

**收工即收窗**：脚本收到 stop 会自己关窗（CDP `Browser.close` + 杀进程兜底），`--duration` 到期或中途抛异常也有 `atexit` 兜底。中途改方向、脚本被强杀导致窗口残留时，一律补一条：

```bash
python scripts/capture.py --close              # 按 9222 端口关掉残留窗口
python scripts/capture.py --close --port 9333  # 换过端口就带上--port
```

**这个窗口不留给用户手动关**。做完一个站、要转下一个任务前，先确认端口不再监听。

用户是先给 HTML 的 HAR（不是自己抓的）时，跳过抓包直接进 §3。

**抓不起来的三条退路**，按顺序试：
1. 没有图形界面 → 让用户在自己电脑上手动抓，见 §5。
2. 端口被占/策略禁用 → `--port 9333`，再不行 `--browser` 指路径，再不行 `--attach` 挂用户已开的调试端口。
3. 浏览器能开但录不到 → 大概率录得太短，用户操作完才停；不要用 `--duration 5` 这种。

## 3. 洗数据

```bash
python scripts/sanitize.py site.har            # 先抹密码/token/cookie 值
python scripts/summarize.py site.har --out site.txt --only-api
```

`summary` 是本技能最重要的一步：它把 HAR 压成「逐条请求 + 认证链路 + 登录/签到候选」。**读它，不要读原始 HAR**（几万行，读不完）。

要看细节再定向取：

```bash
python scripts/summarize.py site.har --only-api --limit-resp 1200 | grep -A3 "api/sign"
```

## 4. 逆向成 spec.json

从 summary 里推四件事，写成 spec（格式见 `scripts/build_tpl.py` 顶部注释）：

| 要推的 | 怎么找 |
|---|---|
| 登录接口 | summary 的「登录候选」+ 状态 200/201 + 响应里出现 token |
| 签到接口 | 「签到候选」+ 紧跟在登录之后 + 返回 `ok/streak/coins` 之类 |
| 认证载体 | 后续请求带 `Authorization: Bearer ...` 还是靠 Cookie |
| 判断字段 | 签到响应里能看出「已签/成功」的布尔或文案 |

写 spec 的四条要求：
- 把账号密码换成 `{{username}}` / `{{password}}`，**spec 里不许留真实凭据**
- 第一步登录必须 `extract` 出 token，后面步骤才引用得到
- 每步至少一条 `asserts`（优先 `status`，内容里的关键字符串次之）
- 必有 `log` 段，正文写一句人话，否则 QD 日志空白

## 5. 生成模板

```bash
python scripts/build_tpl.py spec.json --out 我的模板/某站签到.har --tpl-out 我的模板/某站签到.json --check
```

`--check` 不过就是结构错（断言在 rule 里、checked 缺失），改 spec 重来。
脚本会顺手报「日志里哪些变量没有来源」，按提示补 extract。

## 5.5 撞上 WAF 图形验证码怎么办

有些站（典型：网宿 CWAAP，响应头 `Wzws-Ray`，正文含 `CWAP-waf`）会把请求 302 到 `/waf_text_verify.html`，那页就是一张**普通图形验证码**（`<img src="/waf_text_captcha">`）。QD 侧能解：dddd OCR + 提交答案，四步就过。

```jsonc
// ① GET  <waf_text_captcha>            取图，extract cap = 整段 content（base64）
// ② POST api://util/dddd/ocr           识别
// ③ GET  <waf_text_verify.html?captcha={{code}}>  302 到 "/" 即放行
// ④ 再发业务请求（签到）
```

spec 里这么写（`build_tpl.py` 已支持 `cookies` 数组与 `form_data`）：

```jsonc
{"method": "GET", "url": ".../waf_text_captcha", "cookies": [...],
 "extract": [{"name": "cap", "re": "(?s)(.+)", "from": "content"}]},
{"method": "POST", "url": "api://util/dddd/ocr",
 "headers": {"Content-Type": "application/json"},
 "form_data": "{\"img\":\"{{ cap }}\",\"imgurl\":\"\",\"old\":\"False\",\"extra_onnx_name\":\"\"}",
 "form_mime": "application/json",
 "asserts": [{"re": "OK", "from": "content"}],
 "extract": [{"name": "code", "re": "\"Result\": \"(.*?)\"", "from": "content"}]},
{"method": "GET", "url": ".../waf_text_verify.html?captcha={{code}}",
 "asserts": [{"re": "302", "from": "status"}]}
```

四条硬规矩，踩任意一条都过不了：

1. **cookie 必须走 `request.cookies` 数组**，不能写 `Cookie` 头。显式头会顶掉服务端刚下发的 WAF cookie，于是无限挑战。
2. **用户只肯填一条串时的做法**（推荐，实测 52pojie 全流程通过）：模板里给一个 `cookie` 变量，只在罐里放**登录真正需要的那条**，用正则从整串里抠值：

   ```jsonc
   "cookies": [{"name": "htVC_2132_auth",
                "value": "{{ regex_replace(cookie, '.*?htVC_2132_auth=([^;]+).*', '\\\\1') }}",
                "domain": "www.52pojie.cn", "path": "/"}]
   ```

   - 用 `regex_replace` 而不是 `regex_search`：后者返回列表 `['...']`，`| first`、`[0]` 在 QD 里都会 500。
   - Jinja 字符串里要写 **两个反斜杠** 才等于一个 `\1`（`'\\1'`）。
   - 其余 cookie（WAF 的 `wzws_*`）由 cookie 罐自动收，不用用户填。
   - 变量写在 cookies 数组里，QD 仍会识别并生成输入框（实测 `/tpl/<id>/var` 出现 `input-cookie`）。
2. **调 `api://util/*` 用 `request.data` + `mimeType`**，写 `postData` 会回 `HTTP 415`；`content` 里的中文要转 `\uXXXX`，否则日志渲染不出来。
3. **验证码这一步不要带 Referer**。实测带上 Referer 提交必失败（回 200 而不是 302）。
4. **OCR 会返回小写字母、长度不一定对**，别在 OCR 步写死校验。
5. **单次识别率很低（52pojie 实测 `old:True` 约 1/3，`old:False` 只有 1/6），必须一次跑里连试多轮**：把「取图 → OCR → 提交」整块重复 3 遍，前两步和提交步的断言放宽成永远可过（`200` 或 `200|302`），**由最后的业务步判定**，并在业务步加 `fail: [{"re":"302","from":"status"}]`（没通过 WAF 时业务请求会被 302 回挑战页）。

   实测这版 6/6 全过；只写一轮时 6 次跑 2~3 次失败，定时任务就会在日志里报 `Failed at 3/6 request, Fail assert: {"re": "200"} from failed_asserts, Request URL: .../waf_text_verify.html?captcha={{code}}`——看到这句就是「验证码认错了」，不是 cookie 掉了。
6. **日志只写业务结果，别写 WAF 轮次状态**。踩过两次：先写成 `验证码{{code1}}/{{code2}}/{{code3}}`（三个码并排，看着像一次识别出三个），改成 `WAF第1轮{{v1}}…` 后又出现「三轮全 200 却签到成功」——因为 WAF 放行过一次后，后续轮的取图拿到的根本不是挑战，返回码不可信。**正确写法**：多轮步骤不加 `extract`，日志只写业务步结果（如 `申请{{s4}}｜领取{{s5}}`）。要排障就看 QD 的失败步号（`Failed at 3/12 request` 一眼能定位到第几轮）。

## 5.6 WAF 会从「图形验证码」升级成「JS 挑战」——QD 里没救，改真浏览器

同一站两种挑战模式会**随时间/风控自动切换**，昨天能过、今天可能就过不去了。判据（裸打业务接口看正文即可）：

| 正文特征 | 模式 | QD 能不能做 |
|---|---|---|
| 302 到 `/waf_text_verify.html`、`/waf_text_captcha` 回 JPEG | 图形验证码 | 能，走 §5.5 多轮 OCR |
| 200 但正文是 `Please enable JavaScript and refresh the page.` + `/wzws-waf-cgi/json2.js` + `wzwsquestion`/`wzwsfactor`/`WZWS_CONFIRM_PREFIX_LABEL` | **JS 挑战** | **不能**，模板引擎没有算术循环，也不带浏览器指纹 |

52pojie 实测：昨天是图形验证码（3 轮 OCR 6/6 过），今天同一账号同一 cookie 直接回 JS 挑战，模板跑到业务步就 `Fail assert: {"re": "wzws", "from": "content"}`。

**处置顺序**：

1. 先告诉用户这一站今天变了模式，QD 模板过不去，别去调 OCR 轮数（调了也没用）。
2. 走真浏览器兜底：`scripts/browser_run.py`（起独立 profile 的浏览器 → 注入 cookie → 让浏览器自己解 JS 挑战 → 逐页 navigate 读正文 → 关窗）。cookie 用环境变量 `QD_COOKIE` 传，别进命令行。
3. 兜底能跑通就交付「Windows 计划任务 + 脚本」而不是 QD 定时，并在交付说明里写清：cookie 失效要重取。
4. **看站规**：有的站明文禁止非人工签到（52pojie 任务页就写着「禁止使用非人工签到…严重重复签到会对账号做禁言处理」）。遇到这种站点，把风险原样告诉用户，由用户决定继续还是放弃，别替用户默认继续。

## 5.7 Discuz 论坛（cookie 站，实测鸿鹄 bbs.hh010.com 跑通）

很多论坛是 Discuz，签到插件 `dsu_paulsign`，认证只靠 cookie，**没有可以抓的登录 POST**（登录页被 `--only-api` 过滤掉很正常，不要因为「抓包里没有登录请求」就以为抓失败了）。

1. 签到链路两步：`GET /forum.php` 取 `name="formhash" value="([0-9a-f]+)"`；`POST /plugin.php?id=dsu_paulsign:sign&operation=qiandao&infloat=1&sign_as=1&inajax=1`，body `formhash={{formhash}}&qdxq=kx&qdmode=2&todaysay=&fastreply=0`，Referer 填 `forum.php`。
2. 成功文案「恭喜你签到成功!获得随机奖励 …」，重复签到文案「您今日已经签到，请明天再来！」——断言写 `签到成功|已经签到`，**两条都算过**。
3. cookie 前缀每个站不同（鸿鹄是 `DX27_d09b`，不是常见的 `_2132`）。`document.cookie` 里看不到 auth（HttpOnly），必须用 CDP `Network.getAllCookies` 取。
4. **必须在登录页勾「记住我」**，否则 `_auth` 是会话级 cookie，浏览器一关就没了，模板第二天就报「您需要先登录才能继续本操作」。
5. Discuz 登录页 formhash 过期会报「您当前的访问请求当中含有非法字符，已经被系统拒绝」，处置是重开一个干净的登录页（CDP `PUT /json/new?url=...login`）再提交，别反复在原页重试。

## 5.8 AI 额度类 / API 面板站（cookie、token 两种，实测 2026-11-20 三站）

这类站（New API 面板、各家 AI 中转站）**没有独立签到页**，签到在控制台/个人页里，且门槛往往不在签到接口本身，而在「怎么拿到一个能用的凭据」。先判形态，再决定是 cookie 还是 token：

| 形态 | 判据 | 做法 |
|---|---|---|
| **New API 面板** | `<title>New API</title>`、首页是个很短的 SPA 壳、`/api/status` 公开可读 | **先看 `/api/status` 的 `password_login_enabled` / `turnstile_check`**：都为真/假就用账号密码全自动（login → 拿 `uid` → 后续步骤 QD 会自动带 Set-Cookie 的 session）；否则退回 cookie 模式 `{{cookie}}` + **`New-Api-User: {{uid}}` 头**（缺这个一律 401）。签到 `POST /api/user/checkin`，断言 `"success":true|今日已签到`；`quota` 单位 500000=¥1 |
| **自研登录 + 图形验证码** | 登录前必调 `/api/user/captcha/action` 之类返回 base64 图片、还要提交 x/y 坐标 | 脚本不可能过；**开窗让用户登一次，从 localStorage 取 token 建 token 模式**（欧亿 AI 实测：`userStore` → `auth.token`） |
| **只有微信/手机验证码** | 登录页没有密码输入框 | 同上，必须人工登一次 |

三条经验：

1. **别用「域名打不开」判死**。同一站的主域和 api 子域可能是两个网络命运（哈基米 `gemai.cc` 直连 200，`api.gemai.cc` 直连必被 reset，走代理才 200）。分别测，能通的配 `_binux_proxy` 即可。
2. **token / cookie 的位置要打出来看，不要猜**。`localStorage` 可能只有一个 `userStore` 键，token 埋在 `auth.token` 里；扁平键 `localStorage.token` 不存在不等于没登录。
3. **AI 站的签到常常被行为验证码挡住**（LinkAI 实测：`POST /api/captcha/get` → aj-captcha，`sign/in` 一律 `870 签到失败`）。判死后删模板，别反复改断言。

日志表达式（`api://util/unicode`）在 AI 站里特别容易踩坑，见 `references/pitfalls.md` 第 26 节「日志表达式三坑」——中文引号会 500、中文必须 `urlencode`、`round(2)` 对 Decimal 报 TypeError、`¥` 会被双重解码成 `Â¥`。取 cookie 用 `Storage.getCookies`，别用 `Network.getAllCookies`。

## 6. 导入 QD 并验证

```bash
# 密码走环境变量，不进命令行历史（Windows: set / PowerShell: $env:）
export QD_PASSWORD='...'
python scripts/qd.py --url http://<host>:<port> login --email <账号>
python scripts/qd.py tpls                      # 找 id，别猜
python scripts/qd.py save --tpl <id> --har 我的模板/某站签到.har --flatten --note "说明"
python scripts/qd.py doctor --tpl <id>
python scripts/qd.py run --tpl <id> --env-file env.txt   # 一行一个 KEY=VALUE，别用 --env 直塞密码
```

`run --env password=...` 会打印警告：密码写进命令行可能被日志记录。优先 `--env-file` 或环境变量 `QD_ENV`。
用户给密码时，**先设环境变量再调命令**；Shell 里不要 echo 密码，也不要写进任何文件。

新建模板用 QD 页面（`/har/edit`）更省事：让用户上传 HAR、填站点名与说明、保存，然后你用 `tpls` 找 id 接 `doctor`。

也可以纯脚本建：`POST /har/save?reponame=&name=<模板名>`，body `{"id":0,"har":<har>,"tpl":har2tpl(har),"setting":{"sitename","siteurl","note"}}`，返回 `{"id":n}`。

建定时任务（比 XML 手点快，实测可用）：`POST /task/new`，表单字段 `_binux_tplid`、`_binux_note`、`_binux_proxy`、`_binux_retry_count`、`_binux_retry_interval`、`_binux_tested`、`group`、`New_group`，以及模板变量（如 `cookie`、`domain`），成功后 302。立即跑一次用 `POST /task/<id>/run`（GET 会 405），日志在 `/task/<id>/log`。改时间走 `/task/<id>/settime`（字段 `cron_sec`、`cron_val`、`ontime_flg`、`randtimezone*`），不确定 cron 格式就别写，交给用户在页面里点。

成功标准是三条同时成立：输入框在、`run` 有输出、**日志里有中文句子和真实数字**。

## 6.5 域名变量：默认不做，确认会漂才做

**先用一句话问用户或自己判断**：这站是稳定站（论坛、公司站、自建站）还是会换域名的资源站/镜像站？

- **稳定站**（绝大多数）：**把域名固定写进模板**，任务页只留真正需要用户填的东西（账号、cookie）。多一个 `domain` 输入框只会让用户问「这是什么，要不要填」。
- **会漂的站**（资源站、成人站、镜像站，用户明说过换过域名）：域名才做成变量 `{{domain}}`，换域名只改这一格，不重建模板、不断历史日志。

判断线索：前端 JS 里有没有 `hostname.includes("xxx.live")` 这类备用域分支、有没有镜像站列表、用户有没有抱怨「前几天还能用」。

做了变量之后要交代清楚：cookie 会绑域名，换域名后旧 cookie 一律失效必须重取；换域名先用 `sitecheck.py` 复检，别默认接口路径没变。

**改已有模板时用 `/tpl/<id>/save`（就地覆盖），不是 `/har/save`（总新建）**。实测 `/tpl/183/save?reponame=&name=...` 返回 `{"id":"183"}`，模板原名原地更新，指向它的定时任务不受影响。

## 8. 交付

给用户四样：能不能做 / 模板文件路径 / 该填什么、什么时候填 / 怎么自己验（刷新页面看输入框、跑一次看日志）。
建议的 Cron：签到类站点每天 `10 0 * * *` 起，避开整点高峰。

## 硬规矩

- **开窗必收窗**。`capture.py` 起了浏览器就必须负责关掉：正常收工自动关（CDP `Browser.close` + 进程兜底），`--duration` 到期和异常退出有 `atexit` 兜底；只有 `--keep-open`、`--attach`（挂用户已开的实例）才不关。中途换方案、脚本被强杀、链路断在别的环节时，**收尾第一条动作是** `capture.py --close`（端口换过就带 `--port`），确认端口不再监听再往下做。**绝不把抓包窗口留给用户手动关**——实测踩过：抓 glados 中途转去修别的站，`--remote-debugging-port=9222` 的 Brave 窗口挂了大半天，用户来问「你打开的浏览器为什么还留着」。
- **日志文本里的 `{{变量}}` 花括号内不能有空格**。写成 `{{ msg }}` 会被表单编码成 `{{%20msg%20}}`，QD 渲染时报 `TemplateSyntaxError("unexpected '%'")`，整条模板第 3 步直接失败。一律写 `{{msg}}`。
- **`POST /har/save` 无论 body 里的 `id` 是什么都会新建**。重复保存会留下同名模板，保存前先 `tpls` 核对名字；改已有模板用 `/tpl/<id>/save` 就地覆盖，多出来的模板用 `POST /tpl/<id>/del` 删（`/delete`、`/remove` 都是 404，`/del` 必须 POST）。删任务用 `POST /task/<id>/del`；`/task/<id>/multi?op=delete` 回 200 但不生效，先删任务再删模板，否则模板一删任务就变 `[已删除]` 孤儿行。
- **`status 200` 不等于成功**。网宿 CWAAP 这类 WAF 的挑战页也返回 200（正文是 `Please enable JavaScript and refresh the page.`，带 `wzws-waf-cgi`）。业务步必须**同时**加内容断言：`fail: [{"re":"wzws","from":"content"},{"re":"CWAP-waf","from":"content"}]`，否则模板会「假成功」——日志显示成功、实际一个字都没签。
- **判成功要读真实结果页**。业务接口 200 之后再加一步读结果页（52pojie 用 `/home.php?mod=task&item=done`），同样要「不是挑战页」才算过。
- **WAF 有两种挑战模式，切换时机不可控**：图形验证码（可 OCR 过）和 JS 挑战（`/waf_zw_verify` + `wzwsquestion`/`wzwsfactor` 算术答案 + 页面内自定义 base64 字符表）。JS 挑战的答案能纯计算出来，但 **QD 模板引擎做不了这种算术**，遇到就当「脚本不可做」，直接建议用户改用真实浏览器。
- **接口域名照抄 HAR 里的 `:authority`**，别把 www 套到数据域上（建E网签到在 `data.justeasy.cn`，用 www 会回整页 HTML）。JSONP 响应里的中文常是 `\uXXXX`，要挂一步 `api://util/unicode` 反转义再写日志。
- **模板里必须出现裸 `{{变量}}`**，只写 `{{ regex_replace(cookie, …) }}` 不会被登记成用户变量，新建任务页就没有输入框。
- **设定时两条合法路子**：① 固定时刻用 `ontime_flg=on` + `ontime_method=ontime` + `ontime_run_date` + `ontimevalue=HH:MM:SS`（实测 `ontimevalue` 里传 `09:00:00` 未必被采纳，提交后常变成「次日同一时刻」，要精确到点就提交后读 `/my/` 的下次执行时间再决定是否重设）；② cron 用 `ontime_method=cron` + `cron_val`（「分 时 天 月 周 [秒]」，秒在最后）。不确定 cron 格式就别硬写，交给用户在页面里点。
- **密码不落盘**。只走 `QD_PASSWORD` 环境变量或 `--password-stdin`，不接受 `--password` 参数（已移除）；shell 里不 echo、不写文件、不贴进回复。
- **输出默认打码**。`summarize.py` 打印前会把 password/token/Authorization/Cookie 值替换成 `***`，只留长度和字段名；`capture.py` 落盘前自动调 `sanitize.py`。
- **改已有模板前先 `dump` 备份**，save 是覆盖写。
- **不要重建模板**，修现有记录，否则任务的定时和历史日志断关联。
- **不要保留抓包里的 Cookie 头**去交给 QD，脏 cookie 会顶掉登录（`build_tpl.py` 默认已丢弃，`keep_cookie` 才留）。
- **一次只做一个站**。多站混一个模板，断言会互相干扰。
- **QD 版本会漂移**。doctor 首行会打模板名与条数；出现「(未命名)」或条数为 0，先怀疑解析。
- 管道截断会引发 `OSError: [Errno 22]`：别把脚本输出接给 `Select-Object -First N` / `head`，重定向到文件再读。
- 这台机器 TLS 被中间人代理拦截，任何 HTTPS 请求要关校验（脚本已处理）。
- **模板里不允许出现「URL 是 `{% if %}` / `{% endif %}`」的条目**。HAR 表达不了条件分支，把 Jinja 写成一条 entry 只会让 QD 去 GET 一个语法串。要条件就改成「无条件提交 + 业务结果断言」（已签到时重复提交多半仍返回 `ok`，实测 linux.sb 就回 `{"ok":1}`）。
- **先分清三种"不通"**：①直连超时 + 代理 403 且正文 `Just a moment`（Cloudflare 挑战）= 不可做；②直连/代理都超时 = 线路抖动，抬 `_binux_retry_count`/`_binux_retry_interval` 挂着；③直连 200、代理超时 = 代理拖累，把任务 `_binux_proxy` 清空（anywlan 就这么修好的）。
- **抗爬 403 页长得像一句 JS**（`window.location.href="/同一路径"`，100 多字节）：这是"置 cookie + 跳回原页"的轻量校验，同一会话第二次请求就 200。在目标请求前加一条同 URL 的预热 GET（断言 `200|403`、不提取变量）即可。
- **Discuz 站点程序化登录回 503 `Discuz! System Error`** 是这站自己的防爬（换 IPv4 也一样）。别反复试密码，直接开抓包窗口让用户登一次，CDP `Network.getAllCookies` 取 `xxx_auth` 写进任务变量。
- **Cloudflare「Just a moment」可试 Byparr，但三个条件缺一不可**：目标**直连可达**、出口 IP**与 QD 一致**、代理是**粘性会话**（换 IP 的代理会让 Byparr 报 `ProxyEgressDrifted` 并 500，拿到的 `cf_clearance` 也当场失效）。拿 cookie 时把返回的 `userAgent` 一起记下，QD 请求必须同 UA。详见 `references/pitfalls.md` §二十二。
- **日志里必须有「可变的具体数字」才算真签到**。`None`、空串、`false`、纯静态欢迎语都可能是断言写松导致的假成功；业务步要有 `success_asserts` 命中结果文案，`failed_asserts` 排掉 `签到失败|请先登录|<!DOCTYPE`。拿到一个站的历史任务后，逐条读 `/task/<id>/log` 抽查一遍。
- **查"假成功"先裸打接口，别先改模板**：用任务里的真实凭据打一次业务接口看真实返回。① 有数字 → 只补 extract/断言；② 返回「插件不存在或已关闭」/人机验证页/`code` 业务拒绝 → 站点自己变了，停手，别浪费时间调模板。四种成因（无 `__log__`、只断言 200 而"已签到"是正常分支、任务挂了轮换代理被限流、站点功能关闭/Turnstile/业务码拒绝）与实测证据见 `references/pitfalls.md` §二十三。
- **站点没有签到插件 ≠ 没得做**：Discuz 站常常配了「每天登录」积分规则，**登录访问一次首页就自动发放**（`贡献+5/金钱+2`）。判据是 `GET /home.php?mod=spacecp&ac=credit&op=log` 积分明细里每天一条「每天登录」。这类站做成「访问首页 + 读积分明细最新一行」的模板即可，日志写 `最近登录奖励：{{d}}｜贡献+{{gx}}｜金钱+{{jq}}`。详见 `references/pitfalls.md` §二十四。
- **判断签到成功要看业务字段，不是看 `success`**：DJI 的 `success:false` 只表示"今天已签过"，`signed:true` 才是真签到；重复签到那次 `increased` 会缺失，日志里不要留 `今日+{{increased}}` 这种会渲染成空白的尾巴。
- **重复签到返回的业务码通常不是 0**。GLaDOS/railgun 重复签到回 `{"code":1,"checkedIn":true,"message":"Already checked in today."}`，拿 `"code":0` 当成功断言的模板第二天必炸。成功断言一律认业务布尔（`"checkedIn":\s*true`、`"signed":\s*true`、`"ok":1`），失败断言认明确的拒绝措辞。
- **失败断言里不要写 `login` 这种泛词**。实测踩过：失败正则 `请先登录|没有登录|login` 命中了正常返回的 `"is_login":1`，一次成功跑被判成失败。只写 `请先登录`、`not_login`、`Unauthorized`、`没有权限`。
- **站点会改名换域换认证方式**。glados.one 已整体改版为 Railgun（`railgun.info`），登录只剩邮箱验证码（没有密码），认证从 token 变 cookie（`koa:sess`）。遇到「首页 200 但 `/console` 里什么都没有」「老 token 一律 `没有权限`」时，先确认是不是改名了：抓一次新站首页的 `site:` 标识与 `/api/user/status` 口径，别在老域名上死磕。
- **登录改成邮箱验证码 = 只能让用户手动登一次**。这类站（GLaDOS/Railgun）没有密码接口，程序化登录这条路断了；开抓包窗口让用户登，再用 CDP `Network.getAllCookies` 取 `koa:sess`。判断用户是不是真的登在了**抓包那个 profile** 里：查 `localStorage` 有没有 `user_id`、域名 cookie 有没有落库，两边都空就是登在用户自己的浏览器里了。
- **墙内站直连超时、走轮换代理 200 就直接配代理**（sex8.cc 实测）。Discuz 的 cookie 会话不绑出口 IP，轮换出口照常可用；签到接口常常不需要 `formhash`（`plugin.php?id=signin:signin_reg` + `ac=regsign` 即可），**已签到时返回空串**，所以断言只能认 `"is_login":1`。
- **全站滑动验证 = 不可做**。判据：403 页只有几百字节、正文只出现 `slide`、脚本是 `/huadong_<hash>.js`、无 geetest/yidun 等第三方指纹，且带 cookie 也全站 403。QD 模板拖不了滑块，保持禁用即可，别去猜接口（haom2 / `bbs.gycq.net` 实测）。
- **百度系 htj 活动站 = 不可做**。写签到强制带 `jt=30$CODED--...` + `jsToken`，前置 `xlab.baidu.com/nop/jnmq.php` 挑战，裸打回 `8001 账号异常` / `8002 jsToken 错误`；`jsToken` 是浏览器运行时产物、刷新即 null，模板引擎拿不到。读接口能 200 不算通，必须裸打写签到看 errno。详见 `references/pitfalls.md` §二十七（库库AI 实测）。
- **`[禁用]` 是 QD 的状态显示，不是任务名**。启用走 `POST /task/<id>/settime`，字段 `ontime_flg=on`、`ontime_method=ontime`、`ontime_run_date`、`ontimevalue`（`HH:MM:SS`）、`randtimezonesw`；提交后 `/my/` 会显示「正常」并给出下次执行时间（实测次日同刻）。
- **新域名第一次跑 30 秒超时先别改模板**。QD 侧对新域名的 DNS/代理是冷启动，连跑 2~3 次通常就过；同站老域名能通、只有新域名超时，基本就是冷启动或代理抽风，把 `_binux_retry_interval` 设 60 拉开重试。
- **调试分步时记得把 `env["variables"]` 合并回传**，否则第二步引用第一步的变量会拿到空值，容易误判成模板有 bug。
- **命令行 `doctor/run` 走的 `har2tpl()` 已补齐 `data/mimeType`**；若用别的工具转 tpl，注意别丢 `data`。

## 关于安全扫描

装了第三方技能的平台（如 WorkBuddy）可能对包做静态扫描，标「运行日志可能打印并暴露敏感信息」。触发点通常就三条：脚本里出现 password/token/cookie 字样、命令行参数收密码、抓包产物含登录态。本技能已针对性处理：

| 扫描敏感点 | 现在的做法 |
|---|---|
| 打印请求体里的密码 | `summarize.py` 打印前统一打码 |
| 密码进命令行 | 移除 `--password`，改环境变量 / stdin |
| HAR 里带 cookie 与 token | `capture.py` 落盘前自动脱敏 |
| 登录态落盘 | 只在 `~/.qd_har/` 存 cookie，等同凭据，**不要外发** |

这些改动不能让扫描器 100% 消停（它看的是特征不是意图），但已经把「日志里出现明文密码」这条路堵死了。

## 参考

- `references/template-schema.md` —— entry 字段、`har2tpl()` 映射、变量扫描规则、`api://` 接口
- `references/reversing.md` —— 从抓包推接口的检查清单与常见认证形态
- `references/pitfalls.md` —— 六个坑、EdgeOne 案例、复核清单
