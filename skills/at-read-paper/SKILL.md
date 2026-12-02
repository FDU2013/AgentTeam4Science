---
name: at-read-paper
description: 精读科研论文并归档至当前 AT 项目，提取带出处的结论和数据表，与项目已有 Idea 比较，交给用户复核。
---

# AT_read_paper

1. 调用 `$at-science-manager` 搜索 DOI、arXiv 编号、标题或原始链接，确定条目 ID，必要时极简建档。有标题或链接但取不到全文时记录来源并保持待读。新 PDF 与已有 PDF 不同时先征得替换确认。
2. 阅读实际全文，对照页码、图表、章节、数据集与实验配置核实结论、局限和数值。按[精读模板](references/templates.md)准备 UTF-8 Markdown 和独立静态 HTML 资源目录。有实验表时提取有依据的 CSV；无实验表时记录原因。
3. 读取项目 Idea，逐一判断相关性，对有依据的关联执行 `link`，说明三维重合点、差异、风险理由和多标签；记录已比较但缺少关联依据的 Idea。传 `skill: "at-read-paper"` 标明来源。
4. 将 PDF、MD、HTML 和表通过共享 CLI 的 `ingest` 作为一批材料归档，传 `complete_reading: true`。检查返回的人工锁定区块，核对托管文件、关系和 `needs_review` 状态。向用户报告项目、论文 ID 和待复核的出处。
