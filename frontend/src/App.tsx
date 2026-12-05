import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Calendar,
  Camera,
  Mic,
  RotateCcw,
  Store,
  X,
} from 'lucide-react';
import { CarousellSimulator } from './components/CarousellSimulator';
import { PickupSchedule } from './components/PickupSchedule';
import { SaleCard } from './components/SaleCard';
import { SaleInspector } from './components/SaleInspector';
import { SellSheet } from './components/SellSheet';
import { VoiceLiveDrawer } from './components/VoiceLiveDrawer';
import { buildWsUrl, fetchState, resetDemo, resolveEscalation } from './lib/api';
import { formatMoney } from './lib/format';
import type {
  ActiveRun,
  ActivityEvent,
  BuyerThread,
  DashboardState,
  EscalationRecord,
  ItemRecord,
  PickupRecord,
  ToastNotice,
} from './lib/types';

type MobileTab = 'sales' | 'simulator' | 'pickups';
type RightPaneTab = 'simulator' | 'pickups';

function upsertById<T extends { id: string }>(list: T[], next: T, prepend = true): T[] {
  const idx = list.findIndex((x) => x.id === next.id);
  if (idx === -1) return prepend ? [next, ...list] : [...list, next];
  const copy = [...list];
  copy[idx] = next;
  return copy;
}

export function App() {
  const [state, setState] = useState<DashboardState | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [sellOpen, setSellOpen] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [mobileTab, setMobileTab] = useState<MobileTab>('sales');
  const [rightTab, setRightTab] = useState<RightPaneTab>('simulator');
  const [toasts, setToasts] = useState<ToastNotice[]>([]);
  const [resetting, setResetting] = useState(false);

  // Maps run_id -> scope_key (item_id) so events without scope_key still route cleanly
  const runScopeRef = useRef<Map<string, string>>(new Map());
  const prevItemStatusRef = useRef<Map<string, string>>(new Map());

  const pushToast = useCallback((notice: Omit<ToastNotice, 'id'>) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [{ ...notice, id }, ...prev].slice(0, 3));
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 5500);
  }, []);

  const hydrate = useCallback(async () => {
    try {
      const data = await fetchState();
      data.active_runs.forEach((r) => {
        if (r.scope_key) runScopeRef.current.set(r.run_id, r.scope_key);
      });
      data.items.forEach((i) => {
        prevItemStatusRef.current.set(i.id, i.status);
      });
      setState(data);
    } catch {
      // retry on next WS reconnect
    }
  }, []);

  useEffect(() => {
    hydrate();
  }, [hydrate]);

  // Live EventBus WebSocket with auto-reconnect
  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    const connect = () => {
      if (closed) return;
      ws = new WebSocket(buildWsUrl('/ws/events'));

      ws.onopen = () => {
        attempt = 0;
        setWsConnected(true);
        hydrate();
      };

      ws.onmessage = (ev) => {
        let event: ActivityEvent;
        try {
          event = JSON.parse(ev.data) as ActivityEvent;
        } catch {
          return;
        }

        const payload = (event.payload || {}) as Record<string, unknown>;

        if (event.type === 'state.reset') {
          runScopeRef.current.clear();
          prevItemStatusRef.current.clear();
          setSelectedItemId(null);
          setState((prev) =>
            prev
              ? {
                  ...prev,
                  items: [],
                  threads: [],
                  escalations: [],
                  pickups: [],
                  chat_history: [],
                  activity: [],
                  active_runs: [],
                }
              : prev
          );
          pushToast({ title: 'Demo reset', detail: 'Ready for a fresh run.', tone: 'neutral' });
          return;
        }

        if (event.type === 'run.started') {
          const runId = String(payload.run_id || event.run_id || '');
          const scopeKey = payload.scope_key ? String(payload.scope_key) : undefined;
          if (runId && scopeKey) runScopeRef.current.set(runId, scopeKey);
          const run: ActiveRun = {
            run_id: runId,
            kind: String(payload.kind || 'agent'),
            summary: String(payload.summary || event.title || 'Running'),
            scope_key: scopeKey,
            started_at: String(payload.started_at || event.created_at),
          };
          setState((prev) =>
            prev
              ? {
                  ...prev,
                  active_runs: [
                    run,
                    ...prev.active_runs.filter((r) => r.run_id !== run.run_id),
                  ],
                  activity: [event, ...prev.activity].slice(0, 120),
                }
              : prev
          );
          return;
        }

        if (event.type === 'run.completed' || event.type === 'run.failed') {
          const runId = String(payload.run_id || event.run_id || '');
          setState((prev) =>
            prev
              ? {
                  ...prev,
                  active_runs: prev.active_runs.filter((r) => r.run_id !== runId),
                  activity: [event, ...prev.activity].slice(0, 120),
                }
              : prev
          );
          if (event.type === 'run.failed') {
            pushToast({
              title: 'Agent run failed',
              detail: String(payload.error || event.detail || ''),
              tone: 'warning',
            });
          }
          hydrate();
          return;
        }

        setState((prev) => {
          if (!prev) return prev;
          let items = prev.items;
          let threads = prev.threads;
          let escalations = prev.escalations;
          let pickups = prev.pickups;

          if (event.type === 'item.created' && payload.item) {
            const item = payload.item as ItemRecord;
            prevItemStatusRef.current.set(item.id, item.status);
            items = upsertById(items, item, true);
          } else if (event.type === 'item.updated' && payload.item) {
            const item = payload.item as ItemRecord;
            const prevStatus = prevItemStatusRef.current.get(item.id);
            prevItemStatusRef.current.set(item.id, item.status);
            items = upsertById(items, item, true);
            if (prevStatus === 'researching' && item.status === 'listed') {
              pushToast({
                title: `Listed ${item.title}`,
                detail: `${formatMoney(item.list_price, item.currency)} · ${item.comps.length} comps researched`,
                tone: 'success',
                itemId: item.id,
              });
            }
          } else if (event.type === 'thread.updated' && payload.thread) {
            const thread = payload.thread as BuyerThread;
            threads = upsertById(threads, thread, true);
          } else if (event.type === 'escalation.created' && payload.escalation) {
            const esc = payload.escalation as EscalationRecord;
            escalations = upsertById(escalations, esc, true);
            pushToast({
              title: esc.title,
              detail: esc.summary,
              tone: 'warning',
              itemId: esc.item_id || undefined,
            });
          } else if (event.type === 'escalation.resolved' && payload.escalation) {
            const esc = payload.escalation as EscalationRecord;
            escalations = upsertById(escalations, esc, false);
          } else if (event.type === 'pickup.booked' && payload.pickup) {
            const pickup = payload.pickup as PickupRecord;
            pickups = upsertById(pickups, pickup, true);
            pushToast({
              title: pickup.batched_with_pickup_id
                ? `Batched pickup booked with ${pickup.buyer_name}`
                : `Pickup booked with ${pickup.buyer_name}`,
              detail: event.detail,
              tone: 'success',
              itemId: pickup.item_id,
            });
          }

          return {
            ...prev,
            items,
            threads,
            escalations,
            pickups,
            activity: [event, ...prev.activity].slice(0, 120),
          };
        });
      };

      ws.onclose = () => {
        setWsConnected(false);
        if (!closed) {
          const delay = Math.min(5000, 600 * Math.pow(1.6, attempt++));
          reconnectTimer = window.setTimeout(connect, delay);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [hydrate, pushToast]);

  const items = state?.items ?? [];
  const threads = state?.threads ?? [];
  const escalations = state?.escalations ?? [];
  const pickups = state?.pickups ?? [];
  const activity = state?.activity ?? [];
  const activeRuns = state?.active_runs ?? [];

  const pendingEscalations = useMemo(
    () => escalations.filter((e) => e.status === 'pending'),
    [escalations]
  );

  // Order Sale Cards: pending decisions first, then active/researching, then newest
  const sortedItems = useMemo(() => {
    const pendingItemIds = new Set(
      pendingEscalations.map((e) => e.item_id).filter(Boolean)
    );
    return [...items].sort((a, b) => {
      const aPend = pendingItemIds.has(a.id) ? 1 : 0;
      const bPend = pendingItemIds.has(b.id) ? 1 : 0;
      if (aPend !== bPend) return bPend - aPend;
      return (b.updated_at || '').localeCompare(a.updated_at || '');
    });
  }, [items, pendingEscalations]);

  const eventsForItem = useCallback(
    (itemId: string): ActivityEvent[] => {
      return activity.filter((ev) => {
        const p = (ev.payload || {}) as Record<string, unknown>;
        if (p.scope_key === itemId || p.item_id === itemId) return true;
        const pItem = p.item as { id?: string } | undefined;
        if (pItem?.id === itemId) return true;
        const pPickup = p.pickup as { item_id?: string } | undefined;
        if (pPickup?.item_id === itemId) return true;
        const pEsc = p.escalation as { item_id?: string } | undefined;
        if (pEsc?.item_id === itemId) return true;
        if (ev.run_id && runScopeRef.current.get(ev.run_id) === itemId) return true;
        return false;
      });
    },
    [activity]
  );

  const selectedItem = items.find((i) => i.id === selectedItemId) ?? null;

  const totalListedValue = useMemo(
    () =>
      items.reduce(
        (sum, i) =>
          i.status !== 'cancelled' && i.list_price ? sum + i.list_price : sum,
        0
      ),
    [items]
  );

  const handleResolveEscalation = async (
    escId: string,
    decision: string,
    note?: string
  ) => {
    await resolveEscalation(escId, decision, note);
    pushToast({
      title: `Decision sent: ${decision}`,
      detail: 'Googey is replying to the buyer now.',
      tone: 'neutral',
    });
  };

  const handleReset = async () => {
    setResetting(true);
    try {
      await resetDemo();
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="min-h-dvh bg-[#F5F5F2] text-[#141518] pb-24 lg:pb-10">
      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-[#E2E2DC] bg-[#F5F5F2]/92 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1380px] items-center justify-between gap-3 px-4 sm:px-6">
          {/* Brand + Live status */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#141518]">
                <span className="h-2.5 w-2.5 rounded-full bg-[#D92B38]" />
              </span>
              <span className="text-[15px] font-bold tracking-tight text-[#141518]">
                Googey
              </span>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                wsConnected
                  ? 'bg-white text-[#141518] ring-1 ring-[#E2E2DC]'
                  : 'bg-[#FEF6E6] text-[#7A4904]'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  wsConnected ? 'bg-[#0E7C5B] animate-live-dot' : 'bg-[#C87A08]'
                }`}
              />
              <span>{wsConnected ? 'Live' : 'Reconnecting'}</span>
            </span>
          </div>

          {/* Desktop summary strip */}
          <div className="hidden items-center gap-5 text-xs text-[#5F636E] lg:flex">
            <span>
              <strong className="font-mono-num font-semibold text-[#141518]">
                {items.length}
              </strong>{' '}
              {items.length === 1 ? 'sale' : 'sales'}
            </span>
            {totalListedValue > 0 && (
              <span>
                <strong className="font-mono-num font-semibold text-[#141518]">
                  {formatMoney(totalListedValue)}
                </strong>{' '}
                listed
              </span>
            )}
            {pendingEscalations.length > 0 && (
              <span className="inline-flex items-center gap-1 font-semibold text-[#C87A08]">
                <AlertCircle className="h-3.5 w-3.5" />
                <span>{pendingEscalations.length} needs decision</span>
              </span>
            )}
            <span>
              <strong className="font-mono-num font-semibold text-[#141518]">
                {pickups.filter((p) => p.status === 'scheduled').length}
              </strong>{' '}
              pickups
            </span>
          </div>

          {/* Right actions */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setVoiceOpen(true)}
              className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-[#E2E2DC] bg-white px-3 text-xs font-semibold text-[#141518] transition-colors hover:border-[#141518]/35"
              title="Gemini 4 Live voice & camera"
            >
              <Mic className="h-3.5 w-3.5 text-[#D92B38]" />
              <span className="hidden sm:inline">Live voice</span>
            </button>

            {items.length > 0 && (
              <button
                type="button"
                onClick={handleReset}
                disabled={resetting}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-[#E2E2DC] bg-white px-2.5 text-xs font-medium text-[#5F636E] transition-colors hover:text-[#141518] disabled:opacity-50"
                title="Reset demo state"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${resetting ? 'animate-spin' : ''}`} />
                <span className="hidden md:inline">Reset</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setSellOpen(true)}
              className="hidden h-9 items-center gap-1.5 rounded-xl bg-[#D92B38] px-3.5 text-xs font-semibold text-white transition-colors hover:bg-[#C1222E] lg:inline-flex"
            >
              <Camera className="h-3.5 w-3.5" />
              <span>Sell item</span>
            </button>
          </div>
        </div>

        {/* Mobile segmented navigation */}
        <div className="border-t border-[#E2E2DC]/80 px-4 py-2 lg:hidden">
          <div className="grid grid-cols-3 rounded-xl bg-[#ECECE8] p-1">
            <button
              type="button"
              onClick={() => setMobileTab('sales')}
              className={`rounded-lg py-1.5 text-xs font-semibold transition-colors ${
                mobileTab === 'sales'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E]'
              }`}
            >
              Sales ({items.length})
            </button>
            <button
              type="button"
              onClick={() => setMobileTab('simulator')}
              className={`rounded-lg py-1.5 text-xs font-semibold transition-colors ${
                mobileTab === 'simulator'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E]'
              }`}
            >
              Carousell Sim
            </button>
            <button
              type="button"
              onClick={() => setMobileTab('pickups')}
              className={`rounded-lg py-1.5 text-xs font-semibold transition-colors ${
                mobileTab === 'pickups'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E]'
              }`}
            >
              Pickups ({pickups.filter((p) => p.status === 'scheduled').length})
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1380px] px-4 py-5 sm:px-6 lg:grid lg:grid-cols-12 lg:gap-6">
        {/* LEFT COLUMN: Active Sale Panels */}
        <section
          className={`lg:col-span-7 ${
            mobileTab === 'sales' ? 'block' : 'hidden lg:block'
          }`}
        >
          <div className="mb-3.5 flex items-baseline justify-between">
            <div>
              <h1 className="text-lg font-bold tracking-tight text-[#141518]">
                Active sales
              </h1>
              <p className="text-xs text-[#5F636E]">
                Each card runs its own selling agent from photo to pickup.
              </p>
            </div>
            {activeRuns.length > 0 && (
              <span className="font-mono-num rounded-full bg-white px-2.5 py-1 text-[11px] font-medium text-[#141518] ring-1 ring-[#E2E2DC]">
                {activeRuns.length} running
              </span>
            )}
          </div>

          {sortedItems.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#D4D4CC] bg-white px-6 py-14 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-[#D92B38]/10 text-[#D92B38]">
                <Camera className="h-6 w-6" />
              </div>
              <h2 className="mt-4 text-base font-semibold tracking-tight text-[#141518]">
                Snap something you want to sell
              </h2>
              <p className="mx-auto mt-1.5 max-w-sm text-xs leading-relaxed text-[#5F636E]">
                Take a photo from your phone or upload one here. Googey identifies the item,
                checks real Singapore market prices, lists it, handles buyers, and batches your
                pickups.
              </p>
              <button
                type="button"
                onClick={() => setSellOpen(true)}
                className="mt-5 hidden items-center gap-2 rounded-xl bg-[#D92B38] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#C1222E] lg:inline-flex"
              >
                <Camera className="h-4 w-4" />
                <span>Sell item</span>
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5">
              {sortedItems.map((item) => {
                const itemThreads = threads.filter((t) => t.item_id === item.id);
                const itemEscalations = escalations.filter((e) => e.item_id === item.id);
                const itemPickups = pickups.filter((p) => p.item_id === item.id);
                const itemRun = activeRuns.find((r) => r.scope_key === item.id);
                const itemEvents = eventsForItem(item.id);
                return (
                  <SaleCard
                    key={item.id}
                    item={item}
                    threads={itemThreads}
                    escalations={itemEscalations}
                    pickups={itemPickups}
                    activeRun={itemRun}
                    latestEvent={itemEvents[0]}
                    selected={selectedItemId === item.id}
                    onSelect={() => setSelectedItemId(item.id)}
                    onResolveEscalation={handleResolveEscalation}
                  />
                );
              })}
            </div>
          )}
        </section>

        {/* RIGHT COLUMN (Desktop split / Mobile tabs): Carousell Simulator & Pickup Schedule */}
        <aside
          className={`lg:col-span-5 ${
            mobileTab !== 'sales' ? 'block' : 'hidden lg:block'
          }`}
        >
          <div className="lg:sticky lg:top-20 space-y-4">
            {/* Desktop tab switch for right column */}
            <div className="hidden grid-cols-2 rounded-xl bg-[#ECECE8] p-1 lg:grid">
              <button
                type="button"
                onClick={() => setRightTab('simulator')}
                className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition-colors ${
                  rightTab === 'simulator'
                    ? 'bg-white text-[#141518] shadow-xs'
                    : 'text-[#5F636E] hover:text-[#141518]'
                }`}
              >
                <Store className="h-3.5 w-3.5" />
                <span>Carousell Simulator</span>
              </button>
              <button
                type="button"
                onClick={() => setRightTab('pickups')}
                className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition-colors ${
                  rightTab === 'pickups'
                    ? 'bg-white text-[#141518] shadow-xs'
                    : 'text-[#5F636E] hover:text-[#141518]'
                }`}
              >
                <Calendar className="h-3.5 w-3.5" />
                <span>
                  Pickups ({pickups.filter((p) => p.status === 'scheduled').length})
                </span>
              </button>
            </div>

            {/* Simulator panel */}
            <div
              className={
                mobileTab === 'simulator'
                  ? 'block'
                  : rightTab === 'simulator'
                    ? 'hidden lg:block'
                    : 'hidden'
              }
            >
              <CarousellSimulator
                items={items}
                threads={threads}
                activeRuns={activeRuns}
              />
            </div>

            {/* Pickups panel */}
            <div
              className={
                mobileTab === 'pickups'
                  ? 'block'
                  : rightTab === 'pickups'
                    ? 'hidden lg:block'
                    : 'hidden'
              }
            >
              <PickupSchedule
                pickups={pickups}
                items={items}
                calendarConnected={Boolean(state?.calendar_connected)}
              />
            </div>
          </div>
        </aside>
      </main>

      {/* Mobile floating primary "Sell item" camera trigger */}
      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-[#E2E2DC] bg-[#F5F5F2]/95 px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5 backdrop-blur-md lg:hidden">
        <button
          type="button"
          onClick={() => setSellOpen(true)}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#D92B38] py-3.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#C1222E] active:scale-[0.99]"
        >
          <Camera className="h-4 w-4" />
          <span>Sell item</span>
        </button>
      </div>

      {/* Live Toast Notifications */}
      {toasts.length > 0 && (
        <div className="pointer-events-none fixed right-4 top-16 z-50 flex w-[calc(100vw-2rem)] max-w-sm flex-col gap-2">
          {toasts.map((t) => (
            <div
              key={t.id}
              onClick={() => {
                if (t.itemId) setSelectedItemId(t.itemId);
                setToasts((prev) => prev.filter((x) => x.id !== t.id));
              }}
              className={`pointer-events-auto flex cursor-pointer items-start justify-between gap-2 rounded-xl border bg-white px-3.5 py-3 shadow-lg ${
                t.tone === 'success'
                  ? 'border-[#0E7C5B]/35'
                  : t.tone === 'warning'
                    ? 'border-[#C87A08]/45'
                    : 'border-[#E2E2DC]'
              }`}
            >
              <div className="min-w-0">
                <div className="text-xs font-semibold text-[#141518]">{t.title}</div>
                {t.detail && (
                  <p className="mt-0.5 truncate text-xs text-[#5F636E]">{t.detail}</p>
                )}
              </div>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setToasts((prev) => prev.filter((x) => x.id !== t.id));
                }}
                className="text-[#8E929E] hover:text-[#141518]"
                aria-label="Dismiss notification"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Sheets & Drawers */}
      <SellSheet
        open={sellOpen}
        onClose={() => setSellOpen(false)}
        onSubmitted={(item) => {
          setMobileTab('sales');
          pushToast({
            title: 'Research started',
            detail: 'Googey is identifying your item and checking Singapore prices.',
            tone: 'neutral',
            itemId: item.id,
          });
        }}
      />

      <SaleInspector
        item={selectedItem}
        threads={selectedItem ? threads.filter((t) => t.item_id === selectedItem.id) : []}
        escalations={
          selectedItem ? escalations.filter((e) => e.item_id === selectedItem.id) : []
        }
        pickups={selectedItem ? pickups.filter((p) => p.item_id === selectedItem.id) : []}
        events={selectedItem ? eventsForItem(selectedItem.id) : []}
        activeRun={
          selectedItem
            ? activeRuns.find((r) => r.scope_key === selectedItem.id)
            : undefined
        }
        onClose={() => setSelectedItemId(null)}
        onResolveEscalation={handleResolveEscalation}
      />

      <VoiceLiveDrawer open={voiceOpen} onClose={() => setVoiceOpen(false)} />
    </div>
  );
}

export default App;
