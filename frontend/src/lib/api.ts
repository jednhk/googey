import type {
  BuyerMessage,
  BuyerThread,
  CalendarSlotsResponse,
  DashboardState,
  EscalationRecord,
  ItemRecord,
} from './types';

async function checkJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

/**
 * Resize and JPEG-compress phone camera photos on-device before uploading.
 * Keeps uploads fast (<250KB) over mobile data and handles large iOS photos cleanly.
 */
export async function compressImageFile(
  file: File,
  maxDim = 1600,
  quality = 0.82
): Promise<File> {
  if (!file.type.startsWith('image/')) return file;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxDim / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));

    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) return file;
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();

    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', quality)
    );
    if (!blob) return file;
    const baseName = file.name.replace(/\.[^.]+$/, '') || 'photo';
    return new File([blob], `${baseName}.jpg`, { type: 'image/jpeg' });
  } catch {
    return file;
  }
}

export async function fetchState(): Promise<DashboardState> {
  const res = await fetch('/api/state', { cache: 'no-store' });
  return checkJson<DashboardState>(res);
}

export async function sellItem(
  files: File[],
  note: string
): Promise<{ item: ItemRecord; run_id: string }> {
  const compressed = await Promise.all(files.map((f) => compressImageFile(f)));
  const form = new FormData();
  for (const f of compressed) {
    form.append('files', f, f.name);
  }
  form.append('note', note.trim() || 'Help me sell this');

  const res = await fetch('/api/items/sell', {
    method: 'POST',
    body: form,
  });
  return checkJson<{ item: ItemRecord; run_id: string }>(res);
}

export async function resolveEscalation(
  escalationId: string,
  decision: string,
  note?: string
): Promise<{ escalation: EscalationRecord; run_id: string }> {
  const res = await fetch(`/api/escalations/${encodeURIComponent(escalationId)}/resolve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, note: note || null }),
  });
  return checkJson<{ escalation: EscalationRecord; run_id: string }>(res);
}

export async function sendBuyerMessage(
  itemId: string,
  payload: {
    buyer_name: string;
    buyer_handle?: string | null;
    text: string;
    offer_price?: number | null;
    thread_id?: string | null;
  }
): Promise<{ thread: BuyerThread; message: BuyerMessage; run_id: string }> {
  const res = await fetch(`/api/marketplace/listings/${encodeURIComponent(itemId)}/message`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return checkJson<{ thread: BuyerThread; message: BuyerMessage; run_id: string }>(res);
}

export async function fetchCalendarSlots(days = 5): Promise<CalendarSlotsResponse> {
  const res = await fetch(`/api/calendar/slots?days=${days}`, { cache: 'no-store' });
  return checkJson<CalendarSlotsResponse>(res);
}

export async function resetDemo(): Promise<{ ok: boolean }> {
  const res = await fetch('/api/demo/reset', { method: 'POST' });
  return checkJson<{ ok: boolean }>(res);
}

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}${path}`;
}
