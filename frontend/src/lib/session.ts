/**
 * 会话标识管理 — 前端侧的 session_id 持久化
 *
 * 行为：
 *   - 所有 API 请求自动带上 `X-Session-Id` header
 *   - 响应头如果带新的 session_id（首次访问）则写入 localStorage
 *   - 清除浏览器数据或手动调用 clearSessionId() 后会重新生成
 */

const STORAGE_KEY = 'hotel_advisor_sid'
const ANONYMOUS_USER_ID_KEY = 'anonymous_user_id'
export const SESSION_HEADER = 'X-Session-Id'

export function getSessionId(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

export function setSessionId(sid: string): void {
  if (!sid || sid.length < 16) return
  try {
    localStorage.setItem(STORAGE_KEY, sid)
  } catch {
    // localStorage 被禁用：本次会话内仍可工作（靠响应头），只是刷新后重建
  }
}

export function clearSessionId(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* noop */
  }
}

/**
 * 返回 fetch 请求应附加的 headers；若已有 session_id 则带上，没有就让服务端生成。
 */
export function sessionHeaders(): Record<string, string> {
  const sid = getSessionId()
  return sid ? { [SESSION_HEADER]: sid } : {}
}

/**
 * 从 fetch 的 Response 对象中提取 session_id 并落盘。
 * 应在每个 API 调用完成后调用一次。
 */
export function captureSessionFromResponse(response: Response): void {
  const sid = response.headers.get(SESSION_HEADER)
  if (sid) setSessionId(sid)
}

export function getAnonymousUserId(): string {
  try {
    const existing = localStorage.getItem(ANONYMOUS_USER_ID_KEY)
    if (existing) return existing

    const uuid =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(16).slice(2)}`
    const userId = `anon_${uuid}`
    localStorage.setItem(ANONYMOUS_USER_ID_KEY, userId)
    return userId
  } catch {
    return `anon_${Date.now()}-${Math.random().toString(16).slice(2)}`
  }
}
