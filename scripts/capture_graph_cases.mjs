import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const cdpPort = process.argv[2] ?? "9223";
const label = process.argv[3] ?? "capture";
const appUrl = "http://127.0.0.1:5173";
const outputDir = path.resolve("outputs", "ui-audit");

const wait = (duration) => new Promise((resolve) => setTimeout(resolve, duration));

async function openTarget() {
  const endpoint = `http://127.0.0.1:${cdpPort}/json/new?${encodeURIComponent(appUrl)}`;
  const response = await fetch(endpoint, { method: "PUT" });
  if (!response.ok) throw new Error(`Cannot open Chrome target: ${response.status}`);
  return response.json();
}

const target = await openTarget();
const socket = new WebSocket(target.webSocketDebuggerUrl);
const pending = new Map();
let requestId = 0;

socket.addEventListener("message", (event) => {
  const message = JSON.parse(String(event.data));
  if (!message.id) return;
  const request = pending.get(message.id);
  if (!request) return;
  pending.delete(message.id);
  if (message.error) request.reject(new Error(message.error.message));
  else request.resolve(message.result);
});

await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});

function send(method, params = {}) {
  requestId += 1;
  return new Promise((resolve, reject) => {
    pending.set(requestId, { resolve, reject });
    socket.send(JSON.stringify({ id: requestId, method, params }));
  });
}

async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text ?? "Browser evaluation failed");
  }
  return result.result.value;
}

async function waitFor(expression, timeout = 12000) {
  const startedAt = Date.now();
  while (Date.now() - startedAt < timeout) {
    if (await evaluate(`Boolean(${expression})`)) return;
    await wait(120);
  }
  throw new Error(`Timed out waiting for: ${expression}`);
}

async function selectEntity(query, expectedName) {
  const hasSelection = await evaluate(`Boolean(document.querySelector('.profile-copy h2'))`);
  if (hasSelection) {
    await evaluate(`document.querySelector('.header-search .icon-button')?.click()`);
    await waitFor(`!document.querySelector('.profile-copy h2')`);
    await wait(180);
  }
  await evaluate(`(() => {
    const input = document.querySelector('.header-search input');
    if (!input) return false;
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, ${JSON.stringify(query)});
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);

  await waitFor(`[...document.querySelectorAll('.search-results button strong')]
    .some((node) => node.textContent.trim() === ${JSON.stringify(expectedName)})`);

  await evaluate(`(() => {
    const label = [...document.querySelectorAll('.search-results button strong')]
      .find((node) => node.textContent.trim() === ${JSON.stringify(expectedName)});
    label?.closest('button')?.click();
  })()`);

  await waitFor(`document.querySelector('.profile-copy h2')?.textContent.trim() === ${JSON.stringify(expectedName)}
    && document.querySelector('.graph-canvas canvas')
    && !document.querySelector('.graph-loading')`);
  await wait(1400);
}

async function captureCase(slug) {
  await evaluate(`(() => {
    const graph = document.querySelector('.graph-panel');
    graph?.scrollIntoView({ block: 'start' });
    window.scrollBy(0, -16);
  })()`);
  await wait(250);
  const screenshot = await send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
  });
  const filePath = path.join(outputDir, `${label}-${slug}.png`);
  await writeFile(filePath, Buffer.from(screenshot.data, "base64"));
  return filePath;
}

async function captureCurrentViewport(slug) {
  const screenshot = await send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
  });
  const filePath = path.join(outputDir, `${label}-${slug}.png`);
  await writeFile(filePath, Buffer.from(screenshot.data, "base64"));
  return filePath;
}

async function selectFromSearchControl(controlIndex, query, expectedName) {
  await evaluate(`(() => {
    const control = document.querySelectorAll('.search-control')[${controlIndex}];
    const input = control?.querySelector('input');
    if (!input) return false;
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, ${JSON.stringify(query)});
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  await waitFor(`[...document.querySelectorAll('.search-control')[${controlIndex}]
    .querySelectorAll('.search-results button strong')]
    .some((node) => node.textContent.trim() === ${JSON.stringify(expectedName)})`);
  await evaluate(`(() => {
    const control = document.querySelectorAll('.search-control')[${controlIndex}];
    const label = [...control.querySelectorAll('.search-results button strong')]
      .find((node) => node.textContent.trim() === ${JSON.stringify(expectedName)});
    label?.closest('button')?.click();
  })()`);
  await wait(180);
}

try {
  await mkdir(outputDir, { recursive: true });
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride", {
    width: 1600,
    height: 1100,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await send("Page.navigate", { url: appUrl });
  await waitFor(`document.readyState === 'complete' && document.querySelector('.sidebar')`);
  await evaluate(`([...document.querySelectorAll('.sidebar nav button')]
    .find((button) => button.textContent.includes('Khám phá thực thể')))?.click()`);
  await waitFor(`document.querySelector('.header-search input')`);

  await selectEntity("Peppino Tirri", "Peppino Tirri");
  const small = await captureCase("small");
  await selectEntity("Manchester City", "Manchester City F.C.");
  const large = await captureCase("large");

  const canvasRect = await evaluate(`(() => {
    const rect = document.querySelector('.graph-canvas').getBoundingClientRect();
    return { left: rect.left, top: rect.top, width: rect.width, height: rect.height };
  })()`);
  await send("Input.dispatchMouseEvent", {
    type: "mouseMoved",
    x: canvasRect.left + canvasRect.width / 2,
    y: canvasRect.top + 60,
  });
  await wait(300);
  const hover = await captureCurrentViewport("large-hover");

  await send("Emulation.setDeviceMetricsOverride", {
    width: 760,
    height: 1000,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await wait(350);
  const mobile = await captureCase("large-mobile");
  if (!await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`)) {
    throw new Error("The graph page overflows horizontally at 760px.");
  }

  await send("Emulation.setDeviceMetricsOverride", {
    width: 390,
    height: 844,
    deviceScaleFactor: 1,
    mobile: true,
  });
  await wait(350);
  const phone = await captureCase("large-phone");
  if (!await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`)) {
    throw new Error("The graph page overflows horizontally at 390px.");
  }

  await send("Emulation.setDeviceMetricsOverride", {
    width: 1600,
    height: 1100,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await evaluate(`([...document.querySelectorAll('.sidebar nav button')]
    .find((button) => button.textContent.includes('Đường đi')))?.click()`);
  await waitFor(`document.querySelectorAll('.path-controls .search-control').length === 2`);
  await selectFromSearchControl(0, "Lionel Messi", "Lionel Messi");
  await selectFromSearchControl(1, "Pep Guardiola", "Pep Guardiola");
  await evaluate(`([...document.querySelectorAll('.path-controls button')]
    .find((button) => button.textContent.includes('Tìm đường nối')))?.click()`);
  await waitFor(`document.querySelector('.path-chain') && document.querySelector('.graph-canvas canvas')`);
  await wait(900);
  const pathGraph = await captureCase("path");

  process.stdout.write(`${small}\n${large}\n${hover}\n${mobile}\n${phone}\n${pathGraph}\n`);
} finally {
  socket.close();
  await fetch(`http://127.0.0.1:${cdpPort}/json/close/${target.id}`).catch(() => undefined);
}
