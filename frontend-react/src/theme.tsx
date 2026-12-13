import React, { createContext, useContext, useEffect, useState } from "react";
import { MoonIcon, SunIcon } from "./components/Icons";

export type ThemeMode = "dark" | "light";

export const THEME_STORAGE_KEY = "tradeone_theme";

function resolveInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") {
      return saved;
    }
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
      return "light";
    }
  } catch {
    // Ignore storage access errors in restricted contexts.
  }
  return "dark";
}

interface ThemeContextValue {
  theme: ThemeMode;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export const ThemeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [theme, setThemeState] = useState<ThemeMode>(resolveInitialTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage write errors.
    }
  }, [theme]);

  const setTheme = (next: ThemeMode) => setThemeState(next);
  const toggleTheme = () => setThemeState((prev) => (prev === "dark" ? "light" : "dark"));

  return (
    <ThemeContext.Provider value={{ theme, setTheme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
};

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return ctx;
}

export interface ChartThemeColors {
  grid: string;
  axis: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  priceStroke: string;
  priceGradientTop: string;
  priceGradientBottom: string;
  equityStroke: string;
  equityGradientTop: string;
  equityGradientBottom: string;
  revenueBar: string;
  patBar: string;
}

export function getChartTheme(theme: ThemeMode): ChartThemeColors {
  if (theme === "light") {
    return {
      grid: "rgba(49, 51, 63, 0.1)",
      axis: "#555867",
      tooltipBg: "rgba(255, 255, 255, 0.96)",
      tooltipBorder: "rgba(49, 51, 63, 0.2)",
      tooltipText: "#31333f",
      priceStroke: "#0284c7",
      priceGradientTop: "rgba(2, 132, 199, 0.24)",
      priceGradientBottom: "rgba(2, 132, 199, 0.02)",
      equityStroke: "#09ab3b",
      equityGradientTop: "rgba(9, 171, 59, 0.24)",
      equityGradientBottom: "rgba(9, 171, 59, 0.02)",
      revenueBar: "#1f77b4",
      patBar: "#2ca02c",
    };
  }
  return {
    grid: "rgba(250, 250, 250, 0.1)",
    axis: "#a3a8b8",
    tooltipBg: "#161922",
    tooltipBorder: "rgba(250, 250, 250, 0.2)",
    tooltipText: "#fafafa",
    priceStroke: "#38bdf8",
    priceGradientTop: "rgba(56, 189, 248, 0.26)",
    priceGradientBottom: "rgba(56, 189, 248, 0.02)",
    equityStroke: "#21c354",
    equityGradientTop: "rgba(33, 195, 84, 0.26)",
    equityGradientBottom: "rgba(33, 195, 84, 0.02)",
    revenueBar: "#1f77b4",
    patBar: "#2ca02c",
  };
}

export const ThemeToggle: React.FC<{ compact?: boolean }> = ({ compact = false }) => {
  const { theme, setTheme } = useTheme();

  return (
    <div
      className={`theme-toggle ${compact ? "theme-toggle--compact" : ""}`}
      role="group"
      aria-label="Color theme"
    >
      <button
        type="button"
        className={`theme-toggle-btn ${theme === "light" ? "active" : ""}`}
        aria-pressed={theme === "light"}
        onClick={() => setTheme("light")}
        title="Switch to Light Mode"
      >
        <SunIcon size={14} />
        {!compact && <span>Light</span>}
      </button>
      <button
        type="button"
        className={`theme-toggle-btn ${theme === "dark" ? "active" : ""}`}
        aria-pressed={theme === "dark"}
        onClick={() => setTheme("dark")}
        title="Switch to Dark Mode"
      >
        <MoonIcon size={14} />
        {!compact && <span>Dark</span>}
      </button>
    </div>
  );
};
