import React, { useState } from "react";
import { ApiError, api } from "../api";
import { AlertCircleIcon, SaveIcon, XIcon } from "./Icons";
import { validateRuleSyntax } from "./RuleBuilderField";

const SCOPE_PART_RE = /^[A-Z0-9][A-Z0-9&_.-]{0,24}$/;

interface SaveStrategyModalProps {
  buyRule: string;
  sellRule: string;
  defaultTickers: string[];
  onClose: () => void;
  onSaved: (message: string) => void;
}

export const SaveStrategyModal: React.FC<SaveStrategyModalProps> = ({
  buyRule,
  sellRule,
  defaultTickers,
  onClose,
  onSaved,
}) => {
  const joinedDefault = defaultTickers.join(",");
  const initialScope =
    joinedDefault.length > 0 && joinedDefault.length <= 50 ? joinedDefault : "PORTFOLIO";

  const [strategyName, setStrategyName] = useState("");
  const [tickerScope, setTickerScope] = useState(initialScope);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    const cleanName = strategyName.trim();
    if (!cleanName) {
      setError("Please enter a strategy name.");
      return;
    }
    const cleanScope = tickerScope.trim().toUpperCase() || "PORTFOLIO";
    if (cleanScope.length > 50) {
      setError("Ticker scope must be 50 characters or fewer (or use PORTFOLIO).");
      return;
    }
    const scopeParts = cleanScope.split(",").map((s) => s.trim()).filter(Boolean);
    if (
      scopeParts.length === 0 ||
      scopeParts.some((part) => part.includes("..") || !SCOPE_PART_RE.test(part))
    ) {
      setError("Ticker scope contains invalid characters.");
      return;
    }
    const buyErr = buyRule.trim() ? validateRuleSyntax(buyRule, "buy", false) : null;
    if (buyErr) {
      setError(`BUY rule invalid: ${buyErr}`);
      return;
    }
    const sellErr = sellRule.trim() ? validateRuleSyntax(sellRule, "sell", false) : null;
    if (sellErr) {
      setError(`SELL rule invalid: ${sellErr}`);
      return;
    }

    setError(null);
    setSaving(true);
    try {
      const resp = await api.saveStrategy({
        strategy_name: cleanName,
        ticker: cleanScope,
        buy_rule: buyRule,
        sell_rule: sellRule,
      });
      onSaved(resp.message || `Saved strategy '${cleanName}'!`);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save strategy.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="save-strat-title">
      <div className="modal-card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
          <h3 id="save-strat-title" className="row" style={{ margin: 0, gap: 8 }}>
            <SaveIcon size={17} />
            <span>Save Strategy</span>
          </h3>
          <button type="button" className="btn btn-ghost btn-sm" aria-label="Close modal" onClick={onClose}>
            <XIcon size={16} />
          </button>
        </div>

        <div className="st-caption" style={{ marginBottom: 12 }}>
          Save these rules to your personal profile for quick access in Automate Trade Setup.
        </div>

        {error && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{error}</div>
          </div>
        )}

        <form onSubmit={handleSave}>
          <div className="field">
            <label htmlFor="modal-strat-name">Strategy Name</label>
            <input
              id="modal-strat-name"
              value={strategyName}
              onChange={(e) => setStrategyName(e.target.value)}
              placeholder="e.g. Listing Month 50% Target"
              autoFocus
            />
          </div>

          <div className="field">
            <label htmlFor="modal-strat-scope">Ticker / Watchlist Scope (max 50 chars)</label>
            <input
              id="modal-strat-scope"
              value={tickerScope}
              maxLength={50}
              onChange={(e) => setTickerScope(e.target.value)}
              placeholder="PORTFOLIO or TCS,RELIANCE"
            />
          </div>

          <div className="st-label">BUY Rule</div>
          <div className="code-preview">{buyRule.trim() || "(empty)"}</div>

          <div className="st-label">SELL Rule</div>
          <div className="code-preview">{sellRule.trim() || "(empty)"}</div>

          <div className="field-row-2" style={{ marginTop: 14 }}>
            <button type="submit" className="btn btn-primary btn-full" disabled={saving}>
              {saving ? "Saving..." : "Save"}
            </button>
            <button type="button" className="btn btn-full" onClick={onClose} disabled={saving}>
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
