export const ADMIN_API =
  process.env.ADMIN_API_BASE || "http://127.0.0.1:8765";

async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${ADMIN_API}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`API ${path} -> ${res.status}`);
  return (await res.json()) as T;
}

export type OverviewStats = {
  files: number;
  accounts: number;
  battles: number;
  wins: number;
  winrate: number;
  abnormal: number;
  match_reject: number;
  today_games: number;
};

export type DailyPoint = {
  date: string;
  games: number;
  wins: number;
  abnormal: number;
  winrate: number;
};

export type VersionRow = {
  version: string;
  accounts: number;
  games: number;
  wins: number;
  winrate: number;
};

export type RecentBattle = {
  ts: string;
  uid: string;
  mode: string;
  rounds: number;
  dur: number;
  result: string;
  reason: number | null;
  version: string;
  won: boolean;
};

export type Overview = {
  last_sync: string;
  stats: OverviewStats;
  latest_version: string;
  latest_coverage: number;
  daily: DailyPoint[];
  versions: VersionRow[];
  recent: RecentBattle[];
  alerts: { level: string; text: string }[];
};

export type AccountRow = {
  uid: string;
  version: string;
  games: number;
  wins: number;
  losses: number;
  winrate: number;
  abnormal: number;
  not_started: number;
  match_reject: number;
  disconnect: number;
  avg_round: number;
  avg_dur: number;
  modes: Record<string, number>;
  last: string;
  tag: string;
  note: string;
  issue: boolean;
  my_code: string;
  invite: string;
  inviter_uid: number | null;
  risk_level?: string;
  risk_label?: string;
  risk_reasons?: string[];
};

export type AccountsResponse = {
  total_accounts: number;
  filtered: number;
  page: number;
  pages: number;
  per_page: number;
  sort: string;
  order: string;
  versions: string[];
  rows: AccountRow[];
};

export type Promoter = {
  code: string;
  name: string;
  contact: string;
  owner_uid: number | null;
  owner_version: string;
  owner_games: number;
  owner_last: string;
  users: number;
  valid_new: number;
  week_new: number;
  active: number;
  games: number;
  last: string;
  reward: number;
  bound: number;
  qualified: number;
  pending: number;
  direct: number;
  l2: number;
  l3: number;
};

export type DistResponse = {
  cfg: Record<string, unknown>;
  promoters: Promoter[];
  paid: unknown[];
  invites: number;
};

export type AccountDetail = {
  uid: string;
  risk?: { level?: string; label?: string; reasons?: string[] };
  risk_events?: Record<string, unknown>[];
  account: {
    version: string;
    games: number;
    wins: number;
    losses: number;
    abnormal: number;
    match_reject: number;
    disconnect: number;
    not_started: number;
    last: string;
    first: string;
    modes: Record<string, number>;
  };
  notes: { tag: string; note: string };
  invite: {
    my_code: string;
    fill: string;
    inviter_uid: number | null;
    since: string;
  };
  battles: {
    ts: string;
    mode: string;
    rounds: number;
    dur: number;
    result: string;
    reason: number | null;
    won: boolean;
  }[];
  events: { ts: string; type: string; line: string }[];
};

export const getOverview = () => apiGet<Overview>("/api/admin/overview");
export const getAccounts = (qs = "") =>
  apiGet<AccountsResponse>(`/api/admin/accounts?${qs}`);
export const getDist = () => apiGet<DistResponse>("/api/admin/dist");
export const getAccount = (uid: string) =>
  apiGet<AccountDetail | { error: string; uid?: string }>(
    `/api/admin/account?uid=${encodeURIComponent(uid)}`
  );

export type AIResponse = {
  updated: string; total: number; accounts: number; winrate: number;
  avg_rounds: number; avg_dur: number; switch_signal: number;
  anomaly_total: number;
  speed: { faster?: number; slower?: number; unknown?: number };
  switch: {
    eval: number; signal: number; applied: number; signal_rate: number;
    apply_rate: number; sig_winrate: number; sig_n: number;
    nosig_winrate: number; nosig_n: number; skill_rounds: number;
  };
  anomaly: Record<string, number>; risk: Record<string, number>;
  anomaly_winrate: number; anomaly_n: number;
  noanomaly_winrate: number; noanomaly_n: number;
  versions: Record<string, number>; modes: Record<string, number>;
  by_uid: { uid: string; versions: string[]; battles: number; winrate: number;
    faster_pct: number; slower_pct: number; signals: number;
    applied: number; last: string }[];
  latest: { ts: string; uid: string; version: string; mode: string;
    won: boolean; rounds: number; faster: number; slower: number;
    signals: number }[];
};

export type KnowledgeResponse = {
  skills: { moves?: number; effects?: number; tagged?: number; error?: string };
  speed: { total?: number; rows: { id: number; name: string; base: number;
    lo: number | null; hi: number | null; n: number }[]; error?: string };
  risk: { updated?: string; entries: Record<string, unknown>[]; error?: string };
  search: { id: number; name: string; power: number; type_name: string;
    category_name: string; priority: number; tags: string[];
    effects: string }[];
};

export type ReleaseResponse = {
  release: Record<string, unknown>;
  version: string;
  dist_files: { name: string; size: number; mtime: string }[];
  coverage: { latest: string; accounts: number; on_latest: number; pct: number };
  last_publish?: {
    ts?: string;
    version?: string;
    ok?: boolean;
    msg?: string;
    checks?: [string, boolean, string][];
  };
};

export type RiskResponse = {
  cfg: Record<string, unknown>;
  risk: Record<string, unknown>;
  eligible: {
    eligible?: Record<string, string[]>;
    suspicious?: { uid?: string; code?: string; reason?: string }[];
    pending?: { uid?: string; code?: string; reason?: string }[];
    mid_groups?: Record<string, string[]>;
    accounts?: string[];
  };
  auto_flags?: {
    uid: string; level: string; label: string; reasons: string[];
    reject: number; abnormal: number; disconnect: number; last: string;
  }[];
};

export type LogsResponse = {
  total: number; shown: number; q: string;
  rows: { name: string; uid: string; version: string; games: number;
    wins: number; losses: number; abnormal: number;
    match_reject: number; ts: string }[];
};

export type FeedbackResponse = {
  total: number;
  items: { id: number; ts: string; uid: string; version: string;
    category: string; content: string; status: string; source: string }[];
  categories: string[];
};

export const getAI = () => apiGet<AIResponse>("/api/admin/ai");
export const getKnowledge = (q = "") =>
  apiGet<KnowledgeResponse>(`/api/admin/knowledge?q=${encodeURIComponent(q)}`);
export const getRelease = () => apiGet<ReleaseResponse>("/api/admin/release");
export const getRisk = () => apiGet<RiskResponse>("/api/admin/risk");
export type RiskTimelineResponse = {
  updated: string; total: number;
  rows: Record<string, unknown>[];
  kinds: Record<string, number>;
};
export const getRiskTimeline = (uid = "", kind = "", limit = 200) =>
  apiGet<RiskTimelineResponse>(
    `/api/admin/risk_timeline?uid=${encodeURIComponent(uid)}&kind=${encodeURIComponent(kind)}&limit=${limit}`
  );
export const getLogs = (q = "") =>
  apiGet<LogsResponse>(`/api/admin/logs?q=${encodeURIComponent(q)}`);
export const getFeedback = (status = "") =>
  apiGet<FeedbackResponse>(`/api/admin/feedback?status=${encodeURIComponent(status)}`);

export type BoardResponse = {
  files: number; accounts: number; active24: number; zero_games: number;
  games: number; latest_upload: string; last_sync: string;
  versions: { version: string; accounts: number; games: number; wins: number;
    winrate: number; abnormal: number }[];
  accounts_rows: { uid: string; version: string; games: number; wins: number;
    losses: number; winrate: number; abnormal: number;
    match_reject: number; last: string }[];
  files_rows: { name: string; uid: string; games: number; version: string }[];
  recent: { ts: string; uid: string; mode: string; rounds: number;
    dur: number; result: string; won: boolean }[];
};

export type BatchRow = {
  id: number; name: string; version: string; goal: string; started: string;
  pass: string; note: string; status: string;
};

export type EventsResponse = {
  total: number;
  rows: { ts: string; uid: string; type: string; line: string }[];
};

export type ErrorsResponse = {
  total: number; rows: { file: string; line: string }[];
};

export type VersionsResponse = {
  rows: { version: string; games: number; wins: number; losses: number;
    winrate: number; avg_rounds: number; avg_dur: number }[];
};

export const getBoard = () => apiGet<BoardResponse>("/api/admin/board");
export const getBatches = () =>
  apiGet<{ items: BatchRow[] }>("/api/admin/batches");
export const getEvents = (q = "") =>
  apiGet<EventsResponse>(`/api/admin/events?q=${encodeURIComponent(q)}`);
export const getErrors = () => apiGet<ErrorsResponse>("/api/admin/errors");
export const getVersions = () => apiGet<VersionsResponse>("/api/admin/versions");

export type ConfigResponse = {
  config: Record<string, unknown>;
};

export type UsersResponse = {
  enabled: boolean;
  users: { name: string; role: string }[];
};

export type OpsResponse = { total: number; lines: string[] };
export type GuideResponse = { text: string };
export type BackupResponse = { last_restore: string };

export const getConfig = () => apiGet<ConfigResponse>("/api/admin/config");
export const getUsers = () => apiGet<UsersResponse>("/api/admin/users");
export const getOps = () => apiGet<OpsResponse>("/api/admin/ops");
export const getGuide = () => apiGet<GuideResponse>("/api/admin/guide");
export const getBackup = () => apiGet<BackupResponse>("/api/admin/backup");

export type EnvironmentRow = {
  env_id: string;
  level: string;
  label: string;
  mid: string;
  accounts: string[];
  install_ids: string[];
  pub_ips: string[];
  local_ips: string[];
  servers: string[];
  versions: string[];
  games: number;
  wins: number;
  losses: number;
  abnormal: number;
  rejects_total: number;
  enter_rejects: number;
  match_rejects: number;
  anomalies: number;
  bp_fallback: number;
  hp_unknown: number;
  settle_miss: number;
  system_msg: number;
  switches: number;
  first: string;
  last: string;
  reasons: string[];
  pub_ip_hash: string;
  last_pub_ip_hash: string;
  original_level?: string;
  original_label?: string;
  override?: boolean;
  override_note?: string;
};

export type EnvironmentsResponse = {
  updated: string;
  counts: {
    total: number;
    contaminated: number;
    watch: number;
    clean: number;
    allow: number;
    unknown: number;
  };
  rows: EnvironmentRow[];
  shared_ips: Record<string, string[]>;
};

export const getEnvironments = () =>
  apiGet<EnvironmentsResponse>("/api/admin/environments");

export type CooldownRow = {
  uid: string;
  version: string;
  risk_level: string;
  last_kind: string;
  last_ts: string;
  reason: string;
  minutes: number;
  until: string;
  remaining_s: number;
  cleared: boolean;
  cleared_ts: string;
  clear_note: string;
  last: string;
  games: number;
};

export type CooldownsResponse = {
  updated: string;
  rows: CooldownRow[];
  clears: Record<string, { ts: number; note?: string }>;
};

export const getCooldowns = () =>
  apiGet<CooldownsResponse>("/api/admin/cooldowns");
