(async function () {
  const { chromium } = require(process.env.AT_SCIENCE_PLAYWRIGHT);
  const fs = require("node:fs"),
    path = require("node:path"),
    assert = require("node:assert/strict"),
    { execFileSync } = require("node:child_process");
  const [url, project, dest, material, python] = process.argv.slice(2);
  const sm = path.join(dest, "at-science-manager/scripts/sm_mcp.py");
  function mcp(tool, args, reading = true) {
    const frames = [
      { id: 1, method: "initialize", params: { protocolVersion: "2025-11-25", capabilities: {} } },
      { method: "notifications/initialized" },
      { id: 2, method: "tools/call", params: { name: "science_" + tool,
        arguments: { working_dir: project, ...(reading && { skill: "at-read-paper" }), ...args } } },
    ];
    const input = frames.map((frame) => JSON.stringify({ jsonrpc: "2.0", ...frame })).join("\n") + "\n";
    const response = execFileSync(python, ["-B", sm], { input, encoding: "utf8" }).trim().split("\n").map(JSON.parse).at(-1);
    assert.ok(response.result && !response.result.isError, JSON.stringify(response));
    return response.result.structuredContent;
  }
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(10000);
    await page.goto(url);
    await page.locator("#create").click();
    await page.locator('[name="kind"]').selectOption("idea");
    await page.locator('[name="title"]').fill("用自适应局部窗口减少注意力计算");
    await page.locator("#submit").click();
    await page.waitForSelector("dialog", { state: "hidden" });
    const idea = mcp("query", { kind: "idea" }, false).entries[0];
    assert.equal(idea.stage, "spark");
    const paper = mcp("create_entry", { kind: "paper",
      title: "Attention Is All You Need",
      pdf: path.join(material, "paper.pdf"),
      idempotency_key: "arxiv-1706.03762",
    }).entry;
    assert.equal(mcp("query", { query: "Attention Is All You Need" }, false).returned, 1);
    let result = mcp("ingest_assets", {
      id: paper.id,
      complete_reading: true,
      patch: { summary: "多头注意力用于翻译。第 8 页表 2 对比 base 与 big。" },
      files: [
        { slot: "markdown", path: path.join(material, "reading.md") },
        { slot: "summary_html", path: path.join(material, "summary") },
        {
          slot: "data_table",
          path: path.join(material, "results.csv"),
          id: "wmt",
          source_kind: "paper_reported",
          provenance: {
            page: "PDF p.8",
            figure_or_table: "Table 2",
            section: "6.1",
            dataset: "WMT 2014 newstest2014 EN-DE / EN-FR",
            setting: "Transformer base / big, BLEU",
          },
        },
      ],
    });
    assert.equal(result.entry.review_state, "needs_review");
    mcp("link_entries", {
      source_id: idea.id,
      target_id: paper.id,
      relation_types: ["baseline", "inspired_by"],
      relevance_score: 90,
      novelty_risk: "medium",
      novelty_risk_reason: "表 1 已讨论固定邻域，但未验证自适应窗口。",
      overlaps: { problem: "降低长序列计算", method: "限制注意力范围", contribution: "比较路径长度与计算量" },
      differentiation: "本 Idea 学习每个位置的窗口宽度。",
    });
    await page.locator(`[data-id="${paper.id}"]`).click();
    await page.locator('[data-act="tab:materials"]').click();
    await page.locator('[data-act="view:pdf"]').click();
    const original = page.locator("#pdf-original");
    await original.waitFor();
    const bytes = await (
      await page.request.get(new URL(await original.getAttribute("href"), url).href)
    ).body();
    assert.deepEqual(bytes, fs.readFileSync(path.join(material, "paper.pdf")));
    const rendered = page.locator("#preview img.pdf-page");
    await rendered.waitFor();
    await rendered.evaluate((img) => img.decode());
    assert.ok(await rendered.evaluate((img) => img.naturalWidth >= 720 && img.naturalHeight > 0));
    if (process.env.AT_SCIENCE_PAPERS) {
      await page.locator("#pdf-number").fill("8");
      await page.locator('[data-act="pdf-jump"]').click();
      await page.getByAltText("PDF 原文第 8 页").waitFor();
      await rendered.evaluate((img) => img.decode());
    }
    if (process.env.AT_SCIENCE_CAPTURE)
      await rendered.screenshot({ path: path.join(process.env.AT_SCIENCE_CAPTURE, "pdf-view.png") });
    await page.locator('[data-act="view:markdown"]').click();
    await page.locator("#preview h1").waitFor();
    await page.locator('[data-act="view:summary_html"]').click();
    const frame = page.frameLocator("#preview iframe");
    await frame.locator("h1").waitFor();
    const summaryFrame = await (await frame.locator("h1").elementHandle()).ownerFrame();
    // Load events are observed by the parent; the sandboxed document cannot run a polling script.
    await summaryFrame.waitForLoadState("load");
    assert.equal(await frame.locator("h1").evaluate((el) => getComputedStyle(el).color), "rgb(22, 71, 55)");
    await frame.locator("img").evaluate((img) => img.decode());
    assert.ok(await frame.locator("img").evaluate((img) => img.naturalWidth > 0));
    assert.equal(await page.locator("#preview iframe").getAttribute("sandbox"), "");
    // Inert marker detects unintended script execution when an external editor changes the canonical HTML.
    const html = path.join(project, "public/science/assets", paper.id, "summary/index.html");
    fs.appendFileSync(html, '<p id="updated">已更新</p><script>document.title="unexpected"</script>');
    await frame.locator("#updated").waitFor();
    assert.notEqual(await frame.locator("h1").evaluate((el) => el.ownerDocument.title), "unexpected");
    await page.locator('[data-act="table:wmt"]').click();
    await page.locator('#preview [data-col="1"]').click();
    assert.match(await page.locator("#preview tbody tr").first().innerText(), /base/);
    await page.locator('#preview [data-col="1"]').click();
    assert.match(await page.locator("#preview tbody tr").first().innerText(), /big/);
    await page.locator('[data-act="review"]').click();
    await page.locator('[name="notes"]').fill("已对照第 8 页表 2。");
    await page.locator('[name="locks"][value="notes"]').check();
    await page.locator("#submit").click();
    await page.waitForSelector("dialog", { state: "hidden" });
    result = mcp("get", { id: paper.id, include_history: true, include_relations: true }, false);
    assert.equal(result.entry.review_state, "reviewed");
    assert.equal(result.entry.revision, paper.revision + 2);
    assert.deepEqual(result.entry.locked_groups, ["notes"]);
    assert.equal(result.relations.length, 1);
    assert.equal(result.history.at(-1).actor, "human:web");
    const t = mcp("create_entry", { kind: "paper",
      title: "The entropy formula for the Ricci flow and its geometric applications",
      pdf: path.join(material, "theory.pdf"),
    }).entry;
    const theory =
      "本文以微分方程推导证明熵的单调性，§3 引入尺度参数并推导 W 泛函的演化；全文没有实测数据表。";
    const notes = "# Ricci 流的熵\n\n" + theory + "见 PDF 第 9–10 页，§3，公式 (3.1)–(3.4)。";
    const summary = '<meta charset="utf-8"><h1>熵的单调性</h1><p>' + theory + "</p>";
    mcp("ingest_assets", {
      id: t.id,
      files: [
        { slot: "markdown", content: notes },
        { slot: "summary_html", content: summary },
      ],
      patch: { data_table_status: "none_applicable", no_table_reason: theory },
      complete_reading: true,
    });
    assert.ok(!fs.existsSync(path.join(project, "public/science/assets", t.id, "tables")));
    await page.locator(`[data-id="${t.id}"]`).click();
    await page.locator('[data-act="tab:materials"]').click();
    await page.locator('[data-act="view:markdown"]').click();
    await page.locator("#preview h1").filter({ hasText: "Ricci 流的熵" }).waitFor();
    await page.locator('[data-act="view:summary_html"]').click();
    await page.frameLocator("#preview iframe").getByText("熵的单调性", { exact: true }).waitFor();
    await page.locator('[data-act="review"]').click();
    await page.locator("#submit").click();
    await page.waitForSelector("dialog", { state: "hidden" });
    assert.equal(mcp("get", { id: t.id }, false).entry.review_state, "reviewed");
    const manifest = path.join(dest, "at-science-manager/.agentteam-install.json");
    const installed = JSON.parse(fs.readFileSync(manifest));
    fs.writeFileSync(manifest, JSON.stringify({ ...installed, science_manager_version: "0.9.0" }));
    await page.waitForFunction(() => document.querySelector("#create").disabled);
    fs.writeFileSync(manifest, JSON.stringify(installed));
    await page.waitForFunction(() => !document.querySelector("#create").disabled);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
