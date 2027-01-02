import React, { useEffect, useMemo, useRef, useState } from "react";
import { MarketCode, api } from "../api";
import { NSE_TICKER_CATALOG } from "../catalog/nseTickers";
import { US_TICKER_CATALOG } from "../catalog/usTickers";
import { SearchIcon, XIcon } from "./Icons";

const DISALLOWED_TICKER_CHARS_RE = /[^A-Za-z0-9&_.\- ]/g;
const CUSTOM_TICKER_RE = /^[A-Z0-9][A-Z0-9&_.\-]{0,24}$/;

interface CatalogOption {
  symbol: string;
  name?: string;
  exchange: string;
}

const directoryCache = new Map<MarketCode, CatalogOption[]>();
const directoryInflight = new Map<MarketCode, Promise<CatalogOption[]>>();

function loadMarketDirectory(market: MarketCode): Promise<CatalogOption[]> {
  if (market === "BSE") {
    return Promise.resolve([]);
  }
  const cached = directoryCache.get(market);
  if (cached) {
    return Promise.resolve(cached);
  }
  const inflight = directoryInflight.get(market);
  if (inflight) {
    return inflight;
  }
  const req = api
    .getMarketTickers(market)
    .then((res) => {
      const rows: CatalogOption[] = (res.tickers || []).map((item) => ({
        symbol: item.symbol,
        name: item.name,
        exchange: item.exchange || market,
      }));
      directoryCache.set(market, rows);
      return rows;
    })
    .catch(() => [])
    .finally(() => {
      directoryInflight.delete(market);
    });
  directoryInflight.set(market, req);
  return req;
}

interface TickerMultiSelectProps {
  id?: string;
  label: string;
  value: string[];
  onChange: (tickers: string[]) => void;
  placeholder?: string;
  showCountCaption?: boolean;
  market?: MarketCode;
}

export const TickerMultiSelect: React.FC<TickerMultiSelectProps> = ({
  id = "ticker-picker",
  label,
  value,
  onChange,
  placeholder = "Search NSE stocks (e.g. TCS, RELIANCE, RUBICON)...",
  showCountCaption = true,
  market = "NSE",
}) => {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);
  const [liveCatalog, setLiveCatalog] = useState<CatalogOption[] | null>(
    () => directoryCache.get(market) ?? null
  );
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
        setNoticeMsg(null);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    if (market === "BSE") {
      setLiveCatalog(null);
      return;
    }
    const cached = directoryCache.get(market);
    if (cached) {
      setLiveCatalog(cached);
      return;
    }
    let cancelled = false;
    setLiveCatalog(null);
    void loadMarketDirectory(market).then((rows) => {
      if (!cancelled) {
        setLiveCatalog(rows);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [market]);

  const selectedSet = useMemo(() => new Set(value), [value]);

  const baseCatalog = useMemo<CatalogOption[]>(() => {
    if (market === "US") {
      if (!liveCatalog || liveCatalog.length === 0) {
        return US_TICKER_CATALOG.map((entry) => ({ ...entry }));
      }
      const seen = new Set<string>();
      const merged: CatalogOption[] = [];
      for (const entry of US_TICKER_CATALOG) {
        seen.add(entry.symbol);
        merged.push({ ...entry });
      }
      for (const entry of liveCatalog) {
        if (!seen.has(entry.symbol)) {
          seen.add(entry.symbol);
          merged.push(entry);
        }
      }
      return merged;
    }

    if (market === "NSE" && liveCatalog && liveCatalog.length > 0) {
      return liveCatalog;
    }

    const badge = market === "BSE" ? "BSE" : "NSE";
    return NSE_TICKER_CATALOG.map((sym) => ({ symbol: sym, exchange: badge }));
  }, [liveCatalog, market]);

  const filteredCatalog = useMemo<CatalogOption[]>(() => {
    const q = query.trim().toUpperCase();
    const exact: CatalogOption[] = [];
    const symStarts: CatalogOption[] = [];
    const nameWordStarts: CatalogOption[] = [];
    const contains: CatalogOption[] = [];

    for (const entry of baseCatalog) {
      if (selectedSet.has(entry.symbol)) continue;
      if (!q) {
        symStarts.push(entry);
        if (symStarts.length >= 50) break;
        continue;
      }
      const symUpper = entry.symbol.toUpperCase();
      const nameUpper = (entry.name || "").toUpperCase();
      const exchUpper = entry.exchange.toUpperCase();
      if (symUpper === q) {
        exact.push(entry);
      } else if (symUpper.startsWith(q)) {
        symStarts.push(entry);
      } else if (
        nameUpper &&
        (nameUpper.startsWith(q) ||
          nameUpper.split(/[\s().-]+/).some((word) => word.startsWith(q)))
      ) {
        nameWordStarts.push(entry);
      } else if (
        symUpper.includes(q) ||
        (nameUpper && nameUpper.includes(q)) ||
        exchUpper.includes(q)
      ) {
        contains.push(entry);
      }
    }

    return [...exact, ...symStarts, ...nameWordStarts, ...contains].slice(0, 50);
  }, [baseCatalog, query, selectedSet]);

  const cleanQuery = query.trim().toUpperCase();

  function isValidSymbol(sym: string): boolean {
    return CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
  }

  function addSymbols(rawInput: string) {
    const parts = rawInput
      .split(/[\s,;]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    if (parts.length === 0) return;

    const next = [...value];
    const invalid: string[] = [];
    for (const part of parts) {
      if (!isValidSymbol(part)) {
        invalid.push(part);
        continue;
      }
      if (!next.includes(part)) {
        next.push(part);
      }
    }

    if (next.length !== value.length) {
      onChange(next);
    }
    if (invalid.length > 0) {
      setNoticeMsg(
        `Ignored invalid ticker(s): ${invalid.slice(0, 3).join(", ")}. Allowed: A–Z, 0–9, &, _, ., - (max 25 chars).`
      );
    } else {
      setNoticeMsg(null);
    }
    setQuery("");
    setActiveIdx(0);
  }

  function removeSymbol(sym: string) {
    onChange(value.filter((item) => item !== sym));
  }

  function handleQueryChange(raw: string) {
    const sanitized = raw.replace(DISALLOWED_TICKER_CHARS_RE, "");
    if (sanitized !== raw) {
      setNoticeMsg("Only letters, numbers, spaces, &, _, ., and - are allowed.");
    } else {
      setNoticeMsg(null);
    }
    setQuery(sanitized);
    setActiveIdx(0);
    setOpen(true);
  }

  const canOfferDirectAdd =
    Boolean(cleanQuery) &&
    !cleanQuery.includes(" ") &&
    isValidSymbol(cleanQuery) &&
    !selectedSet.has(cleanQuery) &&
    !filteredCatalog.some((item) => item.symbol === cleanQuery);

  const totalOptions = filteredCatalog.length + (canOfferDirectAdd ? 1 : 0);

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace" && !query && value.length > 0) {
      removeSymbol(value[value.length - 1]);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      if (totalOptions > 0) {
        setActiveIdx((prev) => (prev + 1) % totalOptions);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (totalOptions > 0) {
        setActiveIdx((prev) => (prev - 1 + totalOptions) % totalOptions);
      }
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (open && activeIdx < filteredCatalog.length && filteredCatalog[activeIdx]) {
        addSymbols(filteredCatalog[activeIdx].symbol);
      } else if (open && canOfferDirectAdd && activeIdx === filteredCatalog.length) {
        addSymbols(cleanQuery);
      } else if (cleanQuery) {
        if (cleanQuery.includes(" ")) {
          setNoticeMsg("Select a matching stock from the list or enter a ticker symbol (e.g. TCS, AAPL).");
        } else if (isValidSymbol(cleanQuery)) {
          addSymbols(cleanQuery);
        } else {
          setNoticeMsg(
            `"${cleanQuery}" is not a valid ticker symbol (allowed: A–Z, 0–9, &, _, ., -, max 25 chars).`
          );
        }
      }
      return;
    }
    if (e.key === "Escape") {
      setOpen(false);
      setQuery("");
    }
  }

  return (
    <div className="field ticker-picker" ref={rootRef}>
      <label htmlFor={id}>{label}</label>

      <div
        className="ticker-chips-box"
        onClick={() => {
          setOpen(true);
        }}
      >
        {value.length === 0 && <SearchIcon size={14} className="muted" />}
        {value.map((sym) => (
          <span key={sym} className="ticker-chip">
            {sym}
            <button
              type="button"
              aria-label={`Remove ${sym}`}
              onClick={(e) => {
                e.stopPropagation();
                removeSymbol(sym);
              }}
            >
              <XIcon size={11} />
            </button>
          </span>
        ))}
        <input
          id={id}
          className="ticker-search-input"
          value={query}
          placeholder={value.length === 0 ? placeholder : "Search ticker..."}
          autoComplete="off"
          onFocus={() => setOpen(true)}
          onChange={(e) => handleQueryChange(e.target.value)}
          onPaste={(e) => {
            const text = e.clipboardData.getData("text");
            if (text.includes(",") || text.includes(";") || text.includes("\n")) {
              e.preventDefault();
              addSymbols(text);
            }
          }}
          onKeyDown={handleKeyDown}
        />
      </div>

      {open && (
        <div className="ticker-dropdown" role="listbox">
          {filteredCatalog.map((item, idx) => (
            <button
              key={`${item.symbol}-${item.exchange}`}
              type="button"
              role="option"
              aria-selected={idx === activeIdx}
              className={`ticker-option ${idx === activeIdx ? "active" : ""}`}
              onMouseEnter={() => setActiveIdx(idx)}
              onMouseDown={(e) => {
                e.preventDefault();
                addSymbols(item.symbol);
              }}
            >
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "baseline",
                  gap: 6,
                  minWidth: 0,
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                <strong className="mono">{item.symbol}</strong>
                {item.name && (
                  <span style={{ fontSize: "0.75rem", opacity: 0.78, overflow: "hidden", textOverflow: "ellipsis" }}>
                    {item.name}
                  </span>
                )}
              </span>
              <span style={{ fontSize: "0.72rem", opacity: 0.75, flexShrink: 0, marginLeft: 8 }}>
                {item.exchange}
              </span>
            </button>
          ))}

          {canOfferDirectAdd && (
            <button
              type="button"
              role="option"
              aria-selected={activeIdx === filteredCatalog.length}
              className={`ticker-option ${activeIdx === filteredCatalog.length ? "active" : ""}`}
              onMouseEnter={() => setActiveIdx(filteredCatalog.length)}
              onMouseDown={(e) => {
                e.preventDefault();
                addSymbols(cleanQuery);
              }}
            >
              <span>Add {cleanQuery}</span>
              <span style={{ fontSize: "0.72rem", opacity: 0.85 }}>{market} custom</span>
            </button>
          )}

          {filteredCatalog.length === 0 && !canOfferDirectAdd && (
            <div className="ticker-empty">
              {cleanQuery.includes(" ")
                ? `No matching stocks for "${cleanQuery}". Enter a ticker symbol without spaces to add manually.`
                : `Type a ${market} ticker symbol (e.g. same-day IPO or custom symbol) and press Enter.`}
            </div>
          )}
        </div>
      )}

      {noticeMsg && (
        <div className="st-caption" style={{ color: "var(--st-amber)" }}>
          {noticeMsg}
        </div>
      )}

      {market === "US" && (
        <div className="st-caption">
          Search US stocks by symbol or company name across NASDAQ &amp; NYSE, or press Enter for a custom ticker.
        </div>
      )}

      {showCountCaption && value.length > 0 && (
        <div className="st-caption">
          <strong>{value.length}</strong> asset(s) selected
        </div>
      )}
    </div>
  );
};
