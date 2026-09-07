import { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft, ExternalLink, Star, MapPin, Tag, TrendingUp, ShieldQuestion } from 'lucide-react'
import { getHotelDetail, type HotelDetailResponse } from '@/lib/api'

const PLATFORM_LABELS: Record<string, string> = {
  ctrip: '携程',
  meituan: '美团',
  douyin: '抖音',
  fliggy: '飞猪',
  booking: 'Booking',
  other: '其他平台',
}

const DIMENSION_LABELS: Record<string, string> = {
  hygiene: '卫生',
  service: '服务',
  facility: '设施',
  noise: '安静',
  location: '位置',
  traffic: '交通',
  breakfast: '早餐',
  value: '价值感',
  visible_cleanliness: '可见整洁',
  maintenance_newness: '维护新旧',
  lighting_space: '采光空间',
  design_coherence: '设计协调',
  authenticity: '图片可信',
  cross_image_consistency: '多图一致',
  scene_uniqueness: '空间辨识度',
}

export default function HotelDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [data, setData] = useState<HotelDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!id) return
    setLoading(true)
    getHotelDetail(id)
      .then((res) => {
        if (res.detail) setError(res.detail)
        else setData(res)
      })
      .catch(() => setError('加载失败'))
      .finally(() => setLoading(false))
  }, [id])

  if (loading) return <div className="flex justify-center py-20 text-muted-foreground">加载中...</div>
  if (error || !data) {
    return (
      <div className="text-center py-20">
        <p className="text-destructive mb-4">{error || '酒店未找到'}</p>
        <button onClick={() => navigate('/')} className="text-primary hover:underline">返回搜索</button>
      </div>
    )
  }

  const { hotel, reputation, quality, visual_assessment: visual, outbound_links: links } = data

  return (
    <div className="space-y-6">
      <button onClick={() => navigate(-1)} className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> 返回
      </button>

      <div className="rounded-xl border bg-card p-6">
        <h1 className="text-2xl font-bold">{hotel.name}</h1>
        <div className="flex flex-wrap items-center gap-3 mt-2 text-sm text-muted-foreground">
          <span className="flex items-center gap-1"><MapPin className="h-4 w-4" />{hotel.city} {hotel.address}</span>
          {hotel.star && <span className="flex items-center gap-1"><Star className="h-4 w-4 text-yellow-500" />{hotel.star}星</span>}
        </div>
        {hotel.tags.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-3">
            {hotel.tags.map((tag) => <span key={tag} className="inline-flex items-center gap-1 rounded-full bg-secondary px-3 py-1 text-xs"><Tag className="h-3 w-3" />{tag}</span>)}
          </div>
        )}
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <MetricCard label="酒店客观质量" value={quality?.hotel_quality_score} confidence={quality?.quality_confidence} />
        <MetricCard label="动态口碑" value={reputation?.dynamic_reputation_score} confidence={reputation?.reputation_confidence} />
        <MetricCard label="视觉品质" value={visual?.visual_quality_score} confidence={visual?.visual_confidence} />
      </div>

      {reputation?.trend === 'improving' && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
          <TrendingUp className="h-4 w-4" />近期评价相较历史基线呈改善趋势，分数会按恢复规则逐步上调。
        </div>
      )}

      <section className="rounded-xl border bg-card p-5">
        <h2 className="font-semibold mb-3">动态口碑维度</h2>
        {reputation ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(reputation.dimension_scores).map(([key, item]) => (
              <MetricCard key={key} label={DIMENSION_LABELS[key] || key} value={item.score} confidence={item.confidence} compact />
            ))}
          </div>
        ) : <Insufficient text="评价证据不足，暂不生成中性分。" />}
      </section>

      <section className="rounded-xl border bg-card p-5">
        <h2 className="font-semibold mb-3">多图视觉分析</h2>
        {visual ? (
          <>
            <p className="mb-1 text-sm text-muted-foreground">{visual.summary}</p>
            <p className="mb-3 text-xs text-muted-foreground">视觉类别：{styleLabel(visual.style_classification)}</p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(visual.dimension_scores).map(([key, value]) => (
                <MetricCard key={key} label={DIMENSION_LABELS[key] || key} value={value} compact />
              ))}
            </div>
            <p className="mt-3 text-xs text-muted-foreground">场景覆盖：{visual.scene_coverage.join('、') || '不足'}</p>
            {visual.contradicted_claims.length > 0 && <p className="mt-2 text-sm text-amber-700">现有多场景图片与“{visual.contradicted_claims.join('、')}”描述存在差异。</p>}
          </>
        ) : <Insufficient text="图片资料不足，暂不参与强排序。" />}
      </section>

      <section className="rounded-xl border bg-card">
        <div className="border-b px-6 py-4">
          <h2 className="font-semibold">前往平台查看</h2>
          <p className="mt-1 text-xs text-muted-foreground">本站当前不承诺实时价格，请在目标平台确认日期、房型、券和最终价。</p>
        </div>
        <div className="flex flex-wrap gap-3 p-6">
          {links.length ? links.map((link) => (
            <a key={`${link.platform}-${link.url}`} href={link.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-sm text-primary hover:bg-muted">
              {PLATFORM_LABELS[link.platform] || link.platform}<ExternalLink className="h-4 w-4" />
            </a>
          )) : <Insufficient text="暂未验证到可用的平台酒店详情链接。" />}
        </div>
      </section>
    </div>
  )
}

function MetricCard({ label, value, confidence, compact = false }: { label: string; value?: number; confidence?: number; compact?: boolean }) {
  return (
    <div className={`rounded-lg border bg-background ${compact ? 'p-3' : 'p-4'}`}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={`${compact ? 'text-xl' : 'text-2xl'} font-bold mt-1`}>{value == null ? '未知' : value.toFixed(1)}</p>
      {confidence != null && <p className="text-xs text-muted-foreground mt-1">置信度 {(confidence * 100).toFixed(0)}%</p>}
    </div>
  )
}

function Insufficient({ text }: { text: string }) {
  return <div className="flex items-center gap-2 text-sm text-muted-foreground"><ShieldQuestion className="h-4 w-4" />{text}</div>
}

function styleLabel(value: string) {
  return ({ modern: '现代且维护良好', aging: '可见老化', well_maintained_traditional: '传统/复古且维护良好', uncertain: '资料不足，无法归类' } as Record<string, string>)[value] || value
}
