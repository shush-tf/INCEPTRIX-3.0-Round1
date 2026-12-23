export type ThemeMode = 'light' | 'dark';

export type ActionBand =
  | 'FREEZE_RECOMMENDED'
  | 'TARGETED_LIEN'
  | 'CONTEXTUAL_MFA'
  | 'ENHANCED_MONITORING'
  | 'MONITOR'
  | 'CLEAR'
  | string;

export interface ShapReason {
  feature: string;
  contribution: number;
  display_value: string;
}

export interface CycleFlag {
  cycle_id: string;
  path: string[];
  banks_traversed: string[];
  value_conservation_ratio: number | null;
  total_elapsed_sec: number | null;
  summary: string;
}

export interface AlertItem {
  ring_id: string;
  typology: string;
  account_count: number;
  banks: string[];
  disputed_flow_inr: number;
  median_dwell_time_sec: number;
  max_taint_share: number;
  risk_score: number;
  priority_score: number;
  community_id: number;
  cycle_count: number;
  action_band: ActionBand;
}

export interface AlertsResponse {
  data_source: 'live' | 'mock';
  generated_at_iso: string;
  total_rings: number;
  alerts: AlertItem[];
}

export interface EnrichedAccount {
  account_id: string;
  bank_id: string;
  first_seen_iso: string;
  chronological_rank: number;
  is_external_stub: boolean;
  role_hint: string;
  risk_score: number;
  haircut_tainted_inr: number;
  fifo_tainted_inr: number;
  account_balance_inr: number;
  taint_share: number;
  action_band: ActionBand;
  top_shap_reasons: ShapReason[];
}

export interface TransactionEdge {
  tx_id: string;
  timestamp_iso: string;
  sender_id: string;
  sender_bank: string;
  receiver_id: string;
  receiver_bank: string;
  amount_inr: number;
  rail: string;
  hop_delta_sec: number;
  is_cross_bank: boolean;
  is_external_stub_edge: boolean;
  stub_side: 'sender' | 'receiver' | null;
}

export interface RingMetrics {
  risk_score: number;
  disputed_flow_inr: number;
  median_dwell_time_sec: number;
  max_taint_share: number;
  priority_score: number;
  action_band: ActionBand;
  account_count: number;
  bank_count: number;
  edge_count: number;
  cycle_count: number;
}

export interface SiloContext {
  active: boolean;
  silo_bank: string | null;
  total_edges: number;
  visible_edges: number;
  total_accounts: number;
  visible_accounts: number;
  total_flow_inr: number;
  visible_flow_inr: number;
  visibility_loss_pct: number;
}

export interface RingDetail {
  data_source: 'live' | 'mock';
  ring_id: string;
  typology: string;
  community_id: number;
  cycle_flags: CycleFlag[];
  banks: string[];
  all_banks: string[];
  accounts: EnrichedAccount[];
  edges: TransactionEdge[];
  ring_metrics: RingMetrics;
  top_shap_reasons: ShapReason[];
  silo_context: SiloContext;
}

export interface ExportResponse {
  ring_id: string;
  generated_at_iso: string;
  sha256_checksum: string;
  narrative_text: string;
  audit_trail_snapshot: Record<string, unknown>;
}

export type SimulationStage =
  | 'idle'
  | 'generating_data'
  | 'running_pulsegraph'
  | 'scoring'
  | 'error'
  | string;

export interface SimulateStatusResponse {
  seed: number;
  running: boolean;
  stage: SimulationStage;
  last_run_iso: string | null;
  last_error: string | null;
}

export interface SimulateResponse {
  status: string;
  seed: number;
  data_source: 'live' | 'mock';
  generated_at_iso: string;
  ring_count: number;
  high_risk_count: number;
  cycle_ring_count: number;
  elapsed_sec: number;
}
