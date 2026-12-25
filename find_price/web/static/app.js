"use strict";

const JOB_KEY = "pricefinder.jobId";
const API_CREDS_KEY = "pricefinder.apiCreds";
const FALLBACK_MODES = [
  { id: "brand_official", label: "品牌官方旗舰店" },
  { id: "any_flagship", label: "旗舰店（优先品牌官方）" },
  { id: "all_shops", label: "全部店铺" },
  { id: "secondary", label: "站外二级市场" },
  { id: "secondary_sample", label: "二级市场·小样" },
];
const MODE_DESCRIPTIONS = {
  brand_official: "只用品牌官方旗舰店：同规格优先，否则按同款正装大规格折算。",
  any_flagship: "优先品牌官方旗舰店；找不到时使用其他旗舰店，仍不做非旗舰店比价。",
  all_shops: "不做旗舰店筛选，输出全部店铺的匹配明细与价格汇总。",
  secondary: "淘宝代购 + 个人/昵称 C 店，合并统计二级市场价格带；排旗舰/自营/专营/二手。",
  secondary_sample: "二级市场小样口径：小样/试用装标题不剔除，规格仍严格匹配；结果单独输出，不与正装价格带混用。",
};
function isSecondaryMode(mode) {
  return mode === "secondary" || mode === "secondary_sample";
}

const STATUS_LABELS = {
  queued: "排队中",
  running: "查询中",
  done: "已完成",
  cancelled: "已取消",
  failed: "失败",
};
const FLAGSHIP_HEADERS = [
  "序号",
  "查询词",
  "结果类型",
  "店铺",
  "规格",
  "同规格价格(元)",
  "正装规格",
  "正装大规格单价(元)",
  "换算小规格总价(元)",
  "折算单支价(元)",
  "商品标题",
  "商品链接",
  "备注",
];
const FLAGSHIP_CLASSES = ["num", "", "type", "", "", "num", "", "num", "num", "num", "wide", "", "wide"];
const ALL_HEADERS = [
  "序号",
  "查询词",
  "匹配数",
  "最低原价",
  "中位原价",
  "平均原价",
  "最低价店铺",
  "最低价商品",
  "最低价链接",
  "抓取时间",
  "明细",
];
const ALL_CLASSES = ["num", "", "num", "num", "num", "num", "", "wide", "", "", ""];
const SECONDARY_HEADERS = [
  "序号",
  "查询词",
  "规格",
  "样本状态",
  "低价带(P10–上限)",
  "主流价",
  "锚点样本(listing/店铺)",
  "可信度",
  "明细",
  "备注",
];
const SECONDARY_CLASSES = ["num", "qcell", "nowrap", "type", "nowrap", "num", "num", "", "", "wide"];
const DETAIL_HEADERS = ["价格排名", "商品标题", "原价(元)", "出价店铺", "销量", "匹配度", "商品链接"];
const SECONDARY_DETAIL_HEADERS = [
  "分组",
  "商品标题",
  "店铺",
  "店铺类型",
  "价格(元)",
  "价格口径",
  "闸门结论",
  "低价锚点",
  "原因",
  "商品链接",
];

const state = {
  config: null,
  mode: "brand_official",
  tab: "paste",
  file: null,
  jobId: null,
  snapshot: null,
  results: [],
  seen: 0,
  pollTimer: null,
  filter: "全部",
  search: "",
  openDetails: new Set(),
  busy: false,
  apiMode: "default",
  lastRenderKey: "",
};

const $ = (id) => document.getElementById(id);

function create(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

let toastTimer = null;
function toast(message, isError = false) {
  const node = $("toast");
  node.textContent = message;
  node.className = "toast" + (isError ? " is-error" : "");
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    node.hidden = true;
  }, isError ? 6000 : 3200);
}

function setFormStatus(text, kind) {
  const node = $("form-status");
  node.textContent = text || "";
  node.className = "form-status" + (kind ? " is-" + kind : "");
}

function rememberJob(jobId) {
  localStorage.setItem(JOB_KEY, jobId);
  if (window.history && window.history.replaceState) {
    const url = new URL(window.location.href);
    url.searchParams.set("job", jobId);
    window.history.replaceState(null, "", url);
  }
}

function forgetJob() {
  localStorage.removeItem(JOB_KEY);
  if (window.history && window.history.replaceState) {
    const url = new URL(window.location.href);
    url.searchParams.delete("job");
    window.history.replaceState(null, "", url);
  }
}

async function api(path, options) {
  const init = Object.assign({}, options || {});
  if (init.body !== undefined) {
    init.headers = Object.assign({ "Content-Type": "application/json" }, init.headers || {});
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (_error) {
      payload = null;
    }
  }
  if (!response.ok) {
    const error = new Error((payload && payload.error) || "请求失败（HTTP " + response.status + "）");
    error.status = response.status;
    throw error;
  }
  return payload;
}

function numberOrNull(id) {
  const raw = $(id).value.trim();
  if (raw === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function parseTime(value) {
  if (!value) return null;
  const date = new Date(String(value).replace(" ", "T"));
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDuration(totalSeconds) {
  const seconds = Math.max(0, Math.round(totalSeconds));
  if (seconds < 60) return seconds + " 秒";
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return minutes + " 分 " + rest + " 秒";
  const hours = Math.floor(minutes / 60);
  return hours + " 小时 " + (minutes % 60) + " 分";
}

function formatBytes(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(2) + " MB";
}

function fmtPrice(value) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(2) : String(value);
}

function numText(value) {
  if (value === null || value === undefined || value === "") return "";
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(2) : String(value);
}

function textOrDash(value) {
  return value === null || value === undefined || value === "" ? "—" : String(value);
}

function makeLink(url, label) {
  const raw = typeof url === "string" ? url.trim() : "";
  if (!raw) return create("span", "is-muted", "—");
  let href = raw;
  if (href.startsWith("//")) href = "https:" + href;
  if (!/^https?:\/\//i.test(href)) return create("span", "is-muted", "—");
  const anchor = create("a", "link", label || "打开");
  anchor.href = href;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  return anchor;
}

function typeBadge(type) {
  const classes = {
    "同规格": "same",
    "大规格换算": "convert",
    "仅价格": "price",
    "未找到": "none",
    "失败": "failed",
    "已取消": "cancelled",
    "已出带": "same",
    "样本不足": "convert",
    "无数据": "none",
    "数据异常": "failed",
  };
  return create("span", "badge " + (classes[type] || "none"), type);
}

/* ---------------- API 凭据 ---------------- */

function readStoredCredentials() {
  const stores = [
    [localStorage, true],
    [sessionStorage, false],
  ];
  for (const [store, remembered] of stores) {
    try {
      const raw = store.getItem(API_CREDS_KEY);
      if (!raw) continue;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        return {
          app_key: String(parsed.app_key || ""),
          app_secret: String(parsed.app_secret || ""),
          adzone_id: String(parsed.adzone_id || ""),
          remembered: remembered,
        };
      }
    } catch (_error) {
      /* 忽略损坏或不可用的浏览器存储 */
    }
  }
  return null;
}

function removeStoredCredentials() {
  try {
    sessionStorage.removeItem(API_CREDS_KEY);
    localStorage.removeItem(API_CREDS_KEY);
  } catch (_error) {
    /* 浏览器禁用存储时忽略 */
  }
}

function setApiMode(mode) {
  state.apiMode = mode === "custom" ? "custom" : "default";
  document.querySelectorAll("#api-switch .mode-option").forEach((button) => {
    const active = button.dataset.api === state.apiMode;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
  });
  $("api-custom-panel").hidden = state.apiMode !== "custom";
  $("api-status").textContent =
    state.apiMode === "custom"
      ? "当前将使用你填写的淘宝客 API 凭据查询。"
      : "当前使用默认 API（config.yaml 中的凭据）。";
}

function loadApiSettings() {
  const saved = readStoredCredentials();
  if (saved) {
    $("api-key").value = saved.app_key;
    $("api-secret").value = saved.app_secret;
    $("api-adzone").value = saved.adzone_id;
    $("api-remember").checked = saved.remembered;
    state.apiMode = "custom";
  }
  setApiMode(state.apiMode);
}

function currentCredentials() {
  return {
    app_key: $("api-key").value.trim(),
    app_secret: $("api-secret").value.trim(),
    adzone_id: $("api-adzone").value.trim(),
  };
}

function persistCredentials(credentials) {
  removeStoredCredentials();
  if (!credentials.app_key && !credentials.app_secret) return;
  try {
    const payload = JSON.stringify(credentials);
    if ($("api-remember").checked) localStorage.setItem(API_CREDS_KEY, payload);
    else sessionStorage.setItem(API_CREDS_KEY, payload);
  } catch (_error) {
    /* 浏览器禁用存储不影响本次查询 */
  }
}

function clearCredentials() {
  if (state.busy) return;
  $("api-key").value = "";
  $("api-secret").value = "";
  $("api-adzone").value = "";
  $("api-remember").checked = false;
  removeStoredCredentials();
  setApiMode("default");
  toast("已清除填写的 API 凭据");
}

/* ---------------- 模式与输入 ---------------- */

function renderModes() {
  const wrap = $("mode-switch");
  wrap.replaceChildren();
  const modes = (state.config && state.config.modes) || FALLBACK_MODES;
  modes.forEach((mode) => {
    const button = create("button", "mode-option");
    button.type = "button";
    button.dataset.mode = mode.id;
    if (mode.id === state.mode) button.classList.add("is-active");
    button.disabled = state.busy;
    button.append(
      create("strong", "", mode.label),
      create("small", "", MODE_DESCRIPTIONS[mode.id] || "")
    );
    button.addEventListener("click", () => setMode(mode.id));
    wrap.append(button);
  });
  $("mode-desc").textContent = MODE_DESCRIPTIONS[state.mode] || "";
}

function setMode(mode) {
  if (state.busy) return;
  state.mode = mode;
  renderModes();
}

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".tab").forEach((button) => {
    const active = button.dataset.tab === tab;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
  });
  $("panel-paste").hidden = tab !== "paste";
  $("panel-file").hidden = tab !== "file";
}

function setFile(file) {
  if (!file) return;
  if (!/\.(xlsx|xlsm|csv)$/i.test(file.name)) {
    toast("仅支持 .xlsx / .xlsm / .csv 文件", true);
    state.file = null;
    $("file-info").hidden = true;
    return;
  }
  if (file.size > 5 * 1024 * 1024) {
    toast("文件超过 5 MiB，请分批上传", true);
    state.file = null;
    $("file-info").hidden = true;
    return;
  }
  state.file = file;
  const info = $("file-info");
  info.hidden = false;
  info.textContent = file.name + " · " + formatBytes(file.size);
}

function fileToBase64(file) {
  return file.arrayBuffer().then((buffer) => {
    const bytes = new Uint8Array(buffer);
    const parts = [];
    const chunk = 0x8000;
    for (let index = 0; index < bytes.length; index += chunk) {
      parts.push(String.fromCharCode.apply(null, bytes.subarray(index, index + chunk)));
    }
    return btoa(parts.join(""));
  });
}

function fillDefaults() {
  const defaults = (state.config && state.config.defaults) || {};
  const secondaryDefaults = (state.config && state.config.secondary_defaults) || {};
  const pages =
    isSecondaryMode(state.mode) && secondaryDefaults.max_pages !== undefined
      ? secondaryDefaults.max_pages
      : defaults.max_pages;
  $("opt-top").value = defaults.top_n === null || defaults.top_n === undefined ? "" : defaults.top_n;
  $("opt-pages").value = pages === null || pages === undefined ? "" : pages;
  $("opt-variants").value =
    isSecondaryMode(state.mode) && secondaryDefaults.max_variants !== undefined
      ? secondaryDefaults.max_variants
      : "";
  $("opt-workers").value =
    isSecondaryMode(state.mode) && secondaryDefaults.workers !== undefined
      ? secondaryDefaults.workers
      : "";
  $("opt-allow-sample").checked =
    isSecondaryMode(state.mode) && Boolean(secondaryDefaults.allow_sample);
  $("opt-threshold").value =
    defaults.relevance_threshold === null || defaults.relevance_threshold === undefined
      ? ""
      : defaults.relevance_threshold;
  $("opt-delay").value =
    defaults.qps_delay === null || defaults.qps_delay === undefined ? "" : defaults.qps_delay;
  $("opt-brands").value = (defaults.brand_keywords || []).join(", ");
}

function setBusy(busy, message) {
  state.busy = busy;
  const submit = $("submit-btn");
  submit.disabled = busy;
  submit.textContent = busy ? "查询中…" : "开始查询";
  const cancel = $("cancel-btn");
  cancel.hidden = !busy;
  cancel.disabled = false;
  document.querySelectorAll("#mode-switch .mode-option").forEach((button) => {
    button.disabled = busy;
  });
  document.querySelectorAll("#api-switch .mode-option").forEach((button) => {
    button.disabled = busy;
  });
  ["api-key", "api-secret", "api-adzone", "api-remember", "api-clear"].forEach((id) => {
    $(id).disabled = busy;
  });
  if (message !== undefined) setFormStatus(message);
}

function resetResults() {
  clearTimeout(state.pollTimer);
  state.results = [];
  state.seen = 0;
  state.snapshot = null;
  state.filter = "全部";
  state.search = "";
  state.openDetails.clear();
  state.lastRenderKey = "";
  $("search-input").value = "";
  $("results-card").hidden = true;
  $("result-head").replaceChildren();
  $("result-body").replaceChildren();
  $("progress-card").hidden = true;
  $("progress-bar").value = 0;
  $("progress-count").textContent = "0 / 0";
  $("progress-current").textContent = "准备中…";
  $("progress-eta").textContent = "";
  $("stat-done").textContent = "0";
  $("stat-failed").textContent = "0";
  $("stat-cancelled").textContent = "0";
  $("stat-elapsed").textContent = "";
}

/* ---------------- 任务提交与轮询 ---------------- */

async function submitJob() {
  if (state.busy) return;

  let credentials = null;
  if (state.apiMode === "custom") {
    credentials = currentCredentials();
    if (!credentials.app_key || !credentials.app_secret) {
      toast("使用自定义 API 时请同时填写 App Key 和 App Secret", true);
      (!credentials.app_key ? $("api-key") : $("api-secret")).focus();
      return;
    }
  }

  let source = null;
  if (state.tab === "paste") {
    const text = $("paste-input").value.trim();
    if (!text) {
      toast("请先粘贴商品内容", true);
      $("paste-input").focus();
      return;
    }
    source = { type: "text", text: text };
  } else {
    if (!state.file) {
      toast("请先选择 .xlsx / .xlsm / .csv 文件", true);
      $("drop-zone").click();
      return;
    }
    setBusy(true, "正在读取文件…");
    try {
      const data = await fileToBase64(state.file);
      source = {
        type: "file",
        filename: state.file.name,
        data: data,
        sheet: $("sheet-input").value.trim() || null,
        column: $("column-input").value.trim() || null,
      };
    } catch (_error) {
      setBusy(false);
      toast("读取文件失败", true);
      return;
    }
  }

  const options = {
    top_n: numberOrNull("opt-top"),
    max_pages: numberOrNull("opt-pages"),
    max_variants: numberOrNull("opt-variants"),
    workers: numberOrNull("opt-workers"),
    allow_sample: $("opt-allow-sample").checked,
    relevance_threshold: numberOrNull("opt-threshold"),
    qps_delay: numberOrNull("opt-delay"),
    brand_keywords: $("opt-brands").value.trim() || null,
  };

  resetResults();
  setBusy(true, "正在创建任务…");
  try {
    const snapshot = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({
        mode: state.mode,
        source: source,
        options: options,
        credentials: credentials || undefined,
      }),
    });
    if (credentials) persistCredentials(credentials);
    state.jobId = snapshot.job_id;
    rememberJob(snapshot.job_id);
    state.snapshot = snapshot;
    applySnapshot(snapshot);
    setFormStatus("任务已创建，正在查询…");
    poll();
  } catch (error) {
    setBusy(false);
    setFormStatus(error.message, "error");
    toast(error.message, true);
  }
}

async function cancelJob() {
  if (!state.jobId) return;
  $("cancel-btn").disabled = true;
  try {
    await api("/api/jobs/" + encodeURIComponent(state.jobId) + "/cancel", {
      method: "POST",
      body: "{}",
    });
    setFormStatus("正在取消，等待当前商品结束…");
  } catch (error) {
    $("cancel-btn").disabled = false;
    toast(error.message, true);
  }
}

async function poll() {
  if (!state.jobId) return;
  clearTimeout(state.pollTimer);
  try {
    const snapshot = await api("/api/jobs/" + encodeURIComponent(state.jobId));
    state.snapshot = snapshot;
    applySnapshot(snapshot);
    await fetchNewResults();
    renderResults(snapshot);
    if (snapshot.status === "queued" || snapshot.status === "running") {
      state.pollTimer = setTimeout(poll, 900);
    } else {
      finishJob(snapshot, false);
    }
  } catch (error) {
    if (error.status === 404) {
      resetJob("任务已失效，请重新提交");
      return;
    }
    setFormStatus("连接中断，正在重试…", "error");
    state.pollTimer = setTimeout(poll, 2000);
  }
}

async function fetchNewResults() {
  let guard = 0;
  while (guard < 30) {
    guard += 1;
    const payload = await api(
      "/api/jobs/" +
        encodeURIComponent(state.jobId) +
        "/results?after=" +
        encodeURIComponent(String(state.seen)) +
        "&limit=200"
    );
    if (!payload.items || payload.items.length === 0) break;
    payload.items.forEach((item) => {
      if (!state.results.some((existing) => existing.index === item.index)) {
        state.results.push(item);
      }
    });
    state.results.sort((a, b) => a.index - b.index);
    state.seen = payload.next_after;
    if (!payload.has_more || payload.items.length < 200) break;
  }
}

function applySnapshot(snapshot) {
  $("progress-card").hidden = false;
  const total = snapshot.total || 0;
  const processed = snapshot.processed || 0;
  const percent = total ? Math.round((processed / total) * 100) : 0;
  $("progress-bar").value = percent;
  $("progress-count").textContent = processed + " / " + total;

  if (snapshot.status === "running") {
    const pending = (snapshot.items || []).find((item) => item.status === "pending");
    const last = snapshot.metrics && snapshot.metrics.last_query;
    $("progress-current").textContent = pending
      ? "正在查询：" + pending.query
      : last
      ? "已完成：" + last
      : "准备查询…";
  } else if (snapshot.status === "queued") {
    $("progress-current").textContent = "排队等待中…";
  } else {
    $("progress-current").textContent = STATUS_LABELS[snapshot.status] || snapshot.status;
  }

  const started = parseTime(snapshot.started_at);
  const ended = parseTime(snapshot.ended_at);
  const elapsed = started ? Math.max(0, ((ended || new Date()) - started) / 1000) : 0;
  if (snapshot.status === "running" && started && processed > 0 && total > processed) {
    $("progress-eta").textContent = "预计剩余 " + formatDuration((elapsed / processed) * (total - processed));
  } else {
    $("progress-eta").textContent = "";
  }
  $("stat-elapsed").textContent = started ? "用时 " + formatDuration(elapsed) : "";

  const items = snapshot.items || [];
  $("stat-done").textContent = String(items.filter((item) => item.status === "done").length);
  $("stat-failed").textContent = String(items.filter((item) => item.status === "failed").length);
  $("stat-cancelled").textContent = String(items.filter((item) => item.status === "cancelled").length);
}

function finishJob(snapshot, silent) {
  setBusy(false);
  renderResults(snapshot);
  if (snapshot.status === "done") {
    setFormStatus("查询完成，可下载价格清单", "ok");
    if (!silent) toast("查询完成，共 " + snapshot.total + " 个商品");
  } else if (snapshot.status === "cancelled") {
    setFormStatus("任务已取消，已完成部分仍可查看和导出", "ok");
    if (!silent) toast("任务已取消");
  } else if (snapshot.status === "failed") {
    const message = snapshot.error || "任务失败";
    setFormStatus(message, "error");
    if (!silent) toast(message, true);
  }
}

function resetJob(message) {
  clearTimeout(state.pollTimer);
  forgetJob();
  state.jobId = null;
  state.snapshot = null;
  state.results = [];
  state.seen = 0;
  state.lastRenderKey = "";
  $("progress-card").hidden = true;
  $("results-card").hidden = true;
  setBusy(false);
  if (message) toast(message, true);
}

async function restoreJob() {
  const jobFromUrl = new URLSearchParams(window.location.search).get("job");
  const jobId = jobFromUrl || localStorage.getItem(JOB_KEY);
  if (!jobId) return;
  try {
    const snapshot = await api("/api/jobs/" + encodeURIComponent(jobId));
    state.jobId = jobId;
    state.snapshot = snapshot;
    rememberJob(jobId);
    if (snapshot.mode && MODE_DESCRIPTIONS[snapshot.mode]) {
      state.mode = snapshot.mode;
      renderModes();
    }
    applySnapshot(snapshot);
    if (snapshot.status === "queued" || snapshot.status === "running") {
      setBusy(true, "任务进行中…");
      poll();
      return;
    }
    await fetchNewResults();
    renderResults(snapshot);
    setBusy(false);
    finishJob(snapshot, true);
  } catch (error) {
    if (error.status === 404) {
      forgetJob();
    } else {
      toast("恢复任务失败：" + error.message, true);
    }
  }
}

/* ---------------- 结果渲染 ---------------- */

function searchText(item) {
  const parts = [item.query || "", item.status || "", item.error || ""];
  if (item.result) {
    Object.keys(item.result).forEach((key) => {
      if (typeof item.result[key] === "string") parts.push(item.result[key]);
    });
  }
  if (item.summary) {
    Object.keys(item.summary).forEach((key) => {
      if (typeof item.summary[key] === "string") parts.push(item.summary[key]);
    });
  }
  if (Array.isArray(item.detail)) {
    item.detail.forEach((row) => {
      parts.push(row["商品标题"] || "", row["出价店铺"] || "", row["店铺"] || "");
    });
  }
  return parts.join(" ");
}

function secondaryStatus(item) {
  if (item.status === "failed") return "失败";
  if (item.status === "cancelled") return "已取消";
  if (item.status === "done") return (item.result && item.result["样本状态"]) || "无数据";
  return "";
}

function visibleItems(mode) {
  const query = state.search.trim().toLowerCase();
  return state.results.filter((item) => {
    if (isSecondaryMode(mode)) {
      if (state.filter !== "全部" && secondaryStatus(item) !== state.filter) return false;
    } else if (state.filter !== "全部") {
      if (state.filter === "失败") {
        if (item.status !== "failed") return false;
      } else if (state.filter === "已取消") {
        if (item.status !== "cancelled") return false;
      } else {
        if (item.status !== "done") return false;
        const type = item.kind === "flagship" && item.result ? item.result["结果类型"] : null;
        if (type !== state.filter) return false;
      }
    }
    if (query && !searchText(item).toLowerCase().includes(query)) return false;
    return true;
  });
}

function appendCell(row, content, className) {
  const cell = create("td", className || "");
  if (content instanceof Node) {
    cell.append(content);
  } else {
    cell.textContent = content === null || content === undefined ? "" : String(content);
  }
  row.append(cell);
  return cell;
}

function appendHeader(row, text, className) {
  const cell = create("th", className || "");
  cell.textContent = text;
  row.append(cell);
}

function renderResults(snapshot) {
  if (!snapshot) return;
  const finished = ["done", "cancelled", "failed"].includes(snapshot.status);
  if (state.results.length === 0 && !finished) {
    $("results-card").hidden = true;
    return;
  }
  $("results-card").hidden = false;

  const mode = snapshot.mode || state.mode;
  const openKey = Array.from(state.openDetails).sort((a, b) => a - b).join(",");
  const key = [
    state.results.length,
    state.filter,
    state.search,
    snapshot.status,
    snapshot.processed,
    mode,
    openKey,
  ].join("|");
  if (key === state.lastRenderKey) {
    updateResultToolbar(snapshot);
    return;
  }
  state.lastRenderKey = key;

  const wrap = $("table-wrap");
  const scrollTop = wrap ? wrap.scrollTop : 0;

  renderSummary(snapshot, mode);
  renderFilterChips(mode);
  updateResultToolbar(snapshot);

  const headers =
    mode === "all_shops"
      ? ALL_HEADERS
      : isSecondaryMode(mode)
      ? SECONDARY_HEADERS
      : FLAGSHIP_HEADERS;
  const classes =
    mode === "all_shops"
      ? ALL_CLASSES
      : isSecondaryMode(mode)
      ? SECONDARY_CLASSES
      : FLAGSHIP_CLASSES;
  const headRow = create("tr");
  headers.forEach((header, index) => appendHeader(headRow, header, classes[index]));
  $("result-head").replaceChildren(headRow);

  const rows = visibleItems(mode);
  const body = $("result-body");
  body.replaceChildren();
  if (rows.length === 0) {
    const row = create("tr");
    const cell = create("td", "empty", "当前筛选下没有结果");
    cell.colSpan = headers.length;
    row.append(cell);
    body.append(row);
  } else if (mode === "all_shops") {
    rows.forEach((item) => renderAllShopsRow(body, item));
  } else if (isSecondaryMode(mode)) {
    rows.forEach((item) => renderSecondaryRow(body, item));
  } else {
    rows.forEach((item) => renderFlagshipRow(body, item));
  }

  if (wrap) wrap.scrollTop = scrollTop;
}

function renderSummary(snapshot, mode) {
  const modeLabel = snapshot.mode_label || (state.mode === mode ? "" : mode);
  let text = (modeLabel ? modeLabel + " · " : "") + "共 " + state.results.length + " 个商品";
  if (isSecondaryMode(mode)) {
    const counts = { 已出带: 0, 样本不足: 0, 无数据: 0, 失败: 0, 已取消: 0 };
    state.results.forEach((item) => {
      const status = secondaryStatus(item);
      if (counts[status] !== undefined) counts[status] += 1;
    });
    const order = ["已出带", "样本不足", "无数据", "失败", "已取消"];
    const parts = order
      .filter((name) => counts[name])
      .map((name) => name + " " + counts[name]);
    if (parts.length) text += " · " + parts.join(" · ");
  } else if (mode === "all_shops") {
    const details = state.results.reduce(
      (sum, item) => sum + (Array.isArray(item.detail) ? item.detail.length : 0),
      0
    );
    text += " · 明细 " + details + " 条";
  } else {
    const counts = {};
    state.results.forEach((item) => {
      let type = "未找到";
      if (item.status === "failed") type = "失败";
      else if (item.status === "cancelled") type = "已取消";
      else if (item.result && item.result["结果类型"]) type = item.result["结果类型"];
      counts[type] = (counts[type] || 0) + 1;
    });
    const order = ["同规格", "大规格换算", "仅价格", "未找到", "失败", "已取消"];
    const parts = order
      .filter((name) => counts[name])
      .map((name) => name + " " + counts[name]);
    if (parts.length) text += " · " + parts.join(" · ");
  }
  if (snapshot.api_source === "custom") {
    text += " · 自定义 API";
  }
  if (snapshot.status === "running" || snapshot.status === "queued") {
    text += " · 进度 " + snapshot.processed + "/" + snapshot.total;
  }
  $("result-summary").textContent = text;
}

function renderFilterChips(mode) {
  const wrap = $("filter-chips");
  wrap.replaceChildren();
  const counts = {};
  if (isSecondaryMode(mode)) {
    counts["全部"] = state.results.length;
    ["已出带", "样本不足", "无数据", "数据异常", "失败", "已取消"].forEach((name) => {
      counts[name] = 0;
    });
    state.results.forEach((item) => {
      const status = secondaryStatus(item);
      if (counts[status] !== undefined) counts[status] += 1;
    });
  } else if (mode === "all_shops") {
    counts["全部"] = state.results.length;
    counts["失败"] = state.results.filter((item) => item.status === "failed").length;
    counts["已取消"] = state.results.filter((item) => item.status === "cancelled").length;
  } else {
    counts["全部"] = state.results.length;
    ["同规格", "大规格换算", "仅价格", "未找到", "失败", "已取消"].forEach((name) => {
      counts[name] = 0;
    });
    state.results.forEach((item) => {
      if (item.status === "failed") counts["失败"] += 1;
      else if (item.status === "cancelled") counts["已取消"] += 1;
      else if (item.status === "done" && item.result) {
        const type = item.result["结果类型"] || "未找到";
        counts[type] = (counts[type] || 0) + 1;
      }
    });
  }
  const keys =
    mode === "all_shops"
      ? ["全部", "失败", "已取消"]
      : isSecondaryMode(mode)
      ? ["全部", "已出带", "样本不足", "不收敛", "无数据", "数据异常", "失败", "已取消"]
      : ["全部", "同规格", "大规格换算", "仅价格", "未找到", "失败", "已取消"];
  if (!keys.includes(state.filter)) state.filter = "全部";
  keys.forEach((name) => {
    const button = create("button", "chip");
    button.type = "button";
    if (state.filter === name) button.classList.add("is-active");
    button.append(create("span", "", name));
    const count = create("span", "chip-count", String(counts[name] || 0));
    button.append(count);
    button.addEventListener("click", () => {
      state.filter = name;
      renderResults(state.snapshot);
    });
    wrap.append(button);
  });
}

function updateResultToolbar(snapshot) {
  const exportable = ["done", "cancelled"].includes(snapshot.status);
  $("export-btn").disabled = !exportable;
  $("copy-btn").disabled = visibleItems(snapshot.mode || state.mode).length === 0;
  const mode = snapshot.mode || state.mode;
  $("result-note").textContent =
    isSecondaryMode(mode)
      ? "价格为商品级最低 SKU 促销价（zk_final_price，券达标时减券），不含运费。低价带 = P10 到 min(max(P10×1.2, P25), P50)；主流价 = 店铺代表价 ±5% 窗口众数（一店一票），样本不足回退低价位 P50；样本不足时价格带按主流价 ±5% 展示。代购与个人/昵称店合并统计，不拆子渠道。展开「明细」可看低价锚点/入池/剔除/未确认样本。"
      : mode === "all_shops"
      ? "价格均为原价（reserve_price）。全部店铺模式按匹配度保留前 N 条，展开「明细」可看每条出价店铺；表格可左右滚动查看全部列。"
      : "价格均为原价（reserve_price）。「仅价格」表示官方标题未写规格，无法确认同规格或折算；未找到表示该口径下没有可用旗舰店价格；表格可左右滚动查看全部列。";
}

function renderFlagshipRow(body, item) {
  const row = create("tr");
  appendCell(row, item.index + 1, "num");
  appendCell(row, item.query, "qcell");

  if (item.status === "failed") {
    appendCell(row, typeBadge("失败"), "type");
    for (let index = 0; index < 9; index += 1) appendCell(row, "—", "is-muted");
    appendCell(row, item.error || "未知错误", "wide");
    body.append(row);
    return;
  }
  if (item.status === "cancelled") {
    appendCell(row, typeBadge("已取消"), "type");
    for (let index = 0; index < 9; index += 1) appendCell(row, "—", "is-muted");
    appendCell(row, "任务已取消，未查询", "wide");
    body.append(row);
    return;
  }

  const result = item.result || {};
  appendCell(row, typeBadge(result["结果类型"] || "未找到"), "type");
  appendCell(row, textOrDash(result["店铺"]), "nowrap");
  appendCell(row, textOrDash(result["规格"]), "nowrap");
  appendCell(row, fmtPrice(result["同规格价格(元)"]), "num");
  appendCell(row, textOrDash(result["正装规格"]), "nowrap");
  appendCell(row, fmtPrice(result["正装大规格单价(元)"]), "num");
  appendCell(row, fmtPrice(result["换算小规格总价(元)"]), "num");
  appendCell(row, fmtPrice(result["折算单支价(元)"]), "num");
  appendCell(row, textOrDash(result["商品标题"]), "wide");
  appendCell(row, makeLink(result["商品链接"], "打开"));
  appendCell(row, textOrDash(result["备注"]), "wide is-muted");
  body.append(row);
}

function renderSecondaryRow(body, item) {
  const row = create("tr");
  row.dataset.main = "1";
  appendCell(row, item.index + 1, "num");
  appendCell(row, item.query, "qcell");

  if (item.status === "failed" || item.status === "cancelled") {
    appendCell(row, "—", "nowrap");
    appendCell(row, typeBadge(item.status === "failed" ? "失败" : "已取消"), "type");
    for (let index = 0; index < 4; index += 1) appendCell(row, "—", "is-muted");
    appendCell(row, "—", "is-muted");
    appendCell(
      row,
      item.status === "failed" ? "失败: " + (item.error || "未知错误") : "任务已取消，未查询",
      "wide"
    );
    body.append(row);
    return;
  }

  const result = item.result || {};
  appendCell(row, textOrDash(result["规格"]), "nowrap");
  appendCell(row, typeBadge(result["样本状态"] || "无数据"), "type");
  const bandCell = appendCell(row, result["价格带"] ? result["价格带"] : "—", "nowrap");
  if (result["价格校验"]) bandCell.title = result["价格校验"];
  const priceCell = appendCell(row, fmtPrice(result["主流价"]), "num");
  const priceHint = [
    result["主流价方式"],
    result["主流簇样本"],
    result["多峰"] === "是" ? "多峰" : "",
    result["主流价提示"],
  ]
    .filter(Boolean)
    .join("；");
  if (priceHint) priceCell.title = priceHint;
  appendCell(
    row,
    (result["低价锚点listing数"] ?? 0) +
      " 条 / " +
      (result["低价锚点店铺数"] ?? 0) +
      " 家",
    "num"
  );
  appendCell(row, textOrDash(result["低价带可信度"] || result["可信度"]), "");

  const details = Array.isArray(item.detail) ? item.detail : [];
  if (details.length === 0) {
    appendCell(row, "—", "is-muted");
  } else {
    const open = state.openDetails.has(item.index);
    const button = create("button", "detail-toggle", (open ? "收起 " : "明细 ") + details.length);
    button.type = "button";
    button.addEventListener("click", () => {
      if (state.openDetails.has(item.index)) state.openDetails.delete(item.index);
      else state.openDetails.add(item.index);
      renderResults(state.snapshot);
    });
    appendCell(row, button);
  }
  appendCell(row, textOrDash(result["备注"]), "wide is-muted");
  body.append(row);

  if (details.length && state.openDetails.has(item.index)) {
    const detailRow = create("tr", "detail-row");
    const cell = create("td");
    cell.colSpan = SECONDARY_HEADERS.length;
    cell.append(buildSecondaryDetailTable(details));
    detailRow.append(cell);
    body.append(detailRow);
  }
}

function buildSecondaryDetailTable(details) {
  const box = create("div", "detail-box");
  const table = create("table");
  const head = create("thead");
  const headRow = create("tr");
  SECONDARY_DETAIL_HEADERS.forEach((header) => appendHeader(headRow, header));
  head.append(headRow);
  table.append(head);

  const body = create("tbody");
  details.forEach((row) => {
    const tr = create("tr");
    appendCell(tr, row["分组"] || "", "");
    appendCell(tr, row["商品标题"] || "", "wide");
    appendCell(tr, row["店铺"] || "", "nowrap");
    appendCell(tr, row["店铺类型"] || "", "");
    appendCell(tr, fmtPrice(row["价格(元)"]), "num");
    appendCell(tr, row["价格口径"] || "", "");
    appendCell(tr, row["闸门结论"] || "", "");
    appendCell(tr, row["低价锚点"] || "", "");
    appendCell(tr, row["原因"] || row["剔除原因"] || "", "wide is-muted");
    appendCell(tr, makeLink(row["商品链接"], "打开"));
    body.append(tr);
  });
  table.append(body);
  box.append(table);
  return box;
}

function renderAllShopsRow(body, item) {
  const row = create("tr");
  row.dataset.main = "1";
  appendCell(row, item.index + 1, "num");
  appendCell(row, item.query, "qcell");

  if (item.status === "failed" || item.status === "cancelled") {
    for (let index = 0; index < 8; index += 1) appendCell(row, "—", "is-muted");
    appendCell(row, item.status === "failed" ? "失败: " + (item.error || "未知错误") : "已取消", "wide");
    body.append(row);
    return;
  }

  const summary = item.summary || {};
  appendCell(row, summary["匹配数"] === undefined ? 0 : summary["匹配数"], "num");
  appendCell(row, fmtPrice(summary["最低原价"]), "num");
  appendCell(row, fmtPrice(summary["中位原价"]), "num");
  appendCell(row, fmtPrice(summary["平均原价"]), "num");
  appendCell(row, textOrDash(summary["最低价店铺"]), "nowrap");
  appendCell(row, textOrDash(summary["最低价商品"]), "wide");
  appendCell(row, makeLink(summary["最低价链接"], "打开"));
  appendCell(row, textOrDash(summary["抓取时间"]), "nowrap");
  const details = Array.isArray(item.detail) ? item.detail : [];
  if (details.length === 0) {
    appendCell(row, "—", "is-muted");
  } else {
    const open = state.openDetails.has(item.index);
    const button = create("button", "detail-toggle", (open ? "收起 " : "明细 ") + details.length);
    button.type = "button";
    button.addEventListener("click", () => {
      if (state.openDetails.has(item.index)) state.openDetails.delete(item.index);
      else state.openDetails.add(item.index);
      renderResults(state.snapshot);
    });
    appendCell(row, button);
  }
  body.append(row);

  if (details.length && state.openDetails.has(item.index)) {
    const detailRow = create("tr", "detail-row");
    const cell = create("td");
    cell.colSpan = ALL_HEADERS.length;
    cell.append(buildDetailTable(details));
    detailRow.append(cell);
    body.append(detailRow);
  }
}

function buildDetailTable(details) {
  const box = create("div", "detail-box");
  const table = create("table");
  const head = create("thead");
  const headRow = create("tr");
  DETAIL_HEADERS.forEach((header) => appendHeader(headRow, header));
  head.append(headRow);
  table.append(head);

  const body = create("tbody");
  details.forEach((row) => {
    const tr = create("tr");
    appendCell(tr, row["价格排名"] ?? "", "num");
    appendCell(tr, row["商品标题"] || "", "wide");
    appendCell(tr, fmtPrice(row["原价(元)"]), "num");
    appendCell(tr, row["出价店铺"] || "", "nowrap");
    appendCell(tr, row["销量"] ?? "", "num");
    appendCell(tr, row["匹配度"] ?? "", "num");
    appendCell(tr, makeLink(row["商品链接"], "打开"));
    body.append(tr);
  });
  table.append(body);
  box.append(table);
  return box;
}

/* ---------------- 导出与复制 ---------------- */

function flagshipValues(item) {
  const index = item.index + 1;
  if (item.status === "failed") {
    return [index, item.query, "失败", "—", "—", "", "", "", "", "", "—", "", item.error || ""];
  }
  if (item.status === "cancelled") {
    return [index, item.query, "已取消", "—", "—", "", "", "", "", "", "—", "", "任务已取消"];
  }
  const result = item.result || {};
  return [
    index,
    item.query,
    result["结果类型"] || "未找到",
    result["店铺"] || "",
    result["规格"] || "",
    numText(result["同规格价格(元)"]),
    result["正装规格"] || "",
    numText(result["正装大规格单价(元)"]),
    numText(result["换算小规格总价(元)"]),
    numText(result["折算单支价(元)"]),
    result["商品标题"] || "",
    result["商品链接"] || "",
    result["备注"] || "",
  ];
}

function allShopsValues(item) {
  const index = item.index + 1;
  if (item.status === "failed" || item.status === "cancelled") {
    return [
      index,
      item.query,
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      item.status === "failed" ? "失败: " + (item.error || "") : "已取消",
    ];
  }
  const summary = item.summary || {};
  return [
    index,
    item.query,
    summary["匹配数"] ?? 0,
    numText(summary["最低原价"]),
    numText(summary["中位原价"]),
    numText(summary["平均原价"]),
    summary["最低价店铺"] || "",
    summary["最低价商品"] || "",
    summary["最低价链接"] || "",
    summary["抓取时间"] || "",
    (item.detail || []).length + " 条明细",
  ];
}

function secondaryValues(item) {
  const index = item.index + 1;
  if (item.status === "failed" || item.status === "cancelled") {
    return [
      index,
      item.query,
      "",
      item.status === "failed" ? "失败" : "已取消",
      "",
      "",
      "",
      "",
      "",
      item.status === "failed" ? "失败: " + (item.error || "") : "已取消",
    ];
  }
  const result = item.result || {};
  return [
    index,
    item.query,
    result["规格"] || "",
    result["样本状态"] || "无数据",
    result["价格带"] || "",
    numText(result["主流价"]),
    (result["低价锚点listing数"] ?? 0) +
      " 条 / " +
      (result["低价锚点店铺数"] ?? 0) +
      " 家",
    result["低价带可信度"] || result["可信度"] || "",
    (item.detail || []).length + " 条明细",
    result["备注"] || "",
  ];
}

function tsvCell(value) {
  return String(value === null || value === undefined ? "" : value).replace(/[\t\r\n]+/g, " ");
}

async function copyTable() {
  if (!state.snapshot) return;
  const mode = state.snapshot.mode || state.mode;
  const headers =
    mode === "all_shops"
      ? ALL_HEADERS
      : isSecondaryMode(mode)
      ? SECONDARY_HEADERS
      : FLAGSHIP_HEADERS;
  const rows = visibleItems(mode).map((item) =>
    mode === "all_shops"
      ? allShopsValues(item)
      : isSecondaryMode(mode)
      ? secondaryValues(item)
      : flagshipValues(item)
  );
  const text = [headers, ...rows].map((row) => row.map(tsvCell).join("\t")).join("\n");
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const area = create("textarea", "sr-only");
      area.value = text;
      area.setAttribute("readonly", "");
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    toast(
      mode === "all_shops"
        ? "已复制汇总表，完整明细请下载 Excel"
        : isSecondaryMode(mode)
        ? "已复制价格带，完整审计明细请下载 Excel"
        : "已复制当前筛选结果，可直接粘贴到 Excel"
    );
  } catch (_error) {
    toast("复制失败，请手动选择表格内容", true);
  }
}

async function downloadExport() {
  if (!state.jobId) return;
  const button = $("export-btn");
  button.disabled = true;
  try {
    const response = await fetch("/api/jobs/" + encodeURIComponent(state.jobId) + "/export");
    if (!response.ok) {
      let message = "导出失败（HTTP " + response.status + "）";
      try {
        const payload = await response.json();
        if (payload && payload.error) message = payload.error;
      } catch (_error) {
        /* 保留默认提示 */
      }
      throw new Error(message);
    }
    const blob = await response.blob();
    let filename = "价格清单_" + state.jobId + ".xlsx";
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
    if (match) {
      try {
        filename = decodeURIComponent(match[1]);
      } catch (_error) {
        /* 保留默认文件名 */
      }
    }
    const url = URL.createObjectURL(blob);
    const anchor = create("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    toast("价格清单已下载");
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = !state.snapshot || !["done", "cancelled"].includes(state.snapshot.status);
  }
}

/* ---------------- 初始化 ---------------- */

function bindEvents() {
  $("submit-btn").addEventListener("click", submitJob);
  $("cancel-btn").addEventListener("click", cancelJob);
  $("export-btn").addEventListener("click", downloadExport);
  $("copy-btn").addEventListener("click", copyTable);

  document.querySelectorAll(".tab").forEach((button) => {
    button.addEventListener("click", () => switchTab(button.dataset.tab));
  });

  document.querySelectorAll("#api-switch .mode-option").forEach((button) => {
    button.addEventListener("click", () => {
      if (state.busy) return;
      setApiMode(button.dataset.api);
    });
  });
  $("api-clear").addEventListener("click", clearCredentials);

  $("file-input").addEventListener("change", (event) => {
    const file = event.target.files && event.target.files[0];
    setFile(file);
  });

  const dropZone = $("drop-zone");
  ["dragenter", "dragover"].forEach((name) => {
    dropZone.addEventListener(name, (event) => {
      event.preventDefault();
      dropZone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    dropZone.addEventListener(name, (event) => {
      event.preventDefault();
      dropZone.classList.remove("is-dragover");
    });
  });
  dropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    setFile(file);
  });

  $("search-input").addEventListener("input", (event) => {
    state.search = event.target.value;
    if (state.snapshot) renderResults(state.snapshot);
  });
}

async function loadConfig() {
  try {
    state.config = await api("/api/config");
  } catch (error) {
    state.config = {
      modes: FALLBACK_MODES,
      defaults: {
        top_n: 10,
        max_pages: 2,
        qps_delay: 0.6,
        relevance_threshold: 60,
        brand_keywords: ["兰蔻", "lancome", "娇韵诗", "clarins", "雅诗兰黛", "estee", "lauder"],
      },
      secondary_defaults: {
        max_pages: 3,
        max_variants: 4,
        workers: 4,
        allow_sample: false,
      },
    };
    toast("读取配置失败，已使用默认参数", true);
  }
}

async function init() {
  bindEvents();
  loadApiSettings();
  renderModes();
  fillDefaults();
  await loadConfig();
  renderModes();
  fillDefaults();
  await restoreJob();
}

init();
