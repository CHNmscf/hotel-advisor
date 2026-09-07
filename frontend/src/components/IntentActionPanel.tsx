import { CheckCircle2, ExternalLink, Hotel, ShieldCheck } from 'lucide-react'
import type { IntentAction } from '@/lib/api'

export default function IntentActionPanel({
  action,
  onHotelClick,
}: {
  action?: IntentAction
  onHotelClick: (hotelId: string) => void
}) {
  if (!action) return null

  if (action.type === 'hotel_detail' && action.hotel_uid) {
    return (
      <button
        type="button"
        disabled={!action.available}
        onClick={() => onHotelClick(action.hotel_uid!)}
        className="inline-flex items-center gap-2 rounded-lg border bg-card px-4 py-2 text-sm font-medium hover:border-primary/40 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <Hotel className="h-4 w-4" />
        查看{action.hotel_name ? `「${action.hotel_name}」` : '酒店'}详情
      </button>
    )
  }

  if (action.type === 'outbound_request') {
    return (
      <div className="flex flex-wrap gap-2">
        {(action.links || []).map((link) => (
          <a
            key={`${link.platform}-${link.url}`}
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-2 rounded-lg border bg-card px-4 py-2 text-sm font-medium hover:border-primary/40"
          >
            前往 {link.platform}
            <ExternalLink className="h-4 w-4" />
          </a>
        ))}
      </div>
    )
  }

  if (action.type === 'recommendation_explain' && action.decision) {
    const decision = action.decision
    return (
      <div className="rounded-xl border bg-card p-4 text-sm">
        <div className="mb-3 flex items-center gap-2 font-medium">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          第 {decision.rank} 名的结构化推荐依据
        </div>
        <div className="grid grid-cols-3 gap-3 text-center">
          <Metric label="酒店质量" value={decision.hotel_quality_score} />
          <Metric label="个人匹配" value={decision.personal_match_score} />
          <Metric label="资料可信度" value={decision.recommendation_confidence * 100} />
        </div>
        {decision.matched_factors.length > 0 && (
          <p className="mt-3 text-muted-foreground">
            命中因素：{decision.matched_factors.join('、')}
          </p>
        )}
        {decision.risk_flags.length > 0 && (
          <p className="mt-1 text-amber-700">风险提示：{decision.risk_flags.join('、')}</p>
        )}
        {decision.data_gaps.length > 0 && (
          <p className="mt-1 text-muted-foreground">
            资料缺口：{decision.data_gaps.join('、')}
          </p>
        )}
      </div>
    )
  }

  if (action.type === 'feedback' || action.type === 'reset_context') {
    return (
      <div className="inline-flex items-center gap-2 text-sm text-emerald-700">
        <CheckCircle2 className="h-4 w-4" />
        {action.type === 'feedback'
          ? action.recorded
            ? '已写入当前推荐的反馈记录'
            : '反馈未写入'
          : '当前会话已重置'}
      </div>
    )
  }

  return null
}

function Metric({ label, value }: { label: string; value?: number }) {
  return (
    <div className="rounded-lg bg-secondary px-2 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="font-semibold">{value == null ? '未知' : value.toFixed(0)}</div>
    </div>
  )
}
