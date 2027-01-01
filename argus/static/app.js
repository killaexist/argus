"use strict";

const state = {
  session: null,
  report: null,
  tab: "main",
  orders: [],
  accounts: null,
  pendingOrder: null,
  polling: false,
  toastTimer: null,
};

const statusNode = document.getElementById("status");
const dialog = document.getElementById("confirm-dialog");

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, className, handler) {
  const node = element("button", text, className);
  node.type = "button";
  if (handler) node.addEventListener("click", handler);
  return node;
}

function clear(node) {
  node.replaceChildren();
  return node;
}

function date(value) {
  if (!value) return "—";
  const parsed = new Date(typeof value === "number" ? value : value);
  return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString("ru");
}

function metricValue(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value ?? "—");
  return number.toLocaleString("ru", { maximumFractionDigits: 6 });
}

function toast(message, error = false) {
  const node = document.getElementById("toast");
  clearTimeout(state.toastTimer);
  node.textContent = message;
  node.classList.toggle("error", error);
  node.hidden = false;
  state.toastTimer = setTimeout(() => { node.hidden = true; }, 5000);
}

async function api(path, options = {}) {
  const request = { ...options, headers: { ...(options.headers || {}) } };
  if (options.method === "POST") {
    request.headers["Content-Type"] = "application/json";
    request.headers["X-CSRF-Token"] = state.session.csrf_token;
  }
  const response = await fetch(path, request);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function post(path, body = {}) {
  return api(path, { method: "POST", body: JSON.stringify(body) });
}

function cell(value) {
  const node = element("td");
  if (value instanceof Node) {
    node.append(value);
  } else if (typeof value === "string" && /^https?:\/\//.test(value)) {
    const link = element("a", "открыть");
    link.href = value;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    node.append(link);
  } else {
    node.textContent = value === undefined || value === null || value === "" ? "—" : value;
  }
  return node;
}

function section(parent, title) {
  const node = element("section");
  node.append(element("h2", title));
  parent.append(node);
  return node;
}

function table(parent, columns, rows) {
  if (!rows || !rows.length) {
    parent.append(element("p", "Нет данных", "empty"));
    return;
  }
  const wrap = element("div", undefined, "table-wrap");
  const node = element("table");
  const head = element("thead");
  const line = element("tr");
  columns.forEach(([title]) => line.append(element("th", title)));
  head.append(line);
  node.append(head);
  const body = element("tbody");
  rows.forEach((row) => {
    const tr = element("tr");
    columns.forEach(([, key]) => {
      tr.append(cell(typeof key === "function" ? key(row) : row[key]));
    });
    body.append(tr);
  });
  node.append(body);
  wrap.append(node);
  parent.append(wrap);
}

function details(parent, title) {
  const node = element("details");
  node.append(element("summary", title));
  parent.append(node);
  return node;
}

function metrics(parent, items) {
  const grid = element("div", undefined, "summary-grid");
  items.forEach(([label, value]) => {
    const card = element("div", undefined, "metric");
    card.append(element("div", label, "metric-label"));
    const number = Number(value);
    let className = "metric-value";
    if (label.toLowerCase().includes("pnl") && Number.isFinite(number)) {
      className += number > 0 ? " positive" : number < 0 ? " negative" : "";
    }
    card.append(element("div", metricValue(value), className));
    grid.append(card);
  });
  parent.append(grid);
}

const MARKET = [["Рынок", "category"], ["Актив", "symbol"]];
const STATS = [
  ["Сделок", "trades"], ["Win rate %", "win_rate_percent"],
  ["Чистый PnL", "net_pnl"], ["Комиссии", "fees"],
  ["Funding", "funding"], ["Profit factor", "profit_factor"],
  ["Просадка %", "max_drawdown_percent"],
];

function statistics(parent, data) {
  if (!data.summary) {
    parent.append(element("p", "Нет данных", "empty"));
    return;
  }
  table(parent, STATS, [data.summary]);
  const monthly = details(parent, "Результаты по месяцам");
  table(monthly, [["Месяц", "month"], ...STATS],
    Object.entries(data.monthly || {}).map(([month, item]) => ({ month, ...item })));
  const calibration = details(parent, "Калибровка уверенности");
  table(calibration, [
    ["Уровень", "level"], ["Сделок", "trades"],
    ["Win rate %", "win_rate_percent"], ["Средний PnL", "avg_net_pnl"],
    ["Статус", "status"],
  ], ["high", "medium", "low"]
    .filter((level) => data.calibration && data.calibration[level])
    .map((level) => ({ level, ...data.calibration[level] })));
}

function renderJob() {
  const container = document.getElementById("job");
  if (!container || !state.session) return;
  clear(container);
  const job = state.session.job || { status: "idle" };
  if (job.status === "idle") return;
  const labels = { running: "Анализ выполняется", done: "Анализ завершён", failed: "Анализ завершился с ошибкой" };
  const line = element("div", undefined, "job-line");
  if (job.status === "running") line.append(element("span", undefined, "spinner"));
  line.append(element("span", `${labels[job.status] || job.status}${job.offline ? " · offline" : " · online"}`));
  container.append(line);
  if (job.output && job.status !== "running") container.append(element("pre", job.output));
  const run = document.getElementById("run-analysis");
  if (run) run.disabled = job.status === "running";
}

async function startAnalysis() {
  const run = document.getElementById("run-analysis");
  run.disabled = true;
  try {
    state.session.job = await post("/api/analysis", {
      offline: document.getElementById("offline").checked,
      no_agents: document.getElementById("no-agents").checked,
    });
    renderJob();
    pollJob();
  } catch (error) {
    run.disabled = false;
    toast(error.message, true);
  }
}

async function pollJob() {
  if (state.polling) return;
  state.polling = true;
  try {
    while (state.session.job && state.session.job.status === "running") {
      await new Promise((resolve) => setTimeout(resolve, 1200));
      state.session = await api("/api/session");
      renderJob();
    }
    await loadReport();
    renderTestnet();
    toast(state.session.job.status === "done" ? "Отчёт обновлён" : "Проверьте журнал запуска", state.session.job.status !== "done");
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.polling = false;
  }
}

function renderMain() {
  const panel = clear(document.getElementById("main"));
  const toolbar = element("div", undefined, "toolbar");
  toolbar.append(button("Обновить анализ", "primary", startAnalysis));
  toolbar.lastChild.id = "run-analysis";
  const offlineLabel = element("label", undefined, "check");
  const offline = element("input");
  offline.type = "checkbox";
  offline.id = "offline";
  offlineLabel.append(offline, document.createTextNode("offline"));
  const agentsLabel = element("label", undefined, "check");
  const noAgents = element("input");
  noAgents.type = "checkbox";
  noAgents.id = "no-agents";
  agentsLabel.append(noAgents, document.createTextNode("без ИИ-агентов"));
  toolbar.append(offlineLabel, agentsLabel, element("span", undefined, "spacer"));
  toolbar.append(element("span", "Mainnet: только публичные данные", "muted"));
  const job = element("div", undefined, "job");
  job.id = "job";
  toolbar.append(job);
  panel.append(toolbar);

  if (!state.report) {
    panel.append(element("p", "Отчётов пока нет. Запустите анализ.", "empty"));
    renderJob();
    return;
  }

  const report = state.report;
  const results = report.results || [];
  const external = report.external || {};
  const agents = report.agents || {};

  table(section(panel, "Котировки"), [
    ...MARKET, ["Цена", "last_close"], ["Изменение %", "change_percent"],
    ["RVOL", "relative_volume_20"], ["Волатильность %", "volatility_20_percent"],
    ["Funding", "funding_rate_last"], ["OI Δ %", "open_interest_change_percent"],
    ["Свеча закрыта", "last_closed_at"],
  ], results);

  table(section(panel, "Признаки"), [
    ...MARKET, ["ТФ, мин", "interval"], ["Тренд", "trend"],
    ["RSI 14", "rsi_14"], ["ATR %", "atr_percent"],
  ], results.flatMap((item) => Object.entries(item.features || {}).map(
    ([interval, data]) => ({ category: item.category, symbol: item.symbol, interval, ...data }),
  )));

  const signals = section(panel, "ИИ-агенты");
  const roleNames = { analyst: "Аналитик", critic: "Критик", verifier: "Проверяющий" };
  Object.entries(roleNames).forEach(([role, name]) => {
    if (agents[role] && agents[role].summary) {
      signals.append(element("p", `${name}: ${agents[role].summary}`, "agent-note"));
    }
  });
  table(signals, [
    ...MARKET, ["Направление", "side"], ["Вход", "entry"], ["Стоп", "stop"],
    ["Цель", "target"], ["Дней", "horizon_days"], ["Уверенность", "confidence"],
    ["Риск-движок", (item) => (item.risk && item.risk.approved ? "одобрено" : "отклонено")],
    ["Причины", (item) => ((item.risk && item.risk.reasons) || []).join("; ")],
    ["Обоснование", "rationale"],
  ], agents.signals || []);

  const review = details(signals, "Все предложения и проверки агентов");
  review.append(element("h3", "Аналитик"));
  table(review, [...MARKET, ["Направление", "side"], ["Вход", "entry"],
    ["Стоп", "stop"], ["Цель", "target"], ["Уверенность", "confidence"],
    ["Обоснование", "rationale"]], (agents.analyst && agents.analyst.proposals) || []);
  review.append(element("h3", "Критик"));
  table(review, [...MARKET, ["Направление", "side"], ["Вердикт", "verdict"],
    ["Уверенность", "confidence"], ["Замечания", (item) => (item.issues || []).join("; ")],
    ["Комментарий", "comment"]], (agents.critic && agents.critic.reviews) || []);
  review.append(element("h3", "Проверяющий"));
  table(review, [...MARKET, ["Направление", "side"], ["Решение", "decision"],
    ["Уверенность", "confidence"], ["Причины", (item) => (item.reasons || []).join("; ")]],
  (agents.verifier && agents.verifier.decisions) || []);

  table(section(panel, "Новости"), [
    ["Источник", "source"], ["Заголовок", "title"],
    ["Опубликовано", (item) => date(item.published_at)], ["Ссылка", "link"],
  ], external.news || []);

  const externalDetails = details(panel, "Курсы валют и фондовые индексы");
  table(externalDetails, [["База", "base"], ["Валюта", "quote"], ["Курс", "rate"],
    ["Обновлён", (item) => date(item.updated_at)]], external.currencies || []);
  externalDetails.append(element("h3", "Индексы"));
  table(externalDetails, [["Тикер", "symbol"], ["Индекс", "name"], ["Значение", "price"],
    ["Изменение %", "change_percent"], ["Дата", "as_of"]], external.indices || []);

  table(section(panel, "Ошибки источников"), [...MARKET, ["Ошибка", "error"]], report.errors || []);
  renderJob();
}

function tradeColumns() {
  return [...MARKET, ["Направление", "side"], ["Вход", "entry"],
    ["Выход", "exit_price"], ["Количество", "quantity"], ["Причина", "close_reason"],
    ["PnL", "net_pnl"], ["Закрыта", (item) => date(item.closed_at_ms)]];
}

function renderPaper() {
  const panel = clear(document.getElementById("paper"));
  if (!state.report) {
    panel.append(element("p", "Нет отчёта", "empty"));
    return;
  }
  const paper = state.report.paper || {};
  const trading = section(panel, "Paper trading");
  if (paper.account) {
    metrics(trading, [
      ["Капитал", paper.account.equity], ["Реализованный PnL", paper.account.realized_pnl],
      ["Экспозиция", paper.account.exposure], ["Открыто", paper.account.open_positions],
      ["Ожидает", paper.account.pending_orders],
    ]);
    table(trading, [["Статус", "status"], ...MARKET, ["Направление", "side"],
      ["Вход", "entry"], ["Стоп", "stop"], ["Цель", "target"],
      ["Количество", "quantity"], ["Уверенность", "confidence"]], paper.active || []);
  }
  statistics(trading, paper);
  const trades = details(trading, "Закрытые paper-сделки");
  table(trades, tradeColumns(), (paper.trades || []).slice().reverse());

  const backtest = section(panel, "Бэктест");
  const data = state.report.backtest || {};
  if (data.interval_minutes) {
    backtest.append(element("p", `Детерминированная стратегия · ${data.interval_minutes} мин · ${(data.symbols || []).join(", ")}`, "muted"));
  }
  statistics(backtest, data);
  const history = details(backtest, "Сделки бэктеста");
  table(history, tradeColumns(), (data.trades || []).slice().reverse());
}

function kindBadge(kind) {
  return element("span", kind === "fiat" ? "фиат" : "крипто", `kind kind-${kind}`);
}

function renderAccounts(data) {
  const target = clear(document.getElementById("balances"));
  (data.warnings || []).forEach((text) => target.append(element("p", text, "muted")));
  const grid = element("div", undefined, "accounts");
  data.accounts.forEach((account) => {
    const card = element("article", undefined, "account-card");
    const head = element("div", undefined, "account-head");
    const title = element("div");
    title.append(element("h3", account.name), element("span", account.type, "account-type"));
    head.append(title);
    const total = element("div", undefined, "account-total");
    total.append(element("div", "Оценка", "metric-label"));
    total.append(element("div", account.totalUsd == null ? "—" : `${metricValue(account.totalUsd)} $`, "metric-value"));
    head.append(total);
    card.append(head);
    if (account.error) {
      card.append(element("p", account.error, "empty"));
    } else {
      if (account.availableUsd != null) {
        card.append(element("p", `Доступно для торговли: ${metricValue(account.availableUsd)} $`, "muted"));
      }
      table(card, [
        ["Монета", "coin"], ["Тип", (item) => kindBadge(item.kind)],
        ["Баланс", (item) => metricValue(item.walletBalance)],
        ["К переводу", (item) => (item.transferBalance == null ? "—" : metricValue(item.transferBalance))],
        ["В ордерах", (item) => (item.locked == null ? "—" : metricValue(item.locked))],
        ["Оценка", (item) => (item.usdValue == null ? "—" : metricValue(item.usdValue))],
      ], account.coins);
    }
    grid.append(card);
  });
  target.append(grid);
}

async function refreshBalance() {
  const target = document.getElementById("balances");
  const refresh = document.getElementById("refresh-balance");
  refresh.disabled = true;
  target.classList.add("loading");
  try {
    state.accounts = await api("/api/testnet/accounts");
    renderAccounts(state.accounts);
  } catch (error) {
    clear(target).append(element("p", error.message, "empty"));
  } finally {
    target.classList.remove("loading");
    refresh.disabled = false;
  }
}

function openConfirmation(item) {
  state.pendingOrder = item;
  const detailsNode = clear(document.getElementById("confirm-details"));
  const order = item.order;
  detailsNode.append(element("p", `${order.category} ${order.symbol} · ${order.side}`));
  detailsNode.append(element("p", `Количество: ${order.qty} · Цена: ${order.price}`));
  detailsNode.append(element("p", `Стоп: ${item.signal.stop} · Цель: ${item.signal.target} · Макс. риск: ${item.max_loss || "—"}`, "muted"));
  document.getElementById("confirmation").value = "";
  dialog.showModal();
  document.getElementById("confirmation").focus();
}

function renderOrders() {
  const target = clear(document.getElementById("orders"));
  if (!state.orders.length) {
    target.append(element("p", "Исполняемых сигналов нет или ордера ещё не подготовлены", "empty"));
    return;
  }
  const grid = element("div", undefined, "orders");
  state.orders.forEach((item) => {
    const order = item.order;
    const card = element("article", undefined, "order-card");
    card.append(element("h3", `${order.symbol} · ${order.side}`));
    const list = element("dl");
    [["Рынок", order.category], ["Цена", order.price], ["Количество", order.qty],
      ["Стоп", item.signal.stop], ["Цель", item.signal.target],
      ["Макс. риск", item.max_loss], ["Уверенность", item.signal.confidence]].forEach(([key, value]) => {
      list.append(element("dt", key), element("dd", value ?? "—"));
    });
    card.append(list);
    const action = button(item.submitted ? "Отправлен" : "Подтвердить отправку", "order-button", () => openConfirmation(item));
    action.disabled = item.submitted;
    card.append(action);
    grid.append(card);
  });
  target.append(grid);
}

async function prepareOrders() {
  const prepare = document.getElementById("prepare-orders");
  prepare.disabled = true;
  try {
    const data = await post("/api/testnet/orders");
    state.orders = data.orders;
    renderOrders();
  } catch (error) {
    toast(error.message, true);
  } finally {
    prepare.disabled = false;
  }
}

function renderTestnet() {
  const panel = clear(document.getElementById("testnet"));
  const head = element("div", undefined, "environment");
  const description = element("div");
  description.append(element("span", "ИЗОЛИРОВАННАЯ СРЕДА", "badge"));
  description.append(element("h2", "Bybit Testnet"));
  description.append(element("p", "Баланс и ордера только Testnet. Основной Bybit не используется для операций со средствами.", "muted"));
  head.append(description);
  panel.append(head);

  const balance = section(panel, "Счета и валюты");
  balance.append(element("p", "Единый торговый счёт используется для торговли spot и linear, счёт финансирования — для хранения, конвертации и фиата.", "muted"));
  const refresh = button("Обновить счета", "secondary", refreshBalance);
  refresh.id = "refresh-balance";
  balance.append(refresh);
  const balances = element("div", undefined, "balances");
  balances.id = "balances";
  balance.append(balances);
  if (state.accounts) renderAccounts(state.accounts);
  else refreshBalance();

  const execution = section(panel, "Ордера по последним сигналам");
  const enabled = state.session && state.session.testnet_execution;
  execution.append(element("p", enabled
    ? "Сначала подготовьте ордера, затем введите CONFIRM отдельно для каждого."
    : "Отправка выключена. Установите testnet_execution: true в config/core.json и перезагрузите страницу.", "muted"));
  const prepare = button("Подготовить ордера", "primary", prepareOrders);
  prepare.id = "prepare-orders";
  prepare.disabled = !enabled;
  execution.append(prepare);
  const orders = element("div");
  orders.id = "orders";
  execution.append(orders);
  state.orders = [];
  renderOrders();

  const history = section(panel, "Результаты последнего CLI-запуска");
  table(history, [["Статус", "status"], ...MARKET, ["Направление", "side"],
    ["Order ID", "orderId"], ["Ошибка", "error"]],
  (state.report && state.report.testnet_executions) || []);
}

async function submitConfirmation(event) {
  event.preventDefault();
  const submit = dialog.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    const result = await post("/api/testnet/execute", {
      orderLinkId: state.pendingOrder.order.orderLinkId,
      confirmation: document.getElementById("confirmation").value,
    });
    state.pendingOrder.submitted = true;
    dialog.close();
    renderOrders();
    toast(`Testnet-ордер отправлен: ${result.orderId || result.orderLinkId}`);
  } catch (error) {
    toast(error.message, true);
  } finally {
    submit.disabled = false;
  }
}

function switchTab(name) {
  state.tab = name;
  document.querySelectorAll(".tab").forEach((node) => node.classList.toggle("active", node.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((node) => {
    const active = node.id === name;
    node.hidden = !active;
    node.classList.toggle("active", active);
    if (active) {
      node.classList.remove("entering");
      requestAnimationFrame(() => node.classList.add("entering"));
    }
  });
}

async function loadReport() {
  try {
    state.report = await api("/api/report");
    statusNode.textContent = `Отчёт: ${date(state.report.generated_at)}`;
  } catch (error) {
    state.report = null;
    statusNode.textContent = error.message === "no reports" ? "Отчётов нет · запустите анализ" : `Ошибка отчёта: ${error.message}`;
  }
  renderMain();
  renderPaper();
}

async function init() {
  document.querySelectorAll(".tab").forEach((node) => node.addEventListener("click", () => switchTab(node.dataset.tab)));
  document.getElementById("confirm-form").addEventListener("submit", submitConfirmation);
  document.getElementById("confirm-cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { state.pendingOrder = null; });
  try {
    state.session = await api("/api/session");
    await loadReport();
    renderTestnet();
    if (state.session.job.status === "running") pollJob();
  } catch (error) {
    statusNode.textContent = `Ошибка загрузки: ${error.message}`;
  }
}

init();
