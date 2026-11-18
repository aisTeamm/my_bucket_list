import { useEffect, useMemo, useState } from 'react'
import L from 'leaflet'
import { MapContainer, Marker, Polyline, Popup, TileLayer } from 'react-leaflet'

const W_FIELDS = [
  ['temp', '기온(°C)'], ['rain', '강수(mm)'], ['wind', '풍속(m/s)'], ['humidity', '습도(%)'],
]
const STATUS = {
  shortage: ['#d7301f', '부족'], surplus: ['#2166ac', '과잉'],
  normal: ['#9aa3ad', '정상'], unknown: ['#d4d8dd', '정보 없음'],
}
const SOURCE = { manual: '직접 입력', kma: '기상청 예보', 'open-meteo': 'Open-Meteo 예보' }
const pad = (n) => String(n).padStart(2, '0')
const fmtTs = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`
const DOW = '일월화수목금토'
const n1 = (v) => (v == null ? '—' : v.toFixed(1))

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

// 크기 = 예측 대여량
function pinIcon(fill, rent) {
  const h = Math.round(24 + Math.min(Math.sqrt(rent) * 2.5, 18))
  const w = Math.round(h * 0.75)
  return L.divIcon({
    className: 'pin',
    iconSize: [w, h], iconAnchor: [w / 2, h], popupAnchor: [0, -h + 4],
    html: `<svg width="${w}" height="${h}" viewBox="0 0 24 32"><path d="M12 1C5.9 1 1 5.9 1 12c0 8.3 11 19 11 19s11-10.7 11-19C23 5.9 18.1 1 12 1z" fill="${fill}" stroke="#000" stroke-width="1.2"/></svg>`,
  })
}

export default function App() {
  const hours = useMemo(() => nextHours(48), [])
  const [mode, setMode] = useState('predict') // predict | rebalance
  const [ts, setTs] = useState(fmtTs(hours[0]))
  const [stations, setStations] = useState([])
  const [data, setData] = useState(null)
  const [manual, setManual] = useState(false)
  const [form, setForm] = useState({ temp: 15, rain: 0, wind: 2, humidity: 60 })
  const [applied, setApplied] = useState(null) // 직접 입력 적용 값
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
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
    setData(null)
    fetch(`/api/${mode === 'predict' ? 'predictions' : 'rebalance'}?${q}`, { signal: ac.signal })
      .then(async (r) => {
        if (r.ok) return r.json()
        const detail = (await r.json().catch(() => ({}))).detail
        if (detail === 'stock unavailable') {
          // 예측 화면으로 돌아가며 다시 요청하므로 error가 아닌 notice에 남긴다 (사용자 조작 전까지 유지)
          setNotice('실시간 재고를 가져오지 못해 예측 화면으로 돌아왔습니다. 잠시 후 다시 시도하세요.')
          setMode('predict')
          return null
        }
        if (r.status === 503 || r.status === 422) {
          setManual(true)
          throw new Error(r.status === 503
            ? '날씨 예보를 가져오지 못했습니다. 날씨를 직접 입력하고 적용을 누르세요.'
            : '이 시각의 예보가 없습니다. 날씨를 직접 입력하고 적용을 누르세요.')
        }
        throw new Error(`요청 실패 (${r.status})`)
      })
      .then((d) => { if (d) { setData(d); setError('') } })
      .then(() => setLoading(false), (e) => {
        if (e.name === 'AbortError') return // 더 새 요청이 진행 중
        setError(e.message)
        setLoading(false)
      })
    return () => ac.abort()
  }, [mode, ts, manual, applied])

  const isReb = mode === 'rebalance' && data?.stations
  const rows = isReb ? data.stations : (data?.predictions ?? [])
  const byId = useMemo(() => Object.fromEntries(rows.map((p) => [p.station_id, p])), [rows])
  const stById = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s])), [stations])
  const scale = useMemo(() => {
    const v = (data?.predictions ?? []).map((p) => Math.abs(p.net_out)).sort((a, b) => a - b)
    return Math.max(1, v[Math.floor(v.length * 0.95)] ?? 1) // 상위 5%에서 색이 포화
  }, [data])
  const top = useMemo(() => [...(data?.predictions ?? [])].sort((a, b) => b.net_out - a.net_out).slice(0, 10), [data])
  const counts = useMemo(() => {
    const c = { shortage: 0, surplus: 0, normal: 0, unknown: 0 }
    if (isReb) data.stations.forEach((s) => { c[s.status] += 1 })
    return c
  }, [data, isReb])
  const moves = (isReb && data.moves) || []

  const flyToMove = (m) => {
    const a = stById[m.from_id], b = stById[m.to_id]
    if (a && b) map?.flyToBounds([[a.lat, a.lon], [b.lat, b.lon]], { padding: [80, 80], maxZoom: 16 })
  }

  const w = data?.weather
  const end = new Date(new Date(ts).getTime() + 3600e3)
  return (
    <div className="app">
      <header className="bar">
        <h1>공공자전거 수요 예측·재배치</h1>
        <div className="seg" role="group" aria-label="화면">
          {[['predict', '예측'], ['rebalance', '재배치']].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={mode === k} onClick={() => { setNotice(''); setMode(k) }}>{label}</button>
          ))}
        </div>
        <label>
          {mode === 'predict' ? '예측 시각' : '기준 시각'}
          <select value={ts} onChange={(e) => { setNotice(''); setTs(e.target.value) }}>
            {hours.map((d) => (
              <option key={d.getTime()} value={fmtTs(d)}>
                {d.getMonth() + 1}/{d.getDate()}({DOW[d.getDay()]}) {pad(d.getHours())}:00–{pad((d.getHours() + 1) % 24)}:00
              </option>
            ))}
          </select>
        </label>
        <span className="weather">
          {w ? `${w.temp.toFixed(1)}°C · 강수 ${w.rain}mm · 바람 ${w.wind.toFixed(1)}m/s · 습도 ${Math.round(w.humidity)}% (${SOURCE[w.source] ?? '예보'})` : '날씨 —'}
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
      {notice && <div className="error" role="alert">{notice}</div>}
      {error && <div className="error" role="alert">{error}</div>}

      <main>
        <MapContainer center={[37.545, 126.88]} zoom={12} className="map" ref={setMap}>
          <TileLayer attribution='&copy; OpenStreetMap contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {moves.map((m, i) => {
            const a = stById[m.from_id], b = stById[m.to_id]
            return a && b && (
              <Polyline key={i} positions={[[a.lat, a.lon], [b.lat, b.lon]]}
                pathOptions={{ color: '#13804a', weight: 2 + Math.min(m.bikes, 10) / 2, opacity: 0.8, dashArray: '6 4' }} />
            )
          })}
          {stations.map((s) => {
            const p = byId[s.station_id]
            const fill = !p ? '#aaa' : isReb ? STATUS[p.status][0] : color(p.net_out, scale)
            return (
              <Marker key={s.station_id} position={[s.lat, s.lon]} icon={pinIcon(fill, p?.rent ?? 0)}>
                <Popup>
                  <b>{s.station_id}번</b> · {s.gu}<br />
                  {!p ? '예측 없음' : isReb ? (
                    <>
                      현재 {p.bikes ?? '—'}대 / 거치대 {p.docks}<br />
                      예측 대여 {n1(p.rent)} · 반납 {n1(p.ret)}<br />
                      예상 재고 <b>{n1(p.expected)}</b>대 · <b style={{ color: STATUS[p.status][0] }}>{STATUS[p.status][1]}</b>
                    </>
                  ) : (
                    <>거치대 {s.n_docks}<br />예측 대여 {n1(p.rent)} · 반납 {n1(p.ret)}<br />순유출 <b>{n1(p.net_out)}</b>대</>
                  )}
                </Popup>
              </Marker>
            )
          })}
        </MapContainer>

        <aside>
          {isReb ? (
            <>
              <h2>재배치 추천</h2>
              <p className="muted">
                지금부터 {pad(end.getHours())}:00까지 예측 반영 · 우선순위 = 필요 대수 × 예측 대여량
              </p>
              <div className="counts">
                {Object.entries(STATUS).map(([k, [c, label]]) => (
                  <span key={k}><span className="sw" style={{ background: c }} />{label} {counts[k]}</span>
                ))}
              </div>
              <p className="muted">이동 {moves.length}건 · {moves.reduce((a, m) => a + m.bikes, 0)}대</p>
              <ol>
                {moves.map((m, i) => (
                  <li key={i}>
                    <button type="button" onClick={() => flyToMove(m)}>
                      <span>{m.from_id} → {m.to_id}번 <small>{m.distance_km}km</small></span>
                      <b>{m.bikes}대</b>
                    </button>
                  </li>
                ))}
              </ol>
              {moves.length === 0 && <p className="muted">추천할 이동이 없습니다.</p>}
            </>
          ) : (
            <>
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
            </>
          )}
        </aside>
      </main>
    </div>
  )
}
