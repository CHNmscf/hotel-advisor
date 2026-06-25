import { useState } from 'react'
import { Plus, X, GitCompare, Trophy, DollarSign, MessageSquare, Palette } from 'lucide-react'
import { compareHotels, type CompareResponse, type HotelComparison } from '@/lib/api'

export default function Compare() {
  const [hotels, setHotels] = useState<{ name: string; city: string; star: number; rating: number; price: number }[]>([])
  const [result, setResult] = useState<CompareResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [scenario, setScenario] = useState('leisure')

  // 添加酒店表单
  const [form, setForm] = useState({ name: '', city: '', star: 4, rating: 4.5, price: 400 })

  const addHotel = () => {
    if (!form.name.trim() || hotels.length >= 5) return
    setHotels([...hotels, { ...form }])
    setForm({ name: '', city: '', star: 4, rating: 4.5, price: 400 })
  }

  const removeHotel = (idx: number) => {
    setHotels(hotels.filter((_, i) => i !== idx))
    setResult(null)
  }

  const handleCompare = async () => {
    if (hotels.length < 2) return
    setLoading(true)
    try {
      const data = hotels.map((h) => ({
        name: h.name,
        city: h.city,
        star: h.star,
        rating: h.rating,
        prices: [{ platform: 'ctrip', room_type: '标准间', price: h.price }],
      }))
      const res = await compareHotels(data, scenario)
      setResult(res)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">横向对比</h1>
      <p className="text-muted-foreground text-sm">添加 2~5 家酒店进行多维度对比分析</p>

      {/* 添加表单 */}
      <div className="rounded-xl border bg-card p-4">
        <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
          <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="酒店名称" className="col-span-2 rounded-md border px-3 py-2 text-sm" />
          <input value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })}
            placeholder="城市" className="rounded-md border px-3 py-2 text-sm" />
          <input type="number" value={form.star} onChange={(e) => setForm({ ...form, star: +e.target.value })}
            placeholder="星级" min={1} max={5} className="rounded-md border px-3 py-2 text-sm" />
          <input type="number" value={form.price} onChange={(e) => setForm({ ...form, price: +e.target.value })}
            placeholder="价格" className="rounded-md border px-3 py-2 text-sm" />
          <button onClick={addHotel} disabled={!form.name.trim() || hotels.length >= 5}
            className="flex items-center justify-center gap-1 rounded-md bg-primary text-primary-foreground text-sm py-2 hover:bg-primary/90 disabled:opacity-50">
            <Plus className="h-4 w-4" /> 添加
          </button>
        </div>
      </div>

      {/* 已添加酒店 */}
      {hotels.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {hotels.map((h, i) => (
            <span key={i} className="inline-flex items-center gap-2 rounded-full border px-3 py-1 text-sm">
              {h.name} ({h.star}星 ¥{h.price})
              <button onClick={() => removeHotel(i)} className="text-muted-foreground hover:text-destructive">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}

      {/* 场景选择 + 对比按钮 */}
      <div className="flex items-center gap-4">
        <select value={scenario} onChange={(e) => setScenario(e.target.value)}
          className="rounded-md border px-3 py-2 text-sm bg-background">
          <option value="leisure">休闲度假</option>
          <option value="business">商务出行</option>
          <option value="family">亲子出游</option>
          <option value="couple">情侣蜜月</option>
          <option value="budget">穷游背包</option>
        </select>
        <button onClick={handleCompare} disabled={hotels.length < 2 || loading}
          className="flex items-center gap-2 rounded-md bg-primary px-6 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
          <GitCompare className="h-4 w-4" />
          {loading ? '对比中...' : '开始对比'}
        </button>
      </div>

      {/* 对比结果 */}
      {result && (
        <div className="space-y-4">
          {/* 各维度最优 */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <HighlightCard icon={<Trophy className="h-5 w-5 text-yellow-500" />} label="综合最优" value={result.highlights.best_overall} />
            <HighlightCard icon={<DollarSign className="h-5 w-5 text-green-500" />} label="最高性价比" value={result.highlights.best_price} />
            <HighlightCard icon={<MessageSquare className="h-5 w-5 text-blue-500" />} label="口碑最佳" value={result.highlights.best_review} />
            <HighlightCard icon={<Palette className="h-5 w-5 text-purple-500" />} label="颜值最高" value={result.highlights.best_visual} />
          </div>

          {/* 详细对比表格 */}
          <div className="rounded-xl border overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="px-4 py-3 text-left font-medium">酒店</th>
                  <th className="px-4 py-3 text-center font-medium">综合分</th>
                  <th className="px-4 py-3 text-center font-medium">性价比</th>
                  <th className="px-4 py-3 text-center font-medium">口碑</th>
                  <th className="px-4 py-3 text-center font-medium">颜值</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {result.comparison.map((item, i) => (
                  <CompareRow key={i} item={item} isFirst={i === 0} />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function HighlightCard({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="rounded-lg border bg-card p-3 text-center">
      <div className="flex justify-center mb-1">{icon}</div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-sm font-semibold truncate">{value}</p>
    </div>
  )
}

function CompareRow({ item, isFirst }: { item: HotelComparison; isFirst: boolean }) {
  return (
    <tr className={isFirst ? 'bg-primary/5' : ''}>
      <td className="px-4 py-3">
        <div className="font-medium">{item.name}</div>
        <div className="text-xs text-muted-foreground">{item.city} · {item.star}星 · ¥{item.min_price}</div>
      </td>
      <td className="px-4 py-3 text-center">
        <span className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-primary/10 text-primary font-bold text-sm">
          {item.scores.final?.toFixed(0)}
        </span>
      </td>
      <td className="px-4 py-3 text-center text-sm">{item.scores.price?.toFixed(0)}</td>
      <td className="px-4 py-3 text-center text-sm">{item.scores.review?.toFixed(0)}</td>
      <td className="px-4 py-3 text-center text-sm">{item.scores.visual?.toFixed(0)}</td>
    </tr>
  )
}
