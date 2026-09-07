/**
 * SSE 流式客户端 — 兼容 POST 请求（EventSource 仅支持 GET）
 *
 * 通过 fetch + ReadableStream 解析 SSE 格式：
 *   event: <eventName>\n
 *   data: <jsonString>\n
 *   \n
 *
 * 会话绑定：请求会带上 X-Session-Id 头，响应中的 sid 会被写回 localStorage，
 * 后续 /api/hotels/{id} 等接口据此复用同一会话的酒店缓存。
 */

import { captureSessionFromResponse, sessionHeaders } from './session'
import type { IntentAction } from './api'

export interface SSEEvent {
  event: string
  data: any
}

export interface StreamSearchHandlers {
  onStart?: (data: { query_id: string; trace_id?: string; query: string }) => void
  onStep?: (data: { node: string; icon: string; label: string; detail: string }) => void
  onClarify?: (data: { query_id: string; trace_id?: string; question: string }) => void
  onResult?: (data: {
    query_id: string
    trace_id?: string
    count: number
    message?: string
    check_in?: string
    check_out?: string
    date_source?: string
    intent_action?: IntentAction
    recommendations: any[]
  }) => void
  onError?: (data: { trace_id?: string; message: string }) => void
  onDone?: () => void
}

/**
 * 解析 SSE 数据流
 */
async function* parseSSE(reader: ReadableStreamDefaultReader<Uint8Array>): AsyncGenerator<SSEEvent> {
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })

    // SSE 消息以 \n\n 分隔
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() || ''

    for (const block of blocks) {
      if (!block.trim()) continue
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) {
          event = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          data += line.slice(5).trim()
        }
      }
      try {
        yield { event, data: data ? JSON.parse(data) : null }
      } catch (err) {
        console.warn('SSE parse error:', err, block)
      }
    }
  }
}

/**
 * 发起流式搜索请求，回调各类事件
 */
export async function streamSearch(
  query: string,
  handlers: StreamSearchHandlers,
  userId?: string,
): Promise<void> {
  const response = await fetch('/api/search/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...sessionHeaders() },
    body: JSON.stringify({ query, user_id: userId }),
  })

  // 持久化服务端回传的 session_id
  captureSessionFromResponse(response)

  if (!response.ok || !response.body) {
    handlers.onError?.({ message: `请求失败：${response.status}` })
    return
  }

  const reader = response.body.getReader()

  try {
    for await (const evt of parseSSE(reader)) {
      switch (evt.event) {
        case 'start':
          handlers.onStart?.(evt.data)
          break
        case 'step':
          handlers.onStep?.(evt.data)
          break
        case 'clarify':
          handlers.onClarify?.(evt.data)
          break
        case 'result':
          handlers.onResult?.(evt.data)
          break
        case 'error':
          handlers.onError?.(evt.data)
          break
        case 'done':
          handlers.onDone?.()
          return
      }
    }
  } catch (err: any) {
    handlers.onError?.({ message: err?.message || '流式连接中断' })
  }
}
