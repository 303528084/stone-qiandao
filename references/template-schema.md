# QD 模板数据结构

## 一层关系

QD 每个模板（`tpl` 表一行）主键是 **tplid**，同一 `tplid` 可以有多个任务（`task` 表），任务共享模板、各自存变量值。

模板记录里几个关键字段：

| 字段 | 含义 | 谁写它 |
|---|---|---|
| `sitename` / `siteurl` | 网站名、地址 | 保存时提交的 `setting` |
| `note` | 模板说明，新建任务页顶部那个蓝框 | `setting.note` |
| `har` | 抓包原始数据（加密存） | 保存时提交的 `har` |
| `tpl` | 真正执行用的请求数组（加密存） | 服务端由前端算好后提交 |
| `variables` | 变量名数组，**决定新建任务页有没有输入框** | 保存时服务端扫描得出 |
| `init_env` | 变量默认值（来自 `{{ x \| default("v") }}`） | 同上 |

## 两种 HAR 写法，别搞混

**tpl 风格**（`tpl` 字段、社区模板 json 用这个）：

```json
{"comment": "xxx",
 "request": {"method": "POST", "url": "...", "headers": [{"name": "..", "value": ".."}],
             "cookies": [], "data": "{\"username\":\"{{username}}\"}", "mimeType": "application/json"},
 "rule": {"success_asserts": [...], "failed_asserts": [...], "extract_variables": [...]}}
```

**HAR 风格**（QD 编辑器读写的 `har` 用这个，断言在 entry 顶层）：

```json
{"comment": "xxx", "checked": true,
 "request": {"method": "POST", "url": "..",
             "headers": [{"name": "..", "value": "..", "checked": true}],
             "cookies": [], "postData": {"text": "...", "mimeType": ".."}},
 "success_asserts": [...], "failed_asserts": [...], "extract_variables": [...]}
```

`entry_list.js` 的 `har2tpl()` 只读顶层 `success_asserts / failed_asserts / extract_variables`，
以及 `x.checked` 为真的 headers/cookies。**把断言套在 `rule` 里交给编辑器，就会整段丢失。**
`scripts/qd.py` 的 `flatten()` 与 `har2tpl()` 就是这两个函数的等价实现。

## 变量怎么变成输入框

`HARSave`（`POST /tpl/<id>/save`）里做四件事：

1. `variables = get_variables(tpl)`
2. `init_env =` 扫 `{{ x|default("...") }}` 的默认值
3. 两个都 `json.dumps` 后入库
4. `task_new_var.html` 渲染时 `{% for var in variables %}` 生成 input

`get_variables` 的规则（逐条 request 扫描 `method / url / data / header name / header value / cookie name/value`）：

- 收集所有 `{{ 标识符 }}`
- 减去 jinja 内置过滤器名（`md5`、`a2b_base64`、`random` 之类）
- 减去 `loop_*` 系列
- 减去**前面步骤 `extract_variables` 已经提取过的名字**

所以顺序很关键：`{{access_token}}` 只在前一步提取过之后才不会被当成用户输入。

`varname_format()` 还会把 `username` 显示成「用户名」、`password` 显示成「密码」、`cookie` 显示成「Cookies（点击获取）」。
看到英文原名说明变量名不符合这几个约定。

## 日志只有 `__log__`

任务结束后日志取的就是 `new_env["variables"]["__log__"]`，没有它日志为空，跟成败无关。

标准做法：末步用 `api://util/unicode` 把几个提取值拼成一句话，再把它抽出来：

```json
{"comment": "输出可读结果",
 "request": {"method": "POST", "url": "api://util/unicode", "headers": [],
             "data": "html_unescape=false&content=结果｜{% if alreadySigned == 'true' %}今日此前已签{% else %}签到成功{% endif %}｜余额：{{balance}}"},
 "rule": {"success_asserts": [{"re": "\"状态\": \"200\"", "from": "content"}],
          "extract_variables": [{"name": "__log__", "re": "\"转换后\": \"(.*?)\"", "from": "content"}]}}
```

`api://util/unicode` 的返回是**多行** pretty JSON：

```json
{
"转换后": "...",
"状态": "200"
}
```

所以正则必须 `(?s)` 或限定在引号内 `"(.*?)"`；用 `(.*)` 只会抓到第一行的 `{`。

## 常用 `api://` 接口

| url | 作用 | 返回 |
|---|---|---|
| `api://util/unicode` | 转义还原 + 拼日志 | `{"转换后": "...", "状态": "200"}` |
| `api://util/string/replace` | 字符串替换 | 同上结构 |
| `api://util/delay/<秒>` | 延时，伪装间隔 | 简单响应 |

## 断言与提取字段

```json
"success_asserts": [{"re": "200", "from": "status"}]
"failed_asserts":  [{"re": "401", "from": "status"}, {"re": "Unauthorized", "from": "content"}]
"extract_variables": [{"name": "access_token", "re": "(?<=\"access_token\":\")[^\"]+", "from": "content"}]
```

`from` 只有 `status` / `content` 两个取值。提取用 Python `re`，支持 `(?s)` 等内联标志。
