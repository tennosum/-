# 龙之耳 Dragon Sentinel 0.1.0

面向督工的被动式预查 Skill。DeepSeek 是首个使用对象，并非运行依赖。无需第三方包，Python 3.8+。不安装守护进程，不配置 Hooks，不触发任何模型会话。宿主可将同一个只读命令接入既有状态机。

## 导入

将本目录完整复制到龙庭/督工实际支持的 Skill 导入目录（保留 SKILL.md、scripts 和示例配置）。如果宿主尚不支持带脚本的 Skill，将目录放在督工已有授权的工作区，显式让督工读取 SKILL.md 并使用现有本地执行工具。具体导入路径依现场版本而定。

将 config.example.json 复制到 Skill 目录以外的本地文件，例如 sentinel.local.json；替换占位路径、席位 ID。请勿提交真实配置、日志、PID 清单或凭证。

```sh
python3 /path/to/dragon-sentinel/scripts/preflight.py --config /path/to/sentinel.local.json overview
python3 /path/to/dragon-sentinel/scripts/preflight.py --config /path/to/sentinel.local.json inspect engineer-a
python3 /path/to/dragon-sentinel/scripts/preflight.py --config /path/to/sentinel.local.json anomalies
```

输出为一行 JSON。overview 返回精简字段；inspect 返回详细观察；anomalies 筛选带标记的席位（含中期观察提示），信箱元数据始终独立返回。不要依据退出码 0 认定工程健康。

## 数据源配置

### Codex CLI JSONL
每席指定当前会话的一份完整、从会话开始记录的 JSONL 文件。只接受两个可配置的候选事件选择器：event_msg.context_compacted（顶层 type=event_msg、payload.type=context_compacted）或 compacted（顶层 type=compacted）。不能同时计数，否则可能重复。它们并不保证适用于所有版本、供应商或压缩实现。

本机先对照至少一次已知成功压缩事件与原有棒数记录，确认选择器每次成功压缩仅产生一个对应记录，且不把失败、开始、重试或历史恢复误算；确认文件完整、绑定正确后才设置 selector_verified=true。无法核实则保持 false 或改用经过验证的宿主快照。这个工具不会自动发现或绑定日志，不会检测原生远程压缩是否被中转支持。日志发生轮换、截断或会话替换时重新核验绑定。

### 其他引擎及现有状态机
adapter=snapshot 读取宿主已有机制提供的最小 JSON（本 Skill 不产生该快照）：

```json
{"observed_at_epoch": 1797418800, "compactions": 8}
```

信箱可选 mailbox_snapshot 同理，字段为 observed_at_epoch 与 pending（未处理数）。时间戳必须使用采集当时的 Unix 秒；示例数字仅为格式演示。默认 120 秒后视为过期。真实 DSH / 龙庭信箱字段应由现有宿主适配为此格式，不能直接假设兼容。

进程信息可选 pid 与 start_ticks（Linux /proc/<pid>/stat 第22字段，来自可信宿主注册记录）。两项不全则返回 unknown。不要使用进程名或 PID 单独认定席位存活。

## 开销及限制

每次命令有界读取指定文件，不持续轮询；每份日志上限 64 MiB、每行 1 MiB、元数据 64 KiB、最多32席。首版每次重新扫描选定日志，不提供增量缓存，巨型/频繁变化日志推荐使用宿主已维护的快照。读取途中发现变化、无完整行、解析错误或超限时返回未知或部分观测，不将观察次数冒充总次数。配置仅使用可信、普通本地文件；不要配置设备文件、管道或不可信链接。适用 Linux/Android 类环境，Android /proc 可见性因权限而异。没有实际手机宿主适配验证。

**只采集，不唤醒；只呈报，不越权。**

实现为原创轻量预查代码，未复制第三方项目源码。参考思路：Codex JSONL 事件及 Linux /proc 进程身份核验。版本兼容性以实际宿主日志为准。
