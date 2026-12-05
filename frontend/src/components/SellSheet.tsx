import React, { useEffect, useRef, useState } from 'react';
import { Camera, ImagePlus, Loader2, X } from 'lucide-react';
import { sellItem } from '../lib/api';
import type { ItemRecord } from '../lib/types';

interface SellSheetProps {
  open: boolean;
  onClose: () => void;
  onSubmitted: (item: ItemRecord) => void;
}

const QUICK_NOTES = [
  'Like new, barely used',
  'No box, works great',
  'Open to slight nego for fast deal',
];

export function SellSheet({ open, onClose, onSubmitted }: SellSheetProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<string[]>([]);
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);

  const cameraInputRef = useRef<HTMLInputElement | null>(null);
  const galleryInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const urls = files.map((f) => URL.createObjectURL(f));
    setPreviews(urls);
    return () => {
      urls.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [files]);

  useEffect(() => {
    if (!open) {
      setError(null);
      setDragOver(false);
    }
  }, [open]);

  if (!open) return null;

  const addFiles = (incoming: FileList | File[] | null) => {
    if (!incoming) return;
    const arr = Array.from(incoming).filter((f) => f.type.startsWith('image/'));
    if (arr.length === 0) return;
    setFiles((prev) => [...prev, ...arr].slice(0, 6));
    setError(null);
  };

  const removeFile = (idx: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (files.length === 0) {
      setError('Snap or choose at least one photo first.');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const { item } = await sellItem(files, note);
      setFiles([]);
      setNote('');
      onSubmitted(item);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start listing run.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-[#141518]/45 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Sell item"
        className="w-full max-w-lg rounded-t-2xl border border-[#E2E2DC] bg-white shadow-2xl sm:rounded-2xl"
      >
        <div className="flex items-center justify-between border-b border-[#E2E2DC] px-5 py-4">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-[#141518]">
              Sell an item
            </h2>
            <p className="text-xs text-[#5F636E]">
              Snap a photo — Googey researches prices and lists it for you.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="flex h-8 w-8 items-center justify-center rounded-full text-[#5F636E] transition-colors hover:bg-[#ECECE8] hover:text-[#141518]"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          {/* Hidden native camera + gallery file inputs */}
          <input
            ref={cameraInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            className="hidden"
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <input
            ref={galleryInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />

          {/* Photo capture / drop zone */}
          {previews.length === 0 ? (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                addFiles(e.dataTransfer.files);
              }}
              className={`rounded-xl border border-dashed p-5 text-center transition-colors ${
                dragOver
                  ? 'border-[#D92B38] bg-[#D92B38]/5'
                  : 'border-[#D4D4CC] bg-[#F5F5F2]'
              }`}
            >
              <div className="grid grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => cameraInputRef.current?.click()}
                  className="flex flex-col items-center justify-center gap-2 rounded-xl bg-[#D92B38] px-4 py-5 text-sm font-semibold text-white transition-colors hover:bg-[#C1222E] active:scale-[0.99]"
                >
                  <Camera className="h-6 w-6" />
                  <span>Take photo</span>
                </button>
                <button
                  type="button"
                  onClick={() => galleryInputRef.current?.click()}
                  className="flex flex-col items-center justify-center gap-2 rounded-xl border border-[#E2E2DC] bg-white px-4 py-5 text-sm font-semibold text-[#141518] transition-colors hover:bg-[#ECECE8]/60 active:scale-[0.99]"
                >
                  <ImagePlus className="h-6 w-6 text-[#5F636E]" />
                  <span>Choose photo</span>
                </button>
              </div>
              <p className="mt-3 text-xs text-[#5F636E]">
                Or drag and drop item photos here (up to 6)
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="grid grid-cols-3 gap-2.5">
                {previews.map((src, idx) => (
                  <div
                    key={src}
                    className="relative aspect-square overflow-hidden rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]"
                  >
                    <img
                      src={src}
                      alt={`Item photo ${idx + 1}`}
                      className="h-full w-full object-cover"
                    />
                    <button
                      type="button"
                      onClick={() => removeFile(idx)}
                      className="absolute right-1.5 top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-[#141518]/80 text-white hover:bg-[#141518]"
                      aria-label="Remove photo"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
                {previews.length < 6 && (
                  <button
                    type="button"
                    onClick={() => cameraInputRef.current?.click()}
                    className="flex aspect-square flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-[#D4D4CC] bg-[#F5F5F2] text-xs font-medium text-[#5F636E] hover:border-[#141518]/40 hover:text-[#141518]"
                  >
                    <Camera className="h-5 w-5" />
                    <span>Add photo</span>
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Optional quick note / floor constraint */}
          <div className="space-y-2">
            <label
              htmlFor="sell-note"
              className="block text-xs font-medium text-[#5F636E]"
            >
              Notes or price floor (optional)
            </label>
            <textarea
              id="sell-note"
              rows={2}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g. Used 6 months, no box, don't go below $120"
              className="w-full resize-none rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/60 px-3.5 py-2.5 text-sm text-[#141518] placeholder:text-[#8E929E] focus:border-[#141518] focus:bg-white focus:outline-none"
            />
            <div className="flex flex-wrap gap-1.5">
              {QUICK_NOTES.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() =>
                    setNote((prev) =>
                      prev.trim() ? `${prev.trim()}, ${chip.toLowerCase()}` : chip
                    )
                  }
                  className="rounded-full border border-[#E2E2DC] bg-white px-2.5 py-1 text-xs text-[#5F636E] transition-colors hover:border-[#141518]/30 hover:text-[#141518]"
                >
                  + {chip}
                </button>
              ))}
            </div>
          </div>

          {error && (
            <p className="rounded-lg bg-[#D92B38]/10 px-3 py-2 text-xs font-medium text-[#D92B38]">
              {error}
            </p>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-1">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="rounded-xl px-4 py-2.5 text-sm font-medium text-[#5F636E] hover:bg-[#ECECE8]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || files.length === 0}
              className="inline-flex items-center gap-2 rounded-xl bg-[#141518] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#2A2C32] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Starting run…</span>
                </>
              ) : (
                <span>List it</span>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
