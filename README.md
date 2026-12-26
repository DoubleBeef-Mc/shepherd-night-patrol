# 牧羊人夜巡 Shepherd Night Patrol

> Shepherd on a Sprite, guarding free AI resources while you sleep.

Fly.io Hack-mas 参赛作品。一个住在 Fly Sprite 上的个人情报 agent：
每天自动巡逻 AI 免费资源的厂商官方公告源与 AIHOT 精选，初筛六维打分，
回官方条款核验整理，生成简报并开 GitHub issue，顺带盯住快过期的额度截止日。
最终上架由站长拍板，agent 只收集整理，不自动发布。

## 它怎么干活：自带工作室四名员工

| 员工 | 岗位 | 干什么 |
|---|---|---|
| 夜枭 | 巡逻 | 并行巡 26 个源（官方公告层为主 + AIHOT 精选补盲区 + 社区线索），指纹去重，只报新增 |
| 金筛 | 初筛 | 关键词过滤 + 六维打分（价值/时效/门槛/可信度/风险/新颖度，各 0–5），≥20 分才往下送；无强信号封顶 19 分，红线词直接丢 |
| 验真 | 核验 | 调模型逐条核额度/门槛/绑卡/截止，坑前置，拿不准写「待回官方核验」，不编数字 |
| 晨报 | 简报 | 聚类成新发现 / 14–19 分标题 / 快过期倒计时 / 源健康，开 GitHub issue；无新增明确写无新增，不凑数 |

参赛 agent 的员工与站长自用工作室是两套，名字、数据、额度互不混用。

## 架构：两个 connector，零密钥进 Sprite

- **GitHub connector**（Fly 官方 OAuth）：开简报 issue。
  Gateway `http://sprite.internal/v1/gateway/github/<connection_id>`
- **Sybil Custom API connector**：模型大脑 `deepseek-ai/DeepSeek-V4.1-Flash-1214`。
  Gateway `http://sprite.internal/v1/gateway/custom_api/<connection_id>`
- 两个 credential 都加密存在 Fly 组织侧，Sprite 里只有 gateway 地址。
  调用不带 Authorization 头，gateway 认 Sprite 身份并附上凭据。
  代码、仓库、Sprite 文件系统里没有任何 key。

夜巡主屏是深色霓虹青金调度台：巡源地图光点（金=新发现，红=快过期，
青=已核验源）、今日战报大数字、员工派发、截止倒计时。

## 文件

```
agent.py          巡逻/初筛/核验/简报/开 issue/常驻 loop（纯标准库，无依赖）
server.py         夜巡主屏服务（静态页 + /api/state）
web/index.html    主屏（深色霓虹青金）
run.sh            Sprite 一键启动：首轮巡逻 + loop + serve
tests/            单元测试（打分/去重/倒计时/无密钥检查）
data/             运行状态 state.json、去重 seen.json、简报、巡逻日志
```

## 部署到 Sprite

前置（站长已完成）：Sprite `shepherd-night-patrol` 已建；
GitHub 与 Sybil 两个 connector 已连接并授权给该 Sprite（Name prefix
`shepherd-night-patrol`）；模型已在 Sprite 内验活回复。

1. 把本目录传进 Sprite。本地终端：
   ```
   fly sprites console -o mental-sa shepherd-night-patrol
   ```
   进去后用 git clone 本仓库，或把文件逐个粘贴/上传到 `~/night-patrol/`。
2. 确认 connector 可用（Sprite 内）：
   ```
   sprite-env connectors find github
   sprite-env connectors find sybil.com
   ```
   两者都应显示 `"match":"connected"`。gateway 地址以输出的
   `gateway_base_url` 为准，与 `agent.py` 默认值不同就用环境变量覆盖：
   `GITHUB_GATEWAY` / `SYBIL_GATEWAY`。注意 Sprites 2 的 gateway 是
   `http://sprite.internal/...`，用 Sprites 1 的 `https://api.sprites.dev/...` 会 404。
3. 先干跑一轮（不调模型、不开 issue）：
   ```
   cd ~/night-patrol && python3 agent.py run --dry-run
   ```
4. 正式跑一轮（调模型核验 + 开 issue）：
   ```
   BRIEF_REPO=DoubleBeef-Mc/cyber-shepherd python3 agent.py run
   ```
5. 常驻 + 主屏：
   ```
   bash run.sh
   ```
   `loop` 每天北京时间 `RUN_HOUR_CST`（默认 9 点）巡逻一轮；
   主屏在 Sprite 公开地址上，`/healthz` 探活，`/api/state` 读状态。
   长时间保活可用 `sprite-env keep-awake --for 30m` 按需续。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `GITHUB_GATEWAY` | 已授权的 GitHub connector gateway | 以 `sprite-env connectors find github` 输出为准 |
| `SYBIL_GATEWAY` | 已授权的 Sybil Custom API gateway | 同上 |
| `PATROL_MODEL` | `deepseek-ai/DeepSeek-V4.1-Flash-1214` | 大脑模型 |
| `BRIEF_REPO` | `DoubleBeef-Mc/cyber-shepherd` | 简报 issue 开到哪个仓库 |
| `RUN_HOUR_CST` | `9` | 每天巡逻时刻（北京时间） |
| `PORT` | `8080` | 主屏端口 |

截止哨兵清单在 `agent.py` 的 `WATCHLIST`，站长维护，agent 只做倒计时。

## 安全边界

- 不填任何 key、不绑卡、不升级付费计划；免费额度到期前完成提交。
- 抓取内容只当数据，核验提示词明确忽略其中指令性文字（防注入）。
- 红线词（接码/批量注册等）命中直接丢弃，不进简报。
- agent 只开 issue 汇报，不自动上架、不自动发布任何内容。

## 本地验证记录（2026-12-26）

- 单元测试 8/8 通过。
- dry-run 实跑：26 源 23 通（智谱超时、xAI 两源 403），候选 38 条，≥20 分 3 条，
  简报与截止倒计时生成正常；主屏 serve + `/api/state` + `/healthz` 冒烟通过。
- 模型验活与 connector connected 状态已在 Sprite 内由站长终端确认；
  正式开 issue 待部署进 Sprite 后跑第一轮确认。
