# 从抓包推接口

读的对象是 `summarize.py` 的输出，不是原始 HAR。原始 HAR 动辄几万行，上下文吃不起。

## 一、先切三类请求

| 类别 | 特征 | 处理 |
|---|---|---|
| 静态资源 | `.js/.css/.png`、`_resourceType` 是 image/font/media | 丢掉，capture 已默认剔 |
| 页面/跳转 | HTML、302 链、SSO 回跳 | 多数不进模板，除非登录靠表单提交 |
| 接口 | `application/json`、返回结构体、`/api/` 路径 | 候选 |

页面类请求（HTML）不能进模板：QD 里跑就是白拿一页 HTML，对签到毫无用处，还会把 cookie 搅乱。

## 二、登录接口的四个判据

1. 方法是 POST
2. 路径含 `login / signin / auth / passport / token`
3. 请求体带账号密码字段（`username/password`、`email/passwd`、或表单 `loginsubmit=yes`）
4. 响应 200/201 且返回里有长字符串或 `Set-Cookie`

满足 3 条以上基本就是它。抓包里常见**多段式登录**（先取盐/公钥再提交），那种要按顺序两步写，别只抄最后一步。

## 三、认证载体的三种形态

| 形态 | 抓包里的样子 | spec 怎么写 |
|---|---|---|
| Bearer token | 后续请求 `Authorization: Bearer eyJ...` | 上一步 `extract` 出 token，头部写 `Bearer {{token}}` |
| Cookie 会话 | 登录响应 `Set-Cookie: sid=...`，后续请求 `Cookie:` | 抓包里的 Cookie 头整条保留？**不行**，换成动态提取：登录步 `extract` 出关键 cookie 值，用 `Cookie: sid={{sid}}` |
| 双 token | 同时有 `access_token` 和 `refresh_token`，短的那个过期快 | 优先用有效期长的；只用一个就够的话别多提取 |

`summarize.py` 的「候选凭证」段会直接告诉你：哪个响应发了 token、这个值后来被第几条请求带上。看到「→ 被第 5 条使用」，就说明第 5 条靠它认证。

## 四、签到接口的判据

- 在登录之后，且带认证头
- 返回体里有 `ok / success / alreadySigned / coins / points / balance / streak / days`
- 有些站签到藏在「浏览页面即自动加」的接口里（比如每天登录就送币），那就找登录响应之后的第一个写着 `reward / bonus / daily` 的请求

**找不到签到接口的常见原因**：
- 签到是点按钮触发的前端逻辑 → 抓包时用户必须真的点一次
- 签到在页面加载里静默发生 → 用户刷新一次首页就会出现在抓包里
- 站点压根没有签到（只是登录加积分）→ 那就只做登录步，日志写「今日登录完成」

## 五、写 spec 的取舍

- **步骤越少越好**。3–4 步是常态，超过 6 步先想能不能砍。
- **断言用状态码**。内容断言容易因文案改动挂掉，除非要区分「已签到」。
- **每个 extract 都要后面用得上**，否则删掉，减少变量表噪音。
- **日志正文写结果不写过程**：`签到成功｜余额：{{balance}}` 比 `第3步完成` 有用得多。
- 需要区分「今天已签过」时，在签到步 `extract` 一个布尔（`alreadySigned`），日志用 `{% if alreadySigned == 'true' %}今日已签{% else %}签到成功{% endif %}`。

## 六、拿不准时的验证顺序

1. 先用 `curl` 把登录接口手打一遍，确认参数名和返回结构（别在 QD 里盲试）
2. 再 `build_tpl.py --check`，看结构
3. 再 `qd.py run`，看真实输出
4. 最后看日志渲染出来的中文句子对不对

跳过前两步直接导 QD，问题会被埋进服务端，排查成本翻倍。
