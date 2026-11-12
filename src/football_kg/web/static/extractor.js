const form = document.querySelector("#extractForm");
const batchSize = document.querySelector("#batchSize");
const runButton = document.querySelector("#runButton");
const notice = document.querySelector("#notice");
const emptyState = document.querySelector("#emptyState");
const loadingState = document.querySelector("#loadingState");
const resultArea = document.querySelector("#resultArea");
const summary = document.querySelector("#summary");
const pageNames = document.querySelector("#pageNames");
const jsonOutput = document.querySelector("#jsonOutput");
const copyButton = document.querySelector("#copyButton");

function showNotice(message, isError = false) {
  notice.textContent = message;
  notice.classList.toggle("is-error", isError);
  notice.hidden = !message;
}

function setLoading(loading) {
  batchSize.disabled = loading;
  runButton.disabled = loading;
  runButton.textContent = loading ? "Đang chạy" : "Chạy trích xuất";
  loadingState.hidden = !loading;
  if (loading) {
    emptyState.hidden = true;
    resultArea.hidden = true;
  }
}

function renderSummary(result) {
  const values = [
    ["Trang", result.pages.length],
    ["Đoạn", result.paragraphs],
    ["Câu", result.sentences],
    ["Relations", result.relations.length],
  ];
  summary.replaceChildren();
  for (const [label, value] of values) {
    const item = document.createElement("div");
    item.className = "summary-item";
    const name = document.createElement("span");
    const count = document.createElement("strong");
    name.textContent = label;
    count.textContent = String(value);
    item.append(name, count);
    summary.append(item);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showNotice("");
  const limit = Number(batchSize.value);
  try {
    if (!Number.isInteger(limit) || limit < 1 || limit > 5) {
      throw new Error("Batch phải có từ 1 đến 5 trang.");
    }
    setLoading(true);
    const response = await fetch("/api/inspect/text-extraction", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ limit }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `Yêu cầu thất bại (${response.status})`);

    const result = payload.result;
    renderSummary(result);
    pageNames.textContent = result.pages.join(" | ");
    jsonOutput.textContent = JSON.stringify(result, null, 2);
    setLoading(false);
    resultArea.hidden = false;
    showNotice(`Đã quét ${result.sentences} câu và tìm thấy ${result.relations.length} relation.`);
  } catch (error) {
    setLoading(false);
    emptyState.hidden = false;
    showNotice(error.message, true);
  }
});

copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(jsonOutput.textContent);
    copyButton.textContent = "Đã sao chép";
    setTimeout(() => { copyButton.textContent = "Sao chép"; }, 1200);
  } catch {
    showNotice("Trình duyệt không cho phép sao chép tự động.", true);
  }
});
