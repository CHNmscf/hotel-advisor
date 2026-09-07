import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Send, Loader2, MapPin, Star, Tag, Bot, User, CheckCircle2 } from 'lucide-react'
import { streamSearch } from '@/lib/stream'
import { clarifySearch, submitRecommendationFeedback, type IntentAction, type Recommendation } from '@/lib/api'
import { getAnonymousUserId } from '@/lib/session'
import IntentActionPanel from '@/components/IntentActionPanel'

// ── 消息类型 ──────────────────────────────────────────────────────────────────

type Step = {
  icon: string
  label: string
  detail: string
  done: boolean
}

type Message =
  | { id: string; role: 'user'; text: string }
  | { id: string; role: 'ai'; type: 'progress'; steps: Step[]; finished: boolean }
  | { id: string; role: 'ai'; type: 'clarify'; question: string; queryId: string; answered?: boolean }
  | {
      id: string
      role: 'ai'
      type: 'result'
      recommendations: Recommendation[]
      summary: string
      checkIn?: string
      checkOut?: string
      dateSource?: string
      action?: IntentAction
    }
  | { id: string; role: 'ai'; type: 'error'; message: string }

// ── 会话持久化 ────────────────────────────────────────────────────────────────

const CHAT_STORAGE_KEY = 'hotel_advisor_chat_messages'

const WELCOME_MESSAGE: Message = {
  id: 'welcome',
  role: 'ai',
  type: 'result',
  recommendations: [],
  summary: '👋 你好！当前先服务南昌。告诉我商圈、风格和出行需要，我会区分酒店客观质量、个人匹配度与推荐置信度。\n\n例如：「南昌八一广场附近 现代简约风 商务出差」',
}

/** 从 sessionStorage 恢复消息，并将未完成的 progress 标记为已结束（避免幽灵 spinner） */
function loadMessages(): Message[] {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_KEY)
    if (raw) {
      const parsed = JSON.parse(raw) as Message[]
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed.map((m) => {
          if (m.role === 'ai' && 'type' in m && m.type === 'progress' && !m.finished) {
            return { ...m, steps: m.steps.map((s: Step) => ({ ...s, done: true })), finished: true }
          }
          return m
        })
      }
    }
  } catch { /* sessionStorage 不可用时降级 */ }
  return [WELCOME_MESSAGE]
}

// ── 主组件 ────────────────────────────────────────────────────────────────────

export default function Chat() {
  const navigate = useNavigate()
  const [messages, setMessages] = useState<Message[]>(loadMessages)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [clarifyAnswer, setClarifyAnswer] = useState('')
  const scrollRef = useRef<HTMLDivElement>(null)

  // 持久化：每次 messages 变化写入 sessionStorage
  useEffect(() => {
    try {
      sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(messages))
    } catch { /* quota 超限时静默失败 */ }
  }, [messages])

  // 自动滚动到底部
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages, loading])

  const updateLastProgress = (updater: (steps: Step[]) => Step[], finished = false) => {
    setMessages((prev) => {
      const next = [...prev]
      for (let i = next.length - 1; i >= 0; i--) {
        const m = next[i]
        if (m.role === 'ai' && 'type' in m && m.type === 'progress') {
          next[i] = { ...m, steps: updater(m.steps), finished }
          break
        }
      }
      return next
    })
  }

  const send = async () => {
    const q = input.trim()
    if (!q || loading) return

    // 如果有未回答的追问，用底部输入框统一回答
    const lastMsg = messages[messages.length - 1]
    if (lastMsg?.role === 'ai' && 'type' in lastMsg && lastMsg.type === 'clarify' && !lastMsg.answered) {
      setInput('')
      await submitClarify(lastMsg.queryId, lastMsg.id, q)
      return
    }

    const userMsg: Message = { id: `u-${Date.now()}`, role: 'user', text: q }
    const progressMsg: Message = {
      id: `p-${Date.now()}`,
      role: 'ai',
      type: 'progress',
      steps: [],
      finished: false,
    }
    setMessages((prev) => [...prev, userMsg, progressMsg])
    setInput('')
    setLoading(true)

    await streamSearch(q, {
      onStep: (d) => {
        updateLastProgress((steps) => {
          // 把上一个 step 标记为完成
          const updated = steps.map((s) => ({ ...s, done: true }))
          updated.push({ icon: d.icon, label: d.label, detail: d.detail, done: false })
          return updated
        })
      },
      onClarify: (d) => {
        updateLastProgress((steps) => steps.map((s) => ({ ...s, done: true })), true)
        setMessages((prev) => [
          ...prev,
          {
            id: `c-${Date.now()}`,
            role: 'ai',
            type: 'clarify',
            question: d.question,
            queryId: d.query_id,
          },
        ])
      },
      onResult: (d) => {
        recordImpressions(d.recommendations)
        updateLastProgress((steps) => steps.map((s) => ({ ...s, done: true })), true)
        setMessages((prev) => [
          ...prev,
          {
            id: `r-${Date.now()}`,
            role: 'ai',
            type: 'result',
            recommendations: d.recommendations,
            summary: d.message || `已为你筛选出 ${d.count} 家酒店，按综合评分排序：`,
            checkIn: d.check_in,
            checkOut: d.check_out,
            dateSource: d.date_source,
            action: d.intent_action,
          },
        ])
      },
      onError: (d) => {
        updateLastProgress((steps) => steps, true)
        setMessages((prev) => [
          ...prev,
          { id: `e-${Date.now()}`, role: 'ai', type: 'error', message: d.message },
        ])
      },
      onDone: () => setLoading(false),
    }, getAnonymousUserId())
    setLoading(false)
  }

  const submitClarify = async (queryId: string, msgId: string, directAnswer?: string) => {
    const answer = directAnswer ?? clarifyAnswer.trim()
    if (!answer) return
    setClarifyAnswer('')
    setLoading(true)

    // 标记追问已回答
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && 'type' in m && m.type === 'clarify' ? { ...m, answered: true } : m,
      ),
    )
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text: answer }])

    try {
      const res = await clarifySearch(queryId, answer)
      if (res.status === 'clarifying') {
        setMessages((prev) => [
          ...prev,
          {
            id: `c-${Date.now()}`,
            role: 'ai',
            type: 'clarify',
            question: res.message,
            queryId: res.query_id,
          },
        ])
      } else if (res.status === 'completed' && res.recommendations) {
        const recs = res.recommendations
        recordImpressions(recs)
        setMessages((prev) => [
          ...prev,
          {
            id: `r-${Date.now()}`,
            role: 'ai',
            type: 'result',
            recommendations: recs,
            summary: res.message || `已为你筛选出 ${recs.length} 家酒店：`,
            checkIn: res.check_in,
            checkOut: res.check_out,
            dateSource: res.date_source,
            action: res.intent_action,
          },
        ])
      } else {
        setMessages((prev) => [
          ...prev,
          { id: `e-${Date.now()}`, role: 'ai', type: 'error', message: res.message },
        ])
      }
    } catch (err: any) {
      setMessages((prev) => [
        ...prev,
        { id: `e-${Date.now()}`, role: 'ai', type: 'error', message: err.message || '请求失败' },
      ])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex flex-col h-[calc(100vh-8rem)] max-w-4xl mx-auto">
      {/* 消息区 */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-6 space-y-4">
        {messages.map((msg) => (
          <MessageBubble key={msg.id} message={msg} onHotelClick={(id) => navigate(`/hotel/${id}`)} />
        ))}

      </div>

      {/* 输入框 */}
      <div className="border-t bg-background/95 backdrop-blur px-4 py-4">
        <div className="flex gap-2 max-w-3xl mx-auto">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && send()}
            placeholder={loading ? 'AI 正在思考...' : '描述你的需求，例如：北京三里屯 800 以内 含早 安静'}
            disabled={loading}
            className="flex-1 rounded-xl border border-input bg-background px-4 py-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
          />
          <button
            onClick={send}
            disabled={loading || !input.trim()}
            className="inline-flex items-center gap-2 rounded-xl bg-primary px-5 py-3 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            发送
          </button>
        </div>
        <p className="text-center text-xs text-muted-foreground mt-2">
          💡 提示：描述越具体（城市/预算/风格/出行场景），推荐越精准
        </p>
      </div>
    </div>
  )
}

// ── 单条消息气泡 ──────────────────────────────────────────────────────────────

function MessageBubble({
  message,
  onHotelClick,
}: {
  message: Message
  onHotelClick: (id: string) => void
}) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end gap-2">
        <div className="max-w-2xl rounded-2xl rounded-tr-sm bg-primary px-4 py-2.5 text-sm text-primary-foreground">
          {message.text}
        </div>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10">
          <User className="h-4 w-4 text-primary" />
        </div>
      </div>
    )
  }

  // AI 消息
  return (
    <div className="flex gap-2">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-500 to-purple-500">
        <Bot className="h-4 w-4 text-white" />
      </div>
      <div className="flex-1 max-w-3xl">
        {message.type === 'progress' && <ProgressBlock steps={message.steps} finished={message.finished} />}
        {message.type === 'clarify' && (
          <div className="rounded-2xl rounded-tl-sm border border-amber-200 bg-amber-50 px-4 py-3 text-sm">
            <div className="font-medium text-amber-900 mb-1">需要补充信息</div>
            <div className="text-amber-800 whitespace-pre-wrap">{message.question}</div>
          </div>
        )}
        {message.type === 'result' && (
          <div className="space-y-3">
            <div className="rounded-2xl rounded-tl-sm bg-secondary px-4 py-2.5 text-sm whitespace-pre-wrap">
              {message.summary}
            </div>
            <IntentActionPanel action={message.action} onHotelClick={onHotelClick} />
            {message.recommendations.length > 0 && (
              <div className="grid gap-3 md:grid-cols-2">
                {message.recommendations.map((rec) => (
                  <HotelCard
                    key={rec.rank}
                    rec={rec}
                    onClick={() => onHotelClick(rec.hotel.id)}
                  />
                ))}
              </div>
            )}
          </div>
        )}
        {message.type === 'error' && (
          <div className="rounded-2xl rounded-tl-sm border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
            ⚠️ {message.message}
          </div>
        )}
      </div>
    </div>
  )
}

// ── 进度时间线 ────────────────────────────────────────────────────────────────

function ProgressBlock({ steps, finished }: { steps: Step[]; finished: boolean }) {
  return (
    <div className="rounded-2xl rounded-tl-sm bg-secondary px-4 py-3">
      <div className="space-y-2">
        {steps.map((s, i) => {
          const isLast = i === steps.length - 1
          const showSpinner = !s.done && !finished && isLast
          return (
            <div key={i} className="flex items-start gap-2 text-sm">
              <div className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
                {showSpinner ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                ) : s.done || finished ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-green-600" />
                ) : (
                  <span className="h-2 w-2 rounded-full bg-muted-foreground/40" />
                )}
              </div>
              <div className="flex-1">
                <span className="mr-1">{s.icon}</span>
                <span className={s.done || finished ? 'text-muted-foreground' : 'font-medium'}>
                  {s.label}
                </span>
                {s.detail && (
                  <span className="ml-2 text-xs text-muted-foreground">— {s.detail}</span>
                )}
              </div>
            </div>
          )
        })}
        {steps.length === 0 && (
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            正在启动 AI Agent...
          </div>
        )}
      </div>
    </div>
  )
}

// ── 酒店卡片（紧凑版） ────────────────────────────────────────────────────────

function HotelCard({ rec, onClick }: { rec: Recommendation; onClick: () => void }) {
  const { hotel, score, rank, decision } = rec
  return (
    <div
      onClick={() => {
        if (decision?.decision_id) void submitRecommendationFeedback(decision.decision_id, 'hotel_detail_open')
        onClick()
      }}
      className="group cursor-pointer rounded-xl border bg-card p-3 hover:border-primary/40 hover:shadow-md transition-all"
    >
      <div className="flex items-start justify-between mb-2">
        <span className="inline-flex items-center justify-center w-6 h-6 rounded-full bg-primary text-primary-foreground text-[11px] font-bold">
          {rank}
        </span>
        <div className="text-right">
          <span className="text-base font-bold text-primary">{(decision?.confidence_adjusted_score ?? score.final_score).toFixed(1)}</span>
          <div className="text-[10px] text-muted-foreground">推荐分</div>
        </div>
      </div>
      <h3 className="font-semibold text-sm mb-1 group-hover:text-primary truncate">{hotel.name}</h3>
      <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground mb-2">
        <MapPin className="h-3 w-3" />
        <span>{hotel.city}</span>
        {hotel.star && (
          <>
            <Star className="h-3 w-3 text-yellow-500" />
            <span>{hotel.star}星</span>
          </>
        )}
      </div>
      <div className="grid grid-cols-3 gap-1 mb-2 text-[10px]">
        <ScorePill label="酒店质量" v={decision?.hotel_quality_score} color="bg-blue-500" />
        <ScorePill label="个人匹配" v={decision?.personal_match_score} color="bg-purple-500" />
        <ScorePill label="置信度" v={decision ? decision.recommendation_confidence * 100 : undefined} color="bg-emerald-500" />
      </div>
      <div className="flex items-center justify-between">
        <div className="flex flex-wrap gap-1">
          {hotel.tags.slice(0, 2).map((tag) => (
            <span key={tag} className="inline-flex items-center gap-0.5 rounded-full bg-secondary px-1.5 py-0.5 text-[10px]">
              <Tag className="h-2 w-2" />
              {tag}
            </span>
          ))}
        </div>
        {decision?.trend === 'improving' && <span className="text-[10px] text-emerald-700">近期改善</span>}
      </div>
      {decision?.decision_id && (
        <div className="mt-2 flex gap-2 border-t pt-2 text-[10px]">
          <button onClick={(event) => { event.stopPropagation(); void submitRecommendationFeedback(decision.decision_id, 'recommendation_helpful') }} className="text-emerald-700 hover:underline">有帮助</button>
          <button onClick={(event) => { event.stopPropagation(); void submitRecommendationFeedback(decision.decision_id, 'not_interested') }} className="text-muted-foreground hover:underline">不感兴趣</button>
          <button onClick={(event) => { event.stopPropagation(); void submitRecommendationFeedback(decision.decision_id, 'information_incorrect') }} className="text-amber-700 hover:underline">信息有误</button>
        </div>
      )}
    </div>
  )
}

function recordImpressions(recommendations?: Recommendation[]) {
  for (const recommendation of recommendations || []) {
    if (recommendation.decision?.decision_id) {
      void submitRecommendationFeedback(recommendation.decision.decision_id, 'recommendation_impression')
    }
  }
}

function ScorePill({ label, v, color }: { label: string; v?: number; color: string }) {
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className="text-muted-foreground">{label}</span>
      <div className="w-full h-1 rounded-full bg-secondary overflow-hidden">
        <div className={`h-full ${color}`} style={{ width: `${v ?? 0}%` }} />
      </div>
      <span className="font-semibold">{v == null ? '未知' : v.toFixed(0)}</span>
    </div>
  )
}
