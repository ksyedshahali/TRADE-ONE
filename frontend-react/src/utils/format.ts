const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

const ISO_DATE_RE =
  /^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?)?(?:Z|[+-]\d{2}:?\d{2})?$/;

/**
 * Formats ISO dates (YYYY-MM-DD or YYYY-MM-DD HH:MM) as Mon/DD/YYYY (e.g. Oct/10/2026).
 * Preserves non-date values such as "OPEN TRADE" and returns "-" for empty inputs.
 */
export function formatStockDate(raw?: string | number | null): string {
  if (raw === null || raw === undefined) return "-";
  const trimmed = String(raw).trim();
  if (!trimmed || trimmed === "-") return "-";

  const match = trimmed.match(ISO_DATE_RE);
  if (!match) return trimmed;

  const year = match[1];
  const monthIdx = Number(match[2]) - 1;
  const day = match[3];
  const timePart = match[4];

  const month = MONTH_NAMES[monthIdx];
  if (!month) return trimmed;

  const formattedDate = `${month}/${day}/${year}`;
  return timePart ? `${formattedDate} ${timePart}` : formattedDate;
}

function escapeCsvCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "";
  const str = String(value);
  return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
}

/**
 * Triggers a client-side CSV download with a UTF-8 BOM for clean Excel rendering.
 */
export function downloadCsv(
  filename: string,
  headers: string[],
  rows: Array<Array<string | number | null | undefined>>
): void {
  const lines = [
    headers.map(escapeCsvCell).join(","),
    ...rows.map((row) => row.map(escapeCsvCell).join(",")),
  ];
  const blob = new Blob(["\uFEFF" + lines.join("\r\n")], {
    type: "text/csv;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
