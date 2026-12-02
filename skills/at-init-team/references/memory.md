# 有界工作记忆

共用入口和 JSON 输入方式见[命令接口](commands.md)。在角色目录运行可省略 `role`，在项目根传角色名。

| 命令 | 输入与结果 |
| --- | --- |
| `work-context` | 角色目录可省略 `role`；可选 `agent_sha256`、`memory_sha256`。一次只读返回 `Agent.md`、`handoff` 记忆、`.agent/` 个人技能、`1新需求`/`2处理中` 任务快照及代码工作树脏状态与落后 `origin/main` 提交数。角色目录内禁止代办其他角色。|
| `memory-read` | 返回实时渲染的五个槽位 `content`、语义条目、当前 `sha256`。开工传 `view: handoff` 可省去与正文重复的语义字段；同会话传 `if_none_match`（上次 `sha256`）且记忆、实态均未变化且无手改/恢复提示时，仅返回 `unchanged: true` 省去正文。`stale_hints` 提示所引需求已归档。|
| `memory-sync` | 刷新本角色的磁盘文件，或传 `{"all":true}` 刷新全员。语义条目保留。|
| `memory-patch` | 传回 `expected_sha256` 和最小更新。新增条目由脚本分配 ID；修改传原 ID。完整操作见下文。|
| `memory-history` | `{"version":"v1.0"}` 返回正式发布时的记忆；`{"query":"D01","limit":5}` 查变更差异。历史文本最多 8 KiB，`truncated: true` 时缩小 `limit`、用更精确的词或按版本读取。|

## 更新交接现场

```json
{
  "role": "工程师",
  "expected_sha256": "<memory-read 返回的 sha256>",
  "focus": {
    "current_goal": "验证第二个手柄重连。",
    "progress": "已通过键盘和手柄的正常输入用例。",
    "next_step": "运行断开并重连第二个手柄的测试。"
  },
  "ops": [
    {"op":"upsert_decision","summary":"玩法层只接收语义动作。","ref":"meeting:public/meetings/input.md"},
    {"op":"upsert_risk","summary":"手柄重连仍待设备测试，工程师将在周五复核。","ref":"task:<稳定需求ID>"}
  ]
}
```

焦点可用空对象清除。决定与风险的修改沿用 `id`，移除分别用 `retire_decision`、`resolve_risk`。全文最多 6,656 个 UTF-8 字节，焦点最多 800 字节，决定最多 12 条且合计 2,200 字节，风险最多 6 条且合计 1,200 字节，语义栏预算包含渲染标签与来源。超量清单的完整内容可用 `list` 查询。

手改冲突时先读 `manual_diff`，将需要保存的改动整理进补丁，另附本次返回的 `manual_sha256` 作为 `merge_sha256`。原稿保存在项目的 `.at-state/memory-originals/<哈希>.md`。提交失败时先用 `memory-sync` 重试。只有角色记忆及其结构化状态进入本次 Git 提交。
