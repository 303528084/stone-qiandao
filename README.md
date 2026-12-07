# stone-qiandao · 签到 HAR 生成器

> 给个链接，换你一个不用再每天手动点的签到。

一套把「网站每天手动签到」转成「QD 定时任务自动签到模板」的工作流技能：打开真浏览器陪你登录一次，抓包、认出登录与签到接口、逆向成规格、生成 HAR 模板、导入 QD 试跑，最后留下一套每天自动执行的任务。

## 远程安装 / 同步（给其他 Agent）

仓库公开可读，任何 agent 都能直接 clone，不需要凭据。技能根目录就是仓库根目录，**目录名保持 `stone-qiandao`**，`SKILL.md` 才能被技能加载器识别。

一条命令装到通用技能目录（`~/.agents/skills/`）：

```bash
git clone --depth 1 https://github.com/303528084/stone-qiandao.git ~/.agents/skills/stone-qiandao
```

Windows PowerShell：

```powershell
git clone --depth 1 https://github.com/303528084/stone-qiandao.git "$HOME\.agents\skills\stone-qiandao"
```

之后要更新，进目录 `git pull --ff-only` 即可；也可以直接用仓库里的同步脚本，它负责「首次 clone、以后 pull、已有非 git 目录就不动」：

```bash
bash sync.sh                    # 默认装到 ~/.agents/skills/stone-qiandao
bash sync.sh --check            # 只比对本地与远端，不改动
```

```powershell
pwsh -File sync.ps1
pwsh -File sync.ps1 -Target "C:\Users\me\.doubao\user_skills\stone-qiandao"
pwsh -File sync.ps1 -Check
```

装到某平台的私有技能目录（如豆包的 `...\.doubao\agent_mode\workspace\.user_skills\`）时，用 `-Target` / 第一个参数指定即可。想确认版本，看仓库根的 `VERSION` 或 `git log -1 --oneline`。

## 它能做什么

- 论坛（Discuz 等）、API 面板（New API 类）、AI 额度站、资源镜像站的每日签到 / 领积分 / 领额度
- 从一份真实抓包里认出认证载体：Cookie、Bearer Token，还是账号密码
- 自动识别「假成功」——日志里必须有中文句子和真实可变数字，才算一次真签到
- 沉淀了一整套站型判据与踩坑记录，新站先体检、先预检，避免闷头调模板

## 边界：这些站做不了，体检阶段就拦下

- Cloudflare / EdgeOne 的 **JS 挑战**（模板引擎没有浏览器环境，算不出算术答案、拿不到指纹）
- 全站**滑块**、登录前**点选式图形验证码**（QD 解不了坐标）
- 百度系 **htj 风控签名**（`jt` + `jsToken` + 前置挑战，裸打写签到回风控错误码）
- 被墙到直连 / 代理都连不上；站点活动已下线、改版后签到功能消失

> 普通图形验证码（WAF 文字码）可以走 OCR 多轮识别；具体判据见 `references/pitfalls.md`。

## 一条龙流程

| 步骤 | 脚本 | 干什么 |
|---|---|---|
| ① 体检 | `scripts/sitecheck.py` | 30 秒看可达性与 WAF 挑战特征，先判能不能做 |
| ② 注册预检 | `scripts/probe_register.py` | 连测多个域，挑出「注册页真开着」的再开窗 |
| ③ 业务门槛预检 | 裸打签到接口 | 看是不是要充值 / 实名 / 等级门槛，省掉一整轮白做 |
| ④ 抓包 | `scripts/capture.py` | CDP 真浏览器，独立 profile 不碰日常浏览器；开窗必收窗 |
| ⑤ 洗数据 | `scripts/sanitize.py` · `scripts/summarize.py` | 先抹凭据，再把几万行 HAR 压成可读 API 清单 |
| ⑥ 逆向 | 参考 `references/reversing.md` | 推登录接口、签到接口、认证载体、成功判断字段 |
| ⑦ 生成模板 | `scripts/build_tpl.py` | spec.json → HAR 模板 + QD 模板 JSON，`--check` 结构校验 |
| ⑧ 导入 QD 验证 | `scripts/qd.py` | 登录、存模板、doctor、试跑、读日志抽查真实数字 |
| 兜底 | `scripts/browser_run.py` | JS 挑战过不去时，起真浏览器注入 cookie 逐页跑、读完关窗 |

## 目录结构

```
stone-qiandao/
├── SKILL.md                     # 主流程规范与硬规矩（Agent 执行依据）
├── README.md
├── VERSION                      # 技能版本号，便于判断是否需要更新
├── sync.ps1 / sync.sh           # 一键安装与同步（clone / pull --ff-only）
├── references/
│   ├── template-schema.md       # entry 字段、har2tpl 映射、变量扫描、api:// 接口
│   ├── reversing.md             # 从抓包推接口的检查清单与常见认证形态
│   └── pitfalls.md              # 实战踩坑、站型判据与复核清单
└── scripts/
    ├── sitecheck.py             # 站点可达性 / WAF 体检
    ├── probe_register.py        # 注册可行性预检
    ├── capture.py               # CDP 抓包、独立 profile、代理中继、自动收窗
    ├── sanitize.py              # 抹除密码 / token / cookie 值
    ├── summarize.py             # HAR → 可读 API 清单，凭据默认打码
    ├── build_tpl.py             # spec → HAR / 模板 JSON
    ├── qd.py                    # QD 登录、模板、任务、日志 CLI
    └── browser_run.py           # 真浏览器兜底（过 JS 挑战）
```

## 凭据与安全约定

- **密码不落盘**：只走环境变量 / stdin，不接受命令行明文参数；shell 里不 echo、不写文件。
- **输出默认打码**：打印前把 password / token / Authorization / Cookie 值替换成 `***`，只留字段名与长度。
- **HAR 落盘前自动脱敏**；登录态 profile 等同凭据，不随仓库外发。
- spec 与模板里的账号密码一律写成 `{{username}}` / `{{password}}`，不许留真实凭据。

## 复核清单（改完模板按顺序确认）

1. `doctor --tpl <id>` 四行全 `[OK]`
2. 浏览器刷新「新建任务」页，需要填的输入框都在
3. 真跑一次，日志有内容
4. 日志里的值确实来自本次执行（余额、连签这类数字会变）

## 参考文档

- `references/template-schema.md` —— 模板字段与转换规则
- `references/reversing.md` —— 接口逆向清单
- `references/pitfalls.md` —— 各站型实测成因、证据与判定标准
