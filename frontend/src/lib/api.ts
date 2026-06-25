/**
 * API 客户端 — 与后端 FastAPI 通信
 *
 * 所有请求会自动附加 X-Session-Id 头，响应中的新 sid 会被写回 localStorage，
 * 详见 ./session.ts。
 */

import { captureSessionFromResponse, sessionHeaders } from './session'

const BASE_URL = '/api'

/** 统一封装 fetch：注入 session header + 捕获响应 sid */
async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(input, {
    ...init,
    headers: {
      ...(init.headers as Record<string, string> | undefined),
      ...sessionHeaders(),
    },
  })
  captureSessionFromResponse(res)
  return res
}

export interface SearchResponse {
  query_id: string
  trace_id?: string
  status: 'completed' | 'clarifying' | 'failed' | 'pending'
  message: string
  check_in?: string
  check_out?: string
  date_source?: string
  profile_used?: boolean
  profile_error?: boolean
  profile_error_message?: string
  merged_intent?: Record<string, unknown>
  merge_sources?: Record<string, string>
  recommendations?: Recommendation[]
}

export interface Recommendation {
  rank: number
  hotel: Hotel
  score: Score
  reason: string
  matched_factors?: Record<'current_query' | 'user_profile' | 'default', string[]>
}

export interface Hotel {
  id: string
  name: string
  address: string
  city: string
  brand?: string
  star?: number
  rating?: number
  image_urls: string[]
  prices: HotelPrice[]
  tags: string[]
  min_price?: number
  best_platform?: string
}

export interface HotelPrice {
  platform: string
  room_type: string
  price: number
  has_breakfast?: boolean
  url?: string
}

export interface Score {
  hotel_id: string
  price_score: number
  review_score: number
  visual_score: number
  final_score: number
}

export interface CompareResponse {
  scenario: string
  weights: Record<string, number>
  comparison: HotelComparison[]
  highlights: {
    best_overall: string
    best_price: string
    best_review: string
    best_visual: string
  }
}

export interface HotelComparison {
  name: string
  city: string
  star?: number
  rating?: number
  min_price?: number
  tags: string[]
  scores: Record<string, number>
}

export interface UserPreference {
  budget_min?: number
  budget_max?: number
  style_preference?: string
  brand_preference?: string[]
  scenario?: string
  location_preference?: string[]
  facility_preference?: string[]
  ota_preference?: string[]
  negative_preference?: string[]
  source?: string
  updated_at?: string
}

export interface UserPreferenceGetResponse {
  user_id: string
  preferences: UserPreference | null
}

export interface UserPreferenceSaveResponse {
  success: boolean
  message: string
  updated_at: string
}

export interface UserPreferenceClearResponse {
  success: boolean
  message: string
}

export interface DiagnosticEvent {
  event_id: string
  trace_id?: string | null
  query_id?: string | null
  timestamp: string
  component: string
  operation: string
  status: string
  duration_ms?: number | null
  summary?: string
  error_type?: string | null
  error_message?: string | null
  fallback_reason?: string | null
  metrics: Record<string, unknown>
}

export interface DiagnosticSummary {
  request_count: number
  success_rate: number
  error_rate: number
  avg_duration_ms: number
  p95_duration_ms: number
  estimated_cost: number
  rag_hit_rate: number
  recent_errors: DiagnosticEvent[]
}

export interface DiagnosticQueryTrace {
  query_id?: string | null
  trace_id?: string | null
  events: DiagnosticEvent[]
}

export interface DiagnosticTestRun {
  status: string
  summary: {
    passed: number
    failed: number
    skipped?: number
    total?: number
  }
  by_component?: Record<string, { passed: number; failed: number; skipped: number }>
  tests: Array<{
    test_id: string
    nodeid: string
    component: string
    status: string
    duration_ms: number
    error_type?: string | null
    error_message?: string | null
  }>
}

// ── API 方法 ──

export async function searchHotels(query: string, userId?: string): Promise<SearchResponse> {
  const res = await apiFetch(`${BASE_URL}/search`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, user_id: userId }),
  })
  return res.json()
}

export async function clarifySearch(queryId: string, answer: string): Promise<SearchResponse> {
  const res = await apiFetch(`${BASE_URL}/search/clarify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query_id: queryId, answer }),
  })
  return res.json()
}

export async function getHotelDetail(hotelId: string) {
  const res = await apiFetch(`${BASE_URL}/hotels/${hotelId}`)
  return res.json()
}

export async function getHotelPrices(
  hotelId: string,
  dates?: { check_in?: string; check_out?: string },
) {
  const params = new URLSearchParams()
  if (dates?.check_in) params.set('check_in', dates.check_in)
  if (dates?.check_out) params.set('check_out', dates.check_out)
  const query = params.toString()
  const res = await apiFetch(`${BASE_URL}/hotels/${hotelId}/prices${query ? `?${query}` : ''}`)
  return res.json()
}

export async function compareHotels(
  hotels: Record<string, unknown>[],
  scenario?: string,
  budgetMax?: number,
): Promise<CompareResponse> {
  const res = await apiFetch(`${BASE_URL}/hotels/compare`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ hotels, scenario, budget_max: budgetMax }),
  })
  return res.json()
}

export async function getUserPreferences(userId: string): Promise<UserPreferenceGetResponse> {
  const res = await apiFetch(`${BASE_URL}/users/${userId}/preferences`)
  if (!res.ok) throw new Error('failed to load preferences')
  return res.json()
}

export async function updateUserPreferences(
  userId: string,
  prefs: UserPreference,
): Promise<UserPreferenceSaveResponse> {
  const res = await apiFetch(`${BASE_URL}/users/${userId}/preferences`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(prefs),
  })
  if (!res.ok) throw new Error('failed to save preferences')
  return res.json()
}

export async function clearUserPreferences(userId: string): Promise<UserPreferenceClearResponse> {
  const res = await apiFetch(`${BASE_URL}/users/${userId}/preferences`, {
    method: 'DELETE',
  })
  if (!res.ok) throw new Error('failed to clear preferences')
  return res.json()
}

export async function getDiagnosticSummary(): Promise<DiagnosticSummary> {
  const res = await apiFetch(`${BASE_URL}/diagnostics/summary`)
  if (!res.ok) throw new Error('failed to load diagnostics summary')
  return res.json()
}

export async function getLatestDiagnosticTrace(): Promise<DiagnosticQueryTrace> {
  const res = await apiFetch(`${BASE_URL}/diagnostics/latest`)
  if (!res.ok) throw new Error('failed to load diagnostics trace')
  return res.json()
}

export async function getLatestTestDiagnostics(): Promise<DiagnosticTestRun> {
  const res = await apiFetch(`${BASE_URL}/diagnostics/tests/latest`)
  if (!res.ok) throw new Error('failed to load test diagnostics')
  return res.json()
}
