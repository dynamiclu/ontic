// API 客户端。前端访问后端统一走这里；认证 token 与 tenant_id 从会话注入。
// R0 起：登录后持有 access token，注入 `Authorization: Bearer`；401 跳登录页。

import { browser } from '$app/environment';
import { goto } from '$app/navigation';
import { base } from '$app/paths';
import { get, writable } from 'svelte/store';

// 整站挂在 /ontic 下，API 实际地址为 /ontic/api。
const BASE = `${base}/api`;

const TOKEN_KEY = 'ontic_token';
const REFRESH_KEY = 'ontic_refresh_token';
const TENANT_KEY = 'ontic_tenant';

function readStorage(key: string): string | null {
  if (!browser) return null;
  return localStorage.getItem(key);
}

export const accessToken = writable<string | null>(readStorage(TOKEN_KEY));
export const refreshToken = writable<string | null>(readStorage(REFRESH_KEY));
export const tenantId = writable<string>(readStorage(TENANT_KEY) ?? 'default');
export const currentAccount = writable<Account | null>(null);

export function setTenantId(id: string) {
  tenantId.set(id);
  if (browser) localStorage.setItem(TENANT_KEY, id);
}

export function getTenantId() {
  return get(tenantId);
}

function clearSession() {
  accessToken.set(null);
  refreshToken.set(null);
  currentAccount.set(null);
  if (browser) {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  }
}

let refreshPromise: Promise<string | null> | null = null;

async function tryRefresh(): Promise<string | null> {
  // 并发 401 只发一次刷新请求；成功返回新 access token，失败返回 null。
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const rt = get(refreshToken);
    if (!rt) return null;
    try {
      const resp = await fetch(`${BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!resp.ok) return null;
      const body = await resp.json();
      accessToken.set(body.access_token);
      refreshToken.set(body.refresh_token);
      if (browser) {
        localStorage.setItem(TOKEN_KEY, body.access_token);
        localStorage.setItem(REFRESH_KEY, body.refresh_token);
      }
      return body.access_token;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const buildHeaders = (token?: string | null) => {
    const headers: Record<string, string> = {
      'X-Tenant-Id': get(tenantId),
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
    };
    const t = token ?? get(accessToken);
    if (t) headers['Authorization'] = `Bearer ${t}`;
    return headers;
  };

  let resp = await fetch(`${BASE}${path}`, { ...init, headers: buildHeaders() });

  // 401 时先尝试静默续期，成功则用新 token 重试一次；失败才跳登录。
  if (resp.status === 401 && !path.startsWith('/auth/')) {
    const newToken = await tryRefresh();
    if (newToken) {
      resp = await fetch(`${BASE}${path}`, { ...init, headers: buildHeaders(newToken) });
    } else {
      clearSession();
      if (browser) goto(`${base}/login`);
      throw new Error('登录已失效，请重新登录');
    }
  }

  if (!resp.ok) {
    let detail = `${resp.status} ${resp.statusText}`;
    try {
      const body = await resp.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // 非 JSON 响应体（如 204/纯文本），用状态码兜底。
    }
    throw new Error(detail);
  }
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'PUT', body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'PATCH', body: body === undefined ? undefined : JSON.stringify(body) }),
  del: <T = void>(path: string) => request<T>(path, { method: 'DELETE' }),
};

export interface Account {
  id: string;
  email: string;
  name: string;
  role: 'admin' | 'user';
  status: 'active' | 'disabled';
}

export const auth = {
  async login(email: string, password: string): Promise<Account> {
    const body = await api.post<{ access_token: string; refresh_token: string; account: Account }>(
      '/auth/login',
      { email, password },
    );
    accessToken.set(body.access_token);
    refreshToken.set(body.refresh_token);
    currentAccount.set(body.account);
    if (browser) {
      localStorage.setItem(TOKEN_KEY, body.access_token);
      localStorage.setItem(REFRESH_KEY, body.refresh_token);
    }
    return body.account;
  },
  async logout(): Promise<void> {
    try {
      await api.post('/auth/logout');
    } catch {
      // 登出失败不阻断本地清理。
    }
    clearSession();
    if (browser) goto(`${base}/login`);
  },
  async restore(): Promise<Account | null> {
    // 无 access 但有 refresh 时先静默续期，尽量保住会话。
    if (!get(accessToken) && !(await tryRefresh())) return null;
    try {
      const body = await api.get<{ account: Account; tenants: string[] }>('/auth/me');
      currentAccount.set(body.account);
      if (body.tenants.length === 1) setTenantId(body.tenants[0]);
      return body.account;
    } catch {
      if (await tryRefresh()) {
        try {
          const body = await api.get<{ account: Account; tenants: string[] }>('/auth/me');
          currentAccount.set(body.account);
          if (body.tenants.length === 1) setTenantId(body.tenants[0]);
          return body.account;
        } catch {
          // 续期后仍失败，落到清理。
        }
      }
      clearSession();
      return null;
    }
  },
};

export const accountsApi = {
  list: () => api.get<{ accounts: Account[] }>('/accounts'),
  create: (body: { email: string; password: string; name: string; role?: 'admin' | 'user' }) =>
    api.post<Account>('/accounts', body),
  patch: (id: string, body: { name?: string; role?: 'admin' | 'user'; status?: 'active' | 'disabled'; password?: string }) =>
    api.patch<Account>(`/accounts/${id}`, body),
  assignTenant: (id: string, body: { tenant_id: string; role?: 'owner' | 'member' }) =>
    api.post<{ account_id: string; tenant_id: string; role: string }>(`/accounts/${id}/tenants`, body),
};

export const systemApi = {
  get: () => api.get<{ config: Record<string, unknown> }>('/system/config'),
  put: (body: { key: string; value: unknown; secret?: boolean }) =>
    api.put<{ key: string; value: unknown }>('/system/config', body),
};

export const auditApi = {
  list: (tenantId?: string) =>
    api.get<{ audit_logs: AuditLog[] }>(`/audit-logs${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ''}`),
};

export interface AuditLog {
  id: string;
  tenant_id: string | null;
  account_id: string | null;
  action: string;
  detail: Record<string, unknown>;
  ip: string | null;
  created_at: string;
}

export const tenantsApi = {
  list: () => api.get<{ tenants: { tenant_id: string; name: string | null; status: string }[] }>('/tenants'),
};

export interface Document {
  id: string;
  tenant_id: string;
  title: string;
  file_name: string;
  file_type: string;
  file_size: number;
  mime_type: string | null;
  checksum: string | null;
  status: string;
  version: number;
  created_at?: string;
}

export interface DocumentChunk {
  id: string;
  chunk_index: number;
  content: string;
  heading_path: string[];
  page_num: number | null;
  token_count: number | null;
  parent_chunk_id: string | null;
}

export const documentsApi = {
  list: (fileType?: string, status?: string) =>
    api.get<{ documents: Document[] }>(
      `/documents?${fileType ? `file_type=${fileType}&` : ''}${status ? `status=${status}` : ''}`,
    ),
  upload: (file: File, title: string) => {
    const form = new FormData();
    form.append('file', file);
    form.append('title', title);
    return fetch(`${BASE}/documents`, {
      method: 'POST',
      headers: { 'X-Tenant-Id': get(tenantId), ...(get(accessToken) ? { Authorization: `Bearer ${get(accessToken)}` } : {}) },
      body: form,
    }).then((resp) => {
      if (!resp.ok) return resp.json().then((b) => { throw new Error(b.detail ?? '上传失败'); });
      return resp.json() as Promise<{ document: Document; job_id: string }>;
    });
  },
  del: (id: string) => api.del(`/documents/${id}`),
  chunks: (id: string) => api.get<{ chunks: DocumentChunk[] }>(`/documents/${id}/chunks`),
};

export const sttApi = {
  transcribe: (file: Blob, filename = 'audio.webm') => {
    const form = new FormData();
    form.append('file', file, filename);
    return fetch(`${BASE}/stt/transcribe`, {
      method: 'POST',
      headers: { 'X-Tenant-Id': get(tenantId), ...(get(accessToken) ? { Authorization: `Bearer ${get(accessToken)}` } : {}) },
      body: form,
    }).then((resp) => {
      if (!resp.ok) return resp.json().then((b) => { throw new Error(b.detail ?? '语音识别失败'); });
      return resp.json() as Promise<{ text: string }>;
    });
  },
};

export interface EtlMapping {
  id: string;
  tenant_id: string;
  document_id: string;
  sheet: string | null;
  column_mappings: Record<string, unknown>;
  node_key_template: string | null;
}

export const etlApi = {
  save: (body: { document_id: string; sheet?: string | null; column_mappings: Record<string, unknown>; node_key_template?: string | null }) =>
    api.post<{ mapping: EtlMapping }>('/etl/mappings', body),
  list: (documentId?: string) =>
    api.get<{ mappings: EtlMapping[] }>(`/etl/mappings${documentId ? `?document_id=${encodeURIComponent(documentId)}` : ''}`),
  preview: (id: string) => api.post<{ preview: Record<string, unknown>[]; total_rows: number }>(`/etl/mappings/${id}/preview`),
  run: (id: string) => api.post<{ entities_created: number; facts_created: number; rows: number }>(`/etl/mappings/${id}/run`),
};

export interface OwlImport {
  id: string;
  document_id: string | null;
  status: string;
  imported_term_types: number;
  imported_relation_types: number;
  imported_constraints: number;
  error: string | null;
  created_at: string;
}

export const owlApi = {
  export: (format: 'turtle' | 'rdfxml' | 'jsonld' = 'turtle') =>
    fetch(`${BASE}/ontology/export/owl?format=${format}`, {
      method: 'POST',
      headers: { 'X-Tenant-Id': get(tenantId), ...(get(accessToken) ? { Authorization: `Bearer ${get(accessToken)}` } : {}) },
    }).then((r) => {
      if (!r.ok) throw new Error('导出失败');
      return r.text();
    }),
  import: (document_id: string) =>
    api.post<{ import_id: string; diff: Record<string, unknown> }>('/ontology/import/owl', { document_id }),
  apply: (id: string) => api.post<{ import_id: string; promoted: Record<string, number> }>(`/ontology/imports/${id}/apply`),
  list: () => api.get<{ imports: OwlImport[] }>('/ontology/imports'),
};

export interface App {
  id: string;
  tenant_id: string;
  name: string;
  description: string;
  system_prompt: string;
  model_config: Record<string, unknown>;
  tools: unknown[];
  knowledge_scope: Record<string, unknown>;
  visibility: string;
  share_slug: string | null;
  share_enabled: boolean;
  created_at?: string;
}

export interface ChatSession {
  id: string;
  app_id: string;
  tenant_id: string;
  account_id: string | null;
  title: string | null;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: string;
  content_type: string;
  content: string;
  created_at: string;
}

export const appsApi = {
  list: () => api.get<{ apps: App[] }>('/apps'),
  get: (id: string) => api.get<{ app: App }>(`/apps/${id}`),
  create: (body: { name: string; description?: string; system_prompt?: string }) =>
    api.post<{ app: App }>('/apps', body),
  patch: (id: string, body: Partial<App>) => api.patch<{ app: App }>(`/apps/${id}`, body),
  del: (id: string) => api.del(`/apps/${id}`),
  share: (id: string) => api.post<{ share_slug: string; share_enabled: boolean }>(`/apps/${id}/share`),
  sessions: (id: string) => api.get<{ sessions: ChatSession[] }>(`/apps/${id}/sessions`),
  messages: (sessionId: string, before?: string) =>
    api.get<{ messages: ChatMessage[]; next_cursor: string | null }>(
      `/sessions/${sessionId}/messages${before ? `?before=${encodeURIComponent(before)}` : ''}`,
    ),
  shareInfo: (slug: string) => api.get<{ app: { id: string; name: string; description: string } }>(`/share/${slug}`),
  runs: (id: string) => api.get<{ runs: AgentRun[] }>(`/apps/${id}/runs`),
  usage: (id: string) => api.get<{ ask_count: number; avg_latency_ms: number | null; error_count: number }>(`/apps/${id}/usage`),
};

export interface AgentRun {
  id: string;
  app_id: string;
  session_id: string;
  input: Record<string, unknown>;
  steps: Record<string, unknown>[];
  output: string | null;
  status: string;
  latency_ms: number | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface ExtractionCandidate {
  id: string;
  batch_id: string;
  kind: 'entity' | 'relation';
  subject_name: string;
  term_type: string | null;
  relation_type: string | null;
  object_name: string | null;
  confidence: number | null;
  source_text: string | null;
  evidence_tier: string;
  status: 'pending' | 'approved' | 'rejected' | 'merged';
}

export const extractionApi = {
  extract: (documentId: string) => api.post<{ batch_id: string; candidates: number }>(`/documents/${documentId}/extract`),
  candidates: (status?: string) =>
    api.get<{ candidates: ExtractionCandidate[] }>(`/extraction/candidates${status ? `?status=${status}` : ''}`),
  approve: (id: string) => api.post<{ candidate: ExtractionCandidate }>(`/extraction/candidates/${id}/approve`),
  reject: (id: string) => api.post<{ candidate: ExtractionCandidate }>(`/extraction/candidates/${id}/reject`),
  patch: (id: string, body: Partial<ExtractionCandidate>) =>
    api.patch<{ candidate: ExtractionCandidate }>(`/extraction/candidates/${id}`, body),
};

// ---- SSE 流式对话 ----

export async function streamChat(
  path: string,
  message: string,
  onEvent: (name: string, data: Record<string, unknown>) => void,
  sessionId?: string | null,
): Promise<void> {
  const resp = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Tenant-Id': get(tenantId),
      ...(get(accessToken) ? { Authorization: `Bearer ${get(accessToken)}` } : {}),
    },
    body: JSON.stringify({ message, session_id: sessionId ?? null }),
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`请求失败 ${resp.status}`);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      let name = 'message';
      let data = '';
      for (const line of part.split('\n')) {
        if (line.startsWith('event: ')) name = line.slice(7);
        else if (line.startsWith('data: ')) data = line.slice(6);
      }
      if (data) {
        try {
          onEvent(name, JSON.parse(data));
        } catch {
          onEvent(name, { text: data });
        }
      }
    }
  }
}

// ---- 领域类型（与后端 pydantic 模型对齐）----

export interface TermType {
  tenant_id: string;
  value: string;
  status: 'draft' | 'confirmed';
  extra_fields: Record<string, string>;
  node_key_template: string | null;
  description: string | null;
}

export interface RelationType {
  tenant_id: string;
  relation_type: string;
  status: 'draft' | 'confirmed';
  example_phrase: string | null;
}

export interface Constraint {
  tenant_id: string;
  subject_term_type: string;
  relation_type: string;
  object_term_type: string;
  status: 'draft' | 'confirmed';
}

export interface VocabularyEntry {
  tenant_id: string;
  concept: string;
  alt_labels: string[];
  broader: string | null;
  definition: string | null;
}

export interface Term {
  tenant_id: string;
  node_key: string;
  standard_name: string;
  term_type: string;
  source: string;
  extra_properties: Record<string, unknown>;
  created_at?: string;
}

export interface Fact {
  id: string;
  tenant_id: string;
  subject: string;
  predicate: string;
  object: string | number | null;
  valid_from: string | null;
  valid_to: string | null;
  recorded_at: string;
  provenance_id: string | null;
  derived?: boolean;
}

export interface ProvenanceRecord {
  id: string;
  tenant_id: string;
  kind: string;
  attributed_to: string | null;
  generated_by: string | null;
  derived_from: string[];
  informed_by: string[];
  recorded_at: string;
}

export interface DataImpact {
  removed_term_types: string[];
  orphaned_terms_by_type: Record<string, number>;
  total_orphaned_terms: number;
}

// ---- 便捷接口 ----

export const ontologyApi = {
  listTermTypes: (status?: string) =>
    api.get<{ term_types: TermType[] }>(`/ontology/term-types${status ? `?status_=${status}` : ''}`),
  createTermType: (body: { value: string; extra_fields?: Record<string, string>; description?: string }) =>
    api.post<TermType>('/ontology/term-types', body),
  deleteTermType: (value: string) => api.del(`/ontology/term-types/${encodeURIComponent(value)}`),

  listRelationTypes: (status?: string) =>
    api.get<{ relation_types: RelationType[] }>(
      `/ontology/relation-types${status ? `?status_=${status}` : ''}`,
    ),
  createRelationType: (body: { relation_type: string; example_phrase?: string }) =>
    api.post<RelationType>('/ontology/relation-types', body),
  deleteRelationType: (relation_type: string) =>
    api.del(`/ontology/relation-types/${encodeURIComponent(relation_type)}`),

  listConstraints: () =>
    api.get<{ constraints: Constraint[] }>('/ontology/constraints'),
  createConstraint: (body: { subject_term_type: string; relation_type: string; object_term_type: string }) =>
    api.post<Constraint>('/ontology/constraints', body),
  deleteConstraint: (c: Constraint) =>
    api.del(
      `/ontology/constraints?subject_term_type=${encodeURIComponent(c.subject_term_type)}` +
        `&relation_type=${encodeURIComponent(c.relation_type)}` +
        `&object_term_type=${encodeURIComponent(c.object_term_type)}`,
    ),

  listVocabulary: () => api.get<{ vocabulary: VocabularyEntry[] }>('/ontology/vocabulary'),
  upsertVocabulary: (body: { concept: string; alt_labels?: string[]; definition?: string }) =>
    api.post<VocabularyEntry>('/ontology/vocabulary', body),
  deleteVocabulary: (concept: string) => api.del(`/ontology/vocabulary/${encodeURIComponent(concept)}`),

  checkout: () => api.post<{ ok: boolean }>('/ontology/checkout'),
  confirm: () => api.post<{ promoted: Record<string, number>; impact: DataImpact }>('/ontology/confirm'),
  impact: () => api.get<DataImpact>('/ontology/impact'),
};

export const entitiesApi = {
  listTerms: (term_type?: string, limit = 100, offset = 0) =>
    api.get<{ terms: Term[]; total: number }>(
      `/terms?limit=${limit}&offset=${offset}${term_type ? `&term_type=${encodeURIComponent(term_type)}` : ''}`
    ),
  upsertTerm: (body: { node_key?: string; standard_name: string; term_type: string; extra_properties?: Record<string, unknown> }) =>
    api.post<{ node_key: string; provenance_id: string }>('/terms', body),
  listFacts: (limit = 100, offset = 0) =>
    api.get<{ facts: Fact[]; total: number }>(`/facts?limit=${limit}&offset=${offset}`),
  writeFact: (body: { subject: string; predicate: string; object?: string | number | null }) =>
    api.post<{ fact_id: string; provenance_id: string }>('/facts', body),
};

export const provenanceApi = {
  list: () => api.get<{ provenance: ProvenanceRecord[] }>('/provenance'),
  get: (id: string) => api.get<ProvenanceRecord>(`/provenance/${encodeURIComponent(id)}`),
};

export interface ReasoningRule {
  tenant_id: string;
  name: string;
  head: string;
  body: string[];
  description: string | null;
}

export interface Derivation {
  fact_id: string;
  subject: string;
  predicate: string;
  object: string | number | null;
  rule_name: string;
  premises: string[];
  recorded_at?: string;
  valid_from?: string | null;
  valid_to?: string | null;
}

export const reasoningApi = {
  listRules: () => api.get<{ rules: ReasoningRule[] }>('/reasoning/rules'),
  createRule: (body: { name: string; head: string; body: string[]; description?: string }) =>
    api.post<ReasoningRule>('/reasoning/rules', body),
  deleteRule: (name: string) => api.del(`/reasoning/rules/${encodeURIComponent(name)}`),
  run: () => api.post<{ derived_count: number; derivations: Derivation[] }>('/reasoning/run'),
  listDerivations: () => api.get<{ derivations: Derivation[] }>('/reasoning/derivations'),
};

export interface DatalogDerivation {
  subject: string;
  predicate: string;
  object: string | number | null;
  rule_name: string;
  premises: string[];
}

export interface SparqlResult {
  type: string;
  vars?: string[];
  bindings?: Record<string, unknown>[];
  answer?: boolean;
}

export interface TemporalState {
  at: string;
  terms: Term[];
  facts: Fact[];
  fact_count: number;
}

export const queryApi = {
  datalog: (program: string) =>
    api.post<{ derived_count: number; derivations: DatalogDerivation[] }>(
      '/reasoning/datalog/run',
      { program },
    ),
  sparql: (query: string) => api.post<SparqlResult>('/reasoning/sparql', { query }),
  temporalState: (at: string) =>
    api.get<TemporalState>(`/temporal/state?at=${encodeURIComponent(at)}`),
};

export const graphApi = {
  listTerms: () => api.get<{ terms: Term[] }>('/graph/terms'),
  listFacts: () => api.get<{ facts: Fact[] }>('/graph/facts'),
  neighbors: (nodeKey: string, depth = 1, at?: string) =>
    api.get<{ node_key: string; depth: number; neighbors: string[] }>(
      `/graph/neighbors/${encodeURIComponent(nodeKey)}?depth=${depth}` +
        (at ? `&at=${encodeURIComponent(at)}` : ''),
    ),
  path: (source: string, target: string) =>
    api.get<{ path: string[] | null }>(
      `/graph/path?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}`,
    ),
};

export interface Decision {
  id: string;
  tenant_id: string;
  category: string;
  scenario: string;
  reasoning: string;
  outcome: string;
  confidence: number | null;
  decision_maker: string | null;
  metadata: Record<string, unknown>;
  recorded_at: string;
  provenance_id: string | null;
}

export interface DecisionLink {
  id: string;
  tenant_id: string;
  source_decision: string;
  target_decision: string;
  relationship_type: string;
  recorded_at: string;
}

export interface ChainView {
  decision_id: string;
  nodes: Decision[];
  links: { source: string; target: string; relationship_type: string }[];
}

export interface FactConflict {
  subject: string;
  predicate: string;
  values: { object: string | number | null; provenance_id: string | null; source: string | null }[];
}

export interface DuplicateGroup {
  standard_name: string;
  node_keys: string[];
  term_types: string[];
}

export const conflictsApi = {
  factConflicts: () => api.get<{ conflicts: FactConflict[] }>('/conflicts/facts'),
};

export const resolutionApi = {
  duplicates: () => api.get<{ duplicates: DuplicateGroup[] }>('/resolution/duplicates'),
  merge: (canonical: string, duplicates: string[]) =>
    api.post<{ canonical: string; merged: string[]; count: number }>('/resolution/merge', {
      canonical,
      duplicates,
    }),
};

export interface ActionParameter {
  name: string;
  value_type: string;
  required: boolean;
  default?: unknown;
}

export interface ActionValidation {
  type: string;
  subject_param: string;
  property: string;
  operator: string;
  value?: unknown;
}

export interface ActionType {
  tenant_id: string;
  name: string;
  status: 'draft' | 'confirmed';
  description: string;
  parameters: ActionParameter[];
  result_type: string;
  implementation: string;
  validations: ActionValidation[];
}

export interface ActionRun {
  id: string;
  action_name: string;
  input: Record<string, unknown>;
  output: unknown;
  status: string;
  error: string | null;
  latency_ms: number | null;
  provenance_id: string | null;
  started_at: string;
  finished_at: string | null;
}

export const actionsApi = {
  listActionTypes: (status?: string) =>
    api.get<{ action_types: ActionType[] }>(
      `/ontology/action-types${status ? `?status_=${status}` : ''}`,
    ),
  createActionType: (body: {
    name: string;
    description?: string;
    parameters?: ActionParameter[];
    result_type?: string;
    implementation?: string;
    validations?: ActionValidation[];
  }) => api.post<ActionType>('/ontology/action-types', body),
  deleteActionType: (name: string) =>
    api.del(`/ontology/action-types/${encodeURIComponent(name)}`),
  execute: (name: string, input: Record<string, unknown>) =>
    api.post<ActionRun>(`/ontology/action-types/${encodeURIComponent(name)}/execute`, { input }),
  listRuns: () => api.get<{ runs: ActionRun[] }>('/action-runs'),
};

export const decisionsApi = {
  list: (category?: string) =>
    api.get<{ decisions: Decision[] }>(
      `/decisions${category ? `?category=${encodeURIComponent(category)}` : ''}`,
    ),
  record: (body: {
    category: string;
    outcome: string;
    scenario?: string;
    reasoning?: string;
    confidence?: number | null;
    decision_maker?: string | null;
  }) => api.post<{ decision_id: string; provenance_id: string }>('/decisions', body),
  addLink: (body: { source_decision: string; target_decision: string; relationship_type: string }) =>
    api.post<DecisionLink>('/decisions/links', body),
  checkRules: (body: {
    outcome: string;
    confidence?: number | null;
    decision_maker?: string | null;
  }) => api.post<{ compliant: boolean; violations: string[] }>('/decisions/check-rules', body),
  chain: (id: string) => api.get<ChainView>(`/decisions/${encodeURIComponent(id)}/chain`),
  impact: (id: string) => api.get<ChainView>(`/decisions/${encodeURIComponent(id)}/impact`),
};
