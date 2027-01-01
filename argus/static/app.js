"use strict";

const state = {
  session: null,
  report: null,
  quality: null,
  health: null,
  qualityError: null,
  tab: "main",
  orders: [],
  accounts: null,
  operations: [],
  management: "transfer",
  transfer: { from: "FUND", coin: "" },
  convert: { account: "FUND", from: "", to: "BTC", quote: null, timer: null },
  convertOptions: {},
  renderManagement: null,
  pendingAction: null,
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

async function api(path, options = {}, retried = false) {
  const request = { ...options, headers: { ...(options.headers || {}) } };
  if (options.method === "POST") {
    request.headers["Content-Type"] = "application/json";
    request.headers["X-CSRF-Token"] = state.session.csrf_token;
  }
  const response = await fetch(path, request);
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && data.reason === "auth") {
    window.location.replace("/login");
    throw new Error("Требуется вход");
  }
  if (response.status === 403 && data.reason === "csrf" && !retried) {
    state.session = await api("/api/session");
    return api(path, options, true);
  }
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

function renderQuality(panel) {
  const box = section(panel, "Состояние коллекторов и качество данных");
  box.append(button("Проверить состояние", "secondary", async () => {
    await loadQuality();
    renderMain();
  }));
  if (state.qualityError) box.append(element("p", `Ошибка проверки: ${state.qualityError}`, "error"));
  const health = state.health;
  if (health) {
    metrics(box, [
      ["Статус", health.status],
      ["Свободно, МБ", health.disk ? health.disk.free_mb : "—"],
      ["Бэкапов", health.backups ? health.backups.count : "—"],
      ["Пропусков", health.quality ? health.quality.gaps : "—"],
      ["Выбросов", health.quality ? health.quality.outliers : "—"],
      ["Устаревших", health.quality ? health.quality.stale : "—"],
    ]);
  }
  const quality = state.quality;
  if (!quality) {
    box.append(element("p", state.qualityError ? "Нет данных" : "Загрузка…", "empty"));
    return;
  }
  const collectors = quality.collectors || {};
  table(box, [
    ...MARKET, ["ТФ, мин", "interval"],
    ["Последняя свеча", (item) => date(item.latest_ms)],
    ["Возраст, с", (item) => item.age_ms === null ? "—" : Math.round(item.age_ms / 1000)],
    ["Статус", (item) => item.stale ? "устарело" : "ок"],
  ], collectors.candles || []);
  const streams = (collectors.streams || []).map((item) => ({
    symbol: item.symbol,
    trades: item.trades ? `${date(item.trades.latest_ms)}${item.trades.stale ? " · устарело" : ""}` : "—",
    orderbook: item.orderbook ? `${date(item.orderbook.latest_ms)}${item.orderbook.stale ? " · устарело" : ""}` : "—",
    tickers: item.tickers ? `${date(item.tickers.latest_ms)}${item.tickers.stale ? " · устарело" : ""}` : "—",
  }));
  table(box, [["Актив", "symbol"], ["Сделки", "trades"], ["Стакан", "orderbook"], ["Тикеры", "tickers"]], streams);
  const news = collectors.news || {};
  const macro = collectors.macro || [];
  box.append(element("p", `Новости: ${quality.news.articles} статей, ${quality.news.clusters} кластеров, перепечаток свёрнуто ${quality.news.reprints_collapsed}; последняя ${date(news.latest_published_at_ms)}.`, "muted"));
  if (macro.length) {
    table(box, [["Ряд FRED", "series_id"], ["Категория", "category"],
      ["Последнее обновление", (item) => date(item.latest_available_at_ms)]], macro);
  }
  const sources = quality.sources || [];
  if (sources.length) {
    table(box, [["Источник", "source"], ["Тип", "source_type"],
      ["Надёжность", "source_reliability"],
      ["Проверен", (item) => item.verified ? "да" : "нет"]], sources);
  }
  const issues = details(box, "Детали проблем качества");
  table(issues, [["Раздел", "category"], ["Актив", "symbol"], ["ТФ", "interval"],
    ["Пропущено", "missing"], ["Возраст, с", (item) => item.age_ms === undefined ? "—" : Math.round(item.age_ms / 1000)]], quality.stale || []);
  table(issues, [["Актив", "symbol"], ["ТФ", "interval"],
    ["Изменение %", "change_percent"], ["Время", (item) => date(item.timestamp_ms)]], quality.outliers || []);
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
  renderQuality(panel);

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
    ["Цель", "target"], ["Минут", "horizon_minutes"], ["Уверенность", "confidence"],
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
    if (state.renderManagement && state.management === "transfer") state.renderManagement();
  } catch (error) {
    clear(target).append(element("p", error.message, "empty"));
  } finally {
    target.classList.remove("loading");
    refresh.disabled = false;
  }
}

function confirmAction({ title, lines, submit, run }) {
  state.pendingAction = run;
  document.getElementById("confirm-title").textContent = title;
  dialog.querySelector("button[type=submit]").textContent = submit;
  const detailsNode = clear(document.getElementById("confirm-details"));
  lines.forEach(([text, className]) => detailsNode.append(element("p", text, className)));
  document.getElementById("confirmation").value = "";
  dialog.showModal();
  document.getElementById("confirmation").focus();
}

function openConfirmation(item) {
  const order = item.order;
  confirmAction({
    title: "Подтверждение Testnet-ордера",
    submit: "Отправить на Testnet",
    lines: [
      [`${order.category} ${order.symbol} · ${order.side}`],
      [`Количество: ${order.qty} · Цена: ${order.price}`],
      [`Стоп: ${item.signal.stop} · Цель: ${item.signal.target} · Макс. риск: ${item.max_loss || "—"}`, "muted"],
    ],
    run: async (confirmation) => {
      const result = await post("/api/testnet/execute", {
        orderLinkId: order.orderLinkId,
        confirmation,
      });
      item.submitted = true;
      renderOrders();
      logOperation(`Ордер ${order.symbol} ${order.side} ${order.qty}`, result.orderId || result.orderLinkId);
      toast(`Testnet-ордер отправлен: ${result.orderId || result.orderLinkId}`);
    },
  });
}

const ACCOUNT_LABELS = { UNIFIED: "Единый торговый", FUND: "Финансирования" };

function accountCoins(type) {
  const account = ((state.accounts && state.accounts.accounts) || []).find((item) => item.type === type);
  return account ? account.coins.filter((item) => Number(item.transferBalance) > 0) : [];
}

function select(id, options, value) {
  const node = element("select");
  node.id = id;
  options.forEach((option) => {
    if (option.group) {
      const group = element("optgroup");
      group.label = option.group;
      option.items.forEach((item) => group.append(optionNode(item)));
      if (option.items.length) node.append(group);
    } else {
      node.append(optionNode(option));
    }
  });
  if (value !== undefined) node.value = value;
  return node;
}

function optionNode({ value, label }) {
  const node = element("option", label);
  node.value = value;
  return node;
}

function field(label, control) {
  const node = element("label", undefined, "field");
  node.append(element("span", label), control);
  return node;
}

function amountField(id, onMax) {
  const wrap = element("div", undefined, "amount");
  const input = element("input");
  input.id = id;
  input.inputMode = "decimal";
  input.autocomplete = "off";
  input.placeholder = "0.00";
  wrap.append(input, button("Макс", "link-button", onMax));
  return wrap;
}

function logOperation(text, detail) {
  state.operations.unshift({ time: new Date().toLocaleTimeString("ru"), text, detail });
  logOperationsRender();
}

function renderTransfer(container) {
  const form = clear(container);
  const from = state.transfer.from;
  const to = from === "UNIFIED" ? "FUND" : "UNIFIED";
  const coins = accountCoins(from);
  if (!coins.some((item) => item.coin === state.transfer.coin)) {
    state.transfer.coin = coins.length ? coins[0].coin : "";
  }

  const route = element("div", undefined, "route");
  const fromBox = element("div", undefined, "route-account");
  fromBox.append(element("span", "Откуда", "metric-label"), element("strong", ACCOUNT_LABELS[from]));
  const toBox = element("div", undefined, "route-account");
  toBox.append(element("span", "Куда", "metric-label"), element("strong", ACCOUNT_LABELS[to]));
  const swap = button("⇄", "swap", () => {
    state.transfer.from = to;
    swap.classList.add("spin");
    setTimeout(() => renderTransfer(container), 180);
  });
  swap.title = "Поменять счета местами";
  route.append(fromBox, swap, toBox);
  form.append(route);

  if (!coins.length) {
    form.append(element("p", "На счёте-источнике нет средств для перевода", "empty"));
    return;
  }

  const coin = select("transfer-coin", coins.map((item) => ({
    value: item.coin,
    label: `${item.coin}${item.kind === "fiat" ? " · фиат" : ""}`,
  })), state.transfer.coin);
  const current = () => coins.find((item) => item.coin === coin.value);
  const available = element("p", "", "muted");
  const updateAvailable = () => {
    state.transfer.coin = coin.value;
    available.textContent = `Доступно к переводу: ${metricValue(current().transferBalance)} ${coin.value}`;
  };
  coin.addEventListener("change", updateAvailable);
  const amount = amountField("transfer-amount", () => {
    document.getElementById("transfer-amount").value = current().transferBalance;
  });
  const row = element("div", undefined, "form-row");
  row.append(field("Валюта", coin), field("Сумма", amount));
  form.append(row, available);
  updateAvailable();

  const submit = button("Перевести", "primary", () => {
    const value = document.getElementById("transfer-amount").value.trim().replace(",", ".");
    if (!(Number(value) > 0)) {
      toast("Введите сумму", true);
      return;
    }
    confirmAction({
      title: "Подтверждение перевода",
      submit: "Перевести на Testnet",
      lines: [
        [`${value} ${coin.value}`],
        [`${ACCOUNT_LABELS[from]} → ${ACCOUNT_LABELS[to]}`],
        ["Перевод между вашими счетами Testnet, без вывода с биржи.", "muted"],
      ],
      run: async (confirmation) => {
        const result = await post("/api/testnet/transfer", {
          fromAccount: from,
          toAccount: to,
          coin: coin.value,
          amount: value,
          confirmation,
        });
        logOperation(`Перевод ${value} ${coin.value}: ${ACCOUNT_LABELS[from]} → ${ACCOUNT_LABELS[to]}`, result.status);
        toast(`Перевод: ${result.status}`);
        await refreshBalance();
      },
    });
  });
  form.append(submit);
}

async function loadConvertOptions(account) {
  if (!state.convertOptions[account]) {
    state.convertOptions[account] = await api(`/api/testnet/convert/options?account=${account}`);
  }
  return state.convertOptions[account];
}

async function renderConvert(container) {
  const form = clear(container);
  const account = select("convert-account", Object.entries(ACCOUNT_LABELS).map(([value, label]) => ({ value, label })), state.convert.account);
  account.addEventListener("change", () => {
    state.convert.account = account.value;
    state.convert.quote = null;
    renderConvert(container);
  });
  form.append(field("Счёт", account));
  const loading = element("p", "Загрузка списка монет…", "muted");
  form.append(loading);

  let options;
  try {
    options = await loadConvertOptions(state.convert.account);
  } catch (error) {
    loading.textContent = error.message;
    return;
  }
  loading.remove();

  if (!options.from.length) {
    form.append(element("p", "На этом счёте нет монет для конвертации", "empty"));
    return;
  }

  const fromCoin = select("convert-from", options.from.map((item) => ({
    value: item.coin,
    label: `${item.coin} · ${metricValue(item.balance)}`,
  })), state.convert.from);
  const toCoin = select("convert-to", [
    { group: "Криптовалюта", items: options.to.filter((item) => item.kind !== "fiat").map((item) => ({ value: item.coin, label: item.coin })) },
    { group: "Фиат", items: options.to.filter((item) => item.kind === "fiat").map((item) => ({ value: item.coin, label: item.coin })) },
  ], state.convert.to);
  const source = () => options.from.find((item) => item.coin === fromCoin.value);
  const limits = element("p", "", "muted");
  const updateLimits = () => {
    state.convert.from = fromCoin.value;
    state.convert.to = toCoin.value;
    const item = source();
    const fiat = options.to.find((entry) => entry.coin === toCoin.value && entry.kind === "fiat");
    limits.textContent = `Баланс: ${metricValue(item.balance)} ${item.coin} · лимит ${item.min || "—"}–${item.max || "—"}`
      + (fiat ? " · фиатные направления на Testnet могут быть без ликвидности" : "");
  };
  fromCoin.addEventListener("change", updateLimits);
  toCoin.addEventListener("change", updateLimits);
  const amount = amountField("convert-amount", () => {
    const item = source();
    const max = Number(item.max) > 0 ? Math.min(Number(item.balance), Number(item.max)) : Number(item.balance);
    document.getElementById("convert-amount").value = String(max);
  });
  const row = element("div", undefined, "form-row");
  row.append(field("Отдаю", fromCoin), field("Получаю", toCoin), field("Сумма", amount));
  form.append(row, limits);
  if (!options.to.some((item) => item.kind === "fiat")) {
    form.append(element("p", "Конвертация в фиат доступна только на счёте финансирования.", "muted"));
  }
  updateLimits();

  const quoteBox = element("div", undefined, "quote");
  quoteBox.id = "quote";
  const requestQuote = button("Получить котировку", "primary", async () => {
    requestQuote.disabled = true;
    try {
      state.convert.quote = await post("/api/testnet/convert/quote", {
        account: state.convert.account,
        fromCoin: fromCoin.value,
        toCoin: toCoin.value,
        amount: document.getElementById("convert-amount").value.trim().replace(",", "."),
      });
      renderQuote(quoteBox);
    } catch (error) {
      toast(error.message, true);
    } finally {
      requestQuote.disabled = false;
    }
  });
  form.append(requestQuote, quoteBox);
}

function renderQuote(container) {
  clearInterval(state.convert.timer);
  const quote = state.convert.quote;
  const box = clear(container);
  if (!quote) return;
  const card = element("div", undefined, "quote-card");
  card.append(element("div", `${metricValue(quote.fromAmount)} ${quote.fromCoin} → ${metricValue(quote.toAmount)} ${quote.toCoin}`, "quote-main"));
  card.append(element("div", `Курс: 1 ${quote.fromCoin} = ${metricValue(quote.exchangeRate)} ${quote.toCoin}`, "muted"));
  const bar = element("div", undefined, "quote-bar");
  const fill = element("span");
  bar.append(fill);
  const left = element("span", "", "muted");
  const confirm = button("Конвертировать", "danger", () => confirmAction({
    title: "Подтверждение конвертации",
    submit: "Конвертировать на Testnet",
    lines: [
      [`${quote.fromAmount} ${quote.fromCoin} → ${quote.toAmount} ${quote.toCoin}`],
      [`Счёт: ${ACCOUNT_LABELS[quote.account]} · курс ${quote.exchangeRate}`, "muted"],
      ["Котировка действует 15 секунд.", "muted"],
    ],
    run: async (confirmation) => {
      const result = await post("/api/testnet/convert/confirm", { quoteTxId: quote.quoteTxId, confirmation });
      state.convert.quote = null;
      renderQuote(container);
      const status = await waitConvert(result.quoteTxId, result.exchangeStatus);
      logOperation(`Конвертация ${quote.fromAmount} ${quote.fromCoin} → ${quote.toCoin}`, status);
      toast(`Конвертация: ${status}`, status !== "success");
      state.convertOptions = {};
      await refreshBalance();
    },
  }));
  card.append(bar, left, confirm);
  box.append(card);

  const total = Math.max(quote.expiredTime - Date.now(), 1);
  const tick = () => {
    const remaining = quote.expiredTime - Date.now();
    fill.style.transform = `scaleX(${Math.max(remaining / total, 0)})`;
    if (remaining <= 0) {
      clearInterval(state.convert.timer);
      left.textContent = "Котировка истекла";
      confirm.disabled = true;
      card.classList.add("expired");
    } else {
      left.textContent = `Действует ещё ${Math.ceil(remaining / 1000)} с`;
    }
  };
  tick();
  state.convert.timer = setInterval(tick, 200);
}

async function waitConvert(quoteTxId, status) {
  for (let attempt = 0; attempt < 15 && !["success", "failure"].includes(status); attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    status = (await api(`/api/testnet/convert/status?quoteTxId=${encodeURIComponent(quoteTxId)}`)).exchangeStatus;
  }
  return status || "unknown";
}

function renderManagement(section) {
  const enabled = state.session && state.session.testnet_asset_management;
  section.append(element("p", enabled
    ? "Переводы между счетами и конвертация выполняются только на Testnet после ввода CONFIRM."
    : "Управление выключено. Установите testnet_asset_management: true в config/core.json и перезагрузите страницу.", "muted"));
  if (!enabled) return;
  const switcher = element("div", undefined, "segmented");
  const body = element("div", undefined, "management-body");
  const show = (mode) => {
    state.management = mode;
    switcher.querySelectorAll("button").forEach((node) => node.classList.toggle("active", node.dataset.mode === mode));
    body.classList.remove("entering");
    requestAnimationFrame(() => body.classList.add("entering"));
    if (mode === "transfer") renderTransfer(body);
    else renderConvert(body);
  };
  [["transfer", "Перевод"], ["convert", "Конвертация"]].forEach(([mode, label]) => {
    const node = button(label, "segment", () => show(mode));
    node.dataset.mode = mode;
    switcher.append(node);
  });
  section.append(switcher, body);
  state.renderManagement = () => show(state.management);
  show(state.management);
  section.append(element("h3", "Операции за сессию"));
  const operations = element("div");
  operations.id = "operations";
  section.append(operations);
  logOperationsRender();
}

function logOperationsRender() {
  const target = document.getElementById("operations");
  if (!target) return;
  clear(target);
  table(target, [["Время", "time"], ["Операция", "text"], ["Результат", "detail"]], state.operations);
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
  state.renderManagement = null;
  renderManagement(section(panel, "Управление средствами"));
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
  const run = state.pendingAction;
  if (!run) return;
  submit.disabled = true;
  try {
    const confirmation = document.getElementById("confirmation").value;
    if (confirmation !== "CONFIRM") throw new Error("Введите CONFIRM заглавными буквами");
    dialog.close();
    await run(confirmation);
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

async function loadQuality() {
  try {
    [state.quality, state.health] = await Promise.all([
      api("/api/quality"),
      api("/api/health"),
    ]);
    state.qualityError = null;
  } catch (error) {
    state.qualityError = error.message;
  }
}

async function loadReport() {
  try {
    state.report = await api("/api/report");
    statusNode.textContent = `Отчёт: ${date(state.report.generated_at)}`;
  } catch (error) {
    state.report = null;
    statusNode.textContent = error.message === "no reports" ? "Отчётов нет · запустите анализ" : `Ошибка отчёта: ${error.message}`;
  }
  await loadQuality();
  renderMain();
  renderPaper();
}

async function init() {
  document.querySelectorAll(".tab").forEach((node) => node.addEventListener("click", () => switchTab(node.dataset.tab)));
  document.getElementById("confirm-form").addEventListener("submit", submitConfirmation);
  document.getElementById("confirm-cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { state.pendingAction = null; });
  try {
    state.session = await api("/api/session");
    if (state.session.auth) {
      const box = document.getElementById("user-box");
      box.append(element("span", state.session.user));
      box.append(button("Выйти", "secondary", async () => {
        try {
          await post("/api/logout");
        } finally {
          window.location.replace("/login");
        }
      }));
      box.hidden = false;
    }
    await loadReport();
    renderTestnet();
    if (state.session.job.status === "running") pollJob();
  } catch (error) {
    statusNode.textContent = `Ошибка загрузки: ${error.message}`;
  }
}

init();
