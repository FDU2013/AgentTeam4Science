---
name: at-read-paper
description: 精读科研论文并归档至当前 AT 项目，提取带出处的结论和数据表，与项目已有 Idea 比较，交给用户复核。
---

# AT_read_paper

1. 在当前 AT 项目用 `science_query` 按 DOI、arXiv 编号、标题或链接查重，用 `science_get` 核对 revision。需要时用 `science_create_entry` 建档并传稳定的幂等键。取不到全文时记录来源并保持待读。替换不同 PDF 前先征得确认。
2. 阅读实际全文，按[精读模板](references/templates.md)将结论和数值对应到页码、图表、章节、数据集和设置。准备 Markdown、静态 HTML 以及有出处的实验表；纯文本可用 `content` 直接归档，PDF 和含图 HTML 包传入路径。无表论文记录原因。
3. 用 `science_query` 检索项目 Idea，逐一判断相关性。用 `science_link_entries` 登记有依据的关系，说明三维重合点、差异和风险理由，记录已比较但没有关联依据的 Idea。
4. 用 `science_ingest_assets` 将精读材料作为一批归档，传 `expected_revision`、`complete_reading: true` 和 `skill: "at-read-paper"`。用 `science_get` 核对托管正本与 `needs_review`，报告论文 ID、跳过的区块和待核对的出处，请用户在网页中复核。

宿主未挂载科研 MCP 时，调用 `$at-science-manager` 使用其 CLI 兜底完成相同的归档步骤。
