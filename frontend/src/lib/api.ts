export interface HealthStatus {
  status: string;
  app: string;
  gemini_configured: boolean;
  smtp_configured: boolean;
  scheduler_enabled: boolean;
}

export interface SubscriptionPayload {
  email: string;
  topic: string;
  keywords: string[];
  preferred_domains: string[];
  sources: string[];
  language: string;
  day_of_week: number;
  preferred_time: string;
  timezone: string;
  lead_minutes: number;
  max_articles: number;
  lookback_days: number;
}

export interface SubscriptionResponse extends SubscriptionPayload {
  id: number;
  access_token: string;
  manage_token: string;
  is_active: boolean;
  is_confirmed: boolean;
  /** True on signup when tokens were withheld and sent by e-mail (double opt-in). */
  confirmation_required: boolean;
  digest_url: string;
  manage_url: string;
  created_at: string;
  updated_at: string;
}

export interface PublicSubscriptionInfo {
  topic: string;
  keywords: string[];
  sources: string[];
  language: string;
  day_of_week: number;
  preferred_time: string;
  timezone: string;
  is_active: boolean;
  access_token: string;
}

export interface ArticleSummary {
  id: number;
  article_hash: string;
  title: string;
  authors: string[];
  journal: string | null;
  published_date: string | null;
  doi: string | null;
  canonical_url: string;
  source_platform: string;
  verification_status: string;
  bibliographic_reference: string;
  executive_summary: string;
  problem_statement: string;
  methodology: string;
  key_findings: string[];
  limitations_and_impact: string;
  relevance_to_topic: string;
  relevance_score: number;
  grounding_urls: string[];
}

export interface WeeklyDigestSummaryItem {
  id: number;
  week_key: string;
  is_manual: boolean;
  period_start: string;
  period_end: string;
  status: string;
  article_count: number;
  email_status: string;
  email_sent_at: string | null;
  created_at: string;
}

export interface WeeklyDigestDetail extends WeeklyDigestSummaryItem {
  executive_overview: string;
  error_message: string | null;
  articles: ArticleSummary[];
}

export interface DigestPageData {
  subscription: PublicSubscriptionInfo;
  available_weeks: WeeklyDigestSummaryItem[];
  selected_digest: WeeklyDigestDetail | null;
  total_sent_articles: number;
}

export interface TriggerCurationResponse {
  digest: WeeklyDigestDetail;
  email_dispatched: boolean;
  email_message: string;
}

export const DAY_OPTIONS = [
  { value: 0, label: "Segunda-feira" },
  { value: 1, label: "Terça-feira" },
  { value: 2, label: "Quarta-feira" },
  { value: 3, label: "Quinta-feira" },
  { value: 4, label: "Sexta-feira" },
  { value: 5, label: "Sábado" },
  { value: 6, label: "Domingo" },
];

export const SOURCE_OPTIONS: Array<{
  id: string;
  label: string;
  desc: string;
}> = [
  { id: "openalex", label: "OpenAlex", desc: "Base aberta global multidisciplinar com DOI e periódicos" },
  {
    id: "semantic_scholar",
    label: "Semantic Scholar",
    desc: "Grafo acadêmico multidisciplinar da AllenAI com resumos e citações",
  },
  {
    id: "europepmc",
    label: "Europe PMC",
    desc: "PubMed + texto completo PMC + preprints (bioRxiv, medRxiv)",
  },
  { id: "pubmed", label: "PubMed (NCBI)", desc: "Ciências biológicas, medicina e saúde" },
  {
    id: "scielo",
    label: "SciELO",
    desc: "Periódicos científicos de acesso aberto do Brasil, América Latina e Ibéria",
  },
  { id: "arxiv", label: "arXiv", desc: "Preprints de computação, física, biologia quantitativa" },
];

export const DEFAULT_SOURCES: string[] = SOURCE_OPTIONS.map((opt) => opt.id);

export const SOURCE_LABELS: Record<string, string> = {
  openalex: "OpenAlex",
  semantic_scholar: "Semantic Scholar",
  europepmc: "Europe PMC",
  pubmed: "PubMed",
  scielo: "SciELO",
  arxiv: "arXiv",
};

export const COMMON_TIMEZONES = [
  "America/Sao_Paulo",
  "America/Manaus",
  "America/Fortaleza",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Europe/Lisbon",
  "Europe/London",
  "Europe/Berlin",
  "UTC",
];

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `Erro HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data?.detail)) {
        message = data.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ");
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

const BASE_PATH = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(/\/+$/, "");
const API_BASE = `${BASE_PATH}/api`;

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(`${API_BASE}/health`, { cache: "no-store" });
  return handleResponse<HealthStatus>(res);
}

export async function createSubscription(payload: SubscriptionPayload): Promise<SubscriptionResponse> {
  const res = await fetch(`${API_BASE}/subscriptions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<SubscriptionResponse>(res);
}

export async function fetchSubscriptionForManage(manageToken: string): Promise<SubscriptionResponse> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}`, {
    cache: "no-store",
  });
  return handleResponse<SubscriptionResponse>(res);
}

export async function updateSubscription(
  manageToken: string,
  payload: Partial<SubscriptionPayload> & { is_active?: boolean }
): Promise<SubscriptionResponse> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<SubscriptionResponse>(res);
}

export async function deleteSubscription(manageToken: string): Promise<void> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}`, {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 204) {
    throw new Error(`Falha ao excluir assinatura (HTTP ${res.status})`);
  }
}

export async function triggerManualCuration(
  manageToken: string,
  options: { send_email: boolean }
): Promise<TriggerCurationResponse> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ send_email: options.send_email }),
  });
  return handleResponse<TriggerCurationResponse>(res);
}

export async function confirmSubscription(manageToken: string): Promise<SubscriptionResponse> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}/confirm`, {
    method: "POST",
  });
  return handleResponse<SubscriptionResponse>(res);
}

export async function fetchManagedDigest(manageToken: string, digestId: number): Promise<WeeklyDigestDetail> {
  const res = await fetch(
    `${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}/digests/${digestId}`,
    { cache: "no-store" }
  );
  return handleResponse<WeeklyDigestDetail>(res);
}

/**
 * Start a manual curation (runs in the background on the server) and poll until it finishes.
 * Resolves with the final digest; rejects on HTTP errors or after `timeoutMs`.
 */
export async function runCurationAndWait(
  manageToken: string,
  options: { send_email: boolean },
  timeoutMs = 10 * 60 * 1000,
  intervalMs = 3000
): Promise<WeeklyDigestDetail> {
  const started = await triggerManualCuration(manageToken, options);
  const deadline = Date.now() + timeoutMs;
  let digest = started.digest;
  while (digest.status === "generating") {
    if (Date.now() > deadline) {
      throw new Error("A curadoria está demorando mais que o esperado; confira a página de resumos mais tarde.");
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
    digest = await fetchManagedDigest(manageToken, started.digest.id);
  }
  return digest;
}

export function describeFinishedDigest(digest: WeeklyDigestDetail): string {
  if (digest.status === "failed") {
    return digest.error_message || "A curadoria falhou; tente novamente mais tarde.";
  }
  const emailPart: Record<string, string> = {
    sent: "E-mail enviado.",
    failed: "Falha ao enviar o e-mail.",
    skipped: "Nenhum e-mail enviado.",
    pending: "",
  };
  return `Edição ${digest.week_key} gerada com ${digest.article_count} artigo(s). ${
    emailPart[digest.email_status] ?? ""
  }`.trim();
}

export async function sendTestEmail(manageToken: string): Promise<{ sent: boolean; message: string }> {
  const res = await fetch(`${API_BASE}/subscriptions/manage/${encodeURIComponent(manageToken)}/test-email`, {
    method: "POST",
  });
  return handleResponse<{ sent: boolean; message: string }>(res);
}

export async function fetchDigestPage(
  accessToken: string,
  filters?: { week?: string; source?: string; verification?: string; q?: string }
): Promise<DigestPageData> {
  const params = new URLSearchParams();
  if (filters?.week) params.set("week", filters.week);
  if (filters?.source) params.set("source", filters.source);
  if (filters?.verification) params.set("verification", filters.verification);
  if (filters?.q) params.set("q", filters.q);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const res = await fetch(`${API_BASE}/digests/${encodeURIComponent(accessToken)}${qs}`, {
    cache: "no-store",
  });
  return handleResponse<DigestPageData>(res);
}
