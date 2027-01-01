"use strict";

const content = document.getElementById("content");
const status = document.getElementById("status");

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function cell(value) {
  const node = element("td");
  if (typeof value === "string" && /^https?:\/\//.test(value)) {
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

function section(title) {
  const node = element("section");
  node.append(element("h2", title));
  content.append(node);
  return node;
}

function table(parent, columns, rows) {
  if (!rows.length) {
    parent.append(element("p", "Нет данных"));
    return;
  }
  const node = element("table");
  const head = element("tr");
  columns.forEach(([title]) => head.append(element("th", title)));
  node.append(head);
  rows.forEach((row) => {
    const line = element("tr");
    columns.forEach(([, key]) => {
      line.append(cell(typeof key === "function" ? key(row) : row[key]));
    });
    node.append(line);
  });
  parent.append(node);
}

const STATS = [
  ["Сделок", "trades"],
  ["Win rate %", "win_rate_percent"],
  ["Чистый PnL", "net_pnl"],
  ["Комиссии", "fees"],
  ["Funding", "funding"],
  ["Profit factor", "profit_factor"],
  ["Просадка %", "max_drawdown_percent"],
];

function statistics(parent, data) {
  if (!data.summary) {
    parent.append(element("p", "Нет данных"));
    return;
  }
  table(parent, STATS, [data.summary]);
  parent.append(element("h3", "По месяцам"));
  table(
    parent,
    [["Месяц", "month"], ...STATS],
    Object.entries(data.monthly || {}).map(([month, item]) => ({ month, ...item })),
  );
  parent.append(element("h3", "Калибровка уверенности"));
  table(
    parent,
    [
      ["Уровень", "level"],
      ["Сделок", "trades"],
      ["Win rate %", "win_rate_percent"],
      ["Средний PnL", "avg_net_pnl"],
      ["Статус", "status"],
    ],
    ["high", "medium", "low"]
      .filter((level) => data.calibration && data.calibration[level])
      .map((level) => ({ level, ...data.calibration[level] })),
  );
}

function render(report) {
  status.textContent = `Отчёт от ${new Date(report.generated_at).toLocaleString("ru")} · только просмотр`;
  const results = report.results || [];
  const external = report.external || {};
  const agents = report.agents || {};
  const paper = report.paper || {};
  const market = [["Рынок", "category"], ["Актив", "symbol"]];

  table(section("Котировки"), [
    ...market,
    ["Цена", "last_close"],
    ["Изменение %", "change_percent"],
    ["RVOL", "relative_volume_20"],
    ["Волатильность %", "volatility_20_percent"],
    ["Funding", "funding_rate_last"],
    ["OI Δ %", "open_interest_change_percent"],
    ["Свеча закрыта", "last_closed_at"],
  ], results);

  table(section("Признаки"), [
    ...market,
    ["ТФ, мин", "interval"],
    ["Тренд", "trend"],
    ["RSI 14", "rsi_14"],
    ["ATR %", "atr_percent"],
  ], results.flatMap((item) => Object.entries(item.features || {}).map(
    ([interval, data]) => ({ category: item.category, symbol: item.symbol, interval, ...data }),
  )));

  const signals = section("Сигналы ИИ-агентов");
  ["analyst", "critic", "verifier"].forEach((role) => {
    if (agents[role] && agents[role].summary) {
      signals.append(element("p", `${role}: ${agents[role].summary}`));
    }
  });
  table(signals, [
    ...market,
    ["Направление", "side"],
    ["Вход", "entry"],
    ["Стоп", "stop"],
    ["Цель", "target"],
    ["Дней", "horizon_days"],
    ["Уверенность", "confidence"],
    ["Риск-движок", (item) => (item.risk && item.risk.approved ? "одобрено" : "отклонено")],
    ["Причины отказа", (item) => ((item.risk && item.risk.reasons) || []).join("; ")],
    ["Обоснование", "rationale"],
  ], agents.signals || []);

  const trading = section("Paper trading");
  if (paper.account) {
    table(trading, [
      ["Капитал", "equity"],
      ["Реализованный PnL", "realized_pnl"],
      ["Экспозиция", "exposure"],
      ["Открыто", "open_positions"],
      ["Ожидает", "pending_orders"],
    ], [paper.account]);
    trading.append(element("h3", "Позиции и заявки"));
    table(trading, [
      ["Статус", "status"],
      ...market,
      ["Направление", "side"],
      ["Вход", "entry"],
      ["Стоп", "stop"],
      ["Цель", "target"],
      ["Количество", "quantity"],
      ["Уверенность", "confidence"],
    ], paper.active || []);
  }
  statistics(trading, paper);

  statistics(section("Бэктест"), report.backtest || {});

  table(section("Новости"), [
    ["Источник", "source"],
    ["Заголовок", "title"],
    ["Опубликовано", "published_at"],
    ["Ссылка", "link"],
  ], external.news || []);

  table(section("Курсы валют"), [
    ["База", "base"],
    ["Валюта", "quote"],
    ["Курс", "rate"],
    ["Обновлён", "updated_at"],
  ], external.currencies || []);

  table(section("Индексы"), [
    ["Тикер", "symbol"],
    ["Индекс", "name"],
    ["Значение", "price"],
    ["Изменение %", "change_percent"],
    ["Дата", "as_of"],
  ], external.indices || []);

  table(section("Ошибки источников"), [...market, ["Ошибка", "error"]], report.errors || []);
}

async function load() {
  const response = await fetch("/api/report");
  if (response.status === 404) {
    status.textContent = "Отчётов нет. Выполните: python3 -m argus";
    return;
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  render(await response.json());
}

load().catch((error) => {
  status.textContent = `Ошибка загрузки: ${error.message}`;
});
