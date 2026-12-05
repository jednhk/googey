import React, { useEffect, useState } from 'react';
import { Calendar, CalendarCheck, ExternalLink, Layers, MapPin } from 'lucide-react';
import { fetchCalendarSlots } from '../lib/api';
import { formatMoney, formatPickupTime } from '../lib/format';
import type { CalendarSlotsResponse, ItemRecord, PickupRecord } from '../lib/types';

interface PickupScheduleProps {
  pickups: PickupRecord[];
  items: ItemRecord[];
  calendarConnected: boolean;
}

export function PickupSchedule({
  pickups,
  items,
  calendarConnected,
}: PickupScheduleProps) {
  const [slots, setSlots] = useState<CalendarSlotsResponse | null>(null);

  useEffect(() => {
    fetchCalendarSlots(5)
      .then(setSlots)
      .catch(() => {});
  }, [pickups.length]);

  const itemById = new Map(items.map((i) => [i.id, i]));
  const scheduled = pickups.filter((p) => p.status === 'scheduled');
  const batchedCount = scheduled.filter((p) => p.batched_with_pickup_id).length;

  return (
    <div className="space-y-4">
      {/* Calendar status strip */}
      <div className="flex items-center justify-between rounded-2xl border border-[#E2E2DC] bg-white px-4 py-3">
        <div className="flex items-center gap-2.5">
          <Calendar className="h-4 w-4 text-[#5F636E]" />
          <div>
            <div className="text-xs font-semibold text-[#141518]">
              {calendarConnected ? 'Google Calendar connected' : 'Local pickup schedule'}
            </div>
            <div className="text-[11px] text-[#5F636E]">
              {batchedCount > 0
                ? `${batchedCount} pickup${batchedCount > 1 ? 's' : ''} clustered back-to-back`
                : 'Googey batches buyers into adjacent slots automatically'}
            </div>
          </div>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
            calendarConnected
              ? 'bg-[#E8F6F1] text-[#0E7C5B]'
              : 'bg-[#ECECE8] text-[#5F636E]'
          }`}
        >
          {calendarConnected ? 'Synced' : 'Fallback'}
        </span>
      </div>

      {/* Booked pickups */}
      <div className="space-y-2.5">
        <h3 className="text-xs font-semibold text-[#141518]">
          Confirmed pickups ({scheduled.length})
        </h3>
        {scheduled.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[#D4D4CC] bg-white px-5 py-8 text-center">
            <CalendarCheck className="mx-auto h-6 w-6 text-[#8E929E]" />
            <p className="mt-2 text-xs font-medium text-[#141518]">
              No pickups booked yet
            </p>
            <p className="mt-1 text-xs text-[#5F636E]">
              Once a buyer agrees on price and time, Googey books a slot and batches the
              next buyer right beside it.
            </p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {scheduled.map((p) => {
              const item = itemById.get(p.item_id);
              return (
                <div
                  key={p.id}
                  className="rounded-2xl border border-[#E2E2DC] bg-white p-3.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-[#141518]">
                          {p.buyer_name}
                        </span>
                        {p.batched_with_pickup_id && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-[#E8F6F1] px-2 py-0.5 text-[11px] font-semibold text-[#0E7C5B]">
                            <Layers className="h-3 w-3" />
                            <span>Batched</span>
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 truncate text-xs text-[#5F636E]">
                        {item?.title || p.item_id}
                      </p>
                    </div>
                    {p.agreed_price != null && (
                      <span className="font-mono-num shrink-0 text-sm font-semibold text-[#0E7C5B]">
                        {formatMoney(p.agreed_price, item?.currency || 'SGD')}
                      </span>
                    )}
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[#ECECE8] pt-2.5 text-xs text-[#5F636E]">
                    <div className="space-y-0.5">
                      <div className="font-medium text-[#141518]">
                        {formatPickupTime(p.start_time)}
                      </div>
                      <div className="flex items-center gap-1 text-[11px]">
                        <MapPin className="h-3 w-3" />
                        <span>{p.location}</span>
                      </div>
                    </div>
                    {p.calendar_html_link && (
                      <a
                        href={p.calendar_html_link}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-[#E2E2DC] px-2.5 py-1.5 text-xs font-medium text-[#141518] hover:bg-[#F5F5F2]"
                      >
                        <span>Open event</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Suggested batched / free slots */}
      {slots && (slots.recommended_batched_slots.length > 0 || slots.free_slots.length > 0) && (
        <div className="space-y-2">
          <h3 className="text-xs font-semibold text-[#141518]">
            Next open windows
          </h3>
          <div className="flex flex-wrap gap-1.5">
            {slots.recommended_batched_slots.slice(0, 3).map((s) => (
              <span
                key={s.start_time}
                className="inline-flex items-center gap-1 rounded-full bg-[#E8F6F1] px-2.5 py-1 text-[11px] font-medium text-[#0E7C5B]"
              >
                <Layers className="h-3 w-3" />
                <span>{s.label}</span>
              </span>
            ))}
            {slots.free_slots.slice(0, 5).map((s) => (
              <span
                key={s.start_time}
                className="rounded-full border border-[#E2E2DC] bg-white px-2.5 py-1 text-[11px] text-[#5F636E]"
              >
                {s.label}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
