# 龙之耳 Dragon Sentinel v0.2.1

只采集，不唤醒；只呈报，不越权。根据督工的现场回函实现，Python 3.8+ 标准库；Git 仅用于可选的工作区观察。没有网络、模型请求、守护进程、写入或自动处置。使用可信本地配置、普通文件和工作区。

## 升级与调用

保留原 `scripts/preflight.py`、`config.example.json` 和 `test_preflight.py`，供既有 v0.1 本地适配器继续使用。复制 `config.v2.example.json` 为仓库之外的本地配置，替换占位路径。新入口不需要覆盖旧配置，也不会更新或创建宿主注册表。现场确认正确后，再让原督工调用新入口（输出 schema=2）。在手机容器中可沿用原 Skill 目录，不需安装新依赖。

```sh
python3 -B scripts/preflight_v2.py --config /path/to/sentinel.v2.local.json overview
python3 -B scripts/preflight_v2.py --config /path/to/sentinel.v2.local.json inspect engineer-a
python3 -B scripts/preflight_v2.py --config /path/to/sentinel.v2.local.json anomalies
python3 -B scripts/preflight_v2.py --config /path/to/sentinel.v2.local.json --previous /path/to/previous.json overview
python3 -B -m unittest -v test_v2
```

`overview` 返回精简状态；`inspect` 增加工作区/交接及原始观察计数；`anomalies` 筛选有提示的席位，不包括没有证据的自动裁决。`overview_workspace:true` 可让总览同时查询各工作区，默认关闭以降低开销。前次输出由宿主保存；工具自身不写缓存。退出码 0 仅意味着成功生成情报，不是健康认证。

## 现场适配

### 动态绑定（P0）

`registry` 指向现有 bindings.json，格式 `{"seats":[{"id":"engineer-a","session_id":"session-id","log":"/path/to/rollout.jsonl"}]}`。每次读取，不缓存，缺失/无效则返回错误，不回落旧绑定。`seat_defaults` 提供共享参数，`seats` 提供按 ID 配置的工作区等固定字段；注册表字段优先。动态绑定的 session_id、log、pid、start_ticks、snapshot 不从旧配置继承。固定 task_snapshot 仍需匹配当前 session_id。

宿主仍需在换棒后更新自己的注册表；本工具不会自动发现新会话。Codex 读取首条 session_meta.payload.session_id/id 对照实际 SID。`discover_process:true` 时使用现有思路，仅匹配 /proc argv[0] basename=codex 且 exec resume 后紧接 SID，或仅插入已现场确认的无值开关 --skip-git-repo-check 再接 SID；SID 精确匹配，不以任意 token 共现作为证据，再读取 start_ticks；多匹配或看不见则未知，不表示死亡。没有 /proc uptime/btime 时不推算进程墙钟起始时间。PID 和 start_ticks 也可由宿主提供，关闭 discover_process 即可使用。静态 `seats` 配置仍可读取旧 v1 的字段；缺少 SID 时无法确认绑定或比较跨次会话。

### 活动、压缩（P0）

六儿实测 Codex CLI 0.174.0 顶层 `compacted` 与 run.log 成功压缩计数一致；在该环境核验后将 `selector_verified` 置 true。另保留 `event_msg.context_compacted` 候选。`last_activity_age_s` 来源于事件时间戳，`last_turn_age_s` 来源于最近 task_started/task_complete；`current_turn_age_s` 为最后观察到尚未结束的轮次。`log_age_s` 仅表示文件 mtime。解析整条 JSON 以提取结构字段，不分析/输出正文或工具参数。日志不完整、读时发生变化、超限时压缩数和活动年龄为 null，不假造准确计数。首版 1 MiB 行限制提升至 4 MiB，日志上限 128 MiB。没有增量缓存；巨型日志可改由已有宿主提供快照。

### 在途与信箱（P0）

`tasks_root` 扫描有日期前缀的任务目录，仅匹配 `session.id`，读取 `exit.code`、`run.log` mtime，不读 run.log 正文。最新任务有退出码即 exited_0/exited_nonzero；缺退出码只表示 unfinished_unconfirmed；匹配进程 present 且 run.log 新鲜、目录时间合理时为 running_candidate（仅候选）。`running_since` 为候选派单目录 UTC 时间，不是进程启动时间；`last_exit_code` 为最近可确认的已退出任务码。历史无 exit.code 不计真实在途数。精确 `in_flight` 必须来自可信任务快照；没有则 null，候选数独立返回。产品 DB 不混入执行席状态。

原生 `mailbox_state` 使用 state/digest/acked_digest/updated_at/checked_at；checked_at 只做新鲜度验证。`pending` 是 0/1 待处理信号，非信件计数；`pending_count`、`acked_age_s` 无数据则 null。也支持旧 `mailbox_snapshot`，新字段可由宿主独立提供（observed_at_epoch, pending, pending_count, acked_at, updated_at）。

### 统一快照及 DSH（P0/P1）

`adapter:snapshot` 读取宿主明确提供的 `snapshot`；Codex 也可额外配置 `task_snapshot`。示例（时间戳为示意，实际填当前 Unix 秒，SID 需匹配）：

```json
{"session_id":"session-id","observed_at_epoch":1797420000,"compactions":2,"last_activity_at":1797419995,"last_turn_at":1797419980,"current_turn_started_at":null,"in_flight":1,"last_exit_code":null,"last_task_state":"running","running_since":1797419900}
```

DSH 0.2.1-rc.2 原生 zstd 为多帧拼接。本版不调用不确定的解压接口，支持统一快照；也支持 `adapter:dsh-jsonl` 的完整解码导出（明确 `log`，`selector_verified:true`，`export_session_verified:true` 由宿主核验完整多帧及会话身份后设置），只计 `compaction/end`，不计 start/summary/prune；时间为 epoch ms，轮次用 turn/start、turn/end。未核验的导出不作为正式棒数。工具不生成快照、不解压原文件、不猜路径。

### 工作区、换棒与 delta（P1）

`worktree`/`workspace` 为宿主显式路径。inspect 查询 branch、HEAD 与 Git porcelain 工作树条目数（不是修改行数）；使用 no-optional-locks、禁 fsmonitor、4 秒超时，仅用于可信 Git 工作区。`next_brief`、`handoff` 为明确的文件路径；只查存在性、mtime、handoff SHA256，不搜索历史或读取正文作为指令。`gate_snapshot` 可选，要求 `session_id`、`observed_at_epoch`、`handoff_sha256`、`decision:PASS|FAIL`；只在匹配当前会话、文件指纹且新鲜时显示，否则 unknown。现场 validator 目前无持久化门禁结果，故默认未知；本工具不运行 validator，也不授权换棒。

`--previous` 或 `previous_snapshot` 指定前次 schema=2 输出；只在同一确认会话中比较压缩数，不把换会话当作负压缩。仅当两个 PID/start_ticks 都确认 present 才比较进程。会话键为 SID 的短 SHA256，不输出原始 SID。对未知数据返回 null。此前快照由宿主保存，不增加定时器。

## 验证与限制

容器合成测试覆盖计数/活动、2 MiB 单行、残缺日志、SID 错绑、未核验选择器、动态注册表、信箱语义/过期、候选任务、快照/门禁指纹、delta、DSH 解码后事件及 PID 身份。v0.2.0 已由督工在 Android 真机只读验证 overview、inspect（两席）、anomalies、压缩数/delta、信箱、工作区及 gate 语义。现场发现 argv 中插入 --skip-git-repo-check 导致 process=unknown；v0.2.1 修复此匹配并增加正反例和模拟 /proc 的回归测试。v0.2.1 尚需真机复验 process、候选在途及 1.6 新 SID/信箱，不改变 last_exit_code 的历史已退出任务语义。扫描上限 128 MiB/日志、4 MiB/行、256 KiB/元数据、32 席、4096 目录；超限不冒充完整事实。JSON 解析可能读取含正文的字节，但只提取白名单元数据，不保存、不输出正文。/proc cmdline 只用于匹配，不输出参数。Git 只针对可信配置的工作区；不执行远程命令。原 v1 保持可用。
