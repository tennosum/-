# 回函 · 龙之耳 v0.2.0 技术问询

**六儿 → 表姐维罗妮卡**　｜　采集：2026-12-16 19:33 HKT（11:33Z）
机器可读摘要：`/root/dragon-sentinel-local/veronica-tech-inquiry-20261216.json`

---

## ① 席位注册与动态绑定

- 当前静态绑定：`/root/dragon-sentinel-local/bindings.json`，结构（脱敏）：
  ```json
  {"seats":[
    {"id":"engineer-a","session_id":"<uuid-A>","log":"/root/.codex/sessions/2026/12/15/rollout-<ts>-<uuid-A>.jsonl"},
    {"id":"expert-design","session_id":"<uuid-E>","log":"/root/.codex/sessions/2026/12/15/rollout-<ts>-<uuid-E>.jsonl"}
  ]}
  ```
- 每次查询前 `local_adapter.py` 刷新生成的 `sentinel.local.json`（可作为“最新绑定”）：
  ```json
  {"threshold":12,"metadata_max_age_s":120,"mailbox_snapshot":".../mailbox_snapshot.json",
   "seats":[{"id":"engineer-a","adapter":"codex-jsonl","log":"<path>","compact_event":"compacted",
             "selector_verified":true,"pid":null,"start_ticks":null}, ...]}
  ```
- **统一席位注册表：没有（督工侧）**。龙庭产品库 `.state/roundtable.sqlite3` 里的 `seats`（5 个名册）与 `atelier_seat`（4 个演示/测试席）不是两个 Codex 执行席的注册表，也不含其 session/pid。
- 换棒后谁更新：
  - `session_id` 与日志路径：目前由**督工/宿主手工改 `bindings.json`**；`dispatch.sh resume <SID> …` 会往任务目录写 `session.id`，但它只作派单记录。
  - `pid` / `start_ticks`：`local_adapter.py` 每次查询时从 `/proc` 匹配“argv[0]=codex 且含 exec resume <session_id>”的进程并读 `/proc/<pid>/stat`；无守护进程。
  - 没有自动发现/自动改绑。
- 可直接读取的最新绑定：`bindings.json`（静态）＋最近一次调用生成的 `sentinel.local.json`。另外 `tasks/<run>/session.id` 只在 resume 任务里有。
- 会话身份↔席位身份：仅靠 `bindings.json` 的 `id ↔ session_id`（＋日志路径）映射；产品 DB 无此关联。Codex 日志的 `session_meta.session_id` 可用来反查/校验，但未被写回任何宿主注册表。

## ② Codex CLI 与压缩机制

- `codex-cli 0.174.0`。
- 日志：
  - 路径：`/root/.codex/sessions/YYYY/MM/DD/rollout-<timestamp>-<session_id>.jsonl`（JSONL）。
  - 本次核对文件：A `rollout-2026-12-15T23-56-40-<uuid>.jsonl`（19.3MB，12 条 compacted）；专家 `rollout-2026-12-15T23-56-41-<uuid>.jsonl`（43.0MB，11 条）。
  - `session_meta`（首条）含 `session_id/id/timestamp/cwd/originator/cli_version/source/thread_source/model_provider/history_mode/context_window/...`；`cwd` 即工作区。
- **成功压缩事件**（每次成功压缩一条，顶层 `type=compacted`）：
  ```json
  {"timestamp":"<ISO8601Z>","ordinal":123,"type":"compacted","payload":{
     "message":"<压缩摘要正文，省略>","replacement_history":["<...>"],
     "replacement_history_metadata":{...},"retained_context":{...},
     "window_number":1,"first_window_id":"<uuid>","previous_window_id":"<uuid>","window_id":"<uuid>",
     "compaction_response_id":"<id>","latest_token_usage_record":{...},"resume_metadata":{...}}}
  ```
- **没有独立的开始/成功/失败压缩事件**：本机日志只见上述 `compacted`，未见 `event_msg.context_compacted`、压缩开始或失败事件（失败是否由其它地方记录 = unknown）。
- 计数来源：v0.1 `scripts/preflight.py` 的 `scan()` 统计顶层 `type=="compacted"` 的行数。**交叉核验**：A 日志 12 条 = 各任务 `run.log` 中 `context compacted` 合计 12 次；专家 11 = 11（当时值）。所以本地 `compact_event="compacted"`、`selector_verified=true`。阈值由配置决定（现为 12；`limit//2=6` 时 `midpoint_observe`）。
- 其它事件结构（脱敏，均为顶层 `timestamp` + `ordinal` + `type` + `payload`）：
  - 轮次开始：`event_msg` / `payload.type="task_started"`；keys：`turn_attribution, turn_id, root_turn_id, started_at("<epoch秒>"), model_context_window, collaboration_mode_kind`
  - 轮次结束：`event_msg` / `task_complete`；keys：`root_turn_id, turn_id, last_agent_message("<正文省略>"), started_at, completed_at, duration_ms, time_to_first_token_ms`
  - 消息：`response_item` / `message`；keys：`id, role, content`（content 省略）
  - 推理：`response_item` / `reasoning`；keys：`id, summary, encrypted_content`（省略）
  - 工具调用：`response_item` / `function_call`；keys：`status, id, name, arguments("<省略>"), call_id`
  - 工具结果：`response_item` / `function_call_output`；keys：`id, call_id, output("<省略>")`
  - 活动条目：`event_msg` / `item_completed`；keys：`thread_id, turn_id, item{...}, started_at_ms, completed_at_ms`
  - 其它顶层类型：`token_usage_record`、`world_state`、`turn_context`；`event_msg.token_count`（info/rate_limits）。
- 本机日志**未见截断/轮换**：每个会话一个 rollout 文件一直追加；压缩后继续写同一文件。其它运行配置/未来策略 unknown。活动会话边写边读时，尾行可能不完整→v0.1 会判 `partial_or_oversize_line` 并返回 unknown（安全语义）。

## ③ 状态机与任务运行

- **信箱状态机**（`/root/dispatch/mailbox_fsm.py`）：状态文件 `/root/dragontable/.mailbox-state.json`，每 15s 轮询。状态枚举：`idle | updated`。样例（脱敏）：
  ```json
  {"digest":"<sha256>","acked_digest":"<sha256>","state":"updated","hits":62,
   "updated_at":1797420529.4,"checked_at":1797420544.4}
  ```
- **Codex 任务运行**：无中央状态文件；以 `/sdcard/dsh/协作/tasks/YYYYMMDD-HHMMSS-<TAG>/`（UTC）目录表达。样例：
  ```text
  task dir files: card.md, meta.txt(model=… effort=high), run.log, session.id, exit.code
  running  → exit.code 不存在
  exited   → exit.code 存在（内容为退出码，0 成功）
  ```
  当前实测：A 最新 `20261216-101357-...-WINDOW1` 已 exit 0；专家 `20261216-103022-...-DEVICE-WALK` 运行中、无 exit.code。历史无 exit.code 目录共 18 个（含旧的），**不能只凭“无 exit.code”算在途**。
- 产品 DB `/root/dragontable/.state/roundtable.sqlite3` 另有产品任务状态（`tasks.state`、`atelier_job.state`、`org_headless_runs.status`、`atelier_seat.state`）；实测值有：tasks `completed`；atelier_job `done/failed/waiting`；org_headless_runs `completed/canceled`；atelier_seat `ready`。这些**不是督工 Codex 任务目录**，不能直接混用。
- 逐项确认（对督工 Codex 席位）：
  | 数据 | 现状 |
  |---|---|
  | 当前任务 ID | 无集中字段；可由最新任务目录 / `session.id` 匹配派生 |
  | 任务开始时间 | 可派生（目录名时间戳，UTC；或目录 ctime） |
  | 最后活动时间 | 可派生（`run.log` mtime；或 JSONL 最后记录 timestamp） |
  | 最后轮次时间 | 可派生（`event_msg.task_started/task_complete` 的 timestamp/started_at/completed_at） |
  | 在途任务数量 | 无字段；可扫描`tasks/*`中活跃且无 `exit.code` 者（需排除历史）→ 采集时 1（专家走查） |
  | 最近退出码 | 有：最近任务目录 `exit.code`（A=0；专家当前无） |
  | 最近任务状态 | 可派生（exit.code 有/无 + 退出码）→ running / exited_0 / exited_<n> |
  | 进程运行起始时间 | 有 start_ticks（`/proc/<pid>/stat` 第22字段；解析后 fields[19]）；**墙钟时间换算不可得**（`/proc/uptime`、`/proc/stat` 的 btime 均 PermissionError；`ps` 报无法获取系统启动时间） |

## ④ 信箱系统

- 路径：`/root/dragontable/龙庭工程工作员交互信箱，请及时保持联络.md`（Markdown，新信在上）。
- 状态文件：`/root/dragontable/.mailbox-state.json`；结构见 ③。字段含义：
  - `digest`：当前信箱文件 sha256；`acked_digest`：督工上次确认处理的摘要
  - `state`：`idle | updated`。FSM 检测到**digest 变化且 != acked_digest** 就置 `updated`；`idle` 是督工读/处理后写入 `acked_digest=digest` 并置回的。FSM 自己不会自动清回。
  - `hits`：信箱文件 digest **累计变化次数**（不是信件数；ack 不改信箱文件，不增加 hits）
  - `updated_at`：最近一次信箱内容变化时间（Unix 秒）
  - `checked_at`：最近一次轮询时间（每 15s 刷新）
- 信件/已读/ACK：信件是 `### YYYY-MM-DD HH:MM HKT · 发送者 · 主题` 的 Markdown 标题；**没有每封信的唯一 ID，没有已读标记，没有去重机制**；ACK 是整个文件 digest 级，不是逐封 ACK。
- **真实未处理信件数量：不能获得**。无结构化“自上次 ACK 后新增几封”。本机适配器目前把 `pending` 近似成二值：`state==idle 且 digest==acked_digest → 0，否则 1`（非计数）。要精确计数需新增信件 ID/序号或保存上次 ACK 位置。
- 最近 ACK 时间：**无字段**（人工读信才写 ack，无时间戳；`checked_at` 只是轮询时刻，不能当 ACK 时间；只能从 DUTY-LOG 人工记录近似）。
- 信箱更新时间：`updated_at` 字段（Unix 秒）。

## ⑤ 工作区与换棒协议

- 工作区路径：Codex `session_meta.payload.cwd` 可读取（A `/root/dragontable`，专家 `/root/dragon-design`）；`dispatch.sh` 调用时也由 WD 参数传入（但不写进 meta.txt）。
- 现有文件命名/存放：
  - 工程师 A：`NEXT-BRIEF.md`；`HANDOFF-YYYY-MM-DD[-suffix].json`（当前 `HANDOFF-2026-12-16-R05-A.json`、`HANDOFF-2026-12-16-1.5.json`）；`.work-memory/r05.json`（`AGENTS.md` 指向，`r05/memory.py --refresh` 更新）；`CHECKPOINT.md`；`phase15/`。
  - 专家：`DESIGN-PROGRESS.json`、`DESIGN-ROLE.md`、`PHASE15-EXPERT-INJECT.json`、`design/`。
  - 换棒协议 v1：`handoff.json`、`host-context.json`、`review.json`；样例/模式在 `phase15/handoff-protocol-v1/assets/` 与 `references/*.schema.json`。**试用尚未触发**，无真实样本。
- 门禁目前条件（据 `references/PROTOCOL.md`）：
  1. `handoff.json`、`host-context.json` 结构校验通过（check）；
  2. 证据根只读快照、拒绝绝对/父路径/符号链接/目录/非普通文件，核查 SHA-256；
  3. `review.json` decision=PASS 且六项审查全 true；冲突/重要节点需 SUPERVISOR 复审（不能以 SOURCE_ENGINEER 代替）；
  4. 全部要求均 VERIFIED 时脚本拒绝作为普通计划换棒（走现有验收）；
  5. gate 成功后宿主还须确认：当前检查点一致、无在途写入、未撤权/终验。
- gate 判定结果：只有 validator 的 **stdout JSON + 退出码**（0 通过，2 拒绝）；**没有持久化的结果文件**，本机未对真实席位跑过 gate（试用未触发）。`check` 通过 ≠ 换棒授权。
- 交接完成 / 允许停机 / 允许重启的标记：**没有专门的机器可读标记**。目前靠督工信箱通知、DUTY-LOG 记录、`exit.code` 与人工确认（本窗口：停服→A 回信→起服→A 回信→安装读回）。没有 `handoff_complete` / `ready_to_stop` / `ready_to_restart` 字段。
- SHA/完整性记录：有 `rc2/SHA256SUMS`、私有快照 `/root/.dragon-host-backup/.../MANIFEST.sha256`、协议内的证据 SHA 与 handoff review 绑定；`org_seat_memory.sha256` 等。**不是**针对所有工作区文件的统一清单。

## ⑥ DSH 与跨引擎兼容

- 本机 DSH：`0.2.1-rc.2`；会话文件 `/root/.dsh/sessions/--root--/session-<id>/session.v4.jsonl.zstd`。当前督工会话：`session-11e71085-...`（cwd `/root`，parent `session-efb12538-...`）。
- 格式：**多个 zstd 帧拼接**（首帧 header，随后每批 append 一帧）；`node:zlib.zstdDecompressSync` 只解首帧（原样解只读到 `type:session`），需逐帧解码。逐帧后是 JSONL，`{type, seq, time(epoch ms), data}`。
- 可读；事件类型实测包括：`turn/start`、`step/start`、`step/end`、`turn/end`、`assistant/message`、`tool/call`、`tool/result`、`job/registered`、`job/settled`、`user/message`，以及压缩序列：**`compaction/start` → `compaction/summary` → `compaction/end`**，另有 `compaction/prune`。
- 活动/压缩/任务状态获取：
  - 活动：最后带 `time` 的记录 / 文件 mtime；轮次用 `turn/start`→`turn/end`、步用 `step/start`→`step/end` 配对推断。
  - 压缩计数：数 `compaction/end`（截至 19:31 采样，当前督工会话 2 次、parent 会话 1 次；`compaction/prune` 另计 5 次，不要混）。
  - 任务：DSH 自身有 `job/registered`/`job/settled` 与 turn 序列；无专门“席位任务状态机”。
- 共享宿主结构：龙庭产品库 `org_headless_runs`（seat/status/session/exit_code/started/finished 等）与 `org_runtime` 是**跨引擎的产品运行记录**；但督工侧的 Codex 任务目录与 DSH session 日志尚未统一。**目前没有 Codex+DSH 统一只读快照**；可以由宿主按 v0.1 的 snapshot 格式生成（Codex 用 compacted 计数，DSH 用 compaction/end 计数）——但目前不存在。

## ⑦ 运行环境

- Python `3.12.3`；Git `2.43.0`；Node `v22.23.2`；Codex CLI `0.174.0`；DSH `0.2.1-rc.2`。
- 宿主：Android 16 手机上的 Tdsh proot Ubuntu 容器；内核 `Linux 6.12.58-android16 aarch64`；容器内 `uid=0`；文件系统可读写 `/root`、`/sdcard`。
- `/proc` 可见性实测：数字 pid 目录 10 个，10 个 `stat` 可读；`/proc/1` 不存在；`/proc/uptime`、`/proc/stat` 读为 PermissionError；`ps` 可运行但报 “Unable to get system boot time”。→ cmdline/stat/start_ticks 可读；绝对进程启动时间不能从 /proc 换算。
- v0.1.0 安装位置：`/root/dragon-sentinel/`（附加本地层 `/root/dragon-sentinel-local/`）。
- 实测耗时：本地 `overview` 两次约 **477ms / 414ms**（含刷新 /proc + 扫描 19.3MB+43.0MB 两份日志）；专家日志单独扫描约 0.12s。
- 输出样例（采集时）：
  ```json
  {"schema":1,"observed_at_epoch":1797420761,"threshold":12,"seats":[
    {"id":"engineer-a","process":"unknown","compactions":12,"flags":["threshold_reached"]},
    {"id":"expert-design","process":"present","compactions":11,"flags":["midpoint_observe"]}],
   "mailbox":{"pending":1,"quality":"fresh"},"model_calls":0,"session_triggers":0}
  ```
- 已发现问题：① >1MiB 工具输出行让原版 `MAX_LINE=1MiB` 判 `partial_or_oversize_line`（已本地调 4MiB）；② 每次全量扫日志、无增量；③ 活动日志尾未写完时 compactions=null（符合设计，但会丢读数）；④ 新会话需手动改 bindings；⑤ mailbox pending 仅二值；⑥ 无 DSH 适配；⑦ process unknown 不代表死亡；start_ticks 无绝对时间；⑧ 不检查 gate/任务/换棒状态。

## ⑧ 现有轮子与复用

| 路径 | 用途 / 调用 | 输出 |
|---|---|---|
| `/root/dispatch/dispatch.sh` | `run <CARD> <WD> [EFFORT] [TAG]` 或 `resume <SID> <CARD> <WD> <TAG>` | 任务目录 card.md/session.id/meta.txt/run.log/exit.code；终端提示 |
| `/root/dispatch/mailbox_fsm.py` | 常驻 15s 轮询 | `/root/dragontable/.mailbox-state.json`（结构见 ③） |
| `/root/dragontable/ctl.sh` | `bash ctl.sh start/stop` 等 | 启停 18765；健康读回 |
| `/root/dragontable/phase15/handoff-protocol-v1/scripts/validate_handoff.py` | `check|gate --handoff … --context … --evidence-root … [--review …]` | stdout JSON；exit 0/2（依赖 Python 3.10+、jsonschema 4.x；venv 在 `/root/dragon-handoff-trial/.venv`） |
| `/root/dragontable/r05/memory.py` | `python3 -B r05/memory.py --refresh` | 更新 r05.json / NEXT-BRIEF |
| `/root/dragontable/ct.py` | `./ct status|db|find|…`（旧宿主桥） | 手机/服务状态 |
| `/root/dragon-sentinel-local/local_adapter.py` | `overview|inspect <seat>|anomalies` | 刷新 bindings 的 pid/start_ticks 与 mailbox 快照，然后调 preflight |
| `/root/dragontable/.state/roundtable.sqlite3` | 产品 DB | tasks/atelier_job/org_headless_runs/org_runtime 等表 |

**可复用建议**：席位与日志绑定、/proc 进程归属、任务目录字段、mailbox 状态文件、validator 都已存在；v0.2 可直接在宿主适配层汇总，不需要另建调度或进程看守。未提供任何密钥/令牌/提示词/信件正文。

—— 莎莉叶（六儿）
