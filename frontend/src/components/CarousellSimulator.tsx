import React, { useEffect, useMemo, useState } from 'react';
import { Loader2, Send, Store, User } from 'lucide-react';
import { sendBuyerMessage } from '../lib/api';
import { formatClockTime, formatMoney } from '../lib/format';
import type { ActiveRun, BuyerThread, ItemRecord } from '../lib/types';

interface CarousellSimulatorProps {
  items: ItemRecord[];
  threads: BuyerThread[];
  activeRuns: ActiveRun[];
  onSent?: (itemId: string) => void;
}

interface BuyerPreset {
  label: string;
  buyerName: string;
  buyerHandle: string;
  offerPrice: number;
  text: string;
  tag: string;
}

function roundToFive(n: number): number {
  return Math.max(5, Math.round(n / 5) * 5);
}

export function CarousellSimulator({
  items,
  threads,
  activeRuns,
  onSent,
}: CarousellSimulatorProps) {
  const listings = useMemo(
    () =>
      items.filter((i) =>
        ['listed', 'negotiating', 'reserved', 'sold'].includes(i.status)
      ),
    [items]
  );

  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [selectedBuyerName, setSelectedBuyerName] = useState('Marcus');
  const [selectedBuyerHandle, setSelectedBuyerHandle] = useState('@marcus_sg');
  const [offerInput, setOfferInput] = useState('');
  const [messageInput, setMessageInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (listings.length > 0 && !listings.some((l) => l.id === selectedItemId)) {
      setSelectedItemId(listings[0].id);
    } else if (listings.length === 0) {
      setSelectedItemId(null);
    }
  }, [listings, selectedItemId]);

  const activeItem = listings.find((l) => l.id === selectedItemId) ?? null;

  const itemThreads = useMemo(
    () => (activeItem ? threads.filter((t) => t.item_id === activeItem.id) : []),
    [activeItem, threads]
  );

  const activeThread = useMemo(
    () =>
      itemThreads.find(
        (t) => t.buyer_name.toLowerCase() === selectedBuyerName.trim().toLowerCase()
      ) ?? null,
    [itemThreads, selectedBuyerName]
  );

  const isAgentReplying = activeItem
    ? activeRuns.some((r) => r.scope_key === activeItem.id)
    : false;

  const presets: BuyerPreset[] = useMemo(() => {
    if (!activeItem) return [];
    const list = activeItem.list_price ?? 150;
    const target = activeItem.target_price ?? Math.round(list * 0.9);
    const floor = activeItem.floor_price ?? Math.round(target * 0.88);

    const lowball = roundToFive(Math.min(floor * 0.7, list * 0.55));
    const nearFloor = roundToFive(Math.max(lowball + 5, floor * 0.94));
    const fairDeal = roundToFive(target);

    return [
      {
        label: `Lowball (${formatMoney(lowball, activeItem.currency)})`,
        buyerName: 'Marcus',
        buyerHandle: '@marcus_sg',
        offerPrice: lowball,
        text: `Hi bro, ${formatMoney(lowball, activeItem.currency)} fast deal tonight? Can paynow right away`,
        tag: 'Auto-counter',
      },
      {
        label: `Near floor (${formatMoney(nearFloor, activeItem.currency)})`,
        buyerName: 'Sarah',
        buyerHandle: '@sarah.tan',
        offerPrice: nearFloor,
        text: `Hey! Would you let it go at ${formatMoney(nearFloor, activeItem.currency)}? I can self-collect tomorrow around 7pm.`,
        tag: 'Escalates to you',
      },
      {
        label: `Fast deal (${formatMoney(fairDeal, activeItem.currency)})`,
        buyerName: 'Alex',
        buyerHandle: '@alex_k',
        offerPrice: fairDeal,
        text: `Keen at ${formatMoney(fairDeal, activeItem.currency)}! Free to meet tomorrow evening around 7:15pm?`,
        tag: 'Books / batches',
      },
    ];
  }, [activeItem]);

  const dispatchMessage = async (opts: {
    buyerName: string;
    buyerHandle?: string;
    text: string;
    offerPrice?: number | null;
  }) => {
    if (!activeItem || !opts.text.trim()) return;
    setSending(true);
    setError(null);
    try {
      const existing = itemThreads.find(
        (t) => t.buyer_name.toLowerCase() === opts.buyerName.trim().toLowerCase()
      );
      await sendBuyerMessage(activeItem.id, {
        buyer_name: opts.buyerName.trim(),
        buyer_handle:
          opts.buyerHandle ||
          `@${opts.buyerName.trim().toLowerCase().replace(/\s+/g, '_')}`,
        text: opts.text.trim(),
        offer_price: opts.offerPrice ?? null,
        thread_id: existing?.id ?? null,
      });
      setSelectedBuyerName(opts.buyerName.trim());
      setSelectedBuyerHandle(
        opts.buyerHandle ||
          `@${opts.buyerName.trim().toLowerCase().replace(/\s+/g, '_')}`
      );
      onSent?.(activeItem.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send buyer message');
    } finally {
      setSending(false);
    }
  };

  const handleCustomSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!messageInput.trim()) return;
    const parsedOffer =
      offerInput.trim() !== '' && !Number.isNaN(Number(offerInput))
        ? Number(offerInput)
        : null;
    const text = messageInput;
    setMessageInput('');
    setOfferInput('');
    await dispatchMessage({
      buyerName: selectedBuyerName || 'Buyer',
      buyerHandle: selectedBuyerHandle,
      text,
      offerPrice: parsedOffer,
    });
  };

  if (listings.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-[#D4D4CC] bg-white px-6 py-14 text-center">
        <div className="flex h-11 w-11 items-center justify-center rounded-full bg-[#F5F5F2] text-[#5F636E]">
          <Store className="h-5 w-5" />
        </div>
        <h3 className="mt-3 text-sm font-semibold text-[#141518]">
          Waiting for a live listing
        </h3>
        <p className="mt-1 max-w-xs text-xs leading-relaxed text-[#5F636E]">
          Snap an item photo on your phone or click Sell item. Once Googey finishes researching
          and publishes it, you can test buyers messaging it right here.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3.5">
      {/* Listing picker */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-[#141518]">
            Live Carousell listings ({listings.length})
          </span>
          <span className="text-[11px] text-[#5F636E]">Buyer view (Simulator)</span>
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1">
          {listings.map((item) => {
            const active = item.id === activeItem?.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedItemId(item.id)}
                className={`flex shrink-0 items-center gap-2.5 rounded-xl border p-2 pr-3 text-left transition-colors ${
                  active
                    ? 'border-[#141518] bg-[#141518] text-white'
                    : 'border-[#E2E2DC] bg-white text-[#141518] hover:border-[#141518]/35'
                }`}
              >
                {item.image_urls[0] && (
                  <img
                    src={item.image_urls[0]}
                    alt={item.title}
                    className="h-9 w-9 rounded-lg object-cover"
                  />
                )}
                <div className="max-w-[140px]">
                  <div className="truncate text-xs font-semibold">{item.title}</div>
                  <div
                    className={`font-mono-num text-[11px] ${
                      active ? 'text-white/75' : 'text-[#5F636E]'
                    }`}
                  >
                    {formatMoney(item.list_price, item.currency)}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {activeItem && (
        <>
          {/* 1-Click Dynamic Demo Buyer Scenarios */}
          <div className="rounded-2xl border border-[#E2E2DC] bg-white p-3.5">
            <div className="mb-2.5 flex items-center justify-between">
              <span className="text-xs font-semibold text-[#141518]">
                Quick buyer actions
              </span>
              <span className="text-[11px] text-[#5F636E]">
                Tailored to {formatMoney(activeItem.list_price, activeItem.currency)} list
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {presets.map((p) => (
                <button
                  key={p.buyerName}
                  type="button"
                  disabled={sending}
                  onClick={() =>
                    dispatchMessage({
                      buyerName: p.buyerName,
                      buyerHandle: p.buyerHandle,
                      text: p.text,
                      offerPrice: p.offerPrice,
                    })
                  }
                  className="flex flex-col items-start rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/70 p-2.5 text-left transition-colors hover:border-[#141518]/40 hover:bg-white disabled:opacity-50"
                >
                  <div className="flex w-full items-center justify-between gap-1">
                    <span className="text-xs font-semibold text-[#141518]">
                      {p.buyerName}
                    </span>
                    <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-[#5F636E] ring-1 ring-[#E2E2DC]">
                      {p.tag}
                    </span>
                  </div>
                  <span className="font-mono-num mt-1 text-[11px] font-medium text-[#D92B38]">
                    {p.label}
                  </span>
                </button>
              ))}
            </div>
          </div>

          {/* Buyer Chat Window */}
          <div className="flex flex-col overflow-hidden rounded-2xl border border-[#E2E2DC] bg-white">
            {/* Buyer selector bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E2DC] px-3.5 py-2.5">
              <div className="flex items-center gap-1.5">
                <User className="h-3.5 w-3.5 text-[#5F636E]" />
                <span className="text-xs text-[#5F636E]">Acting as</span>
                <input
                  id="sim-buyer-name"
                  name="buyer_name"
                  type="text"
                  value={selectedBuyerName}
                  onChange={(e) => {
                    setSelectedBuyerName(e.target.value);
                    setSelectedBuyerHandle(
                      `@${e.target.value.trim().toLowerCase().replace(/\s+/g, '_') || 'buyer'}`
                    );
                  }}
                  aria-label="Buyer name"
                  className="w-24 rounded-md border border-[#E2E2DC] bg-[#F5F5F2] px-2 py-1 text-xs font-semibold text-[#141518] focus:border-[#141518] focus:bg-white focus:outline-none"
                />
              </div>

              {itemThreads.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {itemThreads.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => {
                        setSelectedBuyerName(t.buyer_name);
                        setSelectedBuyerHandle(t.buyer_handle);
                      }}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                        t.buyer_name.toLowerCase() ===
                        selectedBuyerName.trim().toLowerCase()
                          ? 'bg-[#141518] text-white'
                          : 'bg-[#ECECE8] text-[#5F636E] hover:text-[#141518]'
                      }`}
                    >
                      {t.buyer_name}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Messages */}
            <div className="h-72 space-y-2.5 overflow-y-auto bg-[#F5F5F2]/55 p-3.5">
              {!activeThread || activeThread.messages.length === 0 ? (
                <div className="flex h-full flex-col items-center justify-center text-center">
                  <p className="text-xs font-medium text-[#5F636E]">
                    Tap a quick buyer button above or type an offer as {selectedBuyerName}.
                  </p>
                </div>
              ) : (
                activeThread.messages.map((m) => {
                  // In buyer simulator view, buyer messages sit on the right, seller (Googey) on the left
                  const isBuyer = m.sender === 'buyer';
                  return (
                    <div
                      key={m.id}
                      className={`flex flex-col ${isBuyer ? 'items-end' : 'items-start'}`}
                    >
                      <div
                        className={`max-w-[84%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed ${
                          isBuyer
                            ? 'rounded-tr-sm bg-[#D92B38] text-white'
                            : 'rounded-tl-sm border border-[#E2E2DC] bg-white text-[#141518]'
                        }`}
                      >
                        {m.offer_price != null && (
                          <div
                            className={`font-mono-num mb-1 inline-block rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                              isBuyer
                                ? 'bg-white/20 text-white'
                                : 'bg-[#ECECE8] text-[#141518]'
                            }`}
                          >
                            Offer {formatMoney(m.offer_price, activeItem.currency)}
                          </div>
                        )}
                        <p className="whitespace-pre-wrap">{m.text}</p>
                      </div>
                      <span className="mt-1 px-1 text-[10px] text-[#8E929E]">
                        {isBuyer ? activeThread.buyer_name : 'Seller (Googey)'} ·{' '}
                        {formatClockTime(m.created_at)}
                      </span>
                    </div>
                  );
                })
              )}

              {isAgentReplying && (
                <div className="flex items-center gap-2 text-xs text-[#5F636E]">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#D92B38]" />
                  <span>Googey is replying…</span>
                </div>
              )}
            </div>

            {error && (
              <div className="bg-[#D92B38]/10 px-3.5 py-1.5 text-xs text-[#D92B38]">
                {error}
              </div>
            )}

            {/* Composer */}
            <form
              onSubmit={handleCustomSend}
              className="flex items-center gap-2 border-t border-[#E2E2DC] bg-white p-2.5"
            >
              <input
                id="sim-offer-price"
                name="offer_price"
                type="number"
                min={1}
                step={1}
                value={offerInput}
                onChange={(e) => setOfferInput(e.target.value)}
                placeholder="$ Offer"
                aria-label="Offer price"
                className="font-mono-num w-20 shrink-0 rounded-xl border border-[#E2E2DC] bg-[#F5F5F2] px-2.5 py-2 text-xs text-[#141518] placeholder:text-[#8E929E] focus:border-[#141518] focus:bg-white focus:outline-none"
              />
              <input
                id="sim-buyer-message"
                name="buyer_message"
                type="text"
                value={messageInput}
                onChange={(e) => setMessageInput(e.target.value)}
                placeholder={`Message seller as ${selectedBuyerName}…`}
                className="min-w-0 flex-1 rounded-xl border border-[#E2E2DC] bg-[#F5F5F2] px-3 py-2 text-xs text-[#141518] placeholder:text-[#8E929E] focus:border-[#141518] focus:bg-white focus:outline-none"
              />
              <button
                type="submit"
                disabled={sending || !messageInput.trim()}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#141518] text-white transition-colors hover:bg-[#2A2C32] disabled:opacity-40"
                aria-label="Send buyer message"
              >
                {sending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
              </button>
            </form>
          </div>
        </>
      )}
    </div>
  );
}
