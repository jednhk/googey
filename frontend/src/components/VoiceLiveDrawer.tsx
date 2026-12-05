import React, { useEffect, useRef, useState } from 'react';
import {
  Camera,
  CameraOff,
  CheckCircle2,
  Loader2,
  Mic,
  MicOff,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  Video,
  X,
} from 'lucide-react';
import { buildWsUrl } from '../lib/api';

interface VoiceLiveDrawerProps {
  open: boolean;
  onClose: () => void;
}

interface TranscriptLine {
  id: string;
  role: 'user' | 'assistant';
  text: string;
}

interface StagedPhoto {
  url: string;
  angle: string;
}

const TOOL_LABELS: Record<string, string> = {
  snap_photo: 'Snapping crisp photo…',
  start_listing_agent: 'Dispatching seller agent pod…',
  clear_snapped_photos: 'Clearing staged photos…',
  get_dashboard_summary: 'Checking active sales & pickups…',
  resolve_escalation: 'Sending your decision to buyer…',
  delegate_to_managed_agent: 'Running background task…',
};

function downsampleTo16k(float32: Float32Array, sampleRate: number): Int16Array {
  const ratio = sampleRate / 16000;
  const outLength = Math.max(1, Math.floor(float32.length / ratio));
  const out = new Int16Array(outLength);
  for (let i = 0; i < outLength; i++) {
    const idx = Math.min(float32.length - 1, Math.floor(i * ratio));
    const s = Math.max(-1, Math.min(1, float32[idx]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToInt16(b64: string): Int16Array {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Int16Array(bytes.buffer);
}

export function VoiceLiveDrawer({ open, onClose }: VoiceLiveDrawerProps) {
  const [connected, setConnected] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [status, setStatus] = useState<string>('idle');
  const [toolName, setToolName] = useState<string | null>(null);
  const [cameraOn, setCameraOn] = useState(false);
  const [facingMode, setFacingMode] = useState<'environment' | 'user'>('environment');
  const [shutterFlash, setShutterFlash] = useState(false);
  const [stagedPhotos, setStagedPhotos] = useState<StagedPhoto[]>([]);
  const [dispatchedNotice, setDispatchedNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [transcripts, setTranscripts] = useState<TranscriptLine[]>([]);
  const [textInput, setTextInput] = useState('');

  const wsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const nextPlayTimeRef = useRef<number>(0);
  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([]);
  const micStreamRef = useRef<MediaStream | null>(null);
  const videoStreamRef = useRef<MediaStream | null>(null);
  const videoElRef = useRef<HTMLVideoElement | null>(null);
  const frameTimerRef = useRef<number | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [transcripts]);

  const stopPlayback = () => {
    activeSourcesRef.current.forEach((src) => {
      try {
        src.stop();
      } catch {
        // ignore
      }
    });
    activeSourcesRef.current = [];
    if (playbackCtxRef.current) {
      nextPlayTimeRef.current = playbackCtxRef.current.currentTime;
    }
  };

  const playPcmChunk = (b64: string, sampleRate = 24000) => {
    if (!playbackCtxRef.current) {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      playbackCtxRef.current = new AudioCtx();
      nextPlayTimeRef.current = playbackCtxRef.current.currentTime;
    }
    const ctx = playbackCtxRef.current;
    if (ctx.state === 'suspended') {
      ctx.resume().catch(() => {});
    }
    const pcm16 = base64ToInt16(b64);
    const buffer = ctx.createBuffer(1, pcm16.length, sampleRate);
    const ch = buffer.getChannelData(0);
    for (let i = 0; i < pcm16.length; i++) {
      ch[i] = pcm16[i] / 32768;
    }
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    const startAt = Math.max(ctx.currentTime, nextPlayTimeRef.current);
    src.start(startAt);
    nextPlayTimeRef.current = startAt + buffer.duration;
    activeSourcesRef.current.push(src);
    src.onended = () => {
      activeSourcesRef.current = activeSourcesRef.current.filter((s) => s !== src);
    };
  };

  const captureVideoFrameB64 = (maxDim: number, quality: number): string | null => {
    const video = videoElRef.current;
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) return null;
    const scale = Math.min(1, maxDim / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL('image/jpeg', quality);
    return dataUrl.split(',')[1] || null;
  };

  const triggerShutterFlash = () => {
    setShutterFlash(true);
    window.setTimeout(() => setShutterFlash(false), 200);
  };

  const stopCamera = () => {
    if (frameTimerRef.current) {
      window.clearInterval(frameTimerRef.current);
      frameTimerRef.current = null;
    }
    videoStreamRef.current?.getTracks().forEach((t) => t.stop());
    videoStreamRef.current = null;
    setCameraOn(false);
  };

  // Attach active MediaStream reliably once <video> mounts (crucial on iOS Safari)
  useEffect(() => {
    if (cameraOn && videoElRef.current && videoStreamRef.current) {
      videoElRef.current.srcObject = videoStreamRef.current;
      videoElRef.current.play().catch(() => {});
    }
  }, [cameraOn, facingMode]);

  const startCamera = async (facing: 'environment' | 'user') => {
    stopCamera();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: facing },
          width: { ideal: 1280 },
          height: { ideal: 960 },
        },
      });
      videoStreamRef.current = stream;
      setFacingMode(facing);
      setCameraOn(true);

      frameTimerRef.current = window.setInterval(() => {
        const ws = wsRef.current;
        if (!ws || ws.readyState !== WebSocket.OPEN) return;
        const b64 = captureVideoFrameB64(640, 0.7);
        if (b64) {
          ws.send(JSON.stringify({ type: 'video', data: b64 }));
        }
      }, 1000);
    } catch (err) {
      setError(
        err instanceof Error
          ? `Camera unavailable: ${err.message}`
          : 'Camera permission denied.'
      );
    }
  };

  const stopSession = () => {
    stopCamera();
    stopPlayback();
    wsRef.current?.close();
    wsRef.current = null;
    micStreamRef.current?.getTracks().forEach((t) => t.stop());
    micStreamRef.current = null;
    audioCtxRef.current?.close().catch(() => {});
    audioCtxRef.current = null;
    playbackCtxRef.current?.close().catch(() => {});
    playbackCtxRef.current = null;
    setConnected(false);
    setConnecting(false);
    setStatus('idle');
    setToolName(null);
    setStagedPhotos([]);
  };

  useEffect(() => {
    if (!open) {
      stopSession();
      setTranscripts([]);
      setDispatchedNotice(null);
      setError(null);
    }
    return () => {
      stopSession();
    };
  }, [open]);

  const appendTranscript = (role: 'user' | 'assistant', chunk: string) => {
    const clean = chunk;
    if (!clean) return;
    setTranscripts((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.role === role) {
        const merged = [...prev];
        merged[merged.length - 1] = { ...last, text: last.text + clean };
        return merged;
      }
      return [...prev.slice(-24), { id: `${Date.now()}-${Math.random()}`, role, text: clean }];
    });
  };

  const startSession = async (withVideo: boolean) => {
    setError(null);
    setConnecting(true);
    setStatus('connecting');
    setDispatchedNotice(null);

    // Unlock BOTH playback and mic capture AudioContexts synchronously inside the tap gesture
    // (critical on iOS Safari, which suspends AudioContexts created inside async callbacks).
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    try {
      if (!playbackCtxRef.current) {
        playbackCtxRef.current = new AudioCtx();
        nextPlayTimeRef.current = playbackCtxRef.current.currentTime;
      }
      if (playbackCtxRef.current.state === 'suspended') {
        playbackCtxRef.current.resume().catch(() => {});
      }
      if (!audioCtxRef.current) {
        audioCtxRef.current = new AudioCtx();
      }
      if (audioCtxRef.current.state === 'suspended') {
        audioCtxRef.current.resume().catch(() => {});
      }
    } catch {
      // fallback on open
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      micStreamRef.current = stream;

      if (withVideo) {
        await startCamera('environment');
      }

      const ws = new WebSocket(buildWsUrl('/ws/voice'));
      wsRef.current = ws;

      ws.onopen = () => {
        setConnected(true);
        setConnecting(false);
        setStatus('listening');

        const ctx = audioCtxRef.current || new AudioCtx();
        audioCtxRef.current = ctx;
        if (ctx.state === 'suspended') {
          ctx.resume().catch(() => {});
        }
        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(4096, 1, 1);
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;
        processor.onaudioprocess = (ev) => {
          if (ws.readyState !== WebSocket.OPEN) return;
          const pcm = downsampleTo16k(ev.inputBuffer.getChannelData(0), ctx.sampleRate);
          const b64 = bytesToBase64(new Uint8Array(pcm.buffer));
          ws.send(JSON.stringify({ type: 'audio', data: b64 }));
        };
        source.connect(processor);
        processor.connect(silentGain);
        silentGain.connect(ctx.destination);
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'audio' && msg.data) {
            playPcmChunk(msg.data, msg.sample_rate || 24000);
          } else if (msg.type === 'interrupted') {
            stopPlayback();
          } else if (msg.type === 'status') {
            setStatus(msg.state || 'listening');
            setToolName(msg.tool_name || null);
          } else if (msg.type === 'capture_photo') {
            // Gemini decided to snap a crisp high-res photo from the live camera!
            triggerShutterFlash();
            const hiResB64 = captureVideoFrameB64(1600, 0.86);
            if (ws.readyState === WebSocket.OPEN) {
              ws.send(
                JSON.stringify({
                  type: 'captured_photo',
                  request_id: msg.request_id,
                  angle: msg.angle || 'front',
                  data: hiResB64,
                })
              );
            }
          } else if (msg.type === 'photo_snapped') {
            if (Array.isArray(msg.photos)) {
              setStagedPhotos(msg.photos);
            }
          } else if (msg.type === 'photos_cleared') {
            setStagedPhotos([]);
          } else if (msg.type === 'photos_dispatched') {
            setStagedPhotos([]);
            setDispatchedNotice(
              `Dispatched seller pod for ${msg.item_name || 'item'} (${msg.count || 0} photo${
                msg.count === 1 ? '' : 's'
              })`
            );
            window.setTimeout(() => setDispatchedNotice(null), 5000);
          } else if (msg.type === 'transcript' && msg.text) {
            appendTranscript(msg.role === 'user' ? 'user' : 'assistant', msg.text);
          } else if (msg.type === 'error') {
            setError(msg.message || 'Voice bridge error');
          }
        } catch {
          // ignore malformed event
        }
      };

      ws.onerror = () => {
        setError('Could not connect to Gemini Live session.');
        setConnecting(false);
      };

      ws.onclose = () => {
        setConnected(false);
        setConnecting(false);
        setStatus('idle');
      };
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Microphone access is required for Gemini Live.'
      );
      setConnecting(false);
      setStatus('idle');
    }
  };

  const handleManualSnap = () => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || !cameraOn) return;
    triggerShutterFlash();
    const hiResB64 = captureVideoFrameB64(1600, 0.86);
    if (hiResB64) {
      ws.send(
        JSON.stringify({
          type: 'captured_photo',
          angle: `shot_${stagedPhotos.length + 1}`,
          data: hiResB64,
        })
      );
    }
  };

  const handleClearStaged = () => {
    const ws = wsRef.current;
    setStagedPhotos([]);
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'clear_staged' }));
    }
  };

  const sendTextPrompt = (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim() || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      return;
    }
    const text = textInput.trim();
    wsRef.current.send(JSON.stringify({ type: 'text', text }));
    appendTranscript('user', `${text} `);
    setTextInput('');
  };

  if (!open) return null;

  const statusLabel =
    status === 'tool_running' && toolName
      ? TOOL_LABELS[toolName] || `Running ${toolName}…`
      : status === 'thinking'
        ? 'Thinking…'
        : status === 'connecting'
          ? 'Connecting…'
          : connected
            ? 'Listening live'
            : 'Ready';

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-[#141518]/55 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Gemini 4 Live room sweep"
        className="flex max-h-[94dvh] w-full max-w-lg flex-col overflow-hidden rounded-t-2xl border border-[#E2E2DC] bg-white shadow-2xl sm:rounded-2xl"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#E2E2DC] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span
              className={`flex h-8 w-8 items-center justify-center rounded-xl ${
                connected ? 'bg-[#D92B38] text-white' : 'bg-[#141518] text-white'
              }`}
            >
              <Sparkles className="h-4 w-4" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-[#141518]">
                Gemini 4 Live
              </h2>
              <p className="text-[11px] text-[#5F636E]">
                Show items on camera to snap &amp; list, or ask for a rundown.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-full text-[#5F636E] hover:bg-[#ECECE8]"
            aria-label="Close live drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable content */}
        <div className="flex-1 space-y-3.5 overflow-y-auto p-4 sm:p-5">
          {/* Live Video Viewfinder */}
          {cameraOn && (
            <div className="relative overflow-hidden rounded-2xl border border-[#E2E2DC] bg-[#141518]">
              <video
                ref={videoElRef}
                muted
                playsInline
                autoPlay
                className="aspect-[4/3] w-full object-cover"
              />
              {/* Shutter flash overlay */}
              {shutterFlash && (
                <div className="pointer-events-none absolute inset-0 bg-white/85 transition-opacity" />
              )}

              {/* Live status overlay pill */}
              <div className="absolute left-3 top-3 flex items-center gap-1.5 rounded-full bg-[#141518]/75 px-3 py-1 text-[11px] font-medium text-white backdrop-blur-sm">
                <span className="h-2 w-2 rounded-full bg-[#D92B38] animate-live-dot" />
                <span>{statusLabel}</span>
              </div>

              {/* Camera controls overlay */}
              <div className="absolute bottom-3 right-3 flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleManualSnap}
                  className="inline-flex items-center gap-1.5 rounded-full bg-white/95 px-3 py-1.5 text-xs font-semibold text-[#141518] shadow-sm active:scale-95"
                >
                  <Camera className="h-3.5 w-3.5 text-[#D92B38]" />
                  <span>Snap</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    startCamera(facingMode === 'environment' ? 'user' : 'environment')
                  }
                  className="flex h-8 w-8 items-center justify-center rounded-full bg-[#141518]/75 text-white backdrop-blur-sm"
                  aria-label="Flip camera"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          {/* Dispatched seller pod banner */}
          {dispatchedNotice && (
            <div className="flex items-center gap-2 rounded-xl border border-[#0E7C5B]/25 bg-[#E8F6F1] px-3.5 py-2.5 text-xs font-medium text-[#0E7C5B]">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{dispatchedNotice}</span>
            </div>
          )}

          {/* Staged Photos Strip */}
          {stagedPhotos.length > 0 && (
            <div className="rounded-xl border border-[#E2E2DC] bg-[#F5F5F2] p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-semibold text-[#141518]">
                  Snapped for current item ({stagedPhotos.length})
                </span>
                <button
                  type="button"
                  onClick={handleClearStaged}
                  className="inline-flex items-center gap-1 text-[11px] text-[#5F636E] hover:text-[#D92B38]"
                >
                  <Trash2 className="h-3 w-3" />
                  <span>Clear</span>
                </button>
              </div>
              <div className="flex gap-2 overflow-x-auto">
                {stagedPhotos.map((p, idx) => (
                  <div
                    key={`${p.url}-${idx}`}
                    className="relative h-16 w-16 shrink-0 overflow-hidden rounded-lg border border-[#E2E2DC] bg-white"
                  >
                    <img
                      src={p.url}
                      alt={p.angle}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute inset-x-0 bottom-0 truncate bg-[#141518]/70 px-1 py-0.5 text-center text-[9px] font-medium text-white">
                      {p.angle}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Start / Active Session Control Bar */}
          {!connected ? (
            <div className="space-y-2.5 rounded-2xl bg-[#F5F5F2] p-4">
              <p className="text-xs leading-relaxed text-[#5F636E]">
                Point your phone camera at items around your room and talk naturally. Gemini
                snaps crisp photos, asks quick follow-ups, and spawns parallel seller agents
                in the background.
              </p>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button
                  type="button"
                  disabled={connecting}
                  onClick={() => startSession(true)}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#D92B38] px-4 py-3 text-xs font-semibold text-white transition-colors hover:bg-[#C1222E] disabled:opacity-50"
                >
                  {connecting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Video className="h-4 w-4" />
                  )}
                  <span>Start Video + Voice</span>
                </button>
                <button
                  type="button"
                  disabled={connecting}
                  onClick={() => startSession(false)}
                  className="inline-flex items-center justify-center gap-2 rounded-xl border border-[#E2E2DC] bg-white px-4 py-3 text-xs font-semibold text-[#141518] transition-colors hover:bg-[#ECECE8]/60 disabled:opacity-50"
                >
                  <Mic className="h-4 w-4 text-[#D92B38]" />
                  <span>Voice Rundown Only</span>
                </button>
              </div>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-3 rounded-2xl bg-[#F5F5F2] px-4 py-3">
              <div className="flex min-w-0 items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#D92B38] text-white">
                  {status === 'tool_running' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Mic className="h-4 w-4" />
                  )}
                </div>
                <div className="min-w-0">
                  <div className="truncate text-xs font-semibold text-[#141518]">
                    {statusLabel}
                  </div>
                  <div className="text-[11px] text-[#5F636E]">
                    Say &ldquo;sell this&rdquo; or &ldquo;give me a rundown&rdquo;
                  </div>
                </div>
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    cameraOn ? stopCamera() : startCamera(facingMode)
                  }
                  className={`flex h-9 w-9 items-center justify-center rounded-xl border transition-colors ${
                    cameraOn
                      ? 'border-[#141518] bg-[#141518] text-white'
                      : 'border-[#E2E2DC] bg-white text-[#141518]'
                  }`}
                  aria-label="Toggle live camera"
                >
                  {cameraOn ? (
                    <CameraOff className="h-4 w-4" />
                  ) : (
                    <Camera className="h-4 w-4" />
                  )}
                </button>
                <button
                  type="button"
                  onClick={stopSession}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-[#ECECE8] px-3.5 text-xs font-semibold text-[#141518] hover:bg-[#DFDFD8]"
                >
                  <MicOff className="h-3.5 w-3.5" />
                  <span>End</span>
                </button>
              </div>
            </div>
          )}

          {error && (
            <p className="rounded-xl bg-[#D92B38]/10 px-3 py-2 text-xs text-[#D92B38]">
              {error}
            </p>
          )}

          {/* Transcript stream */}
          <div className="h-40 space-y-2 overflow-y-auto rounded-xl border border-[#E2E2DC] bg-[#F5F5F2]/60 p-3">
            {transcripts.length === 0 ? (
              <p className="pt-10 text-center text-xs text-[#8E929E]">
                {connected
                  ? 'Listening — show an item to the camera or ask what is outstanding.'
                  : 'Live conversation transcripts appear here.'}
              </p>
            ) : (
              transcripts.map((t) => (
                <div
                  key={t.id}
                  className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-3 py-1.5 text-xs leading-relaxed ${
                      t.role === 'user'
                        ? 'rounded-tr-sm bg-[#141518] text-white'
                        : 'rounded-tl-sm border border-[#E2E2DC] bg-white text-[#141518]'
                    }`}
                  >
                    {t.text}
                  </div>
                </div>
              ))
            )}
            <div ref={transcriptEndRef} />
          </div>

          {connected && (
            <form onSubmit={sendTextPrompt} className="flex gap-2">
              <input
                id="live-text-prompt"
                name="live_text"
                type="text"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder="Or type to Gemini Live…"
                className="flex-1 rounded-xl border border-[#E2E2DC] bg-[#F5F5F2] px-3 py-2 text-xs focus:border-[#141518] focus:bg-white focus:outline-none"
              />
              <button
                type="submit"
                className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#141518] text-white"
                aria-label="Send text to Gemini Live"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
