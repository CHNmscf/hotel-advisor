import { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft, ExternalLink, Star, MapPin, Tag, TrendingDown, CalendarClock } from 'lucide-react'
import { getHotelDetail } from '@/lib/api'

interface HotelDetailData {
  hotel: {
    id: string
    name: string
    address: string
    city: string
    brand?: string
    star?: number
    rating?: number
    image_urls: string[]
    tags: string[]
  }
  prices: {
    platform: string
    room_type: string
    price: number
    has_breakfast?: boolean
    url?: string
  }[]
  price_summary: {
    platform_count: number
    min_price?: number
    best_platform?: string
    max_saving?: number
    saving_tip?: string
  }
  check_in?: string
  check_out?: string
  date_source?: string
}

const PLATFORM_LABELS: Record<string, string> = {
  ctrip: '携程',
  meituan: '美团',
  douyin: '抖音',
  fliggy: '飞猪',
  booking: 'Booking',
  other: '其他',
}

export default function HotelDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [data, setData] = useState<HotelDetailData | null>(null)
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

  if (loading) {
    return <div className="flex justify-center py-20 text-muted-foreground">加载中...</div>
  }

  if (error || !data) {
    return (
      <div className="text-center py-20">
        <p className="text-destructive mb-4">{error || '酒店未找到'}</p>
        <button onClick={() => navigate('/')} className="text-primary hover:underline">返回搜索</button>
      </div>
    )
  }

  const { hotel, prices, price_summary } = data

  return (
    <div className="space-y-6">
      {/* 返回按钮 */}
      <button onClick={() => navigate(-1)} className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> 返回
      </button>

      {/* 酒店基本信息 */}
      <div className="rounded-xl border bg-card p-6">
        <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">{hotel.name}</h1>
            <div className="flex items-center gap-3 mt-2 text-sm text-muted-foreground">
              <span className="flex items-center gap-1"><MapPin className="h-4 w-4" />{hotel.city} {hotel.address}</span>
              {hotel.star && <span className="flex items-center gap-1"><Star className="h-4 w-4 text-yellow-500" />{hotel.star}星</span>}
              {hotel.rating && <span className="font-medium text-primary">{hotel.rating}分</span>}
            </div>
            {hotel.tags.length > 0 && (
              <div className="flex flex-wrap gap-2 mt-3">
                {hotel.tags.map((tag) => (
                  <span key={tag} className="inline-flex items-center gap-1 rounded-full bg-secondary px-3 py-1 text-xs">
                    <Tag className="h-3 w-3" />{tag}
                  </span>
                ))}
              </div>
            )}
          </div>
          {price_summary.min_price && (
            <div className="text-right">
              <p className="text-3xl font-bold text-primary">¥{price_summary.min_price}</p>
              <p className="text-xs text-muted-foreground">起 · {PLATFORM_LABELS[price_summary.best_platform || ''] || price_summary.best_platform}</p>
            </div>
          )}
        </div>
      </div>

      {/* 价差提示 */}
      {price_summary.saving_tip && (
        <div className="flex items-center gap-2 rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-700">
          <TrendingDown className="h-4 w-4" />
          <span className="font-medium">{price_summary.saving_tip}</span>
          <span className="text-xs">（覆盖 {price_summary.platform_count} 个平台）</span>
        </div>
      )}

      <DefaultDateNotice
        dateSource={data.date_source}
        checkIn={data.check_in}
        checkOut={data.check_out}
      />

      {/* 跨平台比价表 */}
      <div className="rounded-xl border bg-card">
        <div className="border-b px-6 py-4">
          <h2 className="font-semibold">跨平台比价</h2>
        </div>
        <div className="divide-y">
          {prices.length > 0 ? (
            prices.map((p, i) => (
              <div key={i} className="flex items-center justify-between px-6 py-3 hover:bg-muted/50">
                <div className="flex items-center gap-3">
                  <span className="inline-flex items-center justify-center w-16 rounded bg-secondary px-2 py-1 text-xs font-medium">
                    {PLATFORM_LABELS[p.platform] || p.platform}
                  </span>
                  <span className="text-sm">{p.room_type}</span>
                  {p.has_breakfast && <span className="text-xs text-green-600 bg-green-50 px-1.5 py-0.5 rounded">含早</span>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-lg font-bold">¥{p.price}</span>
                  {p.url && (
                    <a href={p.url} target="_blank" rel="noopener noreferrer" className="text-primary hover:text-primary/80">
                      <ExternalLink className="h-4 w-4" />
                    </a>
                  )}
                </div>
              </div>
            ))
          ) : (
            <div className="px-6 py-8 text-center text-muted-foreground text-sm">暂无价格数据</div>
          )}
        </div>
      </div>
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
