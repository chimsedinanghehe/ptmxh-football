const elements = {
  connection: document.querySelector("#connectionState"),
  crawlLimit: document.querySelector("#crawlLimit"),
  priorityRelations: [...document.querySelectorAll('input[name="priorityRelation"]')],
  runRemaining: document.querySelector("#runRemaining"),
  reprocessSnapshot: document.querySelector("#reprocessSnapshot"),
  stopJob: document.querySelector("#stopJob"),
  clearLog: document.querySelector("#clearLog"),
  importNeo4j: document.querySelector("#importNeo4j"),
  openNeo4j: document.querySelector("#openNeo4j"),
  notice: document.querySelector("#notice"),
  stepList: document.querySelector("#stepList"),
  jobState: document.querySelector("#jobState"),
  logOutput: document.querySelector("#logOutput"),
  outputRows: document.querySelector("#outputRows"),
  metricCrawl: document.querySelector("#metricCrawl"),
  metricCrawlDetail: document.querySelector("#metricCrawlDetail"),
  metricNodes: document.querySelector("#metricNodes"),
  metricEdges: document.querySelector("#metricEdges"),
  metricRelations: document.querySelector("#metricRelations"),
  discoveredCount: document.querySelector("#discoveredCount"),
  discoveredList: document.querySelector("#discoveredList"),
};

let lastLog = "";
let currentJobId = null;
let currentLogCount = 0;
let hiddenLogOffset = 0;
let refreshTimer = null;

function setConnection(online) {
  elements.connection.classList.toggle("is-online", online);
  elements.connection.classList.toggle("is-offline", !online);
  elements.connection.querySelector("span:last-child").textContent = online
    ? "Đã kết nối"
    : "Mất kết nối";
}

function showNotice(message, isError = false) {
  elements.notice.textContent = message;
  elements.notice.classList.toggle("is-error", isError);
  elements.notice.hidden = !message;
}

function formatNumber(value) {
  return typeof value === "number" ? value.toLocaleString("vi-VN") : "Chưa có";
}

function formatSize(bytes) {
  if (!Number.isFinite(bytes)) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function jobIsActive(job) {
  return Boolean(job && ["queued", "running"].includes(job.state));
}

function jobLabel(job) {
  if (!job) return ["Sẵn sàng", ""];
  const labels = {
    queued: "Đang chuẩn bị",
    running: job.current_label || "Đang chạy",
    succeeded: "Hoàn thành",
    failed: "Có lỗi",
    stopped: "Đã dừng",
  };
  const classes = {
    queued: "is-running",
    running: "is-running",
    succeeded: "is-success",
    failed: "is-failed",
    stopped: "",
  };
  return [labels[job.state] || job.state, classes[job.state] || ""];
}

function renderMetrics(summary) {
  const crawl = summary?.crawl || {};
  const graph = summary?.graph || {};
  const batch = summary?.batch || {};
  const seedTypes = crawl?.seeds?.types || {};
  const priorityCounts = seedTypes.priority_relations || {};
  const preScreen = seedTypes.pre_screen || {};
  const preScreenBreakdown = Number.isFinite(preScreen.checked)
    ? ` · pre-screen: ${preScreen.accepted || 0}/${preScreen.checked} đạt`
    : "";
  const priorityBreakdown = [
    ["Tactical", priorityCounts.TACTICALLY_INFLUENCED_BY],
    ["Conflict", priorityCounts.CONFLICTED_WITH],
  ]
    .filter(([, count]) => Number.isFinite(count))
    .map(([label, count]) => `${label}: ${count}`)
    .join(", ");
  const seedBreakdown = priorityBreakdown
    ? ` · batch ưu tiên: ${priorityBreakdown}${preScreenBreakdown}`
    : (crawl?.seeds?.discovered || 0) > 0
      ? ` · seed mới: ${seedTypes.clubs || 0} Club, ${seedTypes.players || 0} Player, ${seedTypes.coaches || 0} Coach, ${seedTypes.agents || 0} Agent, ${seedTypes.relation_pages || 0} trang theo quan hệ`
      : "";
  elements.metricCrawl.textContent = formatNumber(crawl.succeeded || 0);
  elements.metricCrawlDetail.textContent = `${crawl.failed || 0} lỗi, ${crawl.cache_hits || 0} từ cache${seedBreakdown}`;
  elements.metricNodes.textContent = formatNumber(graph.nodes);
  elements.metricEdges.textContent = formatNumber(graph.edges);
  if (Number.isFinite(batch.new_relations)) {
    const net = batch.net_change >= 0 ? `+${batch.net_change}` : `${batch.net_change}`;
    elements.metricRelations.textContent = `+${batch.new_relations} mới · -${batch.removed_relations || 0} bị loại · ròng ${net}`;
  } else if (batch.status === "awaiting_processing") {
    elements.metricRelations.textContent = `Đang chờ xử lý ${batch.new_pages || 0} trang mới`;
  } else {
    elements.metricRelations.textContent =
      typeof graph.relation_types === "number"
        ? `${graph.relation_types} loại quan hệ`
        : "Chưa có thống kê";
  }
}

function renderSteps(steps, job) {
  elements.stepList.replaceChildren();
  const active = jobIsActive(job);
  const completed = new Set(job?.completed_steps || []);

  for (const step of steps) {
    const row = document.createElement("li");
    row.className = "step";

    let status = step.done || completed.has(step.key) ? "Hoàn thành" : "Chờ chạy";
    if (step.done || completed.has(step.key)) row.classList.add("is-complete");
    if (job?.current_step === step.key && active) {
      status = "Đang chạy";
      row.classList.add("is-running");
    }
    if (job?.current_step === step.key && job.state === "failed") {
      status = "Thất bại";
      row.classList.add("is-failed");
    }

    const main = document.createElement("div");
    main.className = "step-main";
    const name = document.createElement("span");
    name.className = "step-name";
    name.textContent = step.label;
    const state = document.createElement("span");
    state.className = "step-status";
    state.textContent = status;
    main.append(name, state);

    const button = document.createElement("button");
    button.type = "button";
    button.className = "step-run";
    button.textContent = "Chạy bước này";
    button.disabled = active;
    button.addEventListener("click", () => runPipeline("step", step.key));
    row.append(main, button);
    elements.stepList.append(row);
  }
}

function renderDiscoveredPages(pages) {
  const rows = Array.isArray(pages) ? pages : [];
  elements.discoveredCount.textContent = `${formatNumber(rows.length)} trang`;
  elements.discoveredList.replaceChildren();
  if (!rows.length) {
    const empty = document.createElement("span");
    empty.className = "discovered-empty";
    empty.textContent = "Chưa có trang nào trong checkpoint.";
    elements.discoveredList.append(empty);
    return;
  }
  for (const page of rows) {
    const item = document.createElement("span");
    item.className = "discovered-item";
    item.textContent = page.title;
    item.title = page.page_id ? `page_id=${page.page_id} · revision=${page.revision_id || "?"}` : page.title;
    elements.discoveredList.append(item);
  }
}

function renderJob(job) {
  const active = jobIsActive(job);
  const nextJobId = job?.job_id || null;
  if (nextJobId !== currentJobId) {
    hiddenLogOffset = 0;
    lastLog = "";
  }
  currentJobId = nextJobId;
  const [label, stateClass] = jobLabel(job);
  elements.jobState.textContent = label;
  elements.jobState.className = `job-state ${stateClass}`.trim();
  elements.runRemaining.disabled = active;
  elements.reprocessSnapshot.disabled = active;
  elements.crawlLimit.disabled = active;
  for (const input of elements.priorityRelations) input.disabled = active;
  elements.stopJob.disabled = !active;
  elements.importNeo4j.disabled = active;

  if (!job) return;
  const logs = job.logs || [];
  currentLogCount = logs.length;
  const log = logs.slice(hiddenLogOffset).join("\n").trim();
  if (log && log !== lastLog) {
    const wasNearBottom =
      elements.logOutput.scrollHeight - elements.logOutput.scrollTop - elements.logOutput.clientHeight < 60;
    elements.logOutput.textContent = log;
    if (wasNearBottom || !lastLog) elements.logOutput.scrollTop = elements.logOutput.scrollHeight;
    lastLog = log;
  }
}

function renderOutputs(outputs) {
  elements.outputRows.replaceChildren();
  if (!outputs?.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty-cell";
    cell.textContent = "Chưa có file đầu ra.";
    row.append(cell);
    elements.outputRows.append(row);
    return;
  }

  for (const output of outputs.slice(0, 12)) {
    const row = document.createElement("tr");
    const values = [output.path, output.group, formatSize(output.size), formatTime(output.modified)];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value;
      cell.title = value;
      row.append(cell);
    }
    elements.outputRows.append(row);
  }
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Yêu cầu thất bại (${response.status})`);
  return payload;
}

async function refresh() {
  try {
    const data = await requestJson("/api/status");
    setConnection(true);
    renderMetrics(data.summary);
    renderDiscoveredPages(data.discovered_pages);
    renderSteps(data.steps || [], data.job);
    renderJob(data.job);
    renderOutputs(data.outputs || []);
    const delay = jobIsActive(data.job) ? 1200 : 4000;
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(refresh, delay);
  } catch (error) {
    setConnection(false);
    showNotice(`Không đọc được trạng thái: ${error.message}`, true);
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(refresh, 4000);
  }
}

function selectedLimit() {
  const limit = Number.parseInt(elements.crawlLimit.value, 10);
  if (!Number.isInteger(limit) || limit < 1 || limit > 1000) {
    throw new Error("Số trang crawl phải từ 1 đến 1.000.");
  }
  return limit;
}

function selectedPriorityRelations() {
  return elements.priorityRelations
    .filter((input) => input.checked)
    .map((input) => input.value);
}

async function runPipeline(mode, step = null) {
  try {
    const payload = { mode, limit: selectedLimit() };
    if (step) payload.step = step;
    const includesCrawl = ["crawl", "remaining", "full"].includes(mode)
      || (mode === "step" && step === "crawl");
    if (includesCrawl) payload.priority_relations = selectedPriorityRelations();
    showNotice("Đang khởi tạo tác vụ...");
    const data = await requestJson("/api/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    lastLog = "";
    elements.logOutput.textContent = "Đang chờ log từ pipeline...";
    showNotice(mode === "step" ? "Đã bắt đầu bước được chọn." : "Pipeline đã bắt đầu.");
    renderJob(data.job);
    await refresh();
  } catch (error) {
    showNotice(error.message, true);
  }
}

async function stopPipeline() {
  try {
    const data = await requestJson("/api/stop", {
      method: "POST",
      body: "{}",
    });
    showNotice(data.stopped ? "Đã gửi yêu cầu dừng." : "Không có tác vụ đang chạy.");
    await refresh();
  } catch (error) {
    showNotice(error.message, true);
  }
}

async function importNeo4j() {
  try {
    showNotice("Đang khởi tạo đồng bộ Neo4j...");
    const data = await requestJson("/api/neo4j/import", {
      method: "POST",
      body: "{}",
    });
    lastLog = "";
    hiddenLogOffset = 0;
    elements.logOutput.textContent = "Đang kết nối và đồng bộ graph vào Neo4j...";
    showNotice("Đã bắt đầu đồng bộ Neo4j. Theo dõi kết quả trong nhật ký chạy.");
    renderJob(data.job);
    await refresh();
  } catch (error) {
    showNotice(error.message, true);
  }
}

async function openNeo4j() {
  try {
    await requestJson("/api/neo4j/open", {
      method: "POST",
      body: "{}",
    });
    showNotice("Đã mở Neo4j Browser tại localhost:7474.");
  } catch (error) {
    showNotice(error.message, true);
  }
}

async function openFolder(location) {
  try {
    await requestJson("/api/open", {
      method: "POST",
      body: JSON.stringify({ location }),
    });
    showNotice("Đã mở thư mục kết quả.");
  } catch (error) {
    showNotice(error.message, true);
  }
}

elements.runRemaining.addEventListener("click", () => runPipeline("crawl"));
elements.reprocessSnapshot.addEventListener("click", () => runPipeline("process"));
elements.stopJob.addEventListener("click", stopPipeline);
elements.importNeo4j.addEventListener("click", importNeo4j);
elements.openNeo4j.addEventListener("click", openNeo4j);
elements.clearLog.addEventListener("click", () => {
  elements.logOutput.textContent = "Màn hình log đã được xóa. Log mới vẫn sẽ tiếp tục hiển thị.";
  hiddenLogOffset = currentLogCount;
  lastLog = "";
});

for (const button of document.querySelectorAll("[data-open]")) {
  button.addEventListener("click", () => openFolder(button.dataset.open));
}

refresh();
