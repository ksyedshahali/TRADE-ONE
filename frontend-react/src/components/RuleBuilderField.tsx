import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangleIcon, CheckCircleIcon, ShieldIcon, XIcon } from "./Icons";

export const METRICS_LIST = [
  "Select...",
  "Close",
  "Open",
  "High",
  "Low",
  "Volume",
  "Prev Close",
  "Prev High",
  "Prev Low",
  "Prev Volume",
  "Listing Month High",
  "MACD_Line",
  "MACD_Signal",
  "MACD_Hist",
  "Profit %",
  "Loss %",
  "Days in Trade",
] as const;

interface ParamIndicatorSpec {
  id: string;
  label: string;
  tokenPrefix: string;
  defaultDays: number;
}

export const PARAM_INDICATORS: readonly ParamIndicatorSpec[] = [
  { id: "__PARAM__:SMA", label: "SMA (Days)", tokenPrefix: "SMA", defaultDays: 20 },
  { id: "__PARAM__:EMA", label: "EMA (Days)", tokenPrefix: "EMA", defaultDays: 20 },
  { id: "__PARAM__:RSI", label: "RSI (Days)", tokenPrefix: "RSI", defaultDays: 14 },
  { id: "__PARAM__:ATR", label: "ATR (Days)", tokenPrefix: "ATR", defaultDays: 14 },
  { id: "__PARAM__:BB_Upper", label: "BB_Upper (Days)", tokenPrefix: "BB_Upper", defaultDays: 20 },
  { id: "__PARAM__:BB_Lower", label: "BB_Lower (Days)", tokenPrefix: "BB_Lower", defaultDays: 20 },
  { id: "__PARAM__:High", label: "High (N Days)", tokenPrefix: "High", defaultDays: 30 },
  { id: "__PARAM__:Low", label: "Low (N Days)", tokenPrefix: "Low", defaultDays: 30 },
  { id: "__PARAM__:Volume SMA", label: "Volume SMA (Days)", tokenPrefix: "Volume SMA", defaultDays: 20 },
] as const;

const PARAM_INDICATOR_BY_ID = new Map<string, ParamIndicatorSpec>(
  PARAM_INDICATORS.map((spec) => [spec.id, spec])
);
const CUSTOM_NUMBER_OPTION = "__NUMBER__";

export const LOGIC_LIST = [
  "Select...",
  "Crosses Above",
  "Crosses Below",
  "Is Greater Than (>)",
  "Is Less Than (<)",
  "Is Greater Than Or Equal To (>=)",
  "Is Less Than Or Equal To (<=)",
  "Equals (==)",
  "Not Equals (!=)",
  "AND",
  "OR",
  "(",
  ")",
  "Arm Limit Order (5% Zone) Tomorrow",
  "Lock Ticker on 50% Profit",
] as const;

const METRIC_TOKENS = METRICS_LIST.filter((t) => t !== "Select...");
const LOGIC_TOKENS = LOGIC_LIST.filter((t) => t !== "Select...");
export const WHITELIST_TOKENS: readonly string[] = [
  ...METRIC_TOKENS,
  ...LOGIC_TOKENS,
];

const METRIC_SET = new Set<string>(METRIC_TOKENS);
const COMPARATOR_SET = new Set<string>([
  "Crosses Above",
  "Crosses Below",
  "Is Greater Than (>)",
  "Is Less Than (<)",
  "Is Greater Than Or Equal To (>=)",
  "Is Less Than Or Equal To (<=)",
  "Equals (==)",
  "Not Equals (!=)",
]);
const CONNECTOR_SET = new Set<string>(["AND", "OR", "(", ")"]);

const COMPARATOR_LEXERS: Array<[RegExp, string]> = [
  [/^is\s+greater\s+than\s+or\s+equal\s+to\s*(?:\(\s*>=\s*\))?/i, "Is Greater Than Or Equal To (>=)"],
  [/^is\s+less\s+than\s+or\s+equal\s+to\s*(?:\(\s*<=\s*\))?/i, "Is Less Than Or Equal To (<=)"],
  [/^is\s+greater\s+than\s*(?:\(\s*>\s*\))?/i, "Is Greater Than (>)"],
  [/^is\s+less\s+than\s*(?:\(\s*<\s*\))?/i, "Is Less Than (<)"],
  [/^greater\s+than\s+or\s+equal\s+to\b/i, "Is Greater Than Or Equal To (>=)"],
  [/^less\s+than\s+or\s+equal\s+to\b/i, "Is Less Than Or Equal To (<=)"],
  [/^greater\s+than\b/i, "Is Greater Than (>)"],
  [/^less\s+than\b/i, "Is Less Than (<)"],
  [/^crosses\s+above\b/i, "Crosses Above"],
  [/^crosses\s+below\b/i, "Crosses Below"],
  [/^is\s+not\s+equal\s+to\s*(?:\(\s*!=\s*\))?/i, "Not Equals (!=)"],
  [/^not\s+equals?\s*(?:\(\s*!=\s*\))?/i, "Not Equals (!=)"],
  [/^is\s+equal\s+to\s*(?:\(\s*={1,2}\s*\))?/i, "Equals (==)"],
  [/^equals?\s*(?:\(\s*={1,2}\s*\))?/i, "Equals (==)"],
  [/^>=/, "Is Greater Than Or Equal To (>=)"],
  [/^<=/, "Is Less Than Or Equal To (<=)"],
  [/^!=/, "Not Equals (!=)"],
  [/^==/, "Equals (==)"],
  [/^>/, "Is Greater Than (>)"],
  [/^</, "Is Less Than (<)"],
  [/^=/, "Equals (==)"],
];

const FIELD_LEXERS: Array<[RegExp, string]> = [
  [/^listing[\s_]+month[\s_]+high\b/i, "Listing Month High"],
  [/^days[\s_]+in[\s_]+trade\b/i, "Days in Trade"],
  [/^prev(?:ious)?[\s_]+close\b/i, "Prev Close"],
  [/^prev(?:ious)?[\s_]+high\b/i, "Prev High"],
  [/^prev(?:ious)?[\s_]+low\b/i, "Prev Low"],
  [/^prev(?:ious)?[\s_]+volume\b/i, "Prev Volume"],
  [/^macd[\s_]+line\b/i, "MACD_Line"],
  [/^macd[\s_]+signal\b/i, "MACD_Signal"],
  [/^macd[\s_]+hist\b/i, "MACD_Hist"],
  [/^profit\s*(?:%|pct)\b|^profit\b/i, "Profit %"],
  [/^loss\s*(?:%|pct)\b|^loss\b/i, "Loss %"],
  [/^open\b/i, "Open"],
  [/^high\b/i, "High"],
  [/^low\b/i, "Low"],
  [/^close\b/i, "Close"],
  [/^price\b/i, "Close"],
  [/^volume\b/i, "Volume"],
];

const ARM_LIMIT_LEX_RE = /^arm\s+limit\s+order\s*\(\s*(\d+(?:\.\d+)?)\s*%?\s*zone\s*\)\s*tomorrow\b/i;
const LOCK_PROFIT_LEX_RE = /^lock\s+ticker\s+on\s+(\d+(?:\.\d+)?)\s*%?\s*profit\b/i;
const INDICATOR_LEX_RE = /^(volume[\s_]+sma|bb_upper|bb_lower|sma|ema|rsi|atr|high|low)\s*(?:\(\s*(\d+)\s*\)|_(\d+))/i;
const NUMBER_LEX_RE = /^[+-]?\d+(?:\.\d+)?%?(?=\s|\)|$)/;

const NUMBER_FULL_RE = /^[+-]?\d+(?:\.\d+)?%?$/;
const NUMBER_PREFIX_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)?%?$/;
const INDICATOR_PREFIX_RE = /^(?:volume[\s_]+sma|bb_upper|bb_lower|sma|ema|rsi|atr|high|low)\s*(?:\(\s*\d*\)?|_\d*)$/i;
const ARM_LIMIT_PREFIX_RE = /^arm\s+limit\s+order\s*\(\s*\d*(?:\.\d*)?\s*%?\s*(?:z(?:o(?:n(?:e(?:\s*\)\s*(?:t(?:o(?:m(?:o(?:r(?:r(?:o(?:w)?)?)?)?)?)?)?)?)?)?)?)?)?$/i;
const LOCK_PROFIT_PREFIX_RE = /^lock\s+ticker\s+on\s+\d*(?:\.\d*)?\s*%?\s*(?:p(?:r(?:o(?:f(?:i(?:t)?)?)?)?)?)?$/i;

const TYPING_KEYWORD_PREFIXES = [
  "greater than or equal to",
  "less than or equal to",
  "greater than",
  "less than",
  "is not equal to",
  "not equal",
  "is equal to",
  "equals",
  "previous close",
  "previous high",
  "previous low",
  "previous volume",
  "volume_sma",
  "price",
  "profit pct",
  "loss pct",
  "!=",
  ">=",
  "<=",
  "==",
];

function isWordChar(ch: string | undefined): boolean {
  return !!ch && /[A-Za-z0-9_]/.test(ch);
}

function canonicalizeIndicator(rawKind: string, windowStr: string): string | null {
  const w = Number(windowStr);
  if (!Number.isInteger(w) || w < 2 || w > 500) return null;
  const k = rawKind.replace(/[\s_]+/g, "_").toUpperCase();
  if (k === "VOLUME_SMA") return `Volume SMA(${w})`;
  if (k === "BB_UPPER") return `BB_Upper(${w})`;
  if (k === "BB_LOWER") return `BB_Lower(${w})`;
  if (k === "HIGH") return `High(${w})`;
  if (k === "LOW") return `Low(${w})`;
  return `${k}(${w})`;
}

/**
 * Tokenizes any rule string strictly into whitelisted tokens (metrics, comparators,
 * connectors, parentheses, parameterized indicators 2..500, and finite numbers).
 */
export function tokenizeRuleString(raw: string): { tokens: string[]; invalidParts: string[] } {
  const tokens: string[] = [];
  const invalidParts: string[] = [];
  let i = 0;
  const s = raw || "";

  while (i < s.length) {
    if (/\s/.test(s[i])) {
      i += 1;
      continue;
    }

    const rest = s.slice(i);

    if (rest[0] === "(") {
      tokens.push("(");
      i += 1;
      continue;
    }
    if (rest[0] === ")") {
      tokens.push(")");
      i += 1;
      continue;
    }

    if (rest.slice(0, 2).toUpperCase() === "OR" && !isWordChar(rest[2])) {
      tokens.push("OR");
      i += 2;
      continue;
    }
    if (rest.slice(0, 3).toUpperCase() === "AND" && !isWordChar(rest[3])) {
      tokens.push("AND");
      i += 3;
      continue;
    }

    const armMatch = rest.match(ARM_LIMIT_LEX_RE);
    if (armMatch && !isWordChar(rest[armMatch[0].length])) {
      tokens.push(`Arm Limit Order (${armMatch[1]}% Zone) Tomorrow`);
      i += armMatch[0].length;
      continue;
    }

    const lockMatch = rest.match(LOCK_PROFIT_LEX_RE);
    if (lockMatch && !isWordChar(rest[lockMatch[0].length])) {
      tokens.push(`Lock Ticker on ${lockMatch[1]}% Profit`);
      i += lockMatch[0].length;
      continue;
    }

    let compMatched = false;
    for (const [regex, canonical] of COMPARATOR_LEXERS) {
      const m = rest.match(regex);
      if (m) {
        const rawTok = m[0];
        if (isWordChar(rawTok[rawTok.length - 1]) && isWordChar(rest[rawTok.length])) {
          continue;
        }
        tokens.push(canonical);
        i += rawTok.length;
        compMatched = true;
        break;
      }
    }
    if (compMatched) continue;

    const indMatch = rest.match(INDICATOR_LEX_RE);
    if (indMatch && !isWordChar(rest[indMatch[0].length])) {
      const canon = canonicalizeIndicator(indMatch[1], indMatch[2] || indMatch[3]);
      if (canon) {
        tokens.push(canon);
        i += indMatch[0].length;
        continue;
      }
      invalidParts.push(indMatch[0]);
      i += indMatch[0].length;
      continue;
    }

    let fieldMatched = false;
    for (const [regex, canonical] of FIELD_LEXERS) {
      const m = rest.match(regex);
      if (m) {
        const rawField = m[0];
        if (rawField[rawField.length - 1] !== "%" && isWordChar(rest[rawField.length])) {
          continue;
        }
        tokens.push(canonical);
        i += rawField.length;
        fieldMatched = true;
        break;
      }
    }
    if (fieldMatched) continue;

    const numMatch = rest.match(NUMBER_LEX_RE);
    if (numMatch) {
      tokens.push(numMatch[0]);
      i += numMatch[0].length;
      continue;
    }

    const badMatch = rest.match(/^\S+/);
    const badToken = badMatch ? badMatch[0] : rest[0];
    invalidParts.push(badToken);
    i += badToken.length;
  }

  return { tokens, invalidParts };
}

function isOperandToken(tok: string): boolean {
  if (METRIC_SET.has(tok)) return true;
  if (NUMBER_FULL_RE.test(tok)) return true;
  const indMatch = tok.match(INDICATOR_LEX_RE);
  if (indMatch && indMatch[0].length === tok.length) {
    return canonicalizeIndicator(indMatch[1], indMatch[2] || indMatch[3]) !== null;
  }
  return false;
}

function isActionToken(tok: string): "buy" | "sell" | null {
  if (ARM_LIMIT_LEX_RE.test(tok)) return "buy";
  if (LOCK_PROFIT_LEX_RE.test(tok)) return "sell";
  return null;
}

interface BranchFlags {
  comparisonsCount: number;
  hasLockProfit: boolean;
}

/**
 * Validates that a rule string follows the strict whitelist grammar (mirrors shared/rule_parser.py).
 * Supports arbitrary OR/AND nesting, parentheses, dynamic indicators (2..500), and numbers.
 */
export function validateRuleSyntax(
  rule: string,
  side: "buy" | "sell",
  requireNonEmpty = false
): string | null {
  const trimmed = (rule || "").trim();
  if (!trimmed) {
    return requireNonEmpty ? `${side.toUpperCase()} strategy cannot be empty.` : null;
  }
  if (trimmed.length > 4000) {
    return `${side.toUpperCase()} strategy exceeds maximum length of 4000 characters.`;
  }
  if (/[^A-Za-z0-9\s()><=_%.+\-!]/.test(trimmed) || /!(?!=)/.test(trimmed)) {
    return "Contains unsupported characters. Only letters, numbers, spaces, and ( ) > < = != _ % . + - are allowed.";
  }

  const { tokens, invalidParts } = tokenizeRuleString(trimmed);
  if (invalidParts.length > 0) {
    return `Unsupported token(s): ${invalidParts.join(", ")}.`;
  }
  if (tokens.length === 0) {
    return requireNonEmpty ? `${side.toUpperCase()} strategy cannot be empty.` : null;
  }

  let pos = 0;

  function parseOr(): BranchFlags[] {
    const out = parseAnd();
    while (pos < tokens.length && tokens[pos] === "OR") {
      pos += 1;
      if (pos >= tokens.length || tokens[pos] === "OR" || tokens[pos] === ")") {
        throw new Error("Empty clause around 'OR'. Add conditions on both sides of OR.");
      }
      out.push(...parseAnd());
    }
    return out;
  }

  function parseAnd(): BranchFlags[] {
    let left = parseFactor();
    while (pos < tokens.length && tokens[pos] === "AND") {
      pos += 1;
      if (pos >= tokens.length || tokens[pos] === "AND" || tokens[pos] === "OR" || tokens[pos] === ")") {
        throw new Error("Empty condition around 'AND'. Add conditions on both sides of AND.");
      }
      const right = parseFactor();
      const merged: BranchFlags[] = [];
      for (const lb of left) {
        for (const rb of right) {
          merged.push({
            comparisonsCount: lb.comparisonsCount + rb.comparisonsCount,
            hasLockProfit: lb.hasLockProfit || rb.hasLockProfit,
          });
        }
      }
      left = merged;
    }
    return left;
  }

  function parseFactor(): BranchFlags[] {
    if (pos >= tokens.length) {
      throw new Error("Rule ended unexpectedly.");
    }
    const tok = tokens[pos];
    if (tok === "(") {
      pos += 1;
      if (pos < tokens.length && tokens[pos] === ")") {
        throw new Error("Empty parentheses '()' are not allowed.");
      }
      const inner = parseOr();
      if (pos >= tokens.length || tokens[pos] !== ")") {
        throw new Error("Missing closing ')' parenthesis.");
      }
      pos += 1;
      return inner;
    }

    const actionSide = isActionToken(tok);
    if (actionSide === "buy") {
      pos += 1;
      if (side !== "buy") {
        throw new Error("'Arm Limit Order' can only be used in the BUY strategy.");
      }
      return [{ comparisonsCount: 0, hasLockProfit: false }];
    }
    if (actionSide === "sell") {
      pos += 1;
      if (side !== "sell") {
        throw new Error("'Lock Ticker on X% Profit' can only be used in the SELL strategy.");
      }
      return [{ comparisonsCount: 0, hasLockProfit: true }];
    }

    if (isOperandToken(tok)) {
      const leftOp = tokens[pos];
      pos += 1;
      if (pos >= tokens.length || !COMPARATOR_SET.has(tokens[pos])) {
        throw new Error(`Incomplete condition near '${leftOp}'. Expected a logic comparator.`);
      }
      const comp = tokens[pos];
      pos += 1;
      if (pos >= tokens.length || !isOperandToken(tokens[pos])) {
        throw new Error(`Missing target metric or value after '${comp}'.`);
      }
      pos += 1;
      return [{ comparisonsCount: 1, hasLockProfit: false }];
    }

    throw new Error(`Unexpected token '${tok}'. Start each condition with a metric or '('.`);
  }

  try {
    const branches = parseOr();
    if (pos < tokens.length) {
      throw new Error(`Unexpected token '${tokens[pos]}'.`);
    }
    for (const b of branches) {
      if (side === "buy" && b.comparisonsCount === 0) {
        return "BUY branch needs at least one condition (e.g. Close Is Greater Than (>) SMA(20)).";
      }
      if (side === "sell" && b.comparisonsCount === 0 && !b.hasLockProfit) {
        return "SELL branch needs at least one valid condition.";
      }
    }
    return null;
  } catch (err) {
    return err instanceof Error ? err.message : "Invalid rule syntax.";
  }
}

type SuggestionItem =
  | { kind: "token"; key: string; label: string; token: string }
  | { kind: "param"; key: string; label: string; spec: ParamIndicatorSpec };

function resolveDynamicToken(query: string): string | null {
  const q = query.trim();
  if (!q) return null;

  if (NUMBER_FULL_RE.test(q)) {
    return q;
  }

  const indMatch = q.match(INDICATOR_LEX_RE);
  if (indMatch && indMatch[0].length === q.length) {
    return canonicalizeIndicator(indMatch[1], indMatch[2] || indMatch[3]);
  }

  const armMatch = q.match(ARM_LIMIT_LEX_RE);
  if (armMatch && armMatch[0].length === q.length) {
    return `Arm Limit Order (${armMatch[1]}% Zone) Tomorrow`;
  }

  const lockMatch = q.match(LOCK_PROFIT_LEX_RE);
  if (lockMatch && lockMatch[0].length === q.length) {
    return `Lock Ticker on ${lockMatch[1]}% Profit`;
  }

  for (const [regex, canonical] of COMPARATOR_LEXERS) {
    const m = q.match(regex);
    if (m && m[0].length === q.length) return canonical;
  }
  for (const [regex, canonical] of FIELD_LEXERS) {
    const m = q.match(regex);
    if (m && m[0].length === q.length) return canonical;
  }

  return null;
}

function buildSuggestions(query: string): SuggestionItem[] {
  const q = query.trim();
  if (!q) return [];
  const qLow = q.toLowerCase();

  const exact: SuggestionItem[] = [];
  const starts: SuggestionItem[] = [];
  const contains: SuggestionItem[] = [];
  const seenTokens = new Set<string>();

  const dynamicTok = resolveDynamicToken(q);
  if (dynamicTok) {
    const label = NUMBER_FULL_RE.test(dynamicTok) ? `Use number: ${dynamicTok}` : dynamicTok;
    exact.push({ kind: "token", key: `tok:${dynamicTok}`, label, token: dynamicTok });
    seenTokens.add(dynamicTok);
  }

  for (const tok of WHITELIST_TOKENS) {
    if (seenTokens.has(tok)) continue;
    const low = tok.toLowerCase();
    const item: SuggestionItem = { kind: "token", key: `tok:${tok}`, label: tok, token: tok };
    if (low === qLow) {
      exact.push(item);
    } else if (low.startsWith(qLow)) {
      starts.push(item);
    } else if (low.includes(qLow)) {
      contains.push(item);
    }
  }

  for (const spec of PARAM_INDICATORS) {
    const prefixLow = spec.tokenPrefix.toLowerCase();
    const item: SuggestionItem = {
      kind: "param",
      key: `param:${spec.id}`,
      label: spec.label,
      spec,
    };
    if (prefixLow === qLow) {
      exact.push(item);
    } else if (prefixLow.startsWith(qLow)) {
      starts.push(item);
    } else if (prefixLow.includes(qLow)) {
      contains.push(item);
    }
  }

  return [...exact, ...starts, ...contains].slice(0, 8);
}

function isAllowedTypingPrefix(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) return true;
  const low = trimmed.toLowerCase();

  if (WHITELIST_TOKENS.some((t) => t.toLowerCase().includes(low))) return true;
  if (PARAM_INDICATORS.some((spec) => spec.tokenPrefix.toLowerCase().includes(low))) return true;
  if (TYPING_KEYWORD_PREFIXES.some((p) => p.includes(low))) return true;
  if (NUMBER_PREFIX_RE.test(trimmed)) return true;
  if (INDICATOR_PREFIX_RE.test(trimmed)) return true;
  if (ARM_LIMIT_PREFIX_RE.test(trimmed)) return true;
  if (LOCK_PROFIT_PREFIX_RE.test(trimmed)) return true;

  return false;
}

interface RuleBuilderFieldProps {
  idPrefix: string;
  side: "buy" | "sell";
  heading: string;
  value: string;
  onChange: (nextValue: string) => void;
  placeholder: string;
  heightPx?: number;
}

export const RuleBuilderField: React.FC<RuleBuilderFieldProps> = ({
  idPrefix,
  side,
  heading,
  value,
  onChange,
  placeholder,
  heightPx = 100,
}) => {
  const [metricVal, setMetricVal] = useState("Select...");
  const [logicVal, setLogicVal] = useState("Select...");
  const [pendingParam, setPendingParam] = useState<ParamIndicatorSpec | null>(null);
  const [pendingDays, setPendingDays] = useState("20");
  const [pendingNumberMode, setPendingNumberMode] = useState(false);
  const [pendingNumberVal, setPendingNumberVal] = useState("50");
  const [query, setQuery] = useState("");
  const [insertIndex, setInsertIndex] = useState<number | null>(null);
  const [activeIdx, setActiveIdx] = useState(0);
  const [blockedMsg, setBlockedMsg] = useState<string | null>(null);
  const tokensBoxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const paramInputRef = useRef<HTMLInputElement>(null);
  const blurTimerRef = useRef<number | null>(null);
  const lastCommittedValueRef = useRef(value);

  const tokens = useMemo(() => tokenizeRuleString(value).tokens, [value]);
  const effectiveInsertIndex =
    insertIndex === null ? tokens.length : Math.max(0, Math.min(insertIndex, tokens.length));
  const isMidInsert = effectiveInsertIndex < tokens.length;
  const suggestions = useMemo(() => buildSuggestions(query), [query]);
  const acVisible = suggestions.length > 0;
  const syntaxWarning = useMemo(() => validateRuleSyntax(value, side, false), [value, side]);

  useEffect(() => {
    if (value !== lastCommittedValueRef.current) {
      lastCommittedValueRef.current = value;
      setInsertIndex(null);
      setQuery("");
      setActiveIdx(0);
    }
  }, [value]);

  function cancelBlurTimer() {
    if (blurTimerRef.current !== null) {
      window.clearTimeout(blurTimerRef.current);
      blurTimerRef.current = null;
    }
  }

  function commitTokens(nextTokens: string[]) {
    const nextValue = nextTokens.join(" ");
    lastCommittedValueRef.current = nextValue;
    onChange(nextValue);
  }

  function insertTokens(newTokens: string[]) {
    const valid = newTokens.filter((t) => t && t !== "Select...");
    if (valid.length === 0) return;
    cancelBlurTimer();
    const pos = effectiveInsertIndex;
    const nextTokens = [...tokens.slice(0, pos), ...valid, ...tokens.slice(pos)];
    commitTokens(nextTokens);
    const nextPos = pos + valid.length;
    setInsertIndex(nextPos >= nextTokens.length ? null : nextPos);
    setQuery("");
    setActiveIdx(0);
    setBlockedMsg(null);
  }

  function appendToken(token: string) {
    insertTokens([token]);
  }

  function moveCursorTo(pos: number | null) {
    cancelBlurTimer();
    setInsertIndex(pos !== null && pos >= tokens.length ? null : pos);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  function getInsertIndexFromPoint(clientX: number, clientY: number): number | null {
    const box = tokensBoxRef.current;
    if (!box) return null;
    const chipNodes = Array.from(box.querySelectorAll<HTMLElement>("[data-token-idx]"));
    if (chipNodes.length === 0) return null;

    type ChipRect = { idx: number; rect: DOMRect; midY: number };
    const chips: ChipRect[] = chipNodes
      .map((el) => {
        const idx = Number(el.dataset.tokenIdx);
        const rect = el.getBoundingClientRect();
        return { idx, rect, midY: rect.top + rect.height / 2 };
      })
      .filter((c) => Number.isInteger(c.idx));

    if (chips.length === 0) return null;

    const rows: Array<{ top: number; bottom: number; midY: number; chips: ChipRect[] }> = [];
    for (const chip of chips) {
      const lastRow = rows[rows.length - 1];
      if (lastRow && Math.abs(chip.midY - lastRow.midY) <= chip.rect.height * 0.6) {
        lastRow.chips.push(chip);
        lastRow.top = Math.min(lastRow.top, chip.rect.top);
        lastRow.bottom = Math.max(lastRow.bottom, chip.rect.bottom);
        lastRow.midY = (lastRow.top + lastRow.bottom) / 2;
      } else {
        rows.push({
          top: chip.rect.top,
          bottom: chip.rect.bottom,
          midY: chip.midY,
          chips: [chip],
        });
      }
    }

    const lastRow = rows[rows.length - 1];
    if (clientY > lastRow.bottom + 8) {
      return null;
    }

    let targetRow = rows.find((r) => clientY >= r.top - 3 && clientY <= r.bottom + 3);
    if (!targetRow) {
      targetRow = rows.reduce((best, r) =>
        Math.abs(clientY - r.midY) < Math.abs(clientY - best.midY) ? r : best
      );
    }

    for (const chip of targetRow.chips) {
      const midX = chip.rect.left + chip.rect.width / 2;
      if (clientX <= midX) {
        return chip.idx;
      }
    }

    const afterRow = targetRow.chips[targetRow.chips.length - 1].idx + 1;
    return afterRow >= tokens.length ? null : afterRow;
  }

  function removeTokenAt(index: number) {
    cancelBlurTimer();
    const nextTokens = tokens.filter((_, idx) => idx !== index);
    commitTokens(nextTokens);
    setInsertIndex(index >= nextTokens.length ? null : index);
    setBlockedMsg(null);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  function openPendingParam(spec: ParamIndicatorSpec, fromDropdown = false) {
    cancelBlurTimer();
    setPendingNumberMode(false);
    setPendingParam(spec);
    setPendingDays(String(spec.defaultDays));
    if (fromDropdown) {
      setMetricVal(spec.id);
    }
    setQuery("");
    setActiveIdx(0);
    setBlockedMsg(null);
    requestAnimationFrame(() => {
      paramInputRef.current?.focus();
      paramInputRef.current?.select();
    });
  }

  function handleQueryChange(nextRaw: string) {
    if (nextRaw === "") {
      setQuery("");
      setActiveIdx(0);
      setBlockedMsg(null);
      return;
    }

    // Auto-commit exact whitelisted/dynamic token on trailing space when no longer phrase contains it
    if (nextRaw.endsWith(" ")) {
      const trimmed = nextRaw.trim();
      const lowSpace = nextRaw.toLowerCase();
      const longerContains =
        WHITELIST_TOKENS.some((t) => t.toLowerCase().includes(lowSpace)) ||
        PARAM_INDICATORS.some((spec) => spec.tokenPrefix.toLowerCase().includes(lowSpace)) ||
        TYPING_KEYWORD_PREFIXES.some((p) => p.includes(lowSpace)) ||
        ARM_LIMIT_PREFIX_RE.test(trimmed) ||
        LOCK_PROFIT_PREFIX_RE.test(trimmed);

      if (!longerContains) {
        const resolved =
          WHITELIST_TOKENS.find((t) => t.toLowerCase() === trimmed.toLowerCase()) ||
          resolveDynamicToken(trimmed);
        if (resolved) {
          appendToken(resolved);
          return;
        }
      }
    }

    if (!isAllowedTypingPrefix(nextRaw)) {
      setBlockedMsg(
        "Strict whitelist: only whitelisted metrics, logic, indicators, or numbers can be typed."
      );
      return;
    }

    const indCheck = nextRaw.trim().match(INDICATOR_LEX_RE);
    if (indCheck && indCheck[0].length === nextRaw.trim().length) {
      const w = Number(indCheck[2] || indCheck[3]);
      if (w < 2 || w > 500) {
        setBlockedMsg("Indicator window must be between 2 and 500.");
      } else {
        setBlockedMsg(null);
      }
    } else {
      setBlockedMsg(null);
    }

    setQuery(nextRaw);
    setActiveIdx(0);
  }

  function applySuggestion(item: SuggestionItem) {
    if (item.kind === "param") {
      openPendingParam(item.spec);
      return;
    }
    appendToken(item.token);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  function handleCommitPendingParam() {
    if (!pendingParam) return;
    const w = Number(pendingDays.trim());
    if (!Number.isInteger(w) || w < 2 || w > 500) {
      setBlockedMsg("Indicator window must be a whole number between 2 and 500.");
      return;
    }
    appendToken(`${pendingParam.tokenPrefix}(${w})`);
    setPendingParam(null);
    setMetricVal("Select...");
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  function handleCommitPendingNumber() {
    const clean = pendingNumberVal.trim();
    if (!NUMBER_FULL_RE.test(clean)) {
      setBlockedMsg("Please enter a valid number (e.g. 20, 50, 1.5).");
      return;
    }
    appendToken(clean);
    setPendingNumberMode(false);
    setMetricVal("Select...");
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  const metricSelectId = useMemo(() => `${idPrefix}-metric`, [idPrefix]);
  const logicSelectId = useMemo(() => `${idPrefix}-logic`, [idPrefix]);
  const inputId = useMemo(() => `${idPrefix}-text`, [idPrefix]);

  function getChipModifier(tok: string): string {
    if (COMPARATOR_SET.has(tok) || CONNECTOR_SET.has(tok)) return "rule-token-chip--logic";
    if (isActionToken(tok) !== null) return "rule-token-chip--action";
    return "";
  }

  return (
    <div className="field">
      <div className="rule-heading-row">
        <div className="rule-heading-pill">
          <span
            className={`rule-dot ${side === "buy" ? "rule-dot--buy" : "rule-dot--sell"}`}
            aria-hidden="true"
          />
          <span>{heading}</span>
        </div>
        {tokens.length > 0 && (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ padding: "2px 8px", fontSize: "0.72rem" }}
            onClick={() => {
              cancelBlurTimer();
              commitTokens([]);
              setInsertIndex(null);
              setQuery("");
              setBlockedMsg(null);
            }}
          >
            <XIcon size={12} />
            <span>Clear</span>
          </button>
        )}
      </div>

      <div className="field-row-2" style={{ marginBottom: 6 }}>
        <div>
          <label htmlFor={metricSelectId}>Add Metric</label>
          <select
            id={metricSelectId}
            value={metricVal}
            onChange={(e) => {
              const chosen = e.target.value;
              const paramSpec = PARAM_INDICATOR_BY_ID.get(chosen);
              if (paramSpec) {
                openPendingParam(paramSpec, true);
                return;
              }
              if (chosen === CUSTOM_NUMBER_OPTION) {
                setPendingParam(null);
                setPendingNumberMode(true);
                setPendingNumberVal("50");
                setMetricVal(chosen);
                setBlockedMsg(null);
                requestAnimationFrame(() => {
                  paramInputRef.current?.focus();
                  paramInputRef.current?.select();
                });
                return;
              }
              setPendingParam(null);
              setPendingNumberMode(false);
              appendToken(chosen);
              setMetricVal("Select...");
            }}
          >
            <option value="Select...">Select...</option>
            {METRIC_TOKENS.slice(0, 13).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
            <optgroup label="Custom Period Indicators">
              {PARAM_INDICATORS.map((spec) => (
                <option key={spec.id} value={spec.id}>
                  {spec.label}
                </option>
              ))}
            </optgroup>
            <optgroup label="Position &amp; Numbers">
              {METRIC_TOKENS.slice(13).map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
              <option value={CUSTOM_NUMBER_OPTION}>Custom Number...</option>
            </optgroup>
          </select>
        </div>

        <div>
          <label htmlFor={logicSelectId}>Add Logic</label>
          <select
            id={logicSelectId}
            value={logicVal}
            onChange={(e) => {
              const chosen = e.target.value;
              appendToken(chosen);
              setLogicVal("Select...");
            }}
          >
            {LOGIC_LIST.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </div>
      </div>

      {pendingParam && (
        <div
          className="st-panel"
          style={{
            padding: "8px 10px",
            marginBottom: 8,
            borderRadius: 9,
            background: "var(--bg-surface-alt)",
          }}
        >
          <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
            <span className="badge mono" style={{ flexShrink: 0 }}>
              {pendingParam.tokenPrefix}
            </span>
            <input
              ref={paramInputRef}
              type="number"
              min={2}
              max={500}
              step={1}
              aria-label={`${pendingParam.tokenPrefix} Days`}
              value={pendingDays}
              onChange={(e) => setPendingDays(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleCommitPendingParam();
                } else if (e.key === "Escape") {
                  setPendingParam(null);
                  setMetricVal("Select...");
                }
              }}
              placeholder="Days (2-500)"
              style={{ flex: 1, minWidth: 70, padding: "5px 8px" }}
            />
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={handleCommitPendingParam}
            >
              Add
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-label="Cancel indicator input"
              onClick={() => {
                setPendingParam(null);
                setMetricVal("Select...");
              }}
            >
              <XIcon size={13} />
            </button>
          </div>
          <div className="st-caption" style={{ margin: "4px 0 0" }}>
            Enter lookback days (2–500), e.g. 9, 14, 20, 50, or 200.
          </div>
        </div>
      )}

      {pendingNumberMode && (
        <div
          className="st-panel"
          style={{
            padding: "8px 10px",
            marginBottom: 8,
            borderRadius: 9,
            background: "var(--bg-surface-alt)",
          }}
        >
          <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
            <span className="badge" style={{ flexShrink: 0 }}>
              Value
            </span>
            <input
              ref={paramInputRef}
              type="text"
              aria-label="Custom numeric value"
              value={pendingNumberVal}
              onChange={(e) => setPendingNumberVal(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleCommitPendingNumber();
                } else if (e.key === "Escape") {
                  setPendingNumberMode(false);
                  setMetricVal("Select...");
                }
              }}
              placeholder="e.g. 30, 50, 70"
              style={{ flex: 1, minWidth: 70, padding: "5px 8px" }}
            />
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={handleCommitPendingNumber}
            >
              Add
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-label="Cancel number input"
              onClick={() => {
                setPendingNumberMode(false);
                setMetricVal("Select...");
              }}
            >
              <XIcon size={13} />
            </button>
          </div>
        </div>
      )}

      <div className="rule-field-wrap">
        <div
          ref={tokensBoxRef}
          className="rule-tokens-box"
          style={{ minHeight: heightPx }}
          onClick={(e) => {
            moveCursorTo(getInsertIndexFromPoint(e.clientX, e.clientY));
          }}
        >
          {(() => {
            const tokenInputEl = (
              <input
                key="rule-token-input"
                ref={inputRef}
                id={inputId}
                className={`rule-token-input ${isMidInsert ? "rule-token-input--inline" : ""}`}
                style={
                  isMidInsert ? { width: `${Math.max(query.length + 1, 2)}ch` } : undefined
                }
                aria-label={`${heading} Rule Text`}
                value={query}
                autoComplete="off"
                spellCheck={false}
                placeholder={
                  isMidInsert
                    ? ""
                    : tokens.length === 0
                    ? placeholder
                    : "Type metric, logic, indicator, or number..."
                }
                onClick={(e) => e.stopPropagation()}
                onFocus={() => cancelBlurTimer()}
                onChange={(e) => handleQueryChange(e.target.value)}
                onPaste={(e) => {
                  e.preventDefault();
                  cancelBlurTimer();
                  const pasted = e.clipboardData.getData("text");
                  const parsed = tokenizeRuleString(pasted);
                  if (parsed.tokens.length > 0 && parsed.invalidParts.length === 0) {
                    insertTokens(parsed.tokens);
                  } else {
                    const detail =
                      parsed.invalidParts.length > 0
                        ? `Blocked unsupported text: ${parsed.invalidParts.slice(0, 3).join(", ")}.`
                        : "Paste blocked: only whitelisted rule tokens are allowed.";
                    setBlockedMsg(detail);
                  }
                }}
                onBlur={() => {
                  cancelBlurTimer();
                  blurTimerRef.current = window.setTimeout(() => {
                    blurTimerRef.current = null;
                    if (document.activeElement === inputRef.current) return;
                    const liveVal = (inputRef.current?.value ?? "").trim();
                    if (liveVal) {
                      const resolved =
                        WHITELIST_TOKENS.find((t) => t.toLowerCase() === liveVal.toLowerCase()) ||
                        resolveDynamicToken(liveVal);
                      if (resolved) {
                        appendToken(resolved);
                        return;
                      }
                    }
                    setQuery("");
                    setActiveIdx(0);
                  }, 120);
                }}
                onKeyDown={(e) => {
                  if (!query) {
                    if (e.key === "Backspace" && effectiveInsertIndex > 0) {
                      e.preventDefault();
                      removeTokenAt(effectiveInsertIndex - 1);
                      return;
                    }
                    if (e.key === "Delete" && effectiveInsertIndex < tokens.length) {
                      e.preventDefault();
                      removeTokenAt(effectiveInsertIndex);
                      return;
                    }
                    if (!acVisible && e.key === "ArrowLeft" && effectiveInsertIndex > 0) {
                      e.preventDefault();
                      moveCursorTo(effectiveInsertIndex - 1);
                      return;
                    }
                    if (!acVisible && e.key === "ArrowRight" && effectiveInsertIndex < tokens.length) {
                      e.preventDefault();
                      moveCursorTo(effectiveInsertIndex + 1);
                      return;
                    }
                    if (!acVisible && e.key === "Home" && tokens.length > 0) {
                      e.preventDefault();
                      moveCursorTo(0);
                      return;
                    }
                    if (!acVisible && e.key === "End") {
                      e.preventDefault();
                      moveCursorTo(null);
                      return;
                    }
                  }
                  if (!acVisible) return;
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    setActiveIdx((prev) => (prev + 1) % suggestions.length);
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    setActiveIdx((prev) => (prev - 1 + suggestions.length) % suggestions.length);
                  } else if (e.key === "Tab" || e.key === "Enter") {
                    e.preventDefault();
                    applySuggestion(suggestions[activeIdx]);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    setQuery("");
                    setBlockedMsg(null);
                  }
                }}
              />
            );

            const renderedItems: React.ReactNode[] = [];
            tokens.forEach((tok, idx) => {
              if (idx === effectiveInsertIndex) {
                renderedItems.push(tokenInputEl);
              }
              renderedItems.push(
                <span
                  key={`${tok}-${idx}`}
                  data-token-idx={idx}
                  className={`rule-token-chip ${getChipModifier(tok)}`}
                >
                  <span>{tok}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${tok}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      removeTokenAt(idx);
                    }}
                  >
                    ×
                  </button>
                </span>
              );
            });
            if (effectiveInsertIndex >= tokens.length) {
              renderedItems.push(tokenInputEl);
            }
            return renderedItems;
          })()}
        </div>

        {acVisible && (
          <div className="rule-ac-popup" role="listbox">
            {suggestions.map((item, idx) => (
              <button
                key={item.key}
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                className={`rule-ac-item ${idx === activeIdx ? "active" : ""}`}
                onMouseEnter={() => setActiveIdx(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  applySuggestion(item);
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {blockedMsg && (
        <div className="rule-status-line" style={{ color: "var(--warning)" }}>
          <ShieldIcon size={13} />
          <span>{blockedMsg}</span>
        </div>
      )}

      {!blockedMsg && tokens.length > 0 && syntaxWarning && (
        <div className="rule-status-line" style={{ color: "var(--warning)" }}>
          <AlertTriangleIcon size={13} />
          <span>{syntaxWarning}</span>
        </div>
      )}

      {!blockedMsg && tokens.length > 0 && !syntaxWarning && (
        <div className="rule-status-line" style={{ color: "var(--positive)" }}>
          <CheckCircleIcon size={13} />
          <span>Valid whitelisted rule</span>
        </div>
      )}
    </div>
  );
};
