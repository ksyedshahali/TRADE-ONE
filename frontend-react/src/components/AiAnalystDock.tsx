import React, { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AiAnalyzeResponse,
  AiFinancialRecord,
  AiStockMetrics,
  ApiError,
  api,
} from "../api";
import { getChartTheme, useTheme } from "../theme";
import { downloadCsv } from "../utils/format";
import {
  ActivityIcon,
  AlertCircleIcon,
  BookOpenIcon,
  BotIcon,
  ChartLineIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  DownloadIcon,
  ExternalLinkIcon,
  InfoIcon,
  SendIcon,
  SparklesIcon,
  XIcon,
} from "./Icons";

const WIDTH_STORAGE_KEY = "trade_one_ai_dock_width_v5";
const HEIGHT_STORAGE_KEY = "trade_one_ai_dock_height_v2";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

interface AiAnalystDockProps {
  isOpen: boolean;
  onToggle: (open: boolean) => void;
}

function stripNseSuffix(sym: string): string {
  const upper = sym.trim().toUpperCase();
  return upper.endsWith(".NS") ? upper.slice(0, -3) : upper;
}

function clampDockWidth(w: number): number {
  const maxW = Math.min(640, Math.floor(window.innerWidth * 0.48));
  const minW = Math.min(320, maxW);
  return Math.min(Math.max(Math.round(w), minW), maxW);
}

function getInitialWidth(): number {
  const saved = parseInt(window.localStorage.getItem(WIDTH_STORAGE_KEY) || "", 10);
  const fallback = Math.min(440, Math.floor(window.innerWidth * 0.34));
  return clampDockWidth(Number.isNaN(saved) ? fallback : saved);
}

function clampDockHeight(h: number): number {
  // Max height stops cleanly below topbar / Save Strategy button level
  const maxH = Math.max(300, window.innerHeight - 145);
  const minH = Math.min(280, maxH);
  return Math.min(Math.max(Math.round(h), minH), maxH);
}

function getInitialHeight(): number {
  const saved = parseInt(window.localStorage.getItem(HEIGHT_STORAGE_KEY) || "", 10);
  const fallback = Math.min(500, Math.floor(window.innerHeight * 0.65));
  return clampDockHeight(Number.isNaN(saved) ? fallback : saved);
}

function fmtMoney(val: unknown, currency: string): string {
  if (val === null || val === undefined) return "—";
  let num: number;
  if (typeof val === "string") {
    const s = val.trim();
    if (!s || s === "—" || s === "-" || s === "N/A" || s === "None") return "—";
    num = Number(s.replace(/,/g, ""));
    if (Number.isNaN(num)) return s;
  } else {
    num = Number(val);
    if (Number.isNaN(num)) return "—";
  }
  if (num <= 0) return "—";
  if (currency === "INR") {
    return `₹${(num / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 1 })} Cr`;
  }
  if (Math.abs(num) >= 1e9) return `$${(num / 1e9).toFixed(2)}B`;
  if (Math.abs(num) >= 1e6) return `$${(num / 1e6).toFixed(1)}M`;
  return num.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function estimateMcapFromPe(
  m: AiStockMetrics,
  quarterly: AiFinancialRecord[],
  annual: AiFinancialRecord[]
): number | null {
  const pe = m.pe_ratio;
  if (!pe || pe <= 0) return null;
  if (quarterly.length >= 4) {
    const pats = quarterly
      .slice(-4)
      .map((q) => q.pat)
      .filter((p): p is number => p !== null && p !== undefined);
    if (pats.length === 4) {
      const sum = pats.reduce((acc, cur) => acc + cur, 0);
      if (sum > 0) return pe * sum;
    }
  }
  for (let i = annual.length - 1; i >= 0; i--) {
    const pat = annual[i].pat;
    if (pat !== null && pat !== undefined && pat > 0) {
      return pe * pat;
    }
  }
  return null;
}

function scaleDivisor(currency: string): { div: number; unit: string } {
  return currency === "INR" ? { div: 1e7, unit: "₹ Cr" } : { div: 1e9, unit: "$B" };
}

function fmtTableCell(val: number | null | undefined, div: number): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return (val / div).toLocaleString("en-US", { maximumFractionDigits: 1 });
}

function renderInlineMarkdown(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="ai-inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

const BriefMarkdown: React.FC<{ markdown: string }> = ({ markdown }) => {
  const lines = markdown.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let bullets: string[] = [];

  function flushBullets(keyPrefix: string) {
    if (bullets.length === 0) return;
    blocks.push(
      <ul key={keyPrefix}>
        {bullets.map((b, i) => (
          <li key={i}>{renderInlineMarkdown(b)}</li>
        ))}
      </ul>
    );
    bullets = [];
  }

  lines.forEach((raw, idx) => {
    const line = raw.trim();
    if (!line) {
      flushBullets(`ul-${idx}`);
      return;
    }
    if (line.startsWith("### ")) {
      flushBullets(`ul-${idx}`);
      blocks.push(<h3 key={`h-${idx}`}>{line.slice(4)}</h3>);
    } else if (line.startsWith("## ")) {
      flushBullets(`ul-${idx}`);
      blocks.push(<h3 key={`h-${idx}`}>{line.slice(3)}</h3>);
    } else if (line.startsWith("- ") || line.startsWith("* ")) {
      bullets.push(line.slice(2));
    } else {
      flushBullets(`ul-${idx}`);
      blocks.push(<p key={`p-${idx}`}>{renderInlineMarkdown(line)}</p>);
    }
  });
  flushBullets("ul-end");

  return <div className="ai-brief-md">{blocks}</div>;
};

export const AiAnalystDock: React.FC<AiAnalystDockProps> = ({ isOpen, onToggle }) => {
  const [dockWidth, setDockWidth] = useState<number>(getInitialWidth);
  const [dragging, setDragging] = useState(false);
  const [dockHeight, setDockHeight] = useState<number>(getInitialHeight);
  const [draggingHeight, setDraggingHeight] = useState(false);
  const heightDragStartRef = React.useRef<{ y: number; height: number } | null>(null);

  const [tickerInput, setTickerInput] = useState("");
  const [forceRefresh, setForceRefresh] = useState(false);
  const [analysis, setAnalysis] = useState<AiAnalyzeResponse | null>(null);
  const [activeTab, setActiveTab] = useState<"tables" | "brief" | "charts">("tables");
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");

  const [analyzing, setAnalyzing] = useState(false);
  const [chatting, setChatting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const { theme } = useTheme();
  const chartColors = useMemo(() => getChartTheme(theme), [theme]);

  useEffect(() => {
    function handleResize() {
      setDockWidth(getInitialWidth());
      setDockHeight((prev) => clampDockHeight(prev));
    }
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  useEffect(() => {
    if (!draggingHeight) return;
    function onMouseMove(e: MouseEvent) {
      const start = heightDragStartRef.current;
      if (!start) return;
      const next = clampDockHeight(start.height + (start.y - e.clientY));
      setDockHeight(next);
      window.localStorage.setItem(HEIGHT_STORAGE_KEY, String(next));
    }
    function onMouseUp() {
      setDraggingHeight(false);
      heightDragStartRef.current = null;
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    }
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ns-resize";
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
    return () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
    };
  }, [draggingHeight]);

  useEffect(() => {
    if (!dragging) return;
    function onMouseMove(e: MouseEvent) {
      const next = clampDockWidth(window.innerWidth - 20 - e.clientX);
      setDockWidth(next);
      window.localStorage.setItem(WIDTH_STORAGE_KEY, String(next));
    }
    function onMouseUp() {
      setDragging(false);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    }
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ew-resize";
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
    return () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
    };
  }, [dragging]);

  async function runAnalyze(rawTicker: string, bypassCache: boolean) {
    const clean = stripNseSuffix(rawTicker);
    if (!clean) return;
    setAnalyzing(true);
    setError(null);
    try {
      const res = await api.analyzeStock(clean, bypassCache);
      setAnalysis(res);
      setTickerInput(stripNseSuffix(res.symbol));
      setChatHistory([]);
      setSourcesOpen(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI analysis failed.");
    } finally {
      setAnalyzing(false);
    }
  }

  async function submitChatMessage() {
    const q = chatInput.trim();
    if (!q || !analysis || chatting) return;
    const prior = chatHistory.map((m) => ({ role: m.role, content: m.content }));
    setChatHistory((prev) => [...prev, { role: "user", content: q }]);
    setChatInput("");
    setChatting(true);
    setError(null);
    try {
      const res = await api.chatStock(analysis.symbol, q, prior);
      setChatHistory((prev) => [...prev, { role: "assistant", content: res.answer }]);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "AI chat error.";
      setChatHistory((prev) => [...prev, { role: "assistant", content: `⚠️ ${msg}` }]);
    } finally {
      setChatting(false);
    }
  }

  function handleChatSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submitChatMessage();
  }

  if (!isOpen) {
    return (
      <button
        type="button"
        className="btn btn-primary ai-dock-toggle-pill"
        onClick={() => onToggle(true)}
      >
        <SparklesIcon size={15} />
        <span>AI Analyst</span>
      </button>
    );
  }

  const metrics = analysis?.metrics || {};
  const currency = metrics.currency || "INR";
  const { div, unit } = scaleDivisor(currency);
  const qFin = analysis?.quarterly_financials || [];
  const yFin = analysis?.annual_financials || [];

  const prefix = currency === "INR" ? "₹" : "$";
  let rawMcap = metrics.market_cap ?? null;
  let isEstMcap = false;
  if (!rawMcap) {
    rawMcap = estimateMcapFromPe(metrics, qFin, yFin);
    isEstMcap = rawMcap !== null;
  }
  const mcapFormatted = fmtMoney(rawMcap, currency);
  const mcapStr = isEstMcap && mcapFormatted !== "—" ? `~${mcapFormatted}` : mcapFormatted;

  const keyStats = [
    { stat: "Market Cap", value: mcapStr },
    {
      stat: "Current Price",
      value:
        metrics.current_price !== null && metrics.current_price !== undefined
          ? `${prefix}${metrics.current_price.toLocaleString("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}`
          : "—",
    },
    {
      stat: "P/E Ratio",
      value:
        metrics.pe_ratio !== null && metrics.pe_ratio !== undefined
          ? metrics.pe_ratio.toFixed(1)
          : "—",
    },
    {
      stat: "ROE",
      value:
        metrics.roe !== null && metrics.roe !== undefined
          ? `${(metrics.roe * 100).toFixed(1)}%`
          : "—",
    },
    {
      stat: "Debt / Equity",
      value:
        metrics.debt_to_equity !== null && metrics.debt_to_equity !== undefined
          ? metrics.debt_to_equity.toFixed(2)
          : "—",
    },
    {
      stat: "52W Range",
      value:
        metrics.week_52_low !== null &&
          metrics.week_52_low !== undefined &&
          metrics.week_52_high !== null &&
          metrics.week_52_high !== undefined
          ? `${prefix}${Math.round(metrics.week_52_low).toLocaleString("en-US")} – ${prefix}${Math.round(
            metrics.week_52_high
          ).toLocaleString("en-US")}`
          : "—",
    },
  ];

  const financialRows: Array<{ label: string; key: keyof AiFinancialRecord }> = [
    { label: "Revenue / Sales", key: "revenue" },
    { label: "PAT (Net Profit)", key: "pat" },
    { label: "Borrowings (Debt)", key: "borrowings" },
    { label: "Operating Cash Flow", key: "operating_cash_flow" },
    { label: "Free Cash Flow", key: "free_cash_flow" },
  ];

  const qChartData = qFin.map((r) => ({
    period: r.period,
    Revenue: r.revenue !== null ? Number((r.revenue / div).toFixed(2)) : null,
    PAT: r.pat !== null ? Number((r.pat / div).toFixed(2)) : null,
  }));

  const yChartData = yFin.map((r) => ({
    period: r.period,
    Revenue: r.revenue !== null ? Number((r.revenue / div).toFixed(2)) : null,
    PAT: r.pat !== null ? Number((r.pat / div).toFixed(2)) : null,
  }));

  return (
    <aside
      className="ai-dock-panel"
      style={{ width: dockWidth, height: dockHeight }}
      aria-label="AI Financial Analyst"
    >
      <div
        className={`ai-dock-top-resize-handle ${draggingHeight ? "dragging" : ""}`}
        title="Drag up or down to resize height"
        onMouseDown={(e) => {
          e.preventDefault();
          heightDragStartRef.current = { y: e.clientY, height: dockHeight };
          setDraggingHeight(true);
        }}
      >
        <div className="ai-dock-top-resize-grip" />
      </div>

      <div
        className={`ai-dock-resize-handle ${dragging ? "dragging" : ""}`}
        title="Drag left or right to resize width"
        onMouseDown={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
      >
        <div className="ai-dock-resize-grip" />
      </div>

      {/* 1. Fixed Top Header */}
      <div className="ai-dock-header">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 0 }}>
          <h4 className="row" style={{ margin: 0, fontSize: "0.98rem", gap: 7 }}>
            <BotIcon size={17} />
            <span>AI Analyst</span>
          </h4>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onToggle(false)}>
            <span>Hide</span>
            <XIcon size={14} />
          </button>
        </div>
      </div>

      {/* 2. Scrollable Middle Body */}
      <div className="ai-dock-body">
        {analyzing && (
          <div className="st-alert st-alert-info">
            <ActivityIcon className="st-alert-icon" />
            <div className="st-alert-content">
              Analyzing <strong>{stripNseSuffix(tickerInput)}</strong> — you can keep using the dashboard.
            </div>
          </div>
        )}
        {chatting && (
          <div className="st-alert st-alert-info">
            <ActivityIcon className="st-alert-icon" />
            <div className="st-alert-content">
              AI Analyst is thinking — you can keep using the dashboard.
            </div>
          </div>
        )}
        {error && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{error}</div>
          </div>
        )}

        {!analysis ? (
          <div className="st-alert st-alert-info">
            <InfoIcon className="st-alert-icon" />
            <div className="st-alert-content">
              Type a stock ticker below (e.g. <strong>TCS</strong>, <strong>RELIANCE</strong>,{" "}
              <strong>NVDA</strong>) and press <strong>Enter</strong> or click <strong>Analyze</strong>.
            </div>
          </div>
        ) : (
          <>
            <div style={{ fontWeight: 700, fontSize: "0.98rem" }}>
              {analysis.company_name}{" "}
              <span className="badge mono" style={{ marginLeft: 4 }}>
                {stripNseSuffix(analysis.symbol)}
              </span>
            </div>
            <div className="st-caption" style={{ marginBottom: 8 }}>
              {metrics.sector || "N/A"} •{" "}
              {analysis.cached
                ? `Cached (${analysis.cache_age_hours ?? 0}h ago)`
                : "Fresh (cached 24h)"}
            </div>

            <div className="ai-dock-tabs">
              <button
                type="button"
                className={`ai-dock-tab ${activeTab === "tables" ? "active" : ""}`}
                onClick={() => setActiveTab("tables")}
              >
                <BookOpenIcon size={13} />
                <span>Stats</span>
              </button>
              <button
                type="button"
                className={`ai-dock-tab ${activeTab === "brief" ? "active" : ""}`}
                onClick={() => setActiveTab("brief")}
              >
                <SparklesIcon size={13} />
                <span>Brief</span>
              </button>
              <button
                type="button"
                className={`ai-dock-tab ${activeTab === "charts" ? "active" : ""}`}
                onClick={() => setActiveTab("charts")}
              >
                <ChartLineIcon size={13} />
                <span>Charts</span>
              </button>
            </div>

            {activeTab === "tables" && (
              <div>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <div className="st-label" style={{ marginBottom: 0 }}>Key Stats</div>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      const sym = stripNseSuffix(analysis.symbol);
                      const rows: Array<Array<string | number | null | undefined>> = [
                        ...keyStats.map((r) => ["Key Stat", r.stat, r.value]),
                      ];
                      if (qFin.length > 0) {
                        rows.push(["", "", ""]);
                        rows.push(["Quarterly Financials", `Metric (${unit})`, ...qFin.map((q) => q.period)]);
                        for (const fr of financialRows) {
                          rows.push([
                            "Quarterly",
                            fr.label,
                            ...qFin.map((rec) => fmtTableCell(rec[fr.key] as number | null, div)),
                          ]);
                        }
                      }
                      if (yFin.length > 0) {
                        rows.push(["", "", ""]);
                        rows.push(["YoY Annual Financials", `Metric (${unit})`, ...yFin.map((y) => y.period)]);
                        for (const fr of financialRows) {
                          rows.push([
                            "Annual",
                            fr.label,
                            ...yFin.map((rec) => fmtTableCell(rec[fr.key] as number | null, div)),
                          ]);
                        }
                      }
                      downloadCsv(`${sym}_financials.csv`, ["Section", "Metric", "Value / Periods"], rows);
                    }}
                  >
                    <DownloadIcon size={13} />
                    <span>Download CSV</span>
                  </button>
                </div>
                <div className="table-wrap" style={{ marginBottom: 12 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Stat</th>
                        <th>Value</th>
                      </tr>
                    </thead>
                    <tbody>
                      {keyStats.map((row) => (
                        <tr key={row.stat}>
                          <td>{row.stat}</td>
                          <td>{row.value}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {qFin.length > 0 && (
                  <>
                    <div className="st-label">
                      Quarterly Financials <span className="muted">(in {unit})</span>
                    </div>
                    <div className="table-wrap" style={{ marginBottom: 12 }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Metric</th>
                            {qFin.map((rec) => (
                              <th key={rec.period}>{rec.period}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {financialRows.map((fr) => (
                            <tr key={fr.key}>
                              <td>{fr.label}</td>
                              {qFin.map((rec) => (
                                <td key={rec.period}>{fmtTableCell(rec[fr.key] as number | null, div)}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}

                {yFin.length > 0 && (
                  <>
                    <div className="st-label">
                      YoY Annual Financials <span className="muted">(in {unit})</span>
                    </div>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Metric</th>
                            {yFin.map((rec) => (
                              <th key={rec.period}>{rec.period}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {financialRows.map((fr) => (
                            <tr key={fr.key}>
                              <td>{fr.label}</td>
                              {yFin.map((rec) => (
                                <td key={rec.period}>{fmtTableCell(rec[fr.key] as number | null, div)}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </div>
            )}

            {activeTab === "brief" && (
              <div>
                <BriefMarkdown markdown={analysis.ai_report || ""} />
                {analysis.sources && analysis.sources.length > 0 && (
                  <div className="st-expander" style={{ marginTop: 10 }}>
                    <button
                      type="button"
                      className="st-expander-header"
                      onClick={() => setSourcesOpen((prev) => !prev)}
                    >
                      <span>Sources ({analysis.sources.length})</span>
                      {sourcesOpen ? <ChevronDownIcon size={15} /> : <ChevronRightIcon size={15} />}
                    </button>
                    {sourcesOpen && (
                      <div className="st-expander-body">
                        <ul style={{ margin: 0, paddingLeft: 18 }}>
                          {analysis.sources.map((src, idx) => (
                            <li key={`${src.url}-${idx}`} style={{ marginBottom: 4 }}>
                              <a
                                href={src.url}
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                  color: "var(--accent-primary)",
                                  fontSize: "0.82rem",
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: 4,
                                }}
                              >
                                <span>{src.title || src.url}</span>
                                <ExternalLinkIcon size={11} />
                              </a>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {activeTab === "charts" && (
              <div>
                <div className="st-label">Quarterly Rev vs PAT</div>
                {qChartData.length === 0 ? (
                  <div className="st-caption">No quarterly financials data available.</div>
                ) : (
                  <div style={{ width: "100%", height: 205, marginBottom: 14 }}>
                    <ResponsiveContainer>
                      <BarChart data={qChartData}>
                        <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" />
                        <XAxis
                          dataKey="period"
                          stroke={chartColors.axis}
                          tick={{ fill: chartColors.axis, fontSize: 11 }}
                        />
                        <YAxis
                          stroke={chartColors.axis}
                          tick={{ fill: chartColors.axis, fontSize: 11 }}
                        />
                        <Tooltip
                          contentStyle={{
                            background: chartColors.tooltipBg,
                            border: `1px solid ${chartColors.tooltipBorder}`,
                            borderRadius: 10,
                            color: chartColors.tooltipText,
                            fontSize: 12,
                            boxShadow: "var(--shadow-md)",
                          }}
                        />
                        <Legend wrapperStyle={{ fontSize: 11 }} />
                        <Bar
                          dataKey="Revenue"
                          name={`Rev (${unit})`}
                          fill={chartColors.revenueBar}
                          radius={[4, 4, 0, 0]}
                        />
                        <Bar
                          dataKey="PAT"
                          name={`PAT (${unit})`}
                          fill={chartColors.patBar}
                          radius={[4, 4, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}

                <div className="st-label">YoY Rev vs PAT</div>
                {yChartData.length === 0 ? (
                  <div className="st-caption">No annual financials data available.</div>
                ) : (
                  <div style={{ width: "100%", height: 205 }}>
                    <ResponsiveContainer>
                      <BarChart data={yChartData}>
                        <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" />
                        <XAxis
                          dataKey="period"
                          stroke={chartColors.axis}
                          tick={{ fill: chartColors.axis, fontSize: 11 }}
                        />
                        <YAxis
                          stroke={chartColors.axis}
                          tick={{ fill: chartColors.axis, fontSize: 11 }}
                        />
                        <Tooltip
                          contentStyle={{
                            background: chartColors.tooltipBg,
                            border: `1px solid ${chartColors.tooltipBorder}`,
                            borderRadius: 10,
                            color: chartColors.tooltipText,
                            fontSize: 12,
                            boxShadow: "var(--shadow-md)",
                          }}
                        />
                        <Legend wrapperStyle={{ fontSize: 11 }} />
                        <Bar
                          dataKey="Revenue"
                          name={`Rev (${unit})`}
                          fill={chartColors.revenueBar}
                          radius={[4, 4, 0, 0]}
                        />
                        <Bar
                          dataKey="PAT"
                          name={`PAT (${unit})`}
                          fill={chartColors.patBar}
                          radius={[4, 4, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            )}

            {chatHistory.length > 0 && (
              <>
                <hr className="st-divider" />
                <div className="st-label">Chat</div>
                {chatHistory.map((msg, idx) => (
                  <div key={idx} className={`ai-chat-msg ${msg.role}`}>
                    <strong>{msg.role === "user" ? "You" : "AI Analyst"}:</strong>{" "}
                    <span style={{ whiteSpace: "pre-wrap" }}>{msg.content}</span>
                  </div>
                ))}
              </>
            )}
          </>
        )}
      </div>

      {/* 3. Bottom-Pinned Footer */}
      <div className="ai-dock-footer">
        <form
          className="row"
          style={{ gap: 6, flexWrap: "nowrap", marginBottom: 5 }}
          onSubmit={(e) => {
            e.preventDefault();
            void runAnalyze(tickerInput, forceRefresh);
          }}
        >
          <input
            value={tickerInput}
            onChange={(e) => setTickerInput(stripNseSuffix(e.target.value))}
            placeholder="Indian or US ticker (e.g. TCS, RELIANCE, NVDA)..."
            aria-label="Stock ticker to analyze"
            style={{ flex: 1 }}
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={analyzing}>
            {analyzing ? "..." : "Analyze"}
          </button>
        </form>

        <label
          className="st-checkbox-item"
          style={{ fontSize: "0.76rem", marginBottom: analysis ? 6 : 0 }}
        >
          <input
            type="checkbox"
            checked={forceRefresh}
            onChange={(e) => setForceRefresh(e.target.checked)}
          />
          Bypass 24h cache
        </label>

        {analysis && (
          <form
            className="row"
            style={{ gap: 6, flexWrap: "nowrap" }}
            onSubmit={handleChatSubmit}
          >
            <input
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder={`Ask about ${stripNseSuffix(analysis.symbol)} debt, cash flow, clients...`}
              aria-label="Ask follow-up"
              style={{ flex: 1 }}
            />
            <button type="submit" className="btn btn-primary btn-sm" disabled={chatting}>
              <SendIcon size={13} />
              <span>Send</span>
            </button>
          </form>
        )}
      </div>
    </aside>
  );
};
