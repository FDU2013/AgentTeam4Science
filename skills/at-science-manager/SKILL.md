---
name: at-science-manager
description: 管理 AT 项目的论文、Idea、托管文档、比较关系和复现实验。用于科研建档、查询、更新和恢复。
---

# AT_science_manager

在目标项目中用本技能的 `scripts/sm.py` 读写科研库。先核对项目、条目 ID 和当前 revision。按[命令契约](references/commands.md)提交 UTF-8 JSON；保存返回的条目 ID、跳过的人工锁定区块及需要人工复核的内容。

新建或修改 Idea 时只保存该条目。用户主动要求比较时才检索相应论文，给出问题、方法、贡献的重合点与差异，分别研判相关度和新颖性风险。已有条目的新 PDF 经用户确认后再替换。删除先展示预检清单。网页占用条目时按剩余租约稍后重读重试；版本或 revision 冲突先重读合并。复现启动候选由网页用户检查、授权并启动。
