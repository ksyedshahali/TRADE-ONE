import React, { useEffect, useMemo, useRef, useState } from "react";
import { MarketCode } from "../api";
import { NSE_TICKER_CATALOG } from "../catalog/nseTickers";
import { SearchIcon, XIcon } from "./Icons";

const NSE_CATALOG_SET = new Set<string>(NSE_TICKER_CATALOG);
const DISALLOWED_TICKER_CHARS_RE = /[^A-Za-z0-9&.-]/g;
const CUSTOM_TICKER_RE = /^[A-Z0-9][A-Z0-9&.-]{0,24}$/;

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

  const selectedSet = useMemo(() => new Set(value), [value]);

  const allowCustomMarketTicker = market === "US" || market === "BSE";

  const filteredCatalog = useMemo(() => {
    const q = query.trim().toUpperCase();
    if (market === "US") {
      return [];
    }
    const starts: string[] = [];
    const contains: string[] = [];
    for (const sym of NSE_TICKER_CATALOG) {
      if (selectedSet.has(sym)) continue;
      if (!q) {
        starts.push(sym);
        if (starts.length >= 60) break;
      } else if (sym.startsWith(q)) {
        starts.push(sym);
      } else if (sym.includes(q)) {
        contains.push(sym);
      }
    }
    return [...starts, ...contains].slice(0, 60);
  }, [market, query, selectedSet]);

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
    const sanitized = raw.replace(DISALLOWED_TICKER_CHARS_RE, "");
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
        addSymbols(filteredCatalog[activeIdx]);
      } else if (cleanQuery) {
        if (isValidSymbol(cleanQuery)) {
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

  const badgeLabel = market === "BSE" ? "BSE" : "NSE";

  return (
    <div className="field ticker-picker" ref={rootRef}>
      <label htmlFor={id}>{label}</label>

      <div
        className="ticker-chips-box"
        onClick={() => {
          setOpen(true);
        }}
      >
        {value.length === 0 && (
          <SearchIcon size={14} className="muted" />
        )}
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
            if (text.includes(",") || text.includes("\n") || text.includes(" ")) {
              e.preventDefault();
              addSymbols(text);
            }
          }}
          onKeyDown={handleKeyDown}
        />
      </div>

      {open && (
        <div className="ticker-dropdown" role="listbox">
          {filteredCatalog.length > 0 ? (
            filteredCatalog.map((sym, idx) => (
              <button
                key={sym}
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                className={`ticker-option ${idx === activeIdx ? "active" : ""}`}
                onMouseEnter={() => setActiveIdx(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  addSymbols(sym);
                }}
              >
                <span>{sym}</span>
                <span style={{ fontSize: "0.72rem", opacity: 0.7 }}>{badgeLabel}</span>
              </button>
            ))
          ) : allowCustomMarketTicker && cleanQuery && isValidSymbol(cleanQuery) && !selectedSet.has(cleanQuery) ? (
            <button
              type="button"
              role="option"
              aria-selected={true}
              className="ticker-option active"
              onMouseDown={(e) => {
                e.preventDefault();
                addSymbols(cleanQuery);
              }}
            >
              <span>Add {cleanQuery}</span>
              <span style={{ fontSize: "0.72rem", opacity: 0.85 }}>{market}</span>
            </button>
          ) : (
            <div className="ticker-empty">
              {allowCustomMarketTicker
                ? `Type a ${market} ticker symbol and press Enter.`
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
          Enter US symbols directly (e.g. AAPL, NVDA, MSFT) and press Enter.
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
