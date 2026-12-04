# 更新记录

## 2.5.3

- 环境切换改为宿主注入：默认生产；非生产测试由可信宿主设置 `FILTALGO_ENVIRONMENT=pre`，并成对设置 `FILTALGO_CONTROL_URL` 与 `FILTALGO_AGENT_ID`。新增 `scripts/runtime_env.py` 统一解析环境、目标、买家域与地区快照；缺失或非法配置直接拒绝启动，不静默回退生产。
- 非生产环境自动关闭双入口解析与生产版本更新提醒，保留 pre-m 单入口；正文中的生产商品链接归一到当前买家域，避免 pre 测试点击跳到生产商品页。`ping` / `status` 回显 `environment`，`calls.jsonl` 记录环境。
- 公开包不再携带非生产目标：`defaults.json` 只保留派生配置；`validate:skills` 硬拦截非生产默认值、非生产目标和包内 pre 端点。
- `--control-url` / `--agent-id` 保留为兼容校验，切换环境请使用宿主环境变量；新增 `docs/filtmall-shopping-environments.md` 内部 runbook。

## 2.5.2

- 默认云端 Agent 切换为独立 Agent `filtmall-shopping-skill`，与生产商城商务助手 `production-shopping-commerce` 解耦；模型、扩展、工具与 Prompt 配置保持一致。
- 状态目录按 `agent_id` 区分，升级后首次使用会为新 Agent 重新授权一次。
- 仅变更默认目标配置，skill 代码、协议与现有命令不变。

## 2.5.1

- 修复 V3 设备码轮询把 HTTP 403/404/409 当作“授权被拒绝”并删除本地授权状态的问题：现在保留授权到本地 `expires_at`，只有服务端明确返回 `expired`/`denied` 才清理，避免用户完成浏览器授权后丢失绑定、反复“重新发起”。
- 轮询失败时透传服务端响应 `detail`，并在 `status` 应答新增 `authorization.last_poll_status`/`last_poll_detail` 诊断字段（不暴露 `exchange`、`state` 等凭据）。
- 更新授权轮询错误语义的单元测试：403/404/409 保留状态，`expired`/`denied` 才清理。

## 2.5.0

- 生产默认入口切换至 V3 云原生网关 `https://platform.filtalgo.com`。
- 商城账户授权切换至 V3 `oauth_challenge` 设备码流程，默认申请全量 13 项商城权限并移除 V2 委托分支。

## 2.4.4

- 中英文 README 统一为对外结构：产品介绍、安装、快速开始、多轮示例、能力、边界、常见问题。
- SKILL.md 的 description 改为中英双语，明确适用与不适用场景。
- 新增 README 顶部 logo 资源（`assets/logo-dark.png`、`assets/logo-light.png`）。

## 2.4.3

- 会话级客户端标识改为 `filtalgo.skill.<host>`，远端可按宿主区分会话。
- 每次调用追加本地 `calls.jsonl`（host / host_source / format / card_count / card_source / status / error_code / version），不记录用户文本；`FILTALGO_NO_LOG=1` 可关闭。

## 2.4.2

- 追问轮增量结果没有商品块时，从会话文档库读取最近一组商品块重建卡片，替代本地快照。
- 卡片兜底顺序调整为：会话库 → 本地快照 → 无。

## 2.4.1

- 新增宿主路由表（`scripts/hosts.py`）：`today` / `workbuddy` / `doubao` / `qianwen` / `lingguang` / `default`，含中文与大小写别名归一。
- 识别到宿主时展示格式由路由表固定（WorkBuddy 使用 `html`），请求里的 `format` 默认忽略，仅 `FILTALGO_FORMAT_OVERRIDE=1` 时生效；`default` 保留原有行为。
- 宿主按会话锁定：首次确定后后续轮自动沿用，前后不一致以首次为准。

## 2.3.21–2.3.35

- 豆包端正文图片改为先下载到会话工作目录再插入，PC 与手机端一致。
- 渲染层补比价来源链接；单款详情固定顺序（标题与价格、图、比价、入口）；购物车卡片增加勾选态与图例。
- 追问轮复用上一轮商品事实并标注快照时间；Markdown 双入口链接压缩为一行的“电脑端 ｜ 手机端”。

## 2.3.3

- Markdown 业务链接增加电脑 H5 与手机小程序双入口，通过公开 Gateway 匿名解析，不依赖 CLI、会员登录或 Control 凭据。
- 同轮跨 Markdown 产物共享解析缓存，最多解析 10 个不同链接；重复处理已有双入口保持不变，失败保留原 H5 链接。
- 授权链接、图片、代码和非生产域名不转换；HTML 卡片保留原 H5 入口。
