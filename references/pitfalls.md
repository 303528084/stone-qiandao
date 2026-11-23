# 已踩过的坑

## 一、断言写进 `rule`，保存后全丢

现象：本地写的 HAR 里断言齐全，导入 QD 编辑器点保存，断言和变量提取消失，模板变成「只发请求不校验」。

原因：`rule` 是 tpl 字段的格式，编辑器读的 `har` 字段要求断言在 entry 顶层。`har2tpl()` 只认顶层。

处置：`save --flatten`，或生成 HAR 时就按顶层写。改完立刻 `doctor` 确认「没有任何请求带顶层断言」这条不再是问题。

## 二、没有输入框：`variables` 是空的

现象：新建任务页只有一段蓝色说明，下面直接是「备注/代理/重试次数」，没有用户名密码。

原因：`variables` 在**保存那一刻**由服务端扫描 `{{}}` 得出。如果 HAR 里根本没写 `{{username}}`（因为抓包抓到的是明文），或者保存时断言一起丢了，变量表就是 `[]`。

排查：`GET /tpl/<id>/var`，看有没有 `id="input-..."`。
处置：把请求里的明文值改成 `{{变量}}` 再保存一次；`save` 末尾会打印复查结果。

## 三、日志空白：缺 `__log__`

现象：「成功是成功了，但日志里什么都没有」。

原因：QD 只显示 `__log__` 这个变量。没有它，成功也是空白。

处置：见 `template-schema.md` 的「日志只有 `__log__`」段。注意首次成功的那次历史记录会永久为空，改完必须重跑才能看到。

## 四、正则只抓到半行

现象：日志显示一个 `{`，或只有第一行。

原因：`api://util/unicode` 返回的是多行 pretty JSON，`(.*)` 不跨行。

处置：`(?s)(.*)` 或 `"转换后": "(.*?)"`。

## 五、EdgeOne / 滑动验证类站点，抓到了也跑不通

实测案例：Discuz 论坛挂腾讯云 EdgeOne，直接请求 403 + `<title>滑动验证</title>`。抓到完整 HAR（94 条）后回放，试了七种姿势全部 403：urllib 带 cookie、照搬全部请求头、curl_cffi 模拟 Chrome JA3、系统 curl 带/不带 cookie……只有真浏览器 200。

结论：**挑战页在 JS 层算，服务端拿不到就不认。** 这类站点在 QD 里无论如何都跑不通，别浪费时间调模板，直接判定「不可做」。

判据（在动手抓包之前先看一次）：
- 裸请求返回 403 且页面标题含「滑动验证 / 安全验证 / Just a moment / 请稍候」
- 响应头有 `eo-log-uuid`、`cf-ray`、`server: tencent-cos` 之类
- 站点有独立的人机验证域名（`*.geetest.com`、`hcaptcha.com`、`challenges.cloudflare.com`）

能做的形态：登录、签到都是普通 JSON 接口，认证靠 `Authorization: Bearer` 或普通 cookie，无挑战页。

## 六、模板名和 tplid 配对错位

现象：脚本列出来的模板名跟 id 对不上，改错了模板。

原因：`/my/` 页面里任务列表和模板列表用了同样的 `span` 结构，跨区块抓 span 会错位；同一条模板行内还夹着三个日期 span。

处置：只在 `id="tplsection"` 之后解析，按 `<tr class="` 切行，行内用 `data-content="[^"]*"` 限死。

## 七、抓包侧的五个坑

**1. 录太短，接口没等到**。抓包窗口一开就按「停」，登录还没提交。要按用户真实操作节奏来，Agent 等用户说「好了」再停。

**2. 复用日常浏览器配置，登不进去**。Chromium 136+ 不允许在默认 profile 上开 `--remote-debugging-port`，必须独立 `--user-data-dir`（脚本默认 `./.capture-profile`）。代价是登录态不共享，用户得在这个新窗口里重新登一次——这点要提前讲清楚。

**3. 端口不通**。9222 常被别的调试实例占着。换 9333 试；Windows 上还要确认没有企业策略禁用调试端口。

**4. TLS 被中间人代理拦截**。这台机器 `urllib` 默认请求 HTTPS 会 `CERTIFICATE_VERIFY_FAILED`，脚本已用不校验证书兜底（等价于 curl_cffi 的 `verify=False`）。换机器时若报 SSL 错，先想到这个。

**5. 把抓包里的 Cookie 头原样交给 QD**。脏 cookie 与「登录步现取的新 cookie」冲突，轻则签到失败，重则把账号顶下线。`build_tpl.py` 默认丢弃所有 `Cookie` 头，需要保留才传 `"keep_cookie": true`。

**6. 复用 profile 会把上一站的标签页一起恢复**。同一 `--user-data-dir` 再次启动且上次是强杀退出时，Chromium 会恢复整个会话，一开窗冒出 5~7 个旧站标签（实测见过 7 个建E网页）。`capture.py` 的 `launch()` 现在先清 `Sessions` / `Current Session` / `Last Tabs` 等文件并加 `--disable-session-crashed-bubble`；若还是冒出旧标签，用 CDP `GET /json/close/<id>` 逐个关掉，保证**一站一窗一页**。

**6. 一个站开出两个窗口、一个窗口多个标签，用户会烦**。成因有两个：①同一 `--user-data-dir` 上再次启动浏览器，Chromium 会把命令转给已运行实例并**再开一个窗口**；②排查问题时用 CDP `/json/new` 补开标签页，标签越开越多。处置：整站只启动一次浏览器；补页面用 CDP `Target.createTarget` 后仍是同一窗口，别重启进程；收工必须走 `close_browser()`（CDP `Browser.close`），并复查 `Get-CimInstance Win32_Process` 里带 `capture-profile` 的进程数为 0，再跟用户说「已关」。

## 八、WAF 图形验证码（52pojie / 网宿 CWAAP，已跑通）

**现象**：QD 里第一条请求就 `302 → /waf_text_verify.html`，响应头带 `Wzws-Ray`、正文 `<center>CWAP-waf</center>`。改请求头（补 cookie、补 UA、补全套浏览器头）全部无效——因为挑战存在，不是头的问题。

**那页是什么**：`/waf_text_verify.html` 是个 GET 表单，`<img src="/waf_text_captcha">`，输入框 `name="captcha"`。就是**普通图形验证码**，能 OCR。

**已验证可行的四步**：

1. `GET /waf_text_captcha`，extract 整段 content 作 `cap`（QD 返回的是 base64）
2. `POST api://util/dddd/ocr`，JSON 体 `{"img":"{{cap}}","imgurl":"","old":"False","extra_onnx_name":""}`，extract `"Result"` 作 `code`
3. `GET /waf_text_verify.html?captcha={{code}}`，**302 到 `/` 就算过**
4. 正常发签到请求，200

**四个致命细节**：

| 细节 | 错的写法 | 后果 |
|---|---|---|
| cookie 载体 | `Cookie: {{cookie}}` 头 | 服务端新下发的 WZWS cookie 被顶掉，每次都被重新挑战 |
| 内部接口传参 | `postData` | `HTTP 415: Unsupported Media Type` |
| 验证码请求头 | 带 `Referer` | 提交回 200（失败），去掉 Referer 立刻 302 |
| 大 base64 | 走 URL query | URL 长度限制，必须放请求体 |

补充：`dddd/ocr` 会把字母转小写、位数不固定（实测出现过 3 位与 5 位），断言只认 `"状态": "OK"`，别校验格式。

**单次识别率不够，靠多轮串联顶上去（52pojie 实测定稿）**：`old:True`（旧模型）约 1/3 通过，`old:False` 只有 1/6。所以模板把「取图 → OCR → 提交」整块**重复 3 遍**，前两步与提交步断言放宽成永远可过（`200`、`200|302`），由最后的业务步判定，并在业务步加 `fail: [{"re":"302","from":"status"}]`。

- 效果：改成 3 轮后连跑 6 次 **6/6 全过**；只写一轮时 6 次里 3~4 次失败
- 定时任务日志里出现 `Failed at 3/6 request, Fail assert: {"re": "200"} ... /waf_text_verify.html?captcha={{code}}` 就是「验证码认错了」，**不是 cookie 掉了**，别去改 cookie
- 日志**别写验证码、也别写 WAF 轮次状态**：写 `{{code1}}/{{code2}}/{{code3}}` 像「一次识别出三个码」；写 `第1轮{{v1}}…` 又出现「三轮全 200 却签到成功」（WAF 放行后后续轮取到的已不是挑战，状态不可信）。日志只报业务结果：`申请{{s4}}｜领取{{s5}}`
- 排障靠 QD 的失败步号，如 `Failed at 3/12 request` 就是第 1 轮提交验证码那步
- 轮数可以加，但每轮都是真实请求，别超过 5 轮以免触发风控

**⚠ `200` 陷阱（真实踩过，代价是整条模板白跑一整天）**：CWAAP 的挑战页也是 **HTTP 200**。只断 status 时，模板会「假成功」——日志漂漂亮亮写着 `申请200｜领取200`，实际页面正文是 `Please enable JavaScript and refresh the page.`，一个字都没签。

- 业务步必须加内容断言：`fail: [{"re":"wzws","from":"content"},{"re":"CWAP-waf","from":"content"}]`
- 再加一步读真实结果页（52pojie：`/home.php?mod=task&item=done`），同样断言「不是挑战页」
- 诊断口诀：日志成功但东西没到账 → 先看响应正文有没有 `wzws` / `CWAP`，再看 cookie

**JS 挑战（`/waf_zw_verify`）不要试图在 QD 里复现**：页面里给 `wzwsquestion='数字'`、`wzwsfactor='数字'` 和一个**每次随机的自定义 base64 字符表**，答案 = `WZWS_CONFIRM_PREFIX_LABEL` + `(f(question)*factor + S)`，POST 到 `/waf_zw_verify`（body 用那张字符表编码的 JSON）。Python 能算，但 QD 模板没有算术循环，做不出来 → 直接判定「脚本不可做，改用真实浏览器」。另外实测：即使答案按公式算对，服务端仍回 `wrong`，说明还绑了指纹，别在这上面耗时间。

**模式会自己切换（52pojie 实测）**：同一站同一 cookie，昨天是图形验证码（3 轮 OCR 6/6），今天裸打业务接口直接回 200 + `Please enable JavaScript and refresh the page.` + `/wzws-waf-cgi/json2.js` + `wzwsquestion`/`wzwsfactor`。也就是说模板昨天过、今天必挂，**调 OCR 轮数是白费**。发现是 JS 挑战就走真浏览器兜底 `scripts/browser_run.py`：注入 cookie 后由浏览器自己解挑战，再逐页 navigate 读正文，完事关窗；能跑通就用 Windows 计划任务，别指望 QD 定时。

**站规要看**：52pojie 的任务页明写「禁止使用非人工签到，如浏览器脚本插件自动签到、服务器挂机签到、签到网站签到等，对于严重重复签到会对账号做禁言处理」。这类站把风险原样交代给用户，让用户拍板，不要默默替他跑。

**「本期已申请过」≠ 脚本失败**：52pojie 的签到任务按 **24 小时冷却**（不是零点重置），apply 回「抱歉，本期您已申请过此任务，请下期再来」时说明 24 小时内已领过。定时器要按 24h 以上间隔设，别设成每天零点——零点跑必回这句，容易误判成模板坏了。

**cookie 落地的取舍**：QD 的 cookies 数组要逐条 name/value，而用户只肯粘一条串。**别把 20 条烘焙进模板**（那样新建任务页连输入框都没有，用户会问「怎么没有填 cookie 的地方」）。正确做法：

- 模板声明一个 `cookie` 变量（输入框就有了）
- 罐里只放登录必需的那条，用正则从整串里抠：`{{ regex_replace(cookie, '.*?htVC_2132_auth=([^;]+).*', '\\\\1') }}`
- 52pojie 实测：**只要 `htVC_2132_auth` 一条**就能保持登录，`saltkey` / `sid` 都不需要；WAF 的 `wzws_*` 由罐自动收
- `regex_search` 返回列表，`| first` 和 `[0]` 在 QD 里都会 500；Jinja 字符串里 `\1` 要写成两个反斜杠
- 用户换 cookie 只要在任务页粘贴新串，不用重导模板

## 九、点选验证码 + 充值门槛 + 域名漂移（mox 站，判定放弃）

实测站点 `mox.moxing.lol`（魔性论坛），65 条抓包全部录到，接口一眼能认，但放弃。三个关键教训：

**1. 登录前置是「点选验证码」**：`POST /api/forum/captcha/go/click/challenge` 返回一张图 + key，用户依次点 3 个坐标，`POST .../click/verify` 提交 `dots:[{x,y},...]` 换 `cpass_*`，再带着 `captcha_pass` 调 `/api/forum/login`。**QD 没有点选识别能力**（只有 dddd 图形 OCR、util/dddd/det 检测、滑块），这条路走不通 → 只能 cookie 模式。

**2. 签到有充值门槛**（真正的死因）：`POST /api/forum/check-in/sign` 空 body 就够，但无充值记录时直接回
```json
{"success": false, "message": "签到需先有充值记录，充值任意商品（软妹币/魔币/VIP 等）即可签到。", "code": "NEED_TOPUP"}
```
技术上完全可做，业务上签不了。**所以抓完包要马上裸打一次签到接口读 message，别等模板做完、日志天天报错才发现。**

**3. cookie 只活 1 天**：`mox_session` / `XSRF-TOKEN` 的 `Max-Age=86400`。即使能签到，也等于每天手动补一次 cookie，自动化的意义为零。cookie 模式前先看 `Set-Cookie` 的 `Max-Age`，短于 7 天的站点要评估值不值得做。

**4. 域名会漂**：这类资源站经常换域名，前端 `util.js` 里还留着备用域名分支。模板域名必须走 `{{domain}}` 变量（见 SKILL.md §6.5），否则换域名整条重做。

判定顺序建议：**点选验证码 → 看 cookie 有效期 → 裸打签到接口看业务门槛 → 再决定抓不抓第二遍。**

## 九、日志文本 `{{ msg }}` 带空格 → Jinja 报错（鸿鹄实测）

现象：模板其他步骤都正常，最后日志步失败，报

```
Failed at 3/3 request, Fail assert: {"re": "\"状态\": \"200\"", "from": "content"}
Response Error : HTTP 500: The error occurred when rendering template data:
html_unescape=false&content=...{{%20msg%20}} TemplateSyntaxError("unexpected '%'")
```

原因：日志步的 body 是表单编码，花括号内的空格被编码成 `%20`，于是 Jinja 收到 `{{%20msg%20}}`。

处置：日志文本一律写 `{{msg}}`（花括号内不留空格）。重建模板后同一份 HAR 立刻跑通。

## 十、`/har/save` 总新建，重复保存留下同名模板

现象：`POST /har/save` 返回的 `id` 和 body 里传的 `id` 不一致，越存越多，`/my/` 里出现两三条同名模板。

原因：该接口只做新建，不覆盖；`/tpl/<id>/save` 是编辑器里才有的路径。

处置：保存前先 `tpls` 核对有没有同名；已经多出来的用 **`POST /tpl/<id>/del`** 删掉（`/delete`、`/remove`、`DELETE /tpl/<id>` 全是 404，只有 `/del` 且必须 POST，成功回 302）。

**清场顺序很重要**：先删任务再删模板。删模板后任务会变成 `[已删除] - xxx` 的孤儿行继续挂在 `/my/` 上，删它必须用 **`POST /task/<id>/del`**；`/task/<id>/multi?op=delete` 会回 200 但**根本不生效**（实测踩过，别信它的 200）。

## 十一、Discuz 站点的 cookie 与「记住我」

现象：模板当天跑通，第二天报「您需要先登录才能继续本操作」。

原因：`_auth` 是会话 cookie，不勾「记住我」就没有 `expires`，浏览器关闭即失效；且它带 HttpOnly，`document.cookie` 取不到。

处置：
- 登录时必须勾「记住我」，拿到带 `expires` 的 `*_auth`（鸿鹄长 100 字符）
- 取 cookie 用 CDP `Network.getAllCookies`，别用 JS
- cookie 前缀各站不同（鸿鹄 `DX27_d09b`），不要照抄 `_2132`
- 登录取到的 `formhash` 过期会报「您当前的访问请求当中含有非法字符」→ 重开干净登录页再提交

## 十二、字节系风控（掘金实测）：读接口正常，写接口回 200 空 body

现象（juejin.cn）：
- cookie 在脚本里完全有效：`GET /growth_api/v1/get_cur_point` 正常返回 `{"err_no":0,"data":68}`，`GET /growth_api/v1/get_today_status` 返回 `{"err_no":0,"data":true}`
- 同一个 cookie、同一个 UA，`POST /growth_api/v1/check_in?aid=2608&uuid=…&spider=0` 用 curl_cffi（impersonate=chrome）发出去，回 **200 + `content-length: 0`、body 空**；带抓包里的 `a_bogus` 原样重放也一样空
- 同一 URL 在浏览器页面里 `fetch(..., {credentials:'include'})` 立刻拿到正常 JSON（`{"err_no":15001,"err_msg":"您今日已完成签到"}`）

判据：**同一 cookie 下「只读接口有 JSON、写接口（签到/点赞/上报）回 200 空 body」= 请求被风控静默丢弃，不是 cookie 失效**。字节系（掘金、抖音、头条）的 `a_bogus`/`msToken`/`ttwid` 指纹链在浏览器里生成，模板引擎算不出来。

处置：先别下结论，用「状态接口」验证——空 body 也可能"其实签成功了"。做法：`check_in` 之后立刻 `get_today_status`，看 `data` 是否翻成 `true`；没翻就是真被丢了。这需要在**当天未签到**的状态下测，已签日测不出来。京东/掘金这类站默认判定「脚本不可做」，要跟用户说明白，别硬凑签名参数。

## 十三、接口不在主站域名下 + JSONP 里的 `\uXXXX`（建E网实测，已跑通）

**1. 先去 HAR 里看 `:authority`，别想当然把 www 套上去。** 建E网签到接口是 `https://data.justeasy.cn/sign/index/gosign`，我一开始按 `www.justeasy.cn` 拼，回的是整页 HTML（路由回落到页面），看起来「200 但内容不对」。凡是 JSONP/`sortService` 这类接口，一律以 HAR 里的完整 URL 为准。

**2. 响应是 JSONP 且中文被转义**：`jQuery1({"list":{"num":10},"errmsg":"\u7b7e\u5230\u6210\u529f","status":200})`。直接抽 `"errmsg":"(.*?)"` 出来的是一串 `\uXXXX`，写进日志就是乱码。做法：抽出来后**多挂一步** `api://util/unicode`（`form_data: "html_unescape=false&content={{msg}}"`，抽 `"转换后": "(.*?)"`），日志文本用转义后的 `{{msg2}}`。实测中文正常显示。

**3. 同站不同 cookie 会有不同提示**：只带 `PHPSESSID` → `今日已签到`；再带 `token` → `请勿重复签到`。都以 `status:-200` 表示「今天签过了」，**不要把它写成 fail**，否则每天 8:40 的定时全是失败。

**4. 别拿 `<html` 当唯一判据以外的东西**：这类站 cookie 失效时会退回整页 HTML，所以业务步加 `fail: [{"re":"<!DOCTYPE|<html","from":"content"}]` 比断言状态码有用（状态码永远是 200）。

## 十四、cookie 变量不出现，就没有输入框（`regex_replace` 不算变量）

`jinja_names()` 会跳过 `{{ regex_replace(...) }}` 这种函数调用，所以整条模板里只有 `regex_replace(cookie, …)` 时，QD 认为**没有用户变量**，新建任务页一个输入框都没有。

**做法**：另找一个请求位置写一个裸 `{{cookie}}`。建E网这条最简单——直接在第一步入参里加 `"Cookie": "{{cookie}}"`（该站不需要 cookie 罐接管，响应也不下发新 cookie，不存在「顶掉新 cookie」问题）。验证：`build_tpl.py` 输出里「用户需填的变量」必须是 `cookie`，导入后 `GET /tpl/<id>/var` 里要有 `id="input-cookie"`。

## 十五、QD 定时设置的字段名和 cron 位数（踩了两轮）

`POST /task/<id>/settime` 的字段**不是**页面上的 `ontime_flg` / `cron_val`，而是：

```
sw=on  mode=cron  cron_val="40 8 * * *"
```

- 缺字段时服务端回 `设置失败 'sw'`、`设置失败 'mode'`，会**逐个点名**缺哪个 key——按报错补齐即可，不用猜。
- `cron_val` 是 **5 位（分 时 天 月 周）或 6 位（分 时 天 月 周 秒）**，秒在**最后**。写成 Linux 风格的 `0 40 8 * * *`（秒在最前）会回 `[0 40 8 * * *] is not acceptable, out of range`。
- 成功回 `设置成功，下次执行时间：YYYY-MM-DD HH:MM:SS`；`/my/` 行里的「下次」列同步更新即为生效。

## 十六、Jinja 条件语句被当成一条请求（Linux_SB 实测）

现象：模板里出现 `GET {% if checkin_state == "今天待签到" %}`、`GET {% endif %}` 两条"请求"，日志 `Failed at 2/4 request`。抓包工具把页面里的模板语法当成了独立条目。

原因：HAR 只能表达「一条请求 = 一条 entry」，条件分支无法表达。有人手工把 Jinja 写成了 entry 的 URL。

处置：**删掉这两条假 entry**，把"只在待签到时提交"改成"无条件提交 + 业务结果断言"。判据是"重复提交是否有副作用"——linux.sb 已签到时再 POST 仍回 `{"ok":1}`，所以去掉条件最稳。修完 3 步（GET 状态取 csrf → POST 签到 → GET 复核）即可。

同时注意同名模板成对出现（163/165 都叫 Linux_SB）：以任务实际绑定的 `_binux_tplid` 为准，把干净版存进那一条，另一条留着当备份或按 §十 清掉。

## 十七、"显示正常"不等于真签到：全量日志抽查法

现象：`/my/` 里 40 个任务大多标着「正常」，抽查发现若干个 **假成功**——断言只看状态码，业务结果其实是空/失败。

2026-11-20 实测抓到的形态：

| 形态 | 例 |
|---|---|
| 日志正文就是失败文案 | `Link.AI` 每天记录「签到失败」却标成功 |
| 日志是 `None` | `标准网` 连续多天「成功 None」 |
| 日志字段全空 | `多看聚影`「签到状态： 最近打卡： 本月打卡：」，`传奇素材网`「您累计已签到： 天」 |
| 布尔字段是 false | `DJI` (tpl 473)「成功：false；增长：」 |

做法（一行一条，30 秒扫完）：遍历 `/my/` 里的 task id，逐个读 `/task/<id>/log` 的第一条记录，把「状态 + 正文前 150 字」打出来，人工看正文是否有真实业务结果。

判定标准：**日志里必须出现"可变的具体数字"**（余额/连签天数/今日获得）。只有 `None`、空串、`false`、或纯静态欢迎语，一律视为未验证成功。

修法：把业务结果文案写进 `success_asserts`（如 `{"re":"签到成功|已签到|获得","from":"content"}`），并加 `failed_asserts` 排除失败文案（`签到失败|请先登录|<!DOCTYPE`）。

## 十八、新域名首次访问 30 秒超时，重跑即成功（奶圈实测）

现象：模板改到新域名后，QD 报 `HTTP 599: Connection timed out after 30002 milliseconds`，连续两次；同一 URL 从本机走同一代理是 200。

原因：QD 侧对新域名的 DNS/代理链路是冷启动，第一次解析超时；也可能代理本身间歇抽风。

处置：**别急着改模板**——先把任务连跑 2~3 次。若第 3 次开始稳定成功，就是冷启动，把 `_binux_retry_interval` 设成 60 让重试拉开间隔即可。判据：同站老域名能通、只有新域名超时，且本机直连/代理能通。

同站多域名时先逐个裸测 `POST /wp-admin/admin-ajax.php`（或对应签到接口）能不能返回业务 JSON：奶圈三个候选域名里 `www.naiquan.net` 首页正常但接口恒 400，只有 `www.naiquan05.com` 可用。

## 十九、Cloudflare「Just a moment」+ 代理节点被封（v2ex 判定不可做）

现象：QD 任务连跑都 `Failed at 1/6 request, HTTP 599 timeout`；本机直连 `www.v2ex.com` 4 次全超时，走代理则 403 且正文是（实测 2026-11-19/20 两轮）：
```
Just a moment...*{box-sizing:border-box;...
```
Cloudflare 的人机挑战页。

三种"不通"要分清，处置完全不同：

| 现象 | 含义 | 处置 |
|---|---|---|
| 直连超时、代理 403 + `Just a moment` | 站点在墙外 + CF 对机房 IP 开挑战 | **判定不可做**，除非用户给家宽/住宅代理 |
| 直连/代理都超时 | 线路烂或站点抽风 | 抬高 `_binux_retry_count`/`_binux_retry_interval`，挂着 |
| 直连 200、代理超时 | 代理是拖累 | **去掉任务的 `_binux_proxy`**（anywlan 就是这样修好的） |

顺带一条：v2ex 这类站对数据中心 IP 是 403，别以为是"cookie 失效"或"WAF 拦了模板"，先看响应正文是不是 CF 挑战页。

## 二十、Discuz 站点程序化登录回 503 System Error（anywlan 实测）

现象：`POST member.php?mod=logging&action=login&loginsubmit=yes...`（带正确的 `formhash`/`loginhash`、AJAX 头、Referer）回 **503**，正文：

```
www.anywlan.com - System Error  Discuz! System Error  Time: ... IP: 2001:db8::... BackTraceID: ...
```

强制 IPv4（`CurlOpt.IPRESOLVE=1`）同样 503。同期同一账号在别的 Discuz 站（uiwow.com）程序化登录是通的，说明是这站自己的防爬（或登录风控）。

处置：**不要在 503 上反复试密码**（有锁号风险），直接走 cookie 路线——开抓包窗口让用户登一次，CDP `Network.getAllCookies` 取 `xxx_auth` 那串写进任务变量。本次实测取到 19 条（`fkif_6d19_auth` 102 字符 + `cf_clearance`），写进去立刻跑通（金币 20088 → 20092）。

## 二十一、抗爬「403 + JS 跳回同 URL」：加一步预热就好（魔兽有爱 uiwow 实测）

现象：登录成功（`欢迎您回来`）后 `GET /plugin.php?id=dc_signin` 回 **403**，正文只有一句：

```
window.location.href ="/plugin.php?id=dc_signin";
```

同时下发两个 cookie（`a253c...`、`server_session_...`）。**同一会话再请求一次就 200**，正文是正常的"提示信息 - 魔兽有爱论坛"。

原因是这类站用"第一次回 403 + 置 cookie + JS 跳回原页"做轻量人机校验，浏览器会自动重试，脚本不会。

处置：在目标请求**前面加一条同样的 GET**当预热，断言放宽成 `{"re":"200|403","from":"status"}`、不提取变量。实测加这一步后从「Failed at 3/7」变成连续成功（584 天、连续 89 天、金币 29639）。

## 二十二、用 Byparr / FlareSolverr 换 `cf_clearance`（实测部署与三条硬限制）

Cloudflare 的「Just a moment」在 QD 里算不出来，常规解法是本地跑一个 Byparr（FlareSolverr 的现代替代品），让它用真浏览器把挑战过掉，再把 `cf_clearance` 拿走复用。

**部署（实测在飞牛 NAS `192.168.1.10`，SSH 端口 23，Docker 28.5.2）**

```bash
# 1) ghcr.io 在国内拉不动（实测 15 分钟 0B），换南大镜像源
docker pull ghcr.nju.edu.cn/thephaseless/byparr:latest
# 2) 起容器（不需要代理时不要加 PROXY_*）
docker run -d --name byparr -p 8191:8191 --restart unless-stopped --shm-size=1g \
  -e BROWSER_TIMEZONE=Asia/Shanghai -e BROWSER_LOCALE=zh-CN -e LOG_LEVEL=info \
  ghcr.nju.edu.cn/thephaseless/byparr:latest
```

- 启动时会先下载 GeoIP 库（`github.com` 在墙内超时，重试 3 次约 3 分钟才放弃），**在此之前 8191 不监听**，`curl /docs` 一直 `000`，别以为容器挂了。设了 `BROWSER_TIMEZONE`/`BROWSER_LOCALE` 就不会卡住启动。
- 空闲占用：CPU 0.17%、内存 142 MB（3.8G 总内存的 NAS 完全扛得住）。
- 它不是透明代理，是 JSON API：`POST http://<host>:8191/v1 {"cmd":"request.get","url":"...","maxTimeout":150000}`，返回 `solution.response` / `solution.cookies` / `solution.userAgent`。**别把 8191 填进 QD 的代理框**。

**三条硬限制（这次全踩到了）**

1. **出口 IP 必须和 QD 完全一致**。`cf_clearance` 绑 IP。
2. **代理必须是粘性会话**。实测 `192.168.1.20:7893` 这个出口每次连接都换 IP（连查 6 次：`104.28.162.x / 104.28.157.x / 104.28.167.x / 104.28.152.x…`，全是 Cloudflare WARP 段 104.28.x）。Byparr 会直接报错并 500：

   ```
   ProxyEgressDrifted: the proxy's egress IP changed during the session:
   at launch it was 104.28.162.x, now it is 104.28.165.x
   This proxy does not hold the session sticky for the required duration
   ```

   就算它不报错，拿到的 cookie 也会因为 IP 变了立刻失效。要上 CF 站，得换成固定出口/粘性会话的代理（住宅代理服务一般支持在用户名里加 `-session-xxx`）。
3. **救不了被墙的站**。Byparr 只是"用真浏览器过挑战"，连不上就是连不上：v2ex 直连超时、走轮换代理是 CF 挑战页，去掉代理让 Byparr 直连后依旧返回空（`status: None`）。同一台机器上 anywlan 直连 `200 OK` 正常，说明容器本身没问题。

**正确的前置判断顺序**：先 `curl` 目标确认**直连可达**（200）→ 再看是不是只是 CF 挑战（正文 `Just a moment`）→ 才值得上 Byparr。三条缺一条都是白忙。

**cookie 复用的两个细节**：拿 cookie 的同时要把 `solution.userAgent` 一起记下，QD 请求必须发同一个 UA；QD 任务的 `_binux_proxy` 要么为空、要么指向同一个固定出口，否则 cookie 等于废纸。

**"Byparr 和 QD 要不要放同一台机器"——实测不必（2026-11-20）**

实测两台 NAS（同一局域网、同一条宽带）：

| 主机 | 公网 IPv4 | 公网 IPv6 |
|---|---|---|
| `.10`（Byparr 所在） | `203.0.113.10` | `2001:db8::114` |
| `.11`（QD 所在） | `203.0.113.10` | `2001:db8::544` |

QD 容器 `qd` 的网络模式是 **`qd_default`（bridge，未开 IPv6）**，Byparr 容器同样出不去 IPv6（请求 `ipv6.icanhazip.com` 直接超时）。两者实际出口都是那**同一个公网 IPv4** `203.0.113.10` → 跨机器共享 cookie 天然成立，不需要同宿主机。

**所以判断标准只有一条：两台机器最终对外的 IPv4 是否同一个。** IPv6 每个主机地址不同（同 /64 段但 `::114` ≠ `::544`），只要有一边走了 IPv6、另一边走 IPv4，cookie 立刻对不上——务必让两边都强制 IPv4（容器不开 IPv6 就是天然满足）。

唯一注意：家宽 IPv4 是动态的，**路由器重播号/断电换 IP 后所有 `cf_clearance` 一起作废**，模板里必须写"失败就重新抓 cookie"而不是指望它永久有效。

## 二十三、"假成功"六连查：四种成因与判定证据（2026-11-20 实测）

QD 里"显示正常"的任务日志其实是空的或全是占位符。逐条读 `/task/<id>/log` 后，成因只有四类，且都能用"裸打接口看真实返回"一次判死。

### 成因 1：模板压根没有 `__log__`（最常见，也最好修）

标准网（tpl 103）3 步全是 `status 200` 断言、没有 `__log__` 提取，日志恒为 `None`。修法是把最后一步换成 `api://util/unicode` 写日志，**并且日志里的数字从结果页取**：

```jsonc
// ① POST /member/ajax_sign.php（纯文本返回）  extract msg: "(?s)([\s\S]+)"
// ② GET  /member/                            extract jf: "积分:(\d+)"、jb: "金币[：:](\d+)"（注意：数值是半角，标签是中文全角冒号）
// ③ POST api://util/unicode  content=签到结果：{{msg}}｜积分{{jf}}｜金币{{jb}}
```

实测日志：`签到结果：今天已经签到，明天再来吧！｜积分100｜金币0`。

### 成因 2：断言只看 `status 200`，而接口有"已签到"这个正常分支

DJI 大疆社区（tpl 144）日志恒为 `成功：false；增长：`，看着像失败，其实**早就签到成功**：

```json
首次签到 → {"data":{"item":{"signed":true,"days":474,"mdays":20,"increased":2,"success":true,"credits":2862}}}
当天重复 → {"data":{"item":{"signed":true,"days":474,"mdays":20,"success":false,"credits":2862}}}
```

- `success:false` 只表示"今天已经签过了"，**`signed:true` 才是真的签到了**。
- 判成功要用 `"signed":\s*true` 做内容断言；`increased` 在重复签到那次会缺失，日志别写 `今日+{{increased}}`，会渲染成空白尾巴。改成 `已签到{{days}}天（本月{{mdays}}天）｜积分{{credits}}`。

### 成因 3：任务挂了轮换代理，被站点限流/拒绝

父子被窝（tpl 93，WordPress b2 主题）日志 `恭喜！您今天获得了积分 ｜ 我的积分:` 全是空值，真正原因是任务 `_binux_proxy` 指向那个轮换出口的代理，接口回了 `403 {"code":"invitation_error","message":"点的太快啦！"}`。清空代理走直连后立刻正常。

同站的接口口径（b2 主题通用）：

```
POST /wp-json/jwt-auth/v1/token          body username/password → 取 token（放在返回 JSON 的 "token" 字段）
POST /wp-json/b2/v1/userMission          空 body，Authorization: Bearer <token> → 这就是签到动作
   · 未签到 → 返回完整 JSON，含 "date"/"credit"/"my_credit"
   · 已签到 → 只返回一个字符串 "1"（不是 JSON！正则取不到任何字段）
POST /wp-json/b2/v1/getUserMission       空 body → 真实数字在这里：{"date":"2026-11-20 11:21:01","my_credit":"161","tk":{"days":0,...}}
```

**`tk.days` 是任务进度，签到后归零，不是累计天数**，别拿它当"累计签到天数"写日志（踩过：日志出现"累计0天"）。日志用 `最近签到：{{date}}｜我的积分:{{myc}}`。另外 b2 有频率限制，签到后 30 秒内再打 `userMission` 会回 `403 点的太快啦！`，联调时别连环打。

### 成因 4：站点自己变了，模板怎么改都没用（本次三个）

| 站 | 证据 | 结论 |
|---|---|---|
| 传奇素材网 cfabc（tpl 30） | 签到页 GET 200 但只有 11630 字节的 Discuz「提示信息」页；`POST plugin.php?id=dsu_paulsign:sign&operation=qiandao` 回 `插件不存在或已关闭`；首页也搜不到任何"签到"链接 | **站点签到功能已关闭**，任务不可做 |
| 多看聚影（tpl 110） | 登录页与 `sign.php` 都被 Cloudflare **Turnstile** 接管，正文是 `检查站点连接是否安全 … 请关闭你的代理 … 一次验证，二十四小时有效`，`sitekey: 0x4AAAAAAEpd0ksBZTsdZbx2`，页面上根本没有 `formhash`/`loginhash` | QD 解不了 Turnstile；cookie 只保 24 小时，无法长期无人值守 |
| Link.AI（tpl 66） | 登录正常拿到 token，但 `GET /api/chat/web/app/user/sign/in` 一律 `{"success":false,"code":870,"message":"签到失败"}`；改成 POST 变 `code:999 未知异常`；加 Origin/Referer/platform/sign 各种头都还是 870 | **业务侧拒绝**，不是模板能修的，需要登录网页看该账号有没有签到资格 |

**判定套路固定为三步**：① 用任务里的真实凭据裸打一次目标接口，看真实返回（不是看日志）；② 返回里有数字就只需补 extract/断言；③ 返回的是"插件关闭/人机验证/业务码拒绝"，当场停手，别改模板。

## 二十四、"没有签到插件"≠"没得做"：Discuz 的每日登录积分规则（vvm2 实测）

查"假成功"时最容易误判的一种：站点找不到任何签到插件，插件页回「插件不存在或已关闭」，于是判定任务不可做、直接删掉。**先去看积分明细**——很多 Discuz 站后台配了「每天登录」积分规则，**只要登录访问一次首页就自动发放**，根本不需要签到接口。

判据：`GET /home.php?mod=spacecp&ac=credit&op=log`（积分明细页），表格里每天一条：

```
操作=积分规则   积分变更=贡献 +5 / 金钱 +2   详情=每天登录   变更时间=2026-11-20 11:28
```

实测 vvm2（`bbs.vvm2.cc`，站点名"VV Engine 官方中心"）：签到插件全是「提示信息」页，但积分明细每天都有「每天登录」记录，访问首页当天就多一条。原来那个任务（tpl 36）是**纯假模板**——只从首页读一次积分就叫「签到成功」，一个签到请求都没有。

修好后的三步（模板 36，任务 38 跑通，日志 `最近登录奖励：2026-11-20 11:28｜贡献 5｜金钱 2｜当前积分4319`）：

```jsonc
// ① GET  http://bbs.vvm2.cc/           触发登录奖励；extract jf: "积分:\s*(\d+)"；断言「退出|积分:」在、失败「请先登录|立即登录」
// ② GET  /home.php?mod=spacecp&ac=credit&op=log
//      extract d:  "(\d{4}-\d{2}-\d{2} \d{2}:\d{2})"
//              gx: "贡献\s*<span[^>]*>\s*\+(\d+)"      ← 值被 <span> 包着，不能写成 "贡献 \+(\d+)"
//              jq: "金钱\s*<span[^>]*>\s*\+(\d+)"
//      断言「每天登录」在页面里（证明这条规则还在生效）
// ③ POST api://util/unicode  content=最近登录奖励：{{d}}｜贡献+{{gx}}｜金钱+{{jq}}｜当前积分{{jf}}
```

两个坑：

1. **正则要穿过标签**。原始 HTML 是 `贡献 <span class="xi1">+5</span><br/>金钱 <span class="xi1">+2</span>`，且模板可能用单引号 `class='xi1'`，所以写 `<span[^>]*>`。
2. **首页积分的标记会变**。老模板用的 `class="showmenu">积分: (\d+)` 已经失效（现在挂在 `user-card-general` 里），改模板时用宽一点的 `积分:\s*(\d+)`。

**验证方式**：这类"登录即得"没有签到按钮可按，只能靠积分明细的**最新一行日期是不是今天**来判断真的领到了。定时设在每天固定时段，日志里的日期会跟着变，能一眼看出断没断。

## 二十五、三个「禁用」任务的修复实测：三种典型死法（2026-11-20）

QD 列表里带 `[禁用]` 前缀 = 任务被**停止**（不是名字的一部分），行里状态列写「停止」。修之前先确认是哪一种死法，别一上来就改模板。

| 站 | 表面症状 | 真因 | 处置 |
|---|---|---|---|
| haom2（`bbs.gycq.net`，tpl 31） | `Failed at 1/3 request, HTTP 403: Forbidden` | 站点挂了**自研全站滑动验证**：403 页仅 903 字节，只出现 `slide` 字样 + `/huadong_<hash>.js`，没有 geetest/yidun/dingxiang 等第三方指纹；首页、积分页带 cookie 全 403 | **不可做**（QD 拖不了滑块），保持禁用 |
| glados（`glados.one`，tpl 151） | `Fail assert: {"re":"没有权限"} from failed_asserts` | 站点**改名换域 + 换认证方式**，旧 token/cookie 失效 | 重建模板（见下） |
| sex8.cc（`www.sex8.cc`，tpl 161） | 三次全 `HTTP 599: Connection timed out` | 直连被墙（`Failed to connect after 21s`），**走代理 200**；任务 `_binux_proxy` 为空 | 配代理 + 重建模板 |

### 案例 A：站点改名改版（GLaDOS → Railgun）

- 账号页变成 `railgun.info`，老的 `glados.one` 首页只是品牌落地页，`/auth/login` 直接 404（`Cannot GET /auth/login`），**登录入口在 `/login`（React 页）**。
- 更关键的变化：登录**不再支持密码，只有邮箱验证码**，所以「程序化登录」这条路彻底断掉，只能让用户在抓包窗口里手动登录一次。
- 认证载体从「token（JWT 放 body）」变成 **cookie**（`koa:sess` + `koa:sess.sig`，均 HttpOnly）。旧的 `token` 变量已无用，模板改用 `{{cookie}}`。
- 接口口径：

```
POST /api/user/checkin    Content-Type: application/json, body {}
   首次签到 → {"code":0,"checkedIn":true,"earned":{"2026-11-20":1},"streak":1,"points":0,...}
   重复签到 → {"code":1,"checkedIn":true,"message":"Already checked in today. Come back tomorrow."}
GET  /api/user/points     → {"code":0,"points":"1.0000000000000000","streak":1,"checkedIn":true,...}
GET  /api/user/status     → {"code":0,"data":{"email":...,"leftDays":2,...}}
```

**这里最重要的规矩**：重复签到返回 `code:1` 而不是 `0`，所以**不能拿 `"code":0` 当成功断言**，否则第二天必炸。正确断言是业务字段 `"checkedIn":\s*true`，失败断言写 `没有权限|Unauthorized`。
`points` 是**带引号的字符串**（`"points": "1.0000000000000000"`），extract 用 `"points":\s*"([0-9]+)` 只取整数部分，别原样写进日志（会变成 `1.0000000000000000`）。
日志实测：`已签到｜连续1天｜积分1｜2026-11-20｜Already checked in today. Come back tomorrow.`

### 案例 B：墙内站必须走代理（sex8.cc）

- 直连 `Connection timed out after 30000 ms`，走轮换代理 `http://user:pass@192.168.1.20:7893` 秒回 200 / 42KB。
- 签到接口极简：`POST /plugin.php?id=signin%3Asignin_reg`，body 只有 `ac=regsign`（**不需要 formhash**），返回 `{"status":1,"msg":"签到成功",...}`；**已签到时返回空串 `''`（200、长度 0）**，所以断言只能认 `"is_login":1`，不能认返回文案。
- 积分页 `GET /home.php?mod=spacecp&ac=credit` 的数值写法是 `<li><em> 银币: </em>413 枚</li>`，正则必须写 `银币:\s*</em>\s*(\d+)`（`银币:\s*(\d+)` 匹配不到，中间隔着 `</em>`）。
- 今日奖励明细在表格首行：`<td>银币 <span class="xi1">+3</span></td><td>每日签到奖励</td><td>2026-11-20 11:36</td>`，用 `每日签到奖励</td>\s*<td>([0-9\-: ]{16})` 取时间。
- **轮换出口不影响 Discuz cookie 会话**（实测同一 cookie 跨多个 WARP 出口连续 200），所以墙内 Discuz 站可以直接配轮换代理。

### 案例 C：自造断言把自己坑了（本轮最值得记的一条）

sex8 第一次修完，日志报 `Fail assert: {"re": "请先登录|没有登录|login"} from failed_asserts`，看起来像 cookie 失效。裸打接口发现返回是 `{"status":0,"msg":"今日已签","is_login":1}`——**失败正则里的 `login` 命中了正常字段 `"is_login":1`**。

规矩：**失败断言只写明确的失败措辞**（`请先登录`、`没有登录`、`not_login`、`Unauthorized`），**不要写 `login` 这种泛词**，它会被 `is_login` / `loginhash` / `loginbox` 这类正常字段命中，把一次成功跑成失败。

### 附：抓包 profile 复用会出现旧标签

`capture.py` 只在**端口没被占用**时才会清理会话文件；如果上次浏览器没正常退出、9222 还活着，它就直接复用那个实例，Brave 于是把上次的标签一起恢复出来。处置：先按 `--user-data-dir` 匹配杀干净进程 → 删 `Sessions`/`Current Session`/`Current Tabs` → 再把 `Default/Preferences` 里 `session.restore_on_startup` 设成 `1`（打开新标签页），然后重启抓包。

## 二十六、AI 额度类四站实测（2026-11-20）：token 模式、New API、改版与滑块

「AI 额度类」站点普遍没有独立的签到页，全在控制台/个人页里，且**登录形态差异极大**。这一轮四个站四种死法，全记录如下。

### 案例 A：New API（哈基米 `api.gemai.cc`，tpl 186 / task 181 跑通）

站点是开源面板 **New API**（`<title>New API</title>`，SPA，首页仅 3KB 壳）。这类站全国一大片，口径统一，记住一次就够：

```
GET  /api/status                 公开
GET  /api/user/self              余额/身份，必须带 Cookie + New-Api-User
GET  /api/user/checkin           签到状态：{"data":{"enabled":true,"stats":{"checked_in_today":true,"total_checkins":30,"total_quota":292516100}},"success":true}
POST /api/user/checkin           签到：{"data":{"checkin_date":"2026-11-20","quota_awarded":6794887},"message":"签到成功","success":true}
     · 重复签到 → {"message":"今日已签到","success":false}（HTTP 仍是 200）
```

三条硬规矩：

1. **`New-Api-User: <用户ID>` 头是必须的**。只带 Cookie 会回 `401 {"message":"无权进行此操作，未提供 New-Api-User"}`——很容易误判成 cookie 失效。用户 ID 就是 `/api/user/self` 里的 `id`（实测 12345）。模板里做成 `uid` 变量。
2. **成功断言要同时认两态**：`"success":true|今日已签到`。写死 `"success":true` 第二天必炸（重复签到返回 false）。
3. **`quota` 单位是 500000 = ¥1**。`6794887 / 500000 = 13.59`。整数拼接取两位小数的写法见下面「日志表达式三坑」。

代理：`api.gemai.cc` 解析到 `x.x.x.x`（香港），**墙内直连一律 `Recv failure`/`ERR_CONNECTION_ABORTED`**（浏览器、curl、QD 服务器三方一致），必须给任务配 `_binux_proxy`。同站 `gemai.cc`、`tool.gemai.cc` 直连正常，只有 api 子域被断——所以别用「网站打不开」判定站点已死，先分别测各个子域。

**优先做账号密码模式，别一上来就抓 cookie**（实测 2026-11-20 把 tpl 186 从 cookie 改成密码，任务 181 直接跑通）：

```
GET  /api/status    先看开关：password_login_enabled / turnstile_check / email_verification
POST /api/user/login   {"username","password"}（JSON）
     → 200 {"data":{"id":12345,"username":"your_name","role":1},"success":true}
     → 200 {"message":"Username or password is incorrect, or user has been banned","success":false}
     同时 Set-Cookie: session=...; HttpOnly; Max-Age=2592000（30 天）
```

三条要点：

1. **`username` 填邮箱也能登**（`you@example.com`），不是非得填过显示名 `your_name`；但密码错时返回同一句话，别拿它当"接口不通"。
2. **QD 步骤之间会自动共享 Set-Cookie**。login 那步拿到的 `session` 会被后续步骤自动带上，**不需要**把 cookie 当变量传，也**不需要**在 header 里手写 `Cookie`。模板因此可以是 4 步纯自动：login（extract `uid` = `"id":(\d+)`）→ checkin（头 `New-Api-User: {{uid}}`）→ self → log。用户再也不用开浏览器抓 cookie，也不再受"cookie 过期要重抓"的折磨。
3. **`from` 只有 `status` / `content`**，取不到响应头，所以「从 Set-Cookie 抠值」这个思路本身不成立；能不能用密码模式，完全取决于站点是否开了 `password_login_enabled` 且 `turnstile_check` 为 false。

判据一句话：`/api/status` 里 `password_login_enabled:true` + `turnstile_check:false` ⇒ 先问用户要密码做全自动；只有这条不成立（或无密码登录）才退回 cookie 模式。


### 案例 B：token 模式（欧亿 AI `ai8.rcouyi.com`，tpl 187 / task 180 跑通）

登录链路实测：

```
POST /api/user/captcha/action      {"height":36,"width":100} → {"data":{"id":"...","image":"data:image/jpeg;base64,..."}}
POST /api/user/captcha/action/ver  {"id":"...","x":204,"y":5} → {"code":0,"data":true}
POST /api/user/login               {"account","password","code":"","registrationCode":"","captcha":"1","captchaId":"<id>",...} → {"data":{"token":...}}
POST /api/gift_sign                Authorization: <token>，body {} → {"code":0,"data":{"integral":6,...}}
     · 重复签到 → {"code":1,"data":null,"msg":"今日已签到"}
```

`captcha/action` 是**点选式图形验证码**（提交 x/y 坐标），QD 和脚本都不可能解；探测 9 个常见 captcha 路径全 404，说明是站内自研。**结论：这款站只能 token 模式**——开窗让用户登录一次，从 localStorage 取 token 填进任务变量。

token 藏在 zustand/pinia 的持久化键里：`localStorage.userStore` 的 JSON 结构是 `{auth:{token,email,...}, info:{...}, balance, ...}`，token 在 **`auth.token`**（245 字符）。直接 `localStorage.getItem('token')` 返回 null，`Object.keys(localStorage)` 只有 `userStore` 一个键——**先打印键名、再把 JSON.parse 后的键名打出来，不要盲猜扁平键**。

### 案例 C：站点改版，签到功能没了（边界 AI、文心一格）

| 站 | 证据 | 结论 |
|---|---|---|
| 边界 AI `ai1foo.com` | token 有效（`POST /api/v1/user/points` 返回 `{"code":200,"data":{"points":20}}`），但 `POST /api/v2/user/signin/do` 固定 `{"code":400,"msg":"活动已结束"}` | 活动下线，删模板 |
| 文心一格 `yige.baidu.com` | 整站 301 → `wenxin.baidu.com`（百度文心助手），首页 11KB，`签到×0 电量×0 积分×0 领取×0`；登录还触发 `login_force_verify` + `err_no=120021`；抓包只有 passport 与 `xlab.baidu.com/jnmq` 加密网关 | 签到功能随改版消失，删模板 |

**「改版合并」的判定要点**：域名同域跳转 + 新站首页关键词全 0 + 抓包里没有任何 `sign/checkin/task/point` 请求。别因为「用户说登进去了」就以为功能还在。

### 案例 D：签到被行为验证码挡住（LinkAI `link-ai.tech`，tpl 188 已删）

新版 LinkAI 已取消账号密码登录（只有微信/手机验证码），且签到前会弹「请完成安全验证 / 向右滑动完成验证」：

```
POST /api/captcha/get                  → {"repCode":"0000","repData":{...}}   ← aj-captcha 行为验证
GET  /api/chat/web/app/user/sign/in    → {"success":false,"code":870,"message":"签到失败"}   ← 不带验证票据一律 870
```

登录态是 `localStorage.token`（175 字符 JWT）；积分任务列表 `GET /api/chat/web/app/user/growth/task/list`。**签到不可自动化**，和 gycq 全站滑块同类，判死后直接删模板。

顺带值得记的**新手任务奖励口径**（这类 AI 站的积分玩法固定）：创建云端超级 AI 助理 +200 / 发送第一次对话 +300 / 接入 IM +600，创建后试用期直接延长 1~3 天；「每日签到」是随机积分，但基本都挂验证码。

### 日志表达式三坑（`api://util/unicode`，实测踩爆两次）

1. **表达式里不能出现中文引号**。写 `{{message|default("成功",true)}}` 时，如果中文被 `quote()` 编码过，引号也变成 `%22`，Jinja 里就成了 `default(%22成功%22)` → **HTTP 500 渲染失败**。要么别用字符串默认值（成功态 message 本来就有值），要么把引号留在未编码的原样。
2. **渲染后出现中文会 ASCII 报错**。`'ascii' codec can't encode characters in position 101-105` = 表达式渲染出的中文没 urlencode。变量进 URL 一律 `{{message|urlencode}}`。
3. **`round(2)` 对 Decimal 报 TypeError**（`type str doesn't define __round__`）；`divide()` 出来的是 6 位小数（`663.660000`）。金额用整数拼接，别用 round / format：

```jinja
{{int(divide(quota,500000))}}.{{int(divide(sub(quota,multiply(int(divide(quota,500000)),500000)),5000))}}
```

另外 `¥`（U+00A5）经 `quote()` 后会被 unicode 接口二次解码成 `Â¥`，日志里**直接写「元」**最省事。

### 取 cookie 的正确姿势

`Network.getAllCookies` 在没 `Network.enable` 的独立连接上会返回 `{"error":...}`（直接取 `result["cookies"]` 会 KeyError）。改用它：

```
Storage.getCookies  (无需 enable，返回 result.cookies，含 HttpOnly)
```

用法：抓包 window 关掉后 cookie 仍留在 profile 目录里 → 用同一 `--profile` 再开一次浏览器（`--stop-file` 不建就不会录），连 CDP 取 cookie，取完 `close_port()` 收窗。

## 二十七、百度系 htj 活动站：读接口能通，写签到被 8001 风控挡住（库库AI 实测，判定不可做）

站点：`kuku.baidu.com` 库库AI，签到活动页 `/operation/activitys/kukuPcSignAct/main`（独立 iframe 前端，脚本在 `staticplat.cdn.bcebos.com/kuku/js/`，路由懒加载 chunk 339/959）。

**接口族**（同源 `/act/v2/`）：

```
POST /act/v2/kukuai30/homepage?tid=<id>          读签到日历（不带风控参数，cookie 即可）
POST /act/v2/kukuai30/rewardtips?tid=<id>         读余额 / 抽奖次数
POST /act/v2/kukuai30/signin?tid=<id>&hjs=1&aid=<aid>&ev=sign
       &jt=<编码串>&jsToken=<hex>&js_env=h5&app=universe&clienttype=400   ← 写签到
POST https://xlab.baidu.com/nop/jnmq.php          前置挑战：body p=<hex>，回 {"o":0,"s":"<base64>"}
/api/taskscore/tasklist、/api/taskscore/tasksave  任务积分
/api/genflowpro/activity/invitecode|invitecount   邀请
```

**认证**：请求头没有 Authorization，全靠 cookie（百度系除 BDUSS 外还带 `XFI/XFCS/XFT/ndut_fmt/ab_jid` 等风控 cookie）。cookie 偏短：同一份裸打 homepage 就回 `errno:-6 账户已过期，重新登陆`。

**风控判定（不可做的硬证据）**：

- 写签到被 htj 模块强制加参：`jt`、`jsToken`、`hjs/aid/ev`。前端模块开关 `needJsToken/needHtjParams/needRands/needFsc` 全开，带 `_verifyPassCount` 验证计数和挑战弹窗 `passMod_dialog`。
- 裸打验证（真实 cookie）：不带 `jt/jsToken` 调 signin → `errno 8001 账号异常，无法参与活动`（HTJ_ERROR）；带上旧 jsToken 仍 8001。错误码对照：`8001` HTJ_ERROR、`8002` JSTOKEN_ERROR、`8011/8024` 频繁、`-6` 未登录。
- `jsToken` 挂在 `window.jsToken`，由 nd_bundle 在浏览器运行时生成，**页面刷新后就是 null**；QD 模板引擎没有浏览器环境，拿不到。
- `jt` 前缀 `30$CODED--v30`，本地算法是 `btoa(`${__bid_n}|${location.href}|${Date.now()}|${t}`)` 再按 `r%32` 移位编码——看着能纯 Python 复刻，但末段 `t` 来自挑战回调（兜底串 `dfxaf3 failed to load`），**不过挑战就拿不到 `t`，编码再对也没用**；服务端还同时校验 jsToken 与 htj 验证票。别去抄这个编码。

**识别套路**：

1. 静态先下活动页入口 JS 和懒加载 chunk，搜 `/act/v2/`、`/api/genflowpro/`、`xlab.baidu.com/nop`；读接口、写接口分开列。
2. 读接口（homepage / rewardtips）不带风控参数能 200，**不代表写接口能做**——必须裸打写签到接口看 errno。
3. 见到 `jt=30$CODED--`、`jsToken=`、`xlab.../nop/jnmq.php`、`needHtjParams`、错误码 8001/8002，即判「浏览器指纹 / 挑战类，QD 不可做」。
4. 这类站只有真浏览器兜底（常驻浏览器 + 计划任务）才有机会自动过挑战；cookie 时效短，动手前先确认登录态保持得住。

## 复核清单

改完模板，按顺序确认：

1. `doctor --tpl <id>` 四行全 `[OK]`
2. 浏览器刷新「新建任务」页，输入框在
3. 真跑一次（`run` 或页面点测试），日志有内容
4. 日志里的值确实来自本次执行（余额、连签这类数字会变）
