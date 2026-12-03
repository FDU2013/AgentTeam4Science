---
name: at-science-manager
description: 管理 AT 项目的论文、Idea、托管文档、比较关系和复现实验。用于科研建档、查询、更新和恢复。
---

# AT_science_manager

在 `agent-team-science` MCP 中传入会话绝对目录 `working_dir`。用 `science_query` 找到条目，用 `science_get` 核对项目、ID、revision、现有正本和区块锁。写入时带上当前 revision 和来源技能，建档重试沿用幂等键。

- 新建或修改 Idea 时只保存该条目。用户要求比较时再检索论文，分别评估问题、方法、贡献的重合点、差异、相关度和新颖性风险。
- 更换不同 PDF 前取得用户确认。软删前用 `science_recycle_entry` 的 `preview_delete` 展示受影响的关系和托管文件，确认后执行软删。
- 收到 `ENTRY_LOCKED` 时按剩余租约等待再重读。收到 `REVISION_CONFLICT` 时重读条目或关系图，合并后再写。向用户报告条目 ID、被人工锁跳过的区块和待复核材料。
- 复现启动候选可登记，人工复核、锁定区块、永久清空及启动授权和执行由网页用户完成。

工具速查、恢复方法和无 MCP 宿主的 CLI 用法见[科研操作参考](references/commands.md)。
