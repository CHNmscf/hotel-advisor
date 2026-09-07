import { useEffect, useState } from 'react'
import { Check, Loader2, Save, Trash2 } from 'lucide-react'
import {
  clearUserPreferences,
  getUserPreferences,
  updateUserPreferences,
  type UserPreference,
} from '@/lib/api'
import { getAnonymousUserId } from '@/lib/session'

const defaultPrefs: UserPreference = {
  budget_min: undefined,
  budget_max: undefined,
  style_preference: '',
  brand_preference: [],
  scenario: '',
  location_preference: [],
  facility_preference: [],
  ota_preference: [],
  negative_preference: [],
}

const STYLE_OPTIONS = ['现代简约', '中式古典', '欧式豪华', '日式温馨', '工业风', '北欧清新', '田园风']
const BRAND_OPTIONS = ['亚朵', '全季', '汉庭', '锦江', '希尔顿', '万豪', '洲际', '如家']
const SCENARIO_OPTIONS = [
  { value: '', label: '未指定' },
  { value: 'leisure', label: '休闲度假' },
  { value: 'business', label: '商务出行' },
  { value: 'family', label: '亲子出游' },
  { value: 'couple', label: '情侣出行' },
  { value: 'budget', label: '预算优先' },
]

function parseList(value: string): string[] {
  return value
    .split(/[,，\n]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function formatList(value?: string[]): string {
  return (value || []).join('，')
}

export default function Preferences() {
  const [userId] = useState(() => getAnonymousUserId())
  const [prefs, setPrefs] = useState<UserPreference>(defaultPrefs)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [lastSavedAt, setLastSavedAt] = useState<string | undefined>()

  useEffect(() => {
    let cancelled = false
    async function loadPreferences() {
      setLoading(true)
      setError('')
      try {
        const res = await getUserPreferences(userId)
        if (cancelled) return
        setPrefs(res.preferences || defaultPrefs)
        setLastSavedAt(res.preferences?.updated_at)
      } catch {
        if (!cancelled) setError('读取偏好失败，已保留默认表单值')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    loadPreferences()
    return () => {
      cancelled = true
    }
  }, [userId])

  const handleSave = async () => {
    setSaving(true)
    setStatus('')
    setError('')
    try {
      const res = await updateUserPreferences(userId, prefs)
      setLastSavedAt(res.updated_at)
      setStatus('保存成功')
    } catch {
      setError('保存失败，请稍后重试')
    } finally {
      setSaving(false)
    }
  }

  const handleClear = async () => {
    setSaving(true)
    setStatus('')
    setError('')
    try {
      await clearUserPreferences(userId)
      setPrefs(defaultPrefs)
      setLastSavedAt(undefined)
      setStatus('偏好已清空')
    } catch {
      setError('清空偏好失败，请稍后重试')
    } finally {
      setSaving(false)
    }
  }

  const toggleBrand = (brand: string) => {
    const current = prefs.brand_preference || []
    setPrefs({
      ...prefs,
      brand_preference: current.includes(brand)
        ? current.filter((item) => item !== brand)
        : [...current, brand],
    })
  }

  if (loading) {
    return (
      <div className="mx-auto flex max-w-2xl items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在读取偏好
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold">偏好设置</h1>
        {lastSavedAt && (
          <p className="mt-1 text-sm text-muted-foreground">
            上次保存：{new Date(lastSavedAt).toLocaleString()}
          </p>
        )}
      </div>

      {status && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {status}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-destructive/20 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {error}
        </div>
      )}

      <section className="rounded-lg border bg-card p-5 space-y-4">
        <h2 className="font-semibold">预算范围</h2>
        <div className="grid grid-cols-2 gap-4">
          <NumberField
            label="最低预算"
            value={prefs.budget_min}
            onChange={(value) => setPrefs({ ...prefs, budget_min: value })}
          />
          <NumberField
            label="最高预算"
            value={prefs.budget_max}
            onChange={(value) => setPrefs({ ...prefs, budget_max: value })}
          />
        </div>
      </section>

      <section className="rounded-lg border bg-card p-5 space-y-4">
        <h2 className="font-semibold">装修风格偏好</h2>
        <div className="flex flex-wrap gap-2">
          {STYLE_OPTIONS.map((style) => (
            <button
              key={style}
              type="button"
              onClick={() =>
                setPrefs({ ...prefs, style_preference: style === prefs.style_preference ? '' : style })
              }
              className={`rounded-full px-4 py-1.5 text-sm border transition-colors ${
                style === prefs.style_preference
                  ? 'bg-primary text-primary-foreground border-primary'
                  : 'bg-background hover:bg-muted border-input'
              }`}
            >
              {style}
            </button>
          ))}
        </div>
      </section>

      <section className="rounded-lg border bg-card p-5 space-y-4">
        <h2 className="font-semibold">品牌偏好</h2>
        <div className="flex flex-wrap gap-2">
          {BRAND_OPTIONS.map((brand) => (
            <button
              key={brand}
              type="button"
              onClick={() => toggleBrand(brand)}
              className={`rounded-full px-4 py-1.5 text-sm border transition-colors ${
                prefs.brand_preference?.includes(brand)
                  ? 'bg-primary text-primary-foreground border-primary'
                  : 'bg-background hover:bg-muted border-input'
              }`}
            >
              {brand}
            </button>
          ))}
        </div>
      </section>

      <section className="rounded-lg border bg-card p-5 space-y-4">
        <h2 className="font-semibold">出行场景</h2>
        <select
          value={prefs.scenario || ''}
          onChange={(event) => setPrefs({ ...prefs, scenario: event.target.value })}
          className="w-full rounded-md border px-3 py-2 text-sm bg-background"
        >
          {SCENARIO_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </section>

      <section className="rounded-lg border bg-card p-5 space-y-4">
        <h2 className="font-semibold">更多偏好</h2>
        <TextListField
          label="位置偏好"
          value={prefs.location_preference}
          placeholder="近地铁，近景区"
          onChange={(value) => setPrefs({ ...prefs, location_preference: value })}
        />
        <TextListField
          label="设施偏好"
          value={prefs.facility_preference}
          placeholder="早餐，停车场，健身房"
          onChange={(value) => setPrefs({ ...prefs, facility_preference: value })}
        />
        <TextListField
          label="OTA 平台偏好"
          value={prefs.ota_preference}
          placeholder="携程，美团"
          onChange={(value) => setPrefs({ ...prefs, ota_preference: value })}
        />
        <TextListField
          label="负向偏好"
          value={prefs.negative_preference}
          placeholder="老旧酒店，无窗房"
          onChange={(value) => setPrefs({ ...prefs, negative_preference: value })}
        />
      </section>

      <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
        <button
          type="button"
          onClick={handleSave}
          disabled={saving}
          className="flex items-center justify-center gap-2 rounded-lg bg-primary py-3 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          保存偏好
        </button>
        <button
          type="button"
          onClick={handleClear}
          disabled={saving}
          className="flex items-center justify-center gap-2 rounded-lg border px-5 py-3 text-sm font-medium hover:bg-muted disabled:opacity-50"
        >
          {status === '偏好已清空' ? <Check className="h-4 w-4" /> : <Trash2 className="h-4 w-4" />}
          清空偏好
        </button>
      </div>
    </div>
  )
}

function NumberField({
  label,
  value,
  onChange,
}: {
  label: string
  value?: number
  onChange: (value: number | undefined) => void
}) {
  return (
    <label className="block">
      <span className="text-xs text-muted-foreground">{label}</span>
      <input
        type="number"
        value={value ?? ''}
        min={0}
        onChange={(event) => onChange(event.target.value ? Number(event.target.value) : undefined)}
        className="mt-1 w-full rounded-md border px-3 py-2 text-sm"
      />
    </label>
  )
}

function TextListField({
  label,
  value,
  placeholder,
  onChange,
}: {
  label: string
  value?: string[]
  placeholder: string
  onChange: (value: string[]) => void
}) {
  return (
    <label className="block">
      <span className="text-xs text-muted-foreground">{label}</span>
      <input
        type="text"
        value={formatList(value)}
        placeholder={placeholder}
        onChange={(event) => onChange(parseList(event.target.value))}
        className="mt-1 w-full rounded-md border px-3 py-2 text-sm"
      />
    </label>
  )
}
