import React, { useState } from 'react';
import {
  AlertCircle,
  CalendarCheck,
  Check,
  ChevronRight,
  Loader2,
  MessageSquare,
  Package,
} from 'lucide-react';
import {
  STAGE_LABELS,
  STAGE_ORDER,
  formatMoney,
  formatPickupTime,
  formatTimeAgo,
  stageIndex,
} from '../lib/format';
import type {
  ActiveRun,
  ActivityEvent,
  BuyerThread,
  EscalationRecord,
  ItemRecord,
  PickupRecord,
} from '../lib/types';

interface SaleCardProps {
  item: ItemRecord;
  threads: BuyerThread[];
  escalations: EscalationRecord[];
  pickups: PickupRecord[];
  activeRun?: ActiveRun;
  latestEvent?: ActivityEvent;
  selected?: boolean;
  onSelect: () => void;
  onResolveEscalation: (escId: string, decision: string, note?: string) => Promise<void>;
}

const STAGE_STYLES: Record<string, { bg: string; text: string; dot: string }> = {
  researching: { bg: 'bg-[#ECECE8]', text: 'text-[#141518]', dot: 'bg-[#D92B38]' },
  listed: { bg: 'bg-[#E8F6F1]', text: 'text-[#0E7C5B]', dot: 'bg-[#0E7C5B]' },
  negotiating: { bg: 'bg-[#141518]', text: 'text-white', dot: 'bg-white' },
  reserved: { bg: 'bg-[#E8F6F1]', text: 'text-[#0E7C5B]', dot: 'bg-[#0E7C5B]' },
  sold: { bg: 'bg-[#0E7C5B]', text: 'text-white', dot: 'bg-white' },
  cancelled: { bg: 'bg-[#ECECE8]', text: 'text-[#5F636E]', dot: 'bg-[#5F636E]' },
};

function friendlyLiveStatus(ev?: ActivityEvent, fallback?: string): string {
  if (!ev) return fallback || 'Identifying item and checking Singapore prices…';
  const tool = String((ev.payload as { tool_name?: string } | undefined)?.tool_name || '');
  if (tool.includes('google_search')) return 'Searching Carousell SG market prices…';
  if (tool.includes('memory_save_research')) return 'Saving researched comps & pricing…';
  if (tool.includes('marketplace_create_listing')) return 'Publishing listing to Carousell…';
  if (tool.includes('marketplace_get_thread')) return 'Reading buyer conversation…';
  if (tool.includes('marketplace_reply')) return 'Writing reply to buyer…';
  if (tool.includes('calendar_get_pickup_slots')) return 'Checking your calendar for batched slots…';
  if (tool.includes('calendar_book_pickup')) return 'Booking pickup on your calendar…';
  if (tool.includes('owner_request_approval')) return 'Preparing approval card for you…';
  if (tool.includes('owner_notify')) return 'Sending you an update…';
  if (ev.type === 'agent.thought' && ev.detail) return ev.detail;
  if (ev.title && !ev.title.startsWith('Calling ')) return ev.title;
  return fallback || 'Working in background…';
}

export function SaleCard({
  item,
  threads,
  escalations,
  pickups,
  activeRun,
  latestEvent,
  selected,
  onSelect,
  onResolveEscalation,
}: SaleCardProps) {
  const [resolvingId, setResolvingId] = useState<string | null>(null);

  const pendingEscalation = escalations.find((e) => e.status === 'pending');
  const scheduledPickup = pickups.find((p) => p.status === 'scheduled');
  const stageStyle = STAGE_STYLES[item.status] ?? STAGE_STYLES.researching;
  const currentIdx = stageIndex(item.status);

  const latestThread = [...threads].sort((a, b) =>
    (b.updated_at || '').localeCompare(a.updated_at || '')
  )[0];
  const latestMsg = latestThread?.messages?.[latestThread.messages.length - 1];

  const isWorking = Boolean(activeRun) || item.status === 'researching';
  const coverPhoto = item.image_urls[0];

  const handleQuickDecision = async (
    e: React.MouseEvent,
    esc: EscalationRecord,
    decision: string
  ) => {
    e.stopPropagation();
    setResolvingId(`${esc.id}:${decision}`);
    try {
      await onResolveEscalation(esc.id, decision);
    } finally {
      setResolvingId(null);
    }
  };

  return (
    <article
      onClick={onSelect}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect();
        }
      }}
      className={`group relative cursor-pointer overflow-hidden rounded-2xl border bg-white text-left transition-colors ${
        pendingEscalation
          ? 'border-[#C87A08]/60 ring-1 ring-[#C87A08]/20'
          : selected
            ? 'border-[#141518] ring-1 ring-[#141518]/10'
            : 'border-[#E2E2DC] hover:border-[#141518]/35'
      }`}
    >
      <div className="p-4">
        {/* Top row: photo + core metadata */}
        <div className="flex gap-3.5">
          <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]">
            {coverPhoto ? (
              <img
                src={coverPhoto}
                alt={item.title}
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="flex h-full w-full items-center justify-center text-[#8E929E]">
                <Package className="h-6 w-6" />
              </div>
            )}
            {item.image_urls.length > 1 && (
              <span className="font-mono-num absolute bottom-1 right-1 rounded bg-[#141518]/75 px-1.5 py-0.5 text-[10px] font-medium text-white">
                {item.image_urls.length}
              </span>
            )}
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h3 className="truncate text-[15px] font-semibold tracking-tight text-[#141518]">
                  {item.title}
                </h3>
                <p className="mt-0.5 truncate text-xs text-[#5F636E]">
                  {item.condition}
                  {item.category ? ` · ${item.category}` : ''}
                </p>
              </div>
              <div className="shrink-0 text-right">
                <div className="font-mono-num text-base font-semibold text-[#141518]">
                  {item.list_price != null
                    ? formatMoney(item.list_price, item.currency)
                    : 'Pricing…'}
                </div>
                {item.floor_price != null && (
                  <div className="font-mono-num text-[11px] text-[#5F636E]">
                    Floor {formatMoney(item.floor_price, item.currency)}
                  </div>
                )}
              </div>
            </div>

            {/* Stage pill + quick stats */}
            <div className="mt-2.5 flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${stageStyle.bg} ${stageStyle.text}`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${stageStyle.dot} ${
                    isWorking ? 'animate-live-dot' : ''
                  }`}
                />
                {STAGE_LABELS[item.status] ?? item.status}
              </span>

              {threads.length > 0 && (
                <span className="inline-flex items-center gap-1 text-xs text-[#5F636E]">
                  <MessageSquare className="h-3.5 w-3.5" />
                  <span>
                    {threads.length} {threads.length === 1 ? 'chat' : 'chats'}
                  </span>
                </span>
              )}

              {item.comps.length > 0 && (
                <span className="font-mono-num text-xs text-[#5F636E]">
                  {item.comps.length} comps
                </span>
              )}

              <span className="ml-auto inline-flex items-center gap-0.5 text-xs text-[#8E929E] group-hover:text-[#141518]">
                <span>{formatTimeAgo(item.updated_at)}</span>
                <ChevronRight className="h-3.5 w-3.5" />
              </span>
            </div>
          </div>
        </div>

        {/* 5-step stage bar */}
        <div className="mt-3.5 grid grid-cols-5 gap-1" aria-label="Sale progress">
          {STAGE_ORDER.map((stage, i) => {
            const done = i <= currentIdx;
            const active = i === currentIdx;
            return (
              <div
                key={stage}
                title={STAGE_LABELS[stage]}
                className={`h-1 rounded-full transition-colors ${
                  done
                    ? item.status === 'researching' && active
                      ? 'bg-[#D92B38]'
                      : 'bg-[#0E7C5B]'
                    : 'bg-[#ECECE8]'
                }`}
              />
            );
          })}
        </div>

        {/* Live subagent trace OR latest mirrored buyer chat OR booked pickup */}
        <div className="mt-3 space-y-2">
          {isWorking && (
            <div className="flex items-center gap-2 rounded-xl bg-[#F5F5F2] px-3 py-2 text-xs text-[#141518]">
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#D92B38]" />
              <span className="truncate">
                {friendlyLiveStatus(latestEvent, activeRun?.summary)}
              </span>
            </div>
          )}

          {scheduledPickup && (
            <div className="flex items-center justify-between gap-2 rounded-xl bg-[#E8F6F1] px-3 py-2 text-xs text-[#0E7C5B]">
              <div className="flex min-w-0 items-center gap-2">
                <CalendarCheck className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate font-medium">
                  Pickup with {scheduledPickup.buyer_name} ·{' '}
                  {formatPickupTime(scheduledPickup.start_time)}
                </span>
              </div>
              {scheduledPickup.batched_with_pickup_id && (
                <span className="shrink-0 rounded-full bg-[#0E7C5B] px-2 py-0.5 text-[10px] font-semibold text-white">
                  Batched
                </span>
              )}
            </div>
          )}

          {!isWorking && latestMsg && latestThread && !pendingEscalation && (
            <div className="flex items-center justify-between gap-2 rounded-xl bg-[#F5F5F2] px-3 py-2 text-xs">
              <div className="min-w-0 truncate text-[#141518]">
                <span className="font-semibold">
                  {latestMsg.sender === 'buyer'
                    ? latestThread.buyer_name
                    : 'Googey'}
                  :
                </span>{' '}
                <span className="text-[#5F636E]">{latestMsg.text}</span>
              </div>
              {latestThread.latest_offer != null && (
                <span className="font-mono-num shrink-0 rounded-md bg-white px-2 py-0.5 text-[11px] font-semibold text-[#141518] ring-1 ring-[#E2E2DC]">
                  {formatMoney(latestThread.latest_offer, item.currency)}
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Inline Decision Strip when escalation is pending */}
      {pendingEscalation && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="border-t border-[#C87A08]/25 bg-[#FEF6E6] px-4 py-3"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#C87A08]" />
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-[#7A4904]">
                {pendingEscalation.title}
              </p>
              <p className="mt-0.5 text-xs text-[#7A4904]/90">
                {pendingEscalation.summary}
              </p>
              {pendingEscalation.recommended_action && (
                <p className="mt-1 text-[11px] font-medium text-[#7A4904]">
                  Suggested: {pendingEscalation.recommended_action}
                </p>
              )}
            </div>
          </div>
          <div className="mt-2.5 flex flex-wrap gap-2">
            {pendingEscalation.options.map((opt, idx) => {
              const busy = resolvingId === `${pendingEscalation.id}:${opt}`;
              const isPrimary = idx === 0;
              return (
                <button
                  key={opt}
                  type="button"
                  disabled={Boolean(resolvingId)}
                  onClick={(e) => handleQuickDecision(e, pendingEscalation, opt)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-50 ${
                    isPrimary
                      ? 'bg-[#141518] text-white hover:bg-[#2A2C32]'
                      : 'border border-[#C87A08]/35 bg-white text-[#141518] hover:bg-[#FFFBF2]'
                  }`}
                >
                  {busy ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : isPrimary ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : null}
                  <span>{opt}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </article>
  );
}
