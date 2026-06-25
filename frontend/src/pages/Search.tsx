import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search as SearchIcon, Loader2, MapPin, Star, Tag, CalendarClock } from 'lucide-react'
import { searchHotels, clarifySearch, type SearchResponse, type Recommendation } from '@/lib/api'
import { getAnonymousUserId } from '@/lib/session'

export default function Search() {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(false)
  const [response, setResponse] = useState<SearchResponse | null>(null)
  const [clarifyAnswer, setClarifyAnswer] = useState('')

  const handleSearch = async () => {
    if (!query.trim()) return
    setLoading(true)
    setResponse(null)
    try {
      const res = await searchHotels(query, getAnonymousUserId())
      setResponse(res)
    } catch (err) {
      setResponse({ query_id: '', status: 'failed', message: '网络错误，请重试' })
    } finally {
      setLoading(false)
    }
  }

  const handleClarify = async () => {
    if (!response?.query_id || !clarifyAnswer.trim()) return
    setLoading(true)
    try {
      const res = await clarifySearch(response.query_id, clarifyAnswer)
      setResponse(res)
      setClarifyAnswer('')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* 搜索栏 */}
      <div className="max-w-2xl mx-auto">
        <h1 className="text-2xl font-bold text-center mb-6">智能酒店推荐</h1>
        <p className="text-center text-muted-foreground mb-4">
          用自然语言描述你的需求，AI 帮你找到最合适的酒店
        </p>
        <div className="flex gap-2">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
            placeholder="例如：上海外滩附近500以内，现代简约风，要有早餐"
            className="flex-1 rounded-lg border border-input bg-background px-4 py-3 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          <button
            onClick={handleSearch}
            disabled={loading || !query.trim()}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-6 py-3 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <SearchIcon className="h-4 w-4" />}
            搜索
          </button>
        </div>
      </div>

      {/* 追问区域 */}
      {response?.status === 'clarifying' && (
        <div className="max-w-2xl mx-auto p-4 rounded-lg border border-primary/20 bg-primary/5">
          <p className="text-sm font-medium mb-2">{response.message}</p>
          <div className="flex gap-2">
            <input
              type="text"
              value={clarifyAnswer}
              onChange={(e) => setClarifyAnswer(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleClarify()}
              placeholder="请回答上述问题..."
              className="flex-1 rounded-md border border-input px-3 py-2 text-sm"
            />
            <button
              onClick={handleClarify}
              disabled={loading}
              className="rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:bg-primary/90"
            >
              确认
            </button>
          </div>
        </div>
      )}

      {/* 错误提示 */}
      {response?.status === 'failed' && (
        <div className="max-w-2xl mx-auto p-4 rounded-lg border border-destructive/20 bg-destructive/5 text-destructive text-sm">
          {response.message}
        </div>
      )}

      {/* 推荐结果 */}
      {response?.status === 'completed' && response.recommendations && (
        <div className="space-y-4">
          <DefaultDateNotice
            dateSource={response.date_source}
            checkIn={response.check_in}
            checkOut={response.check_out}
          />
          <h2 className="text-lg font-semibold">{response.message}</h2>
          {response.profile_error && response.profile_error_message && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              {response.profile_error_message}
            </div>
          )}
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {response.recommendations.map((rec) => (
              <HotelCard key={rec.rank} recommendation={rec} onClick={() => navigate(`/hotel/${rec.hotel.id}`)} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function DefaultDateNotice({
  dateSource,
  checkIn,
  checkOut,
}: {
  dateSource?: string
  checkIn?: string
  checkOut?: string
}) {
  if (dateSource !== 'system_default_after_clarify_limit') return null

  return (
    <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      <CalendarClock className="mt-0.5 h-4 w-4 shrink-0" />
      <div>
        <div className="font-medium">你暂未提供入住日期，系统已按当前日期为你查询价格。</div>
        <div className="mt-1 text-amber-800">
          当前使用 {checkIn || '今天'} 入住、{checkOut || '明天'} 离店；价格仅供该日期参考，可修改日期重新查询。
        </div>
      </div>
    </div>
  )
}

function HotelCard({ recommendation, onClick }: { recommendation: Recommendation; onClick: () => void }) {
  const { hotel, score, rank } = recommendation

  return (
    <div
      onClick={onClick}
      className="group cursor-pointer rounded-xl border bg-card p-4 shadow-sm hover:shadow-md transition-all hover:border-primary/30"
    >
      {/* 排名标记 */}
      <div className="flex items-start justify-between mb-3">
        <span className="inline-flex items-center justify-center w-7 h-7 rounded-full bg-primary text-primary-foreground text-xs font-bold">
          {rank}
        </span>
        <span className="text-lg font-bold text-primary">{score.final_score.toFixed(1)}</span>
      </div>

      {/* 酒店信息 */}
      <h3 className="font-semibold text-sm mb-1 group-hover:text-primary transition-colors">{hotel.name}</h3>

      <div className="flex items-center gap-2 text-xs text-muted-foreground mb-2">
        <MapPin className="h-3 w-3" />
        <span>{hotel.city}</span>
        {hotel.star && (
          <>
            <Star className="h-3 w-3 text-yellow-500" />
            <span>{hotel.star}星</span>
          </>
        )}
      </div>

      {/* 评分条 */}
      <div className="space-y-1 mb-3">
        <ScoreBar label="性价比" value={score.price_score} color="bg-green-500" />
        <ScoreBar label="口碑" value={score.review_score} color="bg-blue-500" />
        <ScoreBar label="颜值" value={score.visual_score} color="bg-purple-500" />
      </div>

      {/* 价格和标签 */}
      <MatchedFactorBadges factors={recommendation.matched_factors} />
      <div className="flex items-center justify-between">
        <div className="flex flex-wrap gap-1">
          {hotel.tags.slice(0, 3).map((tag) => (
            <span key={tag} className="inline-flex items-center gap-0.5 rounded-full bg-secondary px-2 py-0.5 text-xs">
              <Tag className="h-2.5 w-2.5" />
              {tag}
            </span>
          ))}
        </div>
        {hotel.min_price && (
          <span className="text-sm font-bold text-primary">¥{hotel.min_price}</span>
        )}
      </div>
    </div>
  )
}

function MatchedFactorBadges({
  factors,
}: {
  factors?: Record<'current_query' | 'user_profile' | 'default', string[]>
}) {
  if (!factors) return null
  const badges: Array<{ key: keyof typeof factors; label: string; className: string }> = [
    { key: 'current_query', label: '本次搜索命中', className: 'border-sky-200 bg-sky-50 text-sky-700' },
    { key: 'user_profile', label: '历史偏好命中', className: 'border-emerald-200 bg-emerald-50 text-emerald-700' },
  ]
  const visible = badges.filter((badge) => factors[badge.key]?.length)
  if (!visible.length) return null

  return (
    <div className="mb-3 flex flex-wrap gap-1.5">
      {visible.map((badge) => (
        <span key={badge.key} className={`rounded border px-2 py-0.5 text-[11px] ${badge.className}`}>
          {badge.label}
        </span>
      ))}
    </div>
  )
}

function ScoreBar({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-xs text-muted-foreground w-10">{label}</span>
      <div className="flex-1 h-1.5 rounded-full bg-secondary">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${value}%` }} />
      </div>
      <span className="text-xs font-medium w-8 text-right">{value.toFixed(0)}</span>
    </div>
  )
}
