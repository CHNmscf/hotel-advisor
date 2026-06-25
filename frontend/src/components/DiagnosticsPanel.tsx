import { useEffect, useMemo, useState } from 'react'
import { Activity, AlertTriangle, CheckCircle2, RefreshCw, X } from 'lucide-react'
import {
  getDiagnosticSummary,
  getLatestDiagnosticTrace,
  getLatestTestDiagnostics,
  type DiagnosticEvent,
  type DiagnosticQueryTrace,
  type DiagnosticSummary,
  type DiagnosticTestRun,
} from '@/lib/api'

type Props = {
  open: boolean
  onClose: () => void
}

const EMPTY_SUMMARY: DiagnosticSummary = {
  request_count: 0,
  success_rate: 0,
  error_rate: 0,
  avg_duration_ms: 0,
  p95_duration_ms: 0,
  estimated_cost: 0,
  rag_hit_rate: 0,
  recent_errors: [],
}

export default function DiagnosticsPanel({ open, onClose }: Props) {
  const [summary, setSummary] = useState<DiagnosticSummary>(EMPTY_SUMMARY)
  const [trace, setTrace] = useState<DiagnosticQueryTrace>({ events: [] })
  const [tests, setTests] = useState<DiagnosticTestRun | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const [summaryData, traceData, testData] = await Promise.all([
        getDiagnosticSummary(),
        getLatestDiagnosticTrace(),
        getLatestTestDiagnostics(),
      ])
      setSummary(summaryData)
      setTrace(traceData)
      setTests(testData)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'failed to load diagnostics')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) void load()
  }, [open])

  const agentEvents = useMemo(
    () => trace.events.filter((event) => event.component === 'agent' || event.component === 'api'),
    [trace.events],
  )
  const ragEvents = useMemo(
    () => trace.events.filter((event) => event.component === 'rag'),
    [trace.events],
  )

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[80] bg-black/20 backdrop-blur-sm" role="dialog" aria-modal="true">
      <div className="fixed bottom-4 right-4 top-4 flex w-[min(920px,calc(100vw-2rem))] flex-col rounded-lg border bg-background shadow-2xl">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-primary" />
            <div>
              <div className="text-sm font-semibold">诊断面板</div>
              <div className="text-xs text-muted-foreground">
                {trace.query_id ? `Query ${trace.query_id}` : '暂无查询链路'}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={load}
              disabled={loading}
              className="rounded-md p-2 text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-50"
              title="刷新"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-2 text-muted-foreground hover:bg-secondary hover:text-foreground"
              title="关闭"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {error && (
            <div className="mb-4 flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertTriangle className="h-4 w-4" />
              {error}
            </div>
          )}

          {!error && summary.request_count === 0 && !trace.events.length && (
            <div className="mb-4 rounded-md border bg-secondary/40 px-3 py-2 text-sm text-muted-foreground">
              暂无诊断数据，运行一次搜索或测试后刷新。
            </div>
          )}

          <div className="grid gap-3 md:grid-cols-4">
            <MetricDonut label="成功率" value={summary.success_rate} tone="success" />
            <MetricDonut label="错误率" value={summary.error_rate} tone="danger" />
            <MetricTile label="P95 耗时" value={`${summary.p95_duration_ms.toFixed(0)} ms`} />
            <MetricTile label="估算成本" value={`$${summary.estimated_cost.toFixed(4)}`} />
          </div>

          <section className="mt-4 rounded-lg border p-3">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold">链路时间线</h2>
              <span className="text-xs text-muted-foreground">{agentEvents.length} events</span>
            </div>
            <Timeline events={agentEvents} />
          </section>

          <section className="mt-4 grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border p-3">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold">RAG 状态</h2>
                <span className="text-xs text-muted-foreground">
                  命中率 {(summary.rag_hit_rate * 100).toFixed(0)}%
                </span>
              </div>
              <RagBars events={ragEvents} />
            </div>

            <div className="rounded-lg border p-3">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold">测试概览</h2>
                <span className="text-xs text-muted-foreground">{tests?.status || 'empty'}</span>
              </div>
              <TestBars tests={tests} />
            </div>
          </section>

          <section className="mt-4 rounded-lg border p-3">
            <h2 className="mb-3 text-sm font-semibold">最近错误</h2>
            <div className="space-y-2">
              {summary.recent_errors.length === 0 ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  暂无错误事件
                </div>
              ) : (
                summary.recent_errors.map((event) => <EventRow key={event.event_id} event={event} />)
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}

function MetricTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border p-3">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-2 text-xl font-semibold">{value}</div>
    </div>
  )
}

function MetricDonut({ label, value, tone }: { label: string; value: number; tone: 'success' | 'danger' }) {
  const percent = Math.max(0, Math.min(100, value * 100))
  const color = tone === 'success' ? '#059669' : '#dc2626'
  return (
    <div className="rounded-lg border p-3">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-2 flex items-center gap-3">
        <div
          className="grid h-14 w-14 place-items-center rounded-full text-xs font-semibold"
          style={{
            background: `conic-gradient(${color} ${percent}%, hsl(var(--secondary)) 0)`,
          }}
        >
          <div className="grid h-10 w-10 place-items-center rounded-full bg-background">
            {percent.toFixed(0)}%
          </div>
        </div>
        <div className="text-xs text-muted-foreground">最近事件</div>
      </div>
    </div>
  )
}

function Timeline({ events }: { events: DiagnosticEvent[] }) {
  if (!events.length) {
    return <div className="text-sm text-muted-foreground">暂无链路事件</div>
  }
  return (
    <div className="flex gap-2 overflow-x-auto pb-1">
      {events.slice(-12).map((event) => (
        <div key={event.event_id} className="min-w-36 rounded-md border bg-secondary/30 p-2">
          <div className="flex items-center gap-1 text-xs font-medium">
            <span className={`h-2 w-2 rounded-full ${statusDot(event.status)}`} />
            {event.operation}
          </div>
          <div className="mt-1 text-[11px] text-muted-foreground">{event.duration_ms ?? 0} ms</div>
          {event.fallback_reason && (
            <div className="mt-1 truncate text-[11px] text-amber-700">{event.fallback_reason}</div>
          )}
        </div>
      ))}
    </div>
  )
}

function RagBars({ events }: { events: DiagnosticEvent[] }) {
  if (!events.length) return <div className="text-sm text-muted-foreground">暂无 RAG 事件</div>
  return (
    <div className="space-y-2">
      {events.slice(-6).map((event) => {
        const hits = Number(event.metrics.hit_count || 0)
        const width = Math.min(100, hits * 20)
        return (
          <div key={event.event_id}>
            <div className="mb-1 flex justify-between text-xs">
              <span>{event.operation}</span>
              <span className="text-muted-foreground">{hits} hits</span>
            </div>
            <div className="h-2 rounded-full bg-secondary">
              <div className={`h-2 rounded-full ${event.status === 'error' ? 'bg-red-500' : 'bg-sky-500'}`} style={{ width: `${width}%` }} />
            </div>
          </div>
        )
      })}
    </div>
  )
}

function TestBars({ tests }: { tests: DiagnosticTestRun | null }) {
  const groups = tests?.by_component || {}
  const entries = Object.entries(groups)
  if (!tests || !entries.length) return <div className="text-sm text-muted-foreground">暂无测试报告</div>
  return (
    <div className="space-y-2">
      {entries.map(([name, item]) => {
        const total = Math.max(1, item.passed + item.failed + item.skipped)
        return (
          <div key={name}>
            <div className="mb-1 flex justify-between text-xs">
              <span>{name}</span>
              <span className="text-muted-foreground">{item.passed}/{total}</span>
            </div>
            <div className="flex h-2 overflow-hidden rounded-full bg-secondary">
              <div className="bg-emerald-500" style={{ width: `${(item.passed / total) * 100}%` }} />
              <div className="bg-red-500" style={{ width: `${(item.failed / total) * 100}%` }} />
              <div className="bg-slate-400" style={{ width: `${(item.skipped / total) * 100}%` }} />
            </div>
          </div>
        )
      })}
    </div>
  )
}

function EventRow({ event }: { event: DiagnosticEvent }) {
  return (
    <div className="rounded-md border px-3 py-2 text-xs">
      <div className="flex items-center justify-between">
        <span className="font-medium">{event.component}.{event.operation}</span>
        <span className="text-muted-foreground">{event.error_type || event.status}</span>
      </div>
      {event.error_message && <div className="mt-1 text-muted-foreground">{event.error_message}</div>}
    </div>
  )
}

function statusDot(status: string) {
  if (status === 'error') return 'bg-red-500'
  if (status === 'degraded') return 'bg-amber-500'
  return 'bg-emerald-500'
}
