# 论文精读材料

`reading.md` 依次写论文身份与版本、研究问题、方法、主要结论、实验依据、局限、与本项目 Idea 的差异。每条实质性结论就近标注“PDF 第 n 页，§章节，图／表号”。区分作者报告、阅读者推断及本地复现。

`summary/index.html` 使用 UTF-8、标题和语义化段落，按相同结构呈现。图文资源使用同目录相对路径及本地 CSS，为图片写明图号与含义。页面只含静态内容。

每张 CSV 的首行写字段名，标明方法、单位、指标方向和比较条件；缺失数值留空。随表提交 `provenance.page / figure_or_table / section / dataset / setting`。论文确实未说明某项时如实标为“原文未报告”。理论或综述全文没有可抽取实验表时提交 `data_table_status: none_applicable` 及具体原因。

例：`{"slot":"data_table","id":"table2","path":"D:/staging/table2.csv","source_kind":"paper_reported","provenance":{"page":"7","figure_or_table":"Table 2","section":"4.2","dataset":"见原表","setting":"见原表"}}`。把示例占位内容换成核对过的原文信息。
