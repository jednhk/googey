export type ItemStatus =
  | 'researching'
  | 'listed'
  | 'negotiating'
  | 'reserved'
  | 'sold'
  | 'cancelled';

export interface PriceComp {
  source: string;
  title: string;
  price: number;
  currency: string;
  url?: string | null;
  condition?: string | null;
}

export interface ItemRecord {
  id: string;
  title: string;
  description: string;
  category: string;
  condition: string;
  currency: string;
  list_price: number | null;
  target_price: number | null;
  floor_price: number | null;
  negotiation_notes: string;
  comps: PriceComp[];
  image_urls: string[];
  image_paths: string[];
  status: ItemStatus;
  external_listing_id: string | null;
  external_url: string | null;
  marketplace: string;
  created_at: string;
  updated_at: string;
}

export interface BuyerMessage {
  id: string;
  thread_id: string;
  sender: 'buyer' | 'agent' | 'owner' | 'system';
  text: string;
  offer_price: number | null;
  created_at: string;
}

export type ThreadStatus =
  | 'active'
  | 'offer_pending'
  | 'escalated'
  | 'scheduled'
  | 'accepted'
  | 'declined'
  | 'closed';

export interface BuyerThread {
  id: string;
  item_id: string;
  buyer_name: string;
  buyer_handle: string;
  status: ThreadStatus;
  latest_offer: number | null;
  agreed_price: number | null;
  external_thread_id: string | null;
  messages: BuyerMessage[];
  created_at: string;
  updated_at: string;
}

export interface EscalationRecord {
  id: string;
  item_id: string | null;
  thread_id: string | null;
  kind:
    | 'below_floor_offer'
    | 'ambiguous_request'
    | 'captcha_or_login'
    | 'schedule_conflict'
    | 'approval'
    | 'info';
  title: string;
  summary: string;
  recommended_action: string;
  options: string[];
  status: 'pending' | 'resolved';
  resolution: string | null;
  resolution_note: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface PickupRecord {
  id: string;
  item_id: string;
  thread_id: string;
  buyer_name: string;
  agreed_price: number | null;
  start_time: string;
  end_time: string;
  location: string;
  calendar_event_id: string | null;
  calendar_html_link: string | null;
  batched_with_pickup_id: string | null;
  status: 'scheduled' | 'completed' | 'cancelled';
  created_at: string;
}

export interface ActivityEvent {
  id: string;
  run_id: string | null;
  type: string;
  title: string;
  detail: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  channel: 'web' | 'telegram' | 'voice';
  text: string;
  image_urls: string[];
  created_at: string;
}

export interface ActiveRun {
  run_id: string;
  kind: string;
  summary: string;
  scope_key?: string;
  started_at: string;
}

export interface DashboardState {
  marketplace_mode: 'simulator' | 'carousell_chrome' | string;
  calendar_connected: boolean;
  telegram_connected: boolean;
  mcp_public_url: string;
  items: ItemRecord[];
  threads: BuyerThread[];
  escalations: EscalationRecord[];
  pickups: PickupRecord[];
  chat_history: ChatMessage[];
  activity: ActivityEvent[];
  active_runs: ActiveRun[];
}

export interface CalendarSlot {
  start_time: string;
  end_time: string;
  label: string;
  batched_candidate: boolean;
  batched_with_pickup_id: string | null;
  batched_note: string;
}

export interface CalendarSlotsResponse {
  source: 'google_calendar' | 'local_fallback' | string;
  timezone: string;
  busy_events: Array<{ start_time: string; end_time: string; summary: string }>;
  recommended_batched_slots: CalendarSlot[];
  free_slots: CalendarSlot[];
}

export interface ToastNotice {
  id: string;
  title: string;
  detail?: string;
  tone: 'neutral' | 'success' | 'warning';
  itemId?: string;
}
