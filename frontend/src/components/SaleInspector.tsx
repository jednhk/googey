import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CalendarCheck,
  Check,
  ExternalLink,
  Loader2,
  MapPin,
  MessageSquare,
  Tag,
  X,
} from 'lucide-react';
import {
  STAGE_LABELS,
  STAGE_ORDER,
  formatClockTime,
  formatMoney,
  formatPickupTime,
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

interface SaleInspectorProps {
  item: ItemRecord | null;
  threads: BuyerThread[];
  escalations: EscalationRecord[];
  pickups: PickupRecord[];
  events: ActivityEvent[];
  activeRun?: ActiveRun;
  onClose: () => void;
  onResolveEscalation: (escId: string, decision: string, note?: string) => Promise<void>;
}

type InspectorTab = 'chats' | 'pricing' | 'trace';

export function SaleInspector({
  item,
  threads,
  escalations,
  pickups,
  events,
  activeRun,
  onClose,
  onResolveEscalation,
}: SaleInspectorProps) {
  const [tab, setTab] = useState<InspectorTab>('pricing');
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [customNote, setCustomNote] = useState('');
  const [resolving, setResolving] = useState<string | null>(null);

  useEffect(() => {
    if (!item) return;
    if (item.status === 'researching') {
      setTab('trace');
    } else if (threads.length > 0) {
      setTab('chats');
    } else {
      setTab('pricing');
    }
    setSelectedThreadId(threads[0]?.id ?? null);
    setCustomNote('');
  }, [item?.id]);

  useEffect(() => {
    if (threads.length > 0 && !threads.some((t) => t.id === selectedThreadId)) {
      setSelectedThreadId(threads[0].id);
    }
  }, [threads, selectedThreadId]);

  if (!item) return null;

  const currentIdx = stageIndex(item.status);
  const pendingEsc = escalations.find((e) => e.status === 'pending');
  const activeThread = threads.find((t) => t.id === selectedThreadId) ?? threads[0] ?? null;
  const scheduledPickup = pickups.find((p) => p.status === 'scheduled');

  const handleDecision = async (esc: EscalationRecord, decision: string) => {
    setResolving(decision);
    try {
      await onResolveEscalation(esc.id, decision, customNote.trim() || undefined);
      setCustomNote('');
    } finally {
      setResolving(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-end justify-end bg-[#141518]/40 backdrop-blur-[1px] sm:items-stretch"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={item.title}
        className="flex max-h-[92dvh] w-full flex-col rounded-t-2xl border-l border-[#E2E2DC] bg-white shadow-2xl sm:max-h-none sm:max-w-xl sm:rounded-none"
      >
        {/* Top bar */}
        <div className="flex items-start justify-between gap-3 border-b border-[#E2E2DC] px-5 py-4">
          <div className="flex min-w-0 items-center gap-3">
            {item.image_urls[0] && (
              <img
                src={item.image_urls[0]}
                alt={item.title}
                className="h-12 w-12 shrink-0 rounded-xl border border-[#E2E2DC] object-cover"
              />
            )}
            <div className="min-w-0">
              <h2 className="truncate text-base font-semibold tracking-tight text-[#141518]">
                {item.title}
              </h2>
              <p className="text-xs text-[#5F636E]">
                {item.condition}
                {item.category ? ` · ${item.category}` : ''}
                {item.list_price != null
                  ? ` · Listed ${formatMoney(item.list_price, item.currency)}`
                  : ''}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[#5F636E] hover:bg-[#ECECE8] hover:text-[#141518]"
            aria-label="Close inspector"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 5-Stage Sequence Rail */}
        <div className="border-b border-[#E2E2DC] bg-[#F5F5F2]/70 px-5 py-3">
          <div className="grid grid-cols-5 gap-1.5">
            {STAGE_ORDER.map((stage, i) => {
              const reached = i <= currentIdx;
              const isCurrent = i === currentIdx;
              return (
                <div key={stage} className="space-y-1">
                  <div
                    className={`h-1.5 rounded-full ${
                      reached
                        ? item.status === 'researching' && isCurrent
                          ? 'bg-[#D92B38]'
                          : 'bg-[#0E7C5B]'
                        : 'bg-[#DFDFD8]'
                    }`}
                  />
                  <div
                    className={`truncate text-[11px] ${
                      isCurrent
                        ? 'font-semibold text-[#141518]'
                        : reached
                          ? 'font-medium text-[#0E7C5B]'
                          : 'text-[#8E929E]'
                    }`}
                  >
                    {STAGE_LABELS[stage]}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Scrollable body */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {/* Pending escalation card */}
          {pendingEsc && (
            <div className="rounded-xl border border-[#C87A08]/40 bg-[#FEF6E6] p-4">
              <div className="flex items-start gap-2.5">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#C87A08]" />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-[#7A4904]">
                    {pendingEsc.title}
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-[#7A4904]/90">
                    {pendingEsc.summary}
                  </p>
                  {pendingEsc.recommended_action && (
                    <p className="mt-1.5 text-xs font-medium text-[#7A4904]">
                      Suggested: {pendingEsc.recommended_action}
                    </p>
                  )}
                </div>
              </div>
              <input
                type="text"
                value={customNote}
                onChange={(e) => setCustomNote(e.target.value)}
                placeholder="Optional note (e.g. counter $145 if self-collect)"
                className="mt-3 w-full rounded-lg border border-[#C87A08]/30 bg-white px-3 py-2 text-xs text-[#141518] placeholder:text-[#8E929E] focus:border-[#141518] focus:outline-none"
              />
              <div className="mt-2.5 flex flex-wrap gap-2">
                {pendingEsc.options.map((opt, idx) => (
                  <button
                    key={opt}
                    type="button"
                    disabled={Boolean(resolving)}
                    onClick={() => handleDecision(pendingEsc, opt)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-50 ${
                      idx === 0
                        ? 'bg-[#141518] text-white hover:bg-[#2A2C32]'
                        : 'border border-[#C87A08]/35 bg-white text-[#141518] hover:bg-[#FFFBF2]'
                    }`}
                  >
                    {resolving === opt ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : idx === 0 ? (
                      <Check className="h-3.5 w-3.5" />
                    ) : null}
                    <span>{opt}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Scheduled Pickup Callout */}
          {scheduledPickup && (
            <div className="rounded-xl border border-[#0E7C5B]/25 bg-[#E8F6F1] p-3.5">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-start gap-2.5">
                  <CalendarCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#0E7C5B]" />
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-[#0B5E45]">
                        Pickup with {scheduledPickup.buyer_name}
                      </span>
                      {scheduledPickup.batched_with_pickup_id && (
                        <span className="rounded-full bg-[#0E7C5B] px-2 py-0.5 text-[10px] font-semibold text-white">
                          Batched back-to-back
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-xs text-[#0B5E45]/90">
                      {formatPickupTime(scheduledPickup.start_time)}
                      {scheduledPickup.agreed_price != null
                        ? ` · ${formatMoney(scheduledPickup.agreed_price, item.currency)}`
                        : ''}
                    </p>
                    <p className="mt-1 flex items-center gap-1 text-xs text-[#0B5E45]/80">
                      <MapPin className="h-3 w-3" />
                      <span>{scheduledPickup.location}</span>
                    </p>
                  </div>
                </div>
                {scheduledPickup.calendar_html_link && (
                  <a
                    href={scheduledPickup.calendar_html_link}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-white px-2.5 py-1.5 text-xs font-medium text-[#0E7C5B] ring-1 ring-[#0E7C5B]/25 hover:bg-[#F5F5F2]"
                  >
                    <span>Calendar</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            </div>
          )}

          {/* Section Switcher */}
          <div className="grid grid-cols-3 rounded-xl bg-[#ECECE8] p-1">
            <button
              type="button"
              onClick={() => setTab('chats')}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition-colors ${
                tab === 'chats'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E] hover:text-[#141518]'
              }`}
            >
              <MessageSquare className="h-3.5 w-3.5" />
              <span>Chats ({threads.length})</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('pricing')}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition-colors ${
                tab === 'pricing'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E] hover:text-[#141518]'
              }`}
            >
              <Tag className="h-3.5 w-3.5" />
              <span>Pricing & comps</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('trace')}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition-colors ${
                tab === 'trace'
                  ? 'bg-white text-[#141518] shadow-xs'
                  : 'text-[#5F636E] hover:text-[#141518]'
              }`}
            >
              <Activity className="h-3.5 w-3.5" />
              <span>Agent log</span>
            </button>
          </div>

          {/* TAB 1: Mirrored Carousell Buyer Chats */}
          {tab === 'chats' && (
            <div className="space-y-3">
              {threads.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[#D4D4CC] bg-[#F5F5F2]/60 px-4 py-8 text-center">
                  <p className="text-sm font-medium text-[#141518]">
                    No buyer chats yet
                  </p>
                  <p className="mt-1 text-xs text-[#5F636E]">
                    {item.status === 'researching'
                      ? 'Chats will appear here once Googey publishes the listing.'
                      : 'Send a buyer message from the Carousell Simulator to watch Googey negotiate live.'}
                  </p>
                </div>
              ) : (
                <>
                  {threads.length > 1 && (
                    <div className="flex gap-1.5 overflow-x-auto pb-1">
                      {threads.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setSelectedThreadId(t.id)}
                          className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                            t.id === activeThread?.id
                              ? 'border-[#141518] bg-[#141518] text-white'
                              : 'border-[#E2E2DC] bg-white text-[#5F636E] hover:text-[#141518]'
                          }`}
                        >
                          {t.buyer_name}
                          {t.latest_offer != null
                            ? ` · ${formatMoney(t.latest_offer, item.currency)}`
                            : ''}
                        </button>
                      ))}
                    </div>
                  )}

                  {activeThread && (
                    <div className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/60">
                      <div className="flex items-center justify-between border-b border-[#E2E2DC] bg-white px-3.5 py-2.5 rounded-t-xl">
                        <div>
                          <span className="text-xs font-semibold text-[#141518]">
                            {activeThread.buyer_name}
                          </span>{' '}
                          <span className="text-xs text-[#8E929E]">
                            {activeThread.buyer_handle}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          {activeThread.agreed_price != null ? (
                            <span className="font-mono-num rounded-full bg-[#E8F6F1] px-2.5 py-0.5 text-xs font-semibold text-[#0E7C5B]">
                              Agreed {formatMoney(activeThread.agreed_price, item.currency)}
                            </span>
                          ) : activeThread.latest_offer != null ? (
                            <span className="font-mono-num rounded-full bg-[#ECECE8] px-2.5 py-0.5 text-xs font-semibold text-[#141518]">
                              Offer {formatMoney(activeThread.latest_offer, item.currency)}
                            </span>
                          ) : null}
                        </div>
                      </div>

                      <div className="max-h-80 space-y-2.5 overflow-y-auto p-3.5">
                        {activeThread.messages.map((m) => {
                          const isBuyer = m.sender === 'buyer';
                          return (
                            <div
                              key={m.id}
                              className={`flex flex-col ${
                                isBuyer ? 'items-start' : 'items-end'
                              }`}
                            >
                              <div
                                className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed ${
                                  isBuyer
                                    ? 'rounded-tl-sm border border-[#E2E2DC] bg-white text-[#141518]'
                                    : 'rounded-tr-sm bg-[#141518] text-white'
                                }`}
                              >
                                {m.offer_price != null && (
                                  <div
                                    className={`font-mono-num mb-1 inline-block rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                                      isBuyer
                                        ? 'bg-[#FEF6E6] text-[#7A4904]'
                                        : 'bg-white/15 text-white'
                                    }`}
                                  >
                                    Offered {formatMoney(m.offer_price, item.currency)}
                                  </div>
                                )}
                                <p className="whitespace-pre-wrap">{m.text}</p>
                              </div>
                              <span className="mt-1 px-1 text-[10px] text-[#8E929E]">
                                {isBuyer ? activeThread.buyer_name : 'Googey (as you)'} ·{' '}
                                {formatClockTime(m.created_at)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* TAB 2: Pricing Strategy, Listing Copy & Comps */}
          {tab === 'pricing' && (
            <div className="space-y-4">
              {/* Photo gallery */}
              {item.image_urls.length > 0 && (
                <div className="flex gap-2 overflow-x-auto pb-1">
                  {item.image_urls.map((url) => (
                    <img
                      key={url}
                      src={url}
                      alt={item.title}
                      className="h-28 w-28 shrink-0 rounded-xl border border-[#E2E2DC] object-cover"
                    />
                  ))}
                </div>
              )}

              {/* Pricing strategy 3-up */}
              <div className="grid grid-cols-3 gap-2.5">
                <div className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/70 p-3">
                  <div className="text-[11px] text-[#5F636E]">List price</div>
                  <div className="font-mono-num mt-1 text-lg font-semibold text-[#141518]">
                    {formatMoney(item.list_price, item.currency)}
                  </div>
                </div>
                <div className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/70 p-3">
                  <div className="text-[11px] text-[#5F636E]">Target</div>
                  <div className="font-mono-num mt-1 text-lg font-semibold text-[#0E7C5B]">
                    {formatMoney(item.target_price, item.currency)}
                  </div>
                </div>
                <div className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/70 p-3">
                  <div className="text-[11px] text-[#5F636E]">Floor (private)</div>
                  <div className="font-mono-num mt-1 text-lg font-semibold text-[#C87A08]">
                    {formatMoney(item.floor_price, item.currency)}
                  </div>
                </div>
              </div>

              {/* Listing description */}
              {item.description && (
                <div className="space-y-1.5">
                  <h3 className="text-xs font-semibold text-[#141518]">
                    Carousell listing copy
                  </h3>
                  <p className="whitespace-pre-wrap rounded-xl border border-[#E2E2DC] bg-white p-3.5 text-xs leading-relaxed text-[#383B44]">
                    {item.description}
                  </p>
                </div>
              )}

              {/* Negotiation notes */}
              {item.negotiation_notes && (
                <div className="space-y-1.5">
                  <h3 className="text-xs font-semibold text-[#141518]">
                    Negotiation rules
                  </h3>
                  <p className="rounded-xl bg-[#F5F5F2] p-3 text-xs leading-relaxed text-[#5F636E]">
                    {item.negotiation_notes}
                  </p>
                </div>
              )}

              {/* Market Comps */}
              <div className="space-y-2">
                <h3 className="text-xs font-semibold text-[#141518]">
                  Market comparables ({item.comps.length})
                </h3>
                {item.comps.length === 0 ? (
                  <p className="rounded-xl bg-[#F5F5F2] p-3 text-xs text-[#5F636E]">
                    {item.status === 'researching'
                      ? 'Searching real Singapore resale listings now…'
                      : 'No comparable listings recorded.'}
                  </p>
                ) : (
                  <div className="divide-y divide-[#E2E2DC] rounded-xl border border-[#E2E2DC] bg-white">
                    {item.comps.map((c, idx) => (
                      <div
                        key={`${c.title}-${idx}`}
                        className="flex items-center justify-between gap-3 px-3.5 py-2.5"
                      >
                        <div className="min-w-0">
                          <div className="truncate text-xs font-medium text-[#141518]">
                            {c.title}
                          </div>
                          <div className="text-[11px] text-[#5F636E]">
                            {c.source}
                            {c.condition ? ` · ${c.condition}` : ''}
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          <span className="font-mono-num text-xs font-semibold text-[#141518]">
                            {formatMoney(c.price, c.currency || item.currency)}
                          </span>
                          {c.url && (
                            <a
                              href={c.url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-[#5F636E] hover:text-[#141518]"
                              aria-label="Open comp source"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 3: Subagent Live Trace */}
          {tab === 'trace' && (
            <div className="space-y-2.5">
              {activeRun && (
                <div className="flex items-center gap-2 rounded-xl bg-[#D92B38]/8 px-3.5 py-2.5 text-xs font-medium text-[#D92B38]">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>{activeRun.summary}</span>
                </div>
              )}

              {events.length === 0 ? (
                <p className="rounded-xl bg-[#F5F5F2] p-4 text-center text-xs text-[#5F636E]">
                  Subagent steps for this item appear here in real time.
                </p>
              ) : (
                <div className="space-y-2">
                  {events.map((ev) => (
                    <div
                      key={ev.id}
                      className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/50 px-3.5 py-2.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-[#141518]">
                          {ev.title}
                        </span>
                        <span className="font-mono-num text-[10px] text-[#8E929E]">
                          {formatClockTime(ev.created_at)}
                        </span>
                      </div>
                      {ev.detail && (
                        <p className="mt-1 break-words text-xs leading-relaxed text-[#5F636E]">
                          {ev.detail}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
