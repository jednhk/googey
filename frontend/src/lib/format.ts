import type { ItemStatus } from './types';

export const STAGE_ORDER: ItemStatus[] = [
  'researching',
  'listed',
  'negotiating',
  'reserved',
  'sold',
];

export const STAGE_LABELS: Record<ItemStatus, string> = {
  researching: 'Researching',
  listed: 'Listed',
  negotiating: 'Negotiating',
  reserved: 'Reserved',
  sold: 'Sold',
  cancelled: 'Cancelled',
};

export function stageIndex(status: ItemStatus): number {
  const idx = STAGE_ORDER.indexOf(status);
  return idx === -1 ? 0 : idx;
}

export function formatMoney(amount: number | null | undefined, currency = 'SGD'): string {
  if (amount == null || Number.isNaN(amount)) return '—';
  const symbol = currency === 'SGD' || currency === 'USD' ? '$' : `${currency} `;
  return `${symbol}${Math.round(amount).toLocaleString()}`;
}

export function formatTimeAgo(iso: string): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 10) return 'just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  return new Date(ts).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export function formatPickupTime(iso: string): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString('en-SG', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  });
}

export function formatClockTime(iso: string): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleTimeString('en-SG', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  });
}
