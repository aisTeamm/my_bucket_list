import { useEffect, useMemo, useState } from 'react'
import L from 'leaflet'
import { MapContainer, Marker, Popup, TileLayer } from 'react-leaflet'

const W_FIELDS = [
  ['temp', '기온(°C)'], ['rain', '강수(mm)'], ['wind', '풍속(m/s)'], ['humidity', '습도(%)'],
]
const pad = (n) => String(n).padStart(2, '0')
const fmtTs = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`
const DOW = '일월화수목금토'

function nextHours(n) {
  const d = new Date()
  d.setMinutes(0, 0, 0)
  return Array.from({ length: n }, (_, i) => new Date(d.getTime() + (i + 1) * 3600e3))
}

// 순유출 > 0: 빨강(부족 우려), < 0: 파랑(쌓임), 0 근처: 회색
function color(net, scale) {
  const t = Math.max(-1, Math.min(1, net / scale))
  const [r, g, b] = t > 0 ? [215, 48, 31] : [33, 102, 172]
  const a = Math.abs(t)
  const mix = (c) => Math.round(170 + (c - 170) * a)
  return `rgb(${mix(r)},${mix(g)},${mix(b)})`
}

// 색 = 순유출, 크기 = 예측 대여량
function pinIcon(fill, rent) {
  const h = Math.round(24 + Math.min(Math.sqrt(rent) * 2.5, 18))
  const w = Math.round(h * 0.75)
  return L.divIcon({
    className: 'pin',
    iconSize: [w, h], iconAnchor: [w / 2, h], popupAnchor: [0, -h + 4],
    html: `<svg width="${w}" height="${h}" viewBox="0 0 24 32"><path d="M12 1C5.9 1 1 5.9 1 12c0 8.3 11 19 11 19s11-10.7 11-19C23 5.9 18.1 1 12 1z" fill="${fill}" stroke="#fff" stroke-width="1.5"/><circle cx="12" cy="12" r="4.2" fill="#fff"/></svg>`,
  })
}

export default function App() {
  const hours = useMemo(() => nextHours(48), [])
  const [ts, setTs] = useState(fmtTs(hours[0]))
  const [stations, setStations] = useState([])
  const [data, setData] = useState(null)
  const [manual, setManual] = useState(false)
  const [form, setForm] = useState({ temp: 15, rain: 0, wind: 2, humidity: 60 })
  const [applied, setApplied] = useState(null) // 직접 입력 적용 값
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [map, setMap] = useState(null)

  useEffect(() => {
    fetch('/api/stations').then((r) => r.json()).then(setStations).catch(() => setError('서버에 연결할 수 없습니다.'))
  }, [])

  useEffect(() => {
    if (manual && !applied) { setLoading(false); return } // 직접 입력 모드: 적용을 누를 때까지 요청하지 않음
    const q = new URLSearchParams({ ts, ...(manual ? applied : {}) })
    const ac = new AbortController()
    setLoading(true)
    fetch(`/api/predictions?${q}`, { signal: ac.signal })
      .then(async (r) => {
        if (r.ok) return r.json()
        if (r.status === 503 || r.status === 422) {
          setManual(true)
          throw new Error(r.status === 503
            ? '날씨 예보를 가져오지 못했습니다. 날씨를 직접 입력하고 적용을 누르세요.'
            : '이 시각의 예보가 없습니다. 날씨를 직접 입력하고 적용을 누르세요.')
        }
        throw new Error(`요청 실패 (${r.status})`)
      })
      .then((d) => { setData(d); setError('') })
      .then(() => setLoading(false), (e) => {
        if (e.name === 'AbortError') return // 더 새 요청이 진행 중
        setError(e.message)
        setLoading(false)
      })
    return () => ac.abort()
  }, [ts, manual, applied])

  const byId = useMemo(() => Object.fromEntries((data?.predictions ?? []).map((p) => [p.station_id, p])), [data])
  const scale = useMemo(() => {
    const v = (data?.predictions ?? []).map((p) => Math.abs(p.net_out)).sort((a, b) => a - b)
    return Math.max(1, v[Math.floor(v.length * 0.95)] ?? 1) // 상위 5%에서 색이 포화
  }, [data])
  const top = useMemo(() => [...(data?.predictions ?? [])].sort((a, b) => b.net_out - a.net_out).slice(0, 10), [data])
  const stById = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s])), [stations])

  const w = data?.weather
  return (
    <div className="app">
      <header className="bar">
        <h1>따릉이 수요 예측</h1>
        <label>
          예측 시각
          <select value={ts} onChange={(e) => setTs(e.target.value)}>
            {hours.map((d) => (
              <option key={d.getTime()} value={fmtTs(d)}>
                {d.getMonth() + 1}/{d.getDate()}({DOW[d.getDay()]}) {pad(d.getHours())}:00–{pad((d.getHours() + 1) % 24)}:00
              </option>
            ))}
          </select>
        </label>
        <span className="weather">
          {w ? `${w.temp.toFixed(1)}°C · 강수 ${w.rain}mm · 바람 ${w.wind.toFixed(1)}m/s · 습도 ${Math.round(w.humidity)}% (${w.source === 'manual' ? '직접 입력' : '예보'})` : '날씨 —'}
        </span>
        <label className="toggle">
          <input type="checkbox" checked={manual} onChange={(e) => { setManual(e.target.checked); if (!e.target.checked) setApplied(null) }} />
          날씨 직접 입력
        </label>
        {loading && <span className="muted">불러오는 중…</span>}
      </header>

      {manual && (
        <form className="bar sub" onSubmit={(e) => { e.preventDefault(); setApplied({ ...form }) }}>
          {W_FIELDS.map(([k, label]) => (
            <label key={k}>
              {label}
              <input type="number" step="0.1" required value={form[k]}
                onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            </label>
          ))}
          <button type="submit">적용</button>
        </form>
      )}
      {error && <div className="error" role="alert">{error}</div>}

      <main>
        <MapContainer center={[37.545, 126.88]} zoom={12} className="map" ref={setMap}>
          <TileLayer attribution='&copy; OpenStreetMap contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {stations.map((s) => {
            const p = byId[s.station_id]
            return (
              <Marker key={s.station_id} position={[s.lat, s.lon]}
                icon={pinIcon(p ? color(p.net_out, scale) : '#aaa', p?.rent ?? 0)}>
                <Popup>
                  <b>{s.station_id}번</b> · {s.gu} · 거치대 {s.n_docks}<br />
                  {p ? <>예측 대여 {p.rent.toFixed(1)} · 반납 {p.ret.toFixed(1)}<br />순유출 <b>{p.net_out.toFixed(1)}</b>대</> : '예측 없음'}
                </Popup>
              </Marker>
            )
          })}
        </MapContainer>

        <aside>
          <h2>순유출 상위 10</h2>
          <p className="muted">자전거가 가장 많이 빠져나갈 대여소 (대여 − 반납)</p>
          <ol>
            {top.map((p) => {
              const s = stById[p.station_id]
              return (
                <li key={p.station_id}>
                  <button type="button" onClick={() => s && map?.flyTo([s.lat, s.lon], 16)}>
                    <span>{p.station_id}번 <small>{s?.gu}</small></span>
                    <b style={{ color: color(p.net_out, scale) }}>{p.net_out > 0 ? '+' : ''}{p.net_out.toFixed(1)}</b>
                  </button>
                </li>
              )
            })}
          </ol>
          <div className="legend">
            <span className="sw" style={{ background: color(-scale, scale) }} /> 유입(쌓임)
            <span className="sw" style={{ background: color(0, scale) }} /> 균형
            <span className="sw" style={{ background: color(scale, scale) }} /> 유출(부족 우려)
            <p className="muted">핀 크기 = 예측 대여량</p>
          </div>
        </aside>
      </main>
    </div>
  )
}
