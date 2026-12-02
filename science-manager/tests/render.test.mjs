import test from "node:test";
import assert from "node:assert/strict";
import { library, relationInfo, esc } from "../render.js";
test("发表日期、指标、Idea 优先级和参照关系独立排序", () => {
  const papers = ["P-1", "P-2"].map((id, i) => ({
    id,
    kind: "paper",
    title: id,
    tags: [],
    metrics: i ? { github_stars: { count: 0 } } : { citations: { count: 2 } },
    bibliographic: i
      ? { preprint_date: "2026-02", publication_type: "preprint" }
      : { published_date: "2025", publication_type: "published" },
  }));
  const ideas = ["I-1", "I-2"].map((id, i) => ({
    id,
    title: id,
    kind: "idea",
    tags: [],
    evaluation: { priority: i ? "P0" : "P2" },
    timeline: { proposed_at: "2025" },
  }));
  const edges = [
    { source_id: "I-1", target_id: "P-1", novelty_risk: "high" },
    { source_id: "P-1", target_id: "I-2", novelty_risk: "low" },
  ];
  const rows = [...ideas, ...papers];
  const view = (opts) => library(rows, edges, opts);
  assert.equal(view({}).ideas[0].id, "I-2");
  assert.equal(view({}).papers[0].id, "P-2");
  assert.equal(view({ sort: "citations" }).papers[0].id, "P-1");
  assert.equal(view({ sort: "stars" }).papers[0].id, "P-2");
  assert.equal(view({ pub: "published" }).papers.length, 1);
  assert.equal(relationInfo("P-1", edges, "").count, 2);
  assert.equal(relationInfo("P-1", edges, "I-2").best.novelty_risk, "low");
  assert.equal(esc("<"), "&lt;");
});

test("按相关程度排序、摘要与作者全文搜索以及风险相同时的相关度次序", () => {
  const papers = [
    {
      id: "P-1",
      kind: "paper",
      title: "Alpha",
      summary: "稀疏注意力机制",
      tags: [],
      metrics: {},
      bibliographic: { authors: ["Alice Wang"], venue: "NeurIPS 2025", published_date: "2025-11", publication_type: "published" },
    },
    {
      id: "P-2",
      kind: "paper",
      title: "Beta",
      summary: "量化压缩",
      tags: [],
      metrics: {},
      bibliographic: { authors: ["Bob Li"], venue: "ICML 2026", published_date: "2026-07", publication_type: "published" },
    },
  ];
  const edges = [
    { source_id: "I-1", target_id: "P-1", novelty_risk: "medium", relevance_score: 95 },
    { source_id: "I-2", target_id: "P-1", novelty_risk: "medium", relevance_score: 60 },
    { source_id: "I-1", target_id: "P-2", novelty_risk: "high", relevance_score: 40 },
  ];
  assert.equal(library(papers, edges, { ref: "I-1", sort: "relevance" }).papers[0].id, "P-1");
  assert.equal(library(papers, edges, { ref: "I-1", sort: "risk" }).papers[0].id, "P-2");
  assert.equal(relationInfo("P-1", edges, "").best.relevance_score, 95);
  assert.equal(library(papers, edges, { query: "稀疏注意力" }).papers[0].id, "P-1");
  assert.equal(library(papers, edges, { query: "Bob Li" }).papers[0].id, "P-2");
  assert.equal(library(papers, edges, { query: "NeurIPS" }).papers[0].id, "P-1");
});
