import re
from dataclasses import dataclass, field
from typing import Optional

_MAX_RULE_LEN = 4000
_MAX_EXPANDED_BRANCHES = 64

_SAFE_RULE_CHARS_RE = re.compile(r"^[A-Za-z0-9\s()><=_%.+\-!]+$")
_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9&_.\-]{0,24}$")

_ARM_LIMIT_RE = re.compile(
    r"^arm\s+limit\s+order\s*\(\s*(\d+(?:\.\d+)?)\s*%?\s*zone\s*\)\s*tomorrow\b",
    re.IGNORECASE,
)
_LOCK_PROFIT_RE = re.compile(
    r"^lock\s+ticker\s+on\s+(\d+(?:\.\d+)?)\s*%?\s*profit\b",
    re.IGNORECASE,
)

_COMPARATOR_TOKEN_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^is\s+greater\s+than\s+or\s+equal\s+to\s*(?:\(\s*>=\s*\))?", re.IGNORECASE), ">="),
    (re.compile(r"^is\s+less\s+than\s+or\s+equal\s+to\s*(?:\(\s*<=\s*\))?", re.IGNORECASE), "<="),
    (re.compile(r"^is\s+greater\s+than\s*(?:\(\s*>\s*\))?", re.IGNORECASE), ">"),
    (re.compile(r"^is\s+less\s+than\s*(?:\(\s*<\s*\))?", re.IGNORECASE), "<"),
    (re.compile(r"^greater\s+than\s+or\s+equal\s+to\b", re.IGNORECASE), ">="),
    (re.compile(r"^less\s+than\s+or\s+equal\s+to\b", re.IGNORECASE), "<="),
    (re.compile(r"^greater\s+than\b", re.IGNORECASE), ">"),
    (re.compile(r"^less\s+than\b", re.IGNORECASE), "<"),
    (re.compile(r"^crosses\s+above\b", re.IGNORECASE), "crosses_above"),
    (re.compile(r"^crosses\s+below\b", re.IGNORECASE), "crosses_below"),
    (re.compile(r"^is\s+not\s+equal\s+to\s*(?:\(\s*!=\s*\))?", re.IGNORECASE), "!="),
    (re.compile(r"^not\s+equals?\s*(?:\(\s*!=\s*\))?", re.IGNORECASE), "!="),
    (re.compile(r"^is\s+equal\s+to\s*(?:\(\s*={1,2}\s*\))?", re.IGNORECASE), "=="),
    (re.compile(r"^equals?\s*(?:\(\s*={1,2}\s*\))?", re.IGNORECASE), "=="),
    (re.compile(r"^>="), ">="),
    (re.compile(r"^<="), "<="),
    (re.compile(r"^!="), "!="),
    (re.compile(r"^=="), "=="),
    (re.compile(r"^>"), ">"),
    (re.compile(r"^<"), "<"),
    (re.compile(r"^="), "=="),
]

_INDICATOR_TOKEN_RE = re.compile(
    r"^(volume[\s_]+sma|bb_upper|bb_lower|sma|ema|rsi|atr|high|low)\s*(?:\(\s*(\d+)\s*\)|_(\d+))",
    re.IGNORECASE,
)

# Longest-first field aliases so multi-word names match before single words
_FIELD_PATTERNS: list[tuple[re.Pattern, tuple[str, Optional[str]]]] = [
    (re.compile(r"^listing[\s_]+month[\s_]+high\b", re.IGNORECASE), ("column", "Listing_Month_High")),
    (re.compile(r"^days[\s_]+in[\s_]+trade\b", re.IGNORECASE), ("days_in_trade", None)),
    (re.compile(r"^prev(?:ious)?[\s_]+close\b", re.IGNORECASE), ("column", "Prev_Close")),
    (re.compile(r"^prev(?:ious)?[\s_]+high\b", re.IGNORECASE), ("column", "Prev_High")),
    (re.compile(r"^prev(?:ious)?[\s_]+low\b", re.IGNORECASE), ("column", "Prev_Low")),
    (re.compile(r"^prev(?:ious)?[\s_]+volume\b", re.IGNORECASE), ("column", "Prev_Volume")),
    (re.compile(r"^macd[\s_]+line\b", re.IGNORECASE), ("column", "MACD_Line")),
    (re.compile(r"^macd[\s_]+signal\b", re.IGNORECASE), ("column", "MACD_Signal")),
    (re.compile(r"^macd[\s_]+hist\b", re.IGNORECASE), ("column", "MACD_Hist")),
    (re.compile(r"^profit\s*(?:%|pct)\b|^profit\b", re.IGNORECASE), ("profit_pct", None)),
    (re.compile(r"^loss\s*(?:%|pct)\b|^loss\b", re.IGNORECASE), ("loss_pct", None)),
    (re.compile(r"^open\b", re.IGNORECASE), ("column", "Open")),
    (re.compile(r"^high\b", re.IGNORECASE), ("column", "High")),
    (re.compile(r"^low\b", re.IGNORECASE), ("column", "Low")),
    (re.compile(r"^close\b", re.IGNORECASE), ("column", "Close")),
    (re.compile(r"^price\b", re.IGNORECASE), ("column", "Close")),
    (re.compile(r"^volume\b", re.IGNORECASE), ("column", "Volume")),
]

_NUMBER_TOKEN_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?%?(?=\s|\)|$)")
_WORD_BOUNDARY_CHAR_RE = re.compile(r"[A-Za-z0-9_]")


@dataclass
class Operand:
    kind: str  # "column", "number", "profit_pct", "loss_pct", "days_in_trade"
    col_name: Optional[str] = None
    value: Optional[float] = None
    indicator: Optional[tuple[str, int]] = None
    raw: str = ""


@dataclass
class Comparison:
    left: Operand
    op: str
    right: Operand
    raw: str


@dataclass
class RuleBranch:
    comparisons: list[Comparison] = field(default_factory=list)
    limit_zone_pct: Optional[float] = None
    lock_profit_pct: Optional[float] = None
    raw: str = ""


@dataclass
class _Token:
    kind: str  # OR, AND, LPAREN, RPAREN, ARM_LIMIT, LOCK_PROFIT, COMPARATOR, OPERAND
    raw: str
    op: Optional[str] = None
    pct: Optional[float] = None
    operand: Optional[Operand] = None


def validate_ticker_symbol(ticker: str) -> str:
    """Strictly validate ticker symbol to prevent path traversal or injection payloads."""
    clean = (ticker or "").strip().upper()
    if not clean or ".." in clean or not _TICKER_RE.match(clean):
        raise ValueError(
            f"Invalid ticker symbol '{ticker}'. Only alphanumeric characters and &, _, ., - are allowed."
        )
    return clean


def validate_ticker_scope(scope: str) -> str:
    """Validate a saved strategy scope ('PORTFOLIO' or comma-separated ticker symbols)."""
    raw = (scope or "PORTFOLIO").strip().upper()
    if not raw or raw == "PORTFOLIO":
        return "PORTFOLIO"
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return "PORTFOLIO"
    return ",".join(validate_ticker_symbol(p) for p in parts)


def _has_word_boundary(text: str, end_idx: int) -> bool:
    if end_idx >= len(text):
        return True
    return not bool(_WORD_BOUNDARY_CHAR_RE.match(text[end_idx]))


def _tokenize_rule(expr: str) -> list[_Token]:
    tokens: list[_Token] = []
    i = 0
    n = len(expr)

    while i < n:
        if expr[i].isspace():
            i += 1
            continue

        rest = expr[i:]

        if rest[0] == "(":
            tokens.append(_Token(kind="LPAREN", raw="("))
            i += 1
            continue
        if rest[0] == ")":
            tokens.append(_Token(kind="RPAREN", raw=")"))
            i += 1
            continue

        # Connectors: OR / AND (strict word boundaries)
        if rest[:2].upper() == "OR" and _has_word_boundary(rest, 2):
            tokens.append(_Token(kind="OR", raw=rest[:2]))
            i += 2
            continue
        if rest[:3].upper() == "AND" and _has_word_boundary(rest, 3):
            tokens.append(_Token(kind="AND", raw=rest[:3]))
            i += 3
            continue

        # Action clauses
        arm_match = _ARM_LIMIT_RE.match(rest)
        if arm_match and _has_word_boundary(rest, arm_match.end()):
            tokens.append(
                _Token(
                    kind="ARM_LIMIT",
                    raw=arm_match.group(0),
                    pct=float(arm_match.group(1)),
                )
            )
            i += arm_match.end()
            continue

        lock_match = _LOCK_PROFIT_RE.match(rest)
        if lock_match and _has_word_boundary(rest, lock_match.end()):
            tokens.append(
                _Token(
                    kind="LOCK_PROFIT",
                    raw=lock_match.group(0),
                    pct=float(lock_match.group(1)),
                )
            )
            i += lock_match.end()
            continue

        # Comparators
        comp_matched = False
        for pattern, op in _COMPARATOR_TOKEN_PATTERNS:
            m = pattern.match(rest)
            if m:
                # Word-only comparators (not ending with ')') must respect word boundaries
                raw_tok = m.group(0)
                if _WORD_BOUNDARY_CHAR_RE.match(raw_tok[-1]) and not _has_word_boundary(rest, m.end()):
                    continue
                tokens.append(_Token(kind="COMPARATOR", raw=raw_tok, op=op))
                i += m.end()
                comp_matched = True
                break
        if comp_matched:
            continue

        # Parameterized indicators: SMA(20), Volume SMA(20), Low(30), RSI_14, etc.
        ind_match = _INDICATOR_TOKEN_RE.match(rest)
        if ind_match and _has_word_boundary(rest, ind_match.end()):
            raw_ind = ind_match.group(0)
            ind_type = re.sub(r"[\s_]+", "_", ind_match.group(1).strip()).upper()
            window = int(ind_match.group(2) or ind_match.group(3))
            if window < 2 or window > 500:
                raise ValueError(f"Indicator window out of range (2-500): {raw_ind}")
            tokens.append(
                _Token(
                    kind="OPERAND",
                    raw=raw_ind,
                    operand=Operand(
                        kind="column",
                        col_name=f"{ind_type}_{window}",
                        indicator=(ind_type, window),
                        raw=raw_ind,
                    ),
                )
            )
            i += ind_match.end()
            continue

        # Field operands
        field_matched = False
        for pattern, (kind, col_name) in _FIELD_PATTERNS:
            m = pattern.match(rest)
            if m:
                raw_field = m.group(0)
                if raw_field[-1] != "%" and not _has_word_boundary(rest, m.end()):
                    continue
                tokens.append(
                    _Token(
                        kind="OPERAND",
                        raw=raw_field,
                        operand=Operand(kind=kind, col_name=col_name, raw=raw_field),
                    )
                )
                i += m.end()
                field_matched = True
                break
        if field_matched:
            continue

        # Numeric literal
        num_match = _NUMBER_TOKEN_RE.match(rest)
        if num_match:
            raw_num = num_match.group(0)
            tokens.append(
                _Token(
                    kind="OPERAND",
                    raw=raw_num,
                    operand=Operand(
                        kind="number",
                        value=float(raw_num.rstrip("%")),
                        raw=raw_num,
                    ),
                )
            )
            i += num_match.end()
            continue

        bad_snippet = rest.split()[0]
        raise ValueError(
            f"Unknown metric or keyword '{bad_snippet}'. Supported: Open, High, Low, Close, Price, Volume, "
            "Prev Close/High/Low/Volume, Listing Month High, SMA(N), EMA(N), RSI(N), ATR(N), "
            "BB_Upper(N), BB_Lower(N), High(N), Low(N), Volume SMA(N), MACD_Line, MACD_Signal, MACD_Hist, "
            "Profit %, Loss %, Days in Trade, comparators, AND/OR, parentheses, or numbers."
        )

    return tokens


class _RuleParser:
    def __init__(self, tokens: list[_Token], side: str):
        self.tokens = tokens
        self.side = side
        self.pos = 0

    def _peek(self) -> Optional[_Token]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _consume(self) -> _Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> list[RuleBranch]:
        branches = self._parse_or()
        if self._peek() is not None:
            raise ValueError(f"Unexpected token '{self._peek().raw}' in {self.side.upper()} strategy.")
        return branches

    def _parse_or(self) -> list[RuleBranch]:
        branches = self._parse_and()
        while self._peek() and self._peek().kind == "OR":
            self._consume()
            if self._peek() is None or self._peek().kind in {"OR", "RPAREN"}:
                raise ValueError(f"{self.side.upper()} strategy has an empty clause around 'OR'.")
            branches.extend(self._parse_and())
            if len(branches) > _MAX_EXPANDED_BRANCHES:
                raise ValueError(f"{self.side.upper()} strategy exceeds maximum complexity ({_MAX_EXPANDED_BRANCHES} branches).")
        return branches

    def _parse_and(self) -> list[RuleBranch]:
        left_branches = self._parse_factor()
        while self._peek() and self._peek().kind == "AND":
            self._consume()
            if self._peek() is None or self._peek().kind in {"AND", "OR", "RPAREN"}:
                raise ValueError(f"{self.side.upper()} strategy has an empty condition around 'AND'.")
            right_branches = self._parse_factor()
            merged: list[RuleBranch] = []
            for lb in left_branches:
                for rb in right_branches:
                    merged.append(
                        RuleBranch(
                            comparisons=[*lb.comparisons, *rb.comparisons],
                            limit_zone_pct=rb.limit_zone_pct if rb.limit_zone_pct is not None else lb.limit_zone_pct,
                            lock_profit_pct=rb.lock_profit_pct if rb.lock_profit_pct is not None else lb.lock_profit_pct,
                            raw=f"{lb.raw} AND {rb.raw}",
                        )
                    )
                    if len(merged) > _MAX_EXPANDED_BRANCHES:
                        raise ValueError(
                            f"{self.side.upper()} strategy exceeds maximum complexity ({_MAX_EXPANDED_BRANCHES} branches)."
                        )
            left_branches = merged
        return left_branches

    def _parse_factor(self) -> list[RuleBranch]:
        tok = self._peek()
        if tok is None:
            raise ValueError(f"{self.side.upper()} strategy ended unexpectedly.")

        if tok.kind == "LPAREN":
            self._consume()
            if self._peek() and self._peek().kind == "RPAREN":
                raise ValueError(f"{self.side.upper()} strategy contains empty parentheses '()'.")
            inner = self._parse_or()
            closing = self._peek()
            if closing is None or closing.kind != "RPAREN":
                raise ValueError(f"{self.side.upper()} strategy is missing a closing ')'.")
            self._consume()
            return inner

        if tok.kind == "ARM_LIMIT":
            self._consume()
            if self.side != "buy":
                raise ValueError("'Arm Limit Order' can only be used in the BUY strategy.")
            return [RuleBranch(limit_zone_pct=tok.pct, raw=tok.raw)]

        if tok.kind == "LOCK_PROFIT":
            self._consume()
            if self.side != "sell":
                raise ValueError("'Lock Ticker on X% Profit' can only be used in the SELL strategy.")
            return [RuleBranch(lock_profit_pct=tok.pct, raw=tok.raw)]

        if tok.kind == "OPERAND":
            left_tok = self._consume()
            comp_tok = self._peek()
            if comp_tok is None or comp_tok.kind != "COMPARATOR":
                raise ValueError(
                    f"Could not parse condition near '{left_tok.raw}'. Expected a comparator like "
                    "'Is Greater Than (>)', 'Is Less Than (<)', 'Crosses Above', or 'Crosses Below'."
                )
            self._consume()
            right_tok = self._peek()
            if right_tok is None or right_tok.kind != "OPERAND":
                raise ValueError(f"Missing metric or value after '{comp_tok.raw}'.")
            self._consume()
            raw_clause = f"{left_tok.raw} {comp_tok.raw} {right_tok.raw}"
            return [
                RuleBranch(
                    comparisons=[
                        Comparison(
                            left=left_tok.operand,
                            op=comp_tok.op,
                            right=right_tok.operand,
                            raw=raw_clause,
                        )
                    ],
                    raw=raw_clause,
                )
            ]

        raise ValueError(
            f"Could not parse condition starting at '{tok.raw}'. Expected a metric, value, or '('."
        )


def parse_rule_expression(expr: str, side: str) -> list[RuleBranch]:
    """Parses plain-English rules into OR-branches of AND-clauses (AND binds tighter than OR, supports parentheses). Zero eval()."""
    if not expr or not expr.strip():
        raise ValueError(f"{side.upper()} strategy cannot be empty.")

    if len(expr) > _MAX_RULE_LEN:
        raise ValueError(f"{side.upper()} strategy exceeds maximum length of {_MAX_RULE_LEN} characters.")
    if not _SAFE_RULE_CHARS_RE.match(expr) or re.search(r"!(?!=)", expr):
        raise ValueError(
            f"{side.upper()} strategy contains unsupported characters. "
            "Only letters, numbers, spaces, and ( ) > < = != _ % . + - are allowed."
        )

    tokens = _tokenize_rule(expr.strip())
    if not tokens:
        raise ValueError(f"{side.upper()} strategy has no valid conditions.")

    branches = _RuleParser(tokens, side).parse()
    for branch in branches:
        if side == "buy" and not branch.comparisons:
            raise ValueError(
                f"BUY branch '{branch.raw}' needs at least one condition (e.g., Close Is Greater Than (>) Listing Month High)."
            )
        if side == "sell" and not branch.comparisons and branch.lock_profit_pct is None:
            raise ValueError(f"SELL branch '{branch.raw}' has no valid condition.")

    return branches


def validate_custom_rules(
    buy_rule: Optional[str],
    sell_rule: Optional[str],
) -> tuple[list[RuleBranch], list[RuleBranch]]:
    return parse_rule_expression(buy_rule or "", "buy"), parse_rule_expression(sell_rule or "", "sell")


def rules_use_listing_month(buy_rule: Optional[str], sell_rule: Optional[str]) -> bool:
    combined = f"{buy_rule or ''} {sell_rule or ''}".lower()
    return "listing month high" in combined or "listing_month_high" in combined
