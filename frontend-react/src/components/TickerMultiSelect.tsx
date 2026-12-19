import React, { useEffect, useMemo, useRef, useState } from "react";
import { MarketCode, api } from "../api";
import { NSE_TICKER_CATALOG } from "../catalog/nseTickers";
import { US_TICKER_CATALOG } from "../catalog/usTickers";
import { SearchIcon, XIcon } from "./Icons";

const NSE_CATALOG_SET = new Set<string>(NSE_TICKER_CATALOG);
const DISALLOWED_TICKER_CHARS_RE = /[^A-Za-z0-9&.-]/g;
const DISALLOWED_US_SEARCH_CHARS_RE = /[^A-Za-z0-9&.\- ]/g;
const CUSTOM_TICKER_RE = /^[A-Z0-9][A-Z0-9&.-]{0,24}$/;

interface CatalogOption {
  symbol: string;
  name?: string;
  exchange: string;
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
  const [remoteResults, setRemoteResults] = useState<CatalogOption[]>([]);
  const [searchingRemote, setSearchingRemote] = useState(false);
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
    setRemoteResults([]);
    setSearchingRemote(false);
  }, [market]);

  useEffect(() => {
    const trimmed = query.trim();
    if (market !== "US" || !open || trimmed.length < 2) {
      setRemoteResults([]);
      setSearchingRemote(false);
      return;
    }

    let cancelled = false;
    setSearchingRemote(true);
    const timer = window.setTimeout(() => {
      void api
        .searchMarketTickers(trimmed, "US", 12)
        .then((res) => {
          if (cancelled) return;
          setRemoteResults(
            (res.results || []).map((item) => ({
              symbol: item.symbol,
              name: item.name,
              exchange: item.exchange || "US",
            }))
          );
        })
        .catch(() => {
          if (!cancelled) setRemoteResults([]);
        })
        .finally(() => {
          if (!cancelled) setSearchingRemote(false);
        });
    }, 220);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [market, open, query]);

  const selectedSet = useMemo(() => new Set(value), [value]);
  const allowCustomMarketTicker = market === "US" || market === "BSE";

  const filteredCatalog = useMemo<CatalogOption[]>(() => {
    const q = query.trim().toUpperCase();
    if (market === "US") {
      const exact: CatalogOption[] = [];
      const symStarts: CatalogOption[] = [];
      const nameWordStarts: CatalogOption[] = [];
      const contains: CatalogOption[] = [];
      const seen = new Set<string>();

      const pushUsMatch = (entry: CatalogOption) => {
        if (selectedSet.has(entry.symbol) || seen.has(entry.symbol)) return;
        seen.add(entry.symbol);
        if (!q) {
          symStarts.push(entry);
          return;
        }
        const symUpper = entry.symbol.toUpperCase();
        const nameUpper = (entry.name || "").toUpperCase();
        const exchUpper = entry.exchange.toUpperCase();
        if (symUpper === q) {
          exact.push(entry);
        } else if (symUpper.startsWith(q)) {
          symStarts.push(entry);
        } else if (
          nameUpper.startsWith(q) ||
          nameUpper.split(/[\s().-]+/).some((word) => word.startsWith(q))
        ) {
          nameWordStarts.push(entry);
        } else if (symUpper.includes(q) || nameUpper.includes(q) || exchUpper.includes(q)) {
          contains.push(entry);
        }
      };

      for (const entry of US_TICKER_CATALOG) {
        pushUsMatch(entry);
      }
      for (const entry of remoteResults) {
        if (selectedSet.has(entry.symbol) || seen.has(entry.symbol)) continue;
        seen.add(entry.symbol);
        const symUpper = entry.symbol.toUpperCase();
        if (symUpper === q) {
          exact.push(entry);
        } else if (symUpper.startsWith(q)) {
          symStarts.push(entry);
        } else {
          contains.push(entry);
        }
      }

      return [...exact, ...symStarts, ...nameWordStarts, ...contains].slice(0, 40);
    }

    const badge = market === "BSE" ? "BSE" : "NSE";
    const starts: CatalogOption[] = [];
    const contains: CatalogOption[] = [];
    for (const sym of NSE_TICKER_CATALOG) {
      if (selectedSet.has(sym)) continue;
      if (!q) {
        starts.push({ symbol: sym, exchange: badge });
        if (starts.length >= 60) break;
      } else if (sym.startsWith(q)) {
        starts.push({ symbol: sym, exchange: badge });
      } else if (sym.includes(q)) {
        contains.push({ symbol: sym, exchange: badge });
      }
    }
    return [...starts, ...contains].slice(0, 60);
  }, [market, query, remoteResults, selectedSet]);

  const cleanQuery = query.trim().toUpperCase();

  function isValidSymbol(sym: string): boolean {
    if (allowCustomMarketTicker) {
      return CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
    }
    return NSE_CATALOG_SET.has(sym);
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
        allowCustomMarketTicker
          ? `Ignored invalid ticker(s): ${invalid.slice(0, 3).join(", ")}.`
          : `Ignored unknown ticker(s): ${invalid.slice(0, 3).join(", ")}. Select from NSE Mainboard only.`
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
    const regex = market === "US" ? DISALLOWED_US_SEARCH_CHARS_RE : DISALLOWED_TICKER_CHARS_RE;
    const sanitized = raw.replace(regex, "");
    if (sanitized !== raw) {
      setNoticeMsg("Only letters, numbers, &, and - are allowed in ticker search.");
    } else {
      setNoticeMsg(null);
    }
    setQuery(sanitized);
    setActiveIdx(0);
    setOpen(true);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace" && !query && value.length > 0) {
      removeSymbol(value[value.length - 1]);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      if (filteredCatalog.length > 0) {
        setActiveIdx((prev) => (prev + 1) % filteredCatalog.length);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (filteredCatalog.length > 0) {
        setActiveIdx((prev) => (prev - 1 + filteredCatalog.length) % filteredCatalog.length);
      }
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (open && filteredCatalog.length > 0 && filteredCatalog[activeIdx]) {
        addSymbols(filteredCatalog[activeIdx].symbol);
      } else if (cleanQuery) {
        if (cleanQuery.includes(" ")) {
          setNoticeMsg("Select a matching stock from the list or enter a ticker symbol (e.g. AAPL).");
        } else if (isValidSymbol(cleanQuery)) {
          addSymbols(cleanQuery);
        } else {
          setNoticeMsg(
            allowCustomMarketTicker
              ? `"${cleanQuery}" is not a valid ticker symbol.`
              : `"${cleanQuery}" is not a listed NSE Mainboard ticker.`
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

  const canOfferDirectAdd =
    allowCustomMarketTicker &&
    Boolean(cleanQuery) &&
    !cleanQuery.includes(" ") &&
    isValidSymbol(cleanQuery) &&
    !selectedSet.has(cleanQuery) &&
    !filteredCatalog.some((item) => item.symbol === cleanQuery);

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
            if (text.includes(",") || text.includes("\n")) {
              e.preventDefault();
              addSymbols(text);
            } else if (text.includes(" ") && market !== "US") {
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
              aria-selected={filteredCatalog.length === 0}
              className={`ticker-option ${filteredCatalog.length === 0 ? "active" : ""}`}
              onMouseDown={(e) => {
                e.preventDefault();
                addSymbols(cleanQuery);
              }}
            >
              <span>Add {cleanQuery}</span>
              <span style={{ fontSize: "0.72rem", opacity: 0.85 }}>{market}</span>
            </button>
          )}

          {filteredCatalog.length === 0 && !canOfferDirectAdd && (
            <div className="ticker-empty">
              {searchingRemote
                ? "Searching NASDAQ & NYSE..."
                : allowCustomMarketTicker
                ? market === "US"
                  ? "Search by US symbol or company name (e.g. AAPL, Apple, NVDA)."
                  : `Type a ${market} ticker symbol and press Enter.`
                : `No matching NSE Mainboard tickers${cleanQuery ? ` for "${cleanQuery}"` : ""}.`}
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
          Search US stocks by symbol or company name (e.g. AAPL, Apple, NVDA, JPM) across NASDAQ &amp; NYSE.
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
