const dateFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" });
const dateTimeFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

export function formatDate(value: string | null): string {
  if (!value) {
    return "Not stated";
  }
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

export function formatDateTime(value: string | null): string {
  if (!value) {
    return "Not yet";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : dateTimeFormat.format(date);
}

export function formatMoney(amount: string | null, currency: string | null): string {
  if (amount === null) {
    return "Not stated";
  }
  const grouped = amount.replace(/^(-?)(\d+)/, (_, sign: string, whole: string) => {
    return sign + whole.replace(/\B(?=(\d{3})+$)/g, ",");
  });
  return currency ? `${grouped} ${currency}` : grouped;
}

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export function humanize(code: string): string {
  return code.replace(/_/g, " ").replace(/^\w/, (letter) => letter.toUpperCase());
}
