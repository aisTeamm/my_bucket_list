import { useEffect, useMemo, useState } from 'react'
import L from 'leaflet'
import { CircleMarker, MapContainer, Marker, Polyline, Popup, Rectangle, TileLayer } from 'react-leaflet'

const W_FIELDS = [
  ['temp', '기온(°C)'], ['rain', '강수(mm)'], ['wind', '풍속(m/s)'], ['humidity', '습도(%)'],
]
const STATUS = {
  shortage: ['#d7301f', '부족'], surplus: ['#2166ac', '과잉'],
  normal: ['#9aa3ad', '정상'], unknown: ['#d4d8dd', '정보 없음'],
}
// 이용자 화면: 다음 정각+1시간(untilH시)까지의 예상 대수로 대여 가능성 표시
const AVAIL = {
  ok: ['#1a9850', '여유'], mid: ['#f2b01e', '보통'], low: ['#d7301f', '곧 부족'],
  none: ['#333', '지금 없음'], unknown: ['#d4d8dd', '정보 없음'],
}
function avail(s) {
  if (s.bikes == null) return 'unknown'
  if (s.bikes === 0) return 'none'
  return s.expected < 2 ? 'low' : s.expected < 5 ? 'mid' : 'ok'
}
const CENTER = [37.545, 126.88]
function km([la1, lo1], [la2, lo2]) {
  const r = Math.PI / 180
  const h = Math.sin((la2 - la1) * r / 2) ** 2 + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.sin((lo2 - lo1) * r / 2) ** 2
  return 2 * 6371 * Math.asin(Math.sqrt(h))
}
const fmtKm = (d) => (d < 1 ? `${Math.round(d * 100) * 10}m` : `${d.toFixed(1)}km`)
const TRUCK = ['#7b3fbf', '#e07b00', '#0f8b8d', '#c2185b', '#5d4037']
const ACTION = { pickup: '싣기', drop: '내리기' }
// 같은 대여소에서 같은 동작이 이어지면(트럭보다 큰 이동을 나눠 실은 경우) 한 번으로 합쳐 보여준다
function mergeStops(stops) {
  return stops.reduce((out, s) => {
    const last = out[out.length - 1]
    if (last && last.station_id === s.station_id && last.action === s.action) out[out.length - 1] = { ...last, bikes: last.bikes + s.bikes, load: s.load }
    else out.push(s)
    return out
  }, [])
}
function stopIcon(n, fill) {
  return L.divIcon({
    className: 'stop', iconSize: [22, 22], iconAnchor: [11, 11],
    html: `<span style="background:${fill}">${n}</span>`,
  })
}
// 입지 추천: 신규 후보 칸(250m) 색 4단계, 번호 마커 색
const SITE_FILL = ['#c7e9c0', '#74c476', '#31a354', '#006d2c']
const NEW_C = '#1b7f3b'
const EXP_C = '#e07b00'
const cellBounds = (c, m) => {
  const dl = m / 2 / 111195
  const dn = dl / Math.cos((c.lat * Math.PI) / 180)
  return [[c.lat - dl, c.lon - dn], [c.lat + dl, c.lon + dn]]
}
const man = (v) => (v >= 10000 ? `${(v / 10000).toFixed(1)}만` : Math.round(v).toLocaleString())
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
  const [mode, setMode] = useState('predict') // predict | rebalance | user | sites
  const [pos, setPos] = useState(null) // 이용자 위치 [lat, lon]
  const [query, setQuery] = useState('')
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
    if (mode !== 'user' || pos || !navigator.geolocation) return
    navigator.geolocation.getCurrentPosition((p) => setPos([p.coords.latitude, p.coords.longitude]), () => {})
  }, [mode, pos])

  useEffect(() => {
    if (mode !== 'sites') return
    const ac = new AbortController()
    setLoading(true)
    setData(null)
    fetch('/api/sites', { signal: ac.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status === 503
        ? '입지 추천 데이터가 아직 없습니다. backend에서 build_sites.py를 실행하세요.' : `요청 실패 (${r.status})`))))
      .then((d) => { setData(d); setError(''); setLoading(false) }, (e) => {
        if (e.name === 'AbortError') return
        setError(e.message)
        setLoading(false)
      })
    return () => ac.abort()
  }, [mode])

  useEffect(() => {
    if (mode === 'sites') return
    const isUser = mode === 'user' // 이용자 화면: 다음 1시간 고정, 날씨는 예보만
    if (!isUser && manual && !applied) { setLoading(false); return } // 직접 입력 모드: 적용을 누를 때까지 요청하지 않음
    const q = new URLSearchParams(isUser ? { ts: fmtTs(hours[0]), routes: false } : { ts, ...(manual ? applied : {}) })
    const ac = new AbortController()
    setLoading(true)
    setData(null)
    fetch(`/api/${mode === 'predict' ? 'predictions' : 'rebalance'}?${q}`, { signal: ac.signal })
      .then(async (r) => {
        if (r.ok) return r.json()
        const detail = (await r.json().catch(() => ({}))).detail
        if (ac.signal.aborted) return null // 그사이 탭을 바꿨으면 이 응답으로 화면을 바꾸지 않는다
        if (isUser) throw new Error('대여소 정보를 불러오지 못했습니다. 잠시 후 다시 시도하세요.')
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
  }, [mode, ts, manual, applied, hours])

  const isReb = mode === 'rebalance' && data?.stations
  const isUser = mode === 'user'
  const isSites = mode === 'sites' && data?.new
  const cellCut = useMemo(() => {
    const v = (isSites ? data.cells : []).map((c) => c.score).sort((a, b) => a - b)
    return [0.25, 0.5, 0.75].map((q) => v[Math.floor(v.length * q)] ?? 0)
  }, [data, isSites])
  const rows = data?.stations ?? data?.predictions ?? []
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
  const routes = useMemo(() => (isReb ? data.routes ?? [] : []).map((r) => ({ ...r, stops: mergeStops(r.stops) })), [data, isReb])
  const near = useMemo(() => {
    if (!isUser || !data?.stations) return []
    const q = query.trim()
    const origin = pos ?? CENTER // 위치 권한이 없으면 지도 기본 중심 기준
    return data.stations
      .filter((s) => stById[s.station_id] && (!q || (s.name ?? '').includes(q) || String(s.station_id).includes(q)))
      .map((s) => ({ ...s, dist: km(origin, [stById[s.station_id].lat, stById[s.station_id].lon]) }))
      .sort((a, b) => a.dist - b.dist)
      .slice(0, 50)
  }, [isUser, data, query, pos, stById])

  const pts = (r) => r.path ?? r.stops.map((s) => stById[s.station_id]).filter(Boolean).map((s) => [s.lat, s.lon])
  const flyTo = (ll) => ll.length && map?.flyToBounds(ll, { padding: [60, 60], maxZoom: 17 })
  const stName = (id) => byId[id]?.name ?? `${id}번`

  const w = data?.weather
  const untilH = data?.ts ? (new Date(data.ts).getHours() + 1) % 24 : ''
  const end = new Date(new Date(ts).getTime() + 3600e3)
  return (
    <div className="app">
      <header className="bar">
        <h1>공공자전거 수요 예측·재배치</h1>
        <div className="seg" role="group" aria-label="화면">
          {[['predict', '예측'], ['rebalance', '재배치'], ['user', '이용자'], ['sites', '입지 추천']].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={mode === k} onClick={() => { setNotice(''); setError(''); setMode(k) }}>{label}</button>
          ))}
        </div>
        {!isUser && mode !== 'sites' && <>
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
        </>}
        {loading && <span className="muted">불러오는 중…</span>}
      </header>

      {manual && !isUser && mode !== 'sites' && (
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
          {/* attribution은 바뀌어도 갱신되지 않아 key로 다시 만든다. 입지 추천은 행정동 경계 출처(CC BY 4.0) 표기 의무 */}
          <TileLayer key={isSites ? 'sites' : 'base'} url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution={'&copy; OpenStreetMap contributors' + (isSites ? ' · 행정동 경계: 통계청 SGIS 가공 vuski/admdongkor (CC BY 4.0)' : '')} />
          {isSites && data.cells.map((c, i) => (
            <Rectangle key={i} bounds={cellBounds(c, data.cell_m)}
              pathOptions={{ weight: 0, fillOpacity: 0.55, fillColor: SITE_FILL[cellCut.filter((t) => c.score >= t).length] }}>
              <Popup>신규 후보 칸 · 점수 {c.score}<br />예상 대여 {c.demand}회/일 · 가장 가까운 대여소 {c.nearest_m}m</Popup>
            </Rectangle>
          ))}
          {routes.map((r) => (
            <Polyline key={r.truck} positions={pts(r)} pathOptions={{ color: TRUCK[(r.truck - 1) % TRUCK.length], weight: 4, opacity: 0.85, dashArray: r.path ? null : '6 8' }} />
          ))}
          {stations.map((s) => {
            const p = byId[s.station_id]
            const fill = !p ? '#aaa' : isUser ? AVAIL[avail(p)][0] : isReb ? STATUS[p.status][0] : color(p.net_out, scale)
            return (
              <Marker key={s.station_id} position={[s.lat, s.lon]} icon={pinIcon(fill, isUser ? 0 : p?.rent ?? 0)}>
                <Popup>
                  <b>{(isUser && p?.name) || `${s.station_id}번`}</b> · {s.gu}<br />
                  {isSites ? `거치대 ${s.n_docks}` : !p ? '예측 없음' : isUser ? (
                    p.bikes == null ? '실시간 정보 없음' : (
                      <>
                        지금 {p.bikes}대 · {untilH}시 예상 약 {Math.max(0, Math.round(p.expected))}대<br />
                        <b style={{ color: AVAIL[avail(p)][0] }}>{AVAIL[avail(p)][1]}</b>
                      </>
                    )
                  ) : isReb ? (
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
          {routes.flatMap((r) => r.stops.map((s, i) => {
            const st = stById[s.station_id]
            return st && (
              <Marker key={`${r.truck}-${i}`} position={[st.lat, st.lon]} zIndexOffset={1000}
                icon={stopIcon(i + 1, TRUCK[(r.truck - 1) % TRUCK.length])}>
                <Popup>트럭 {r.truck} · {i + 1}번째<br /><b>{stName(s.station_id)}</b><br />{s.bikes}대 {ACTION[s.action]} (적재 {s.load}대)</Popup>
              </Marker>
            )
          }))}
          {isSites && data.new.map((c) => (
            <Marker key={`n${c.rank}`} position={[c.lat, c.lon]} zIndexOffset={1000} icon={stopIcon(c.rank, NEW_C)}>
              <Popup><b>신규 후보 {c.rank}</b><br />예상 대여 {c.demand}회/일 · 가장 가까운 대여소 {c.nearest_m}m</Popup>
            </Marker>
          ))}
          {isSites && data.expand.map((c) => (
            <Marker key={`e${c.rank}`} position={[c.lat, c.lon]} zIndexOffset={1000} icon={stopIcon(c.rank, EXP_C)}>
              <Popup><b>증설 후보 {c.rank}</b> · {c.station_id}번<br />출근 순유출 {c.am_out}대/일 · 퇴근 반납 과잉 {c.pm_in}대/일</Popup>
            </Marker>
          ))}
          {isUser && pos && (
            <CircleMarker center={pos} radius={8} pathOptions={{ color: '#fff', weight: 3, fillColor: '#2b7bff', fillOpacity: 1 }}>
              <Popup>내 위치</Popup>
            </CircleMarker>
          )}
        </MapContainer>

        <aside>
          {isSites ? (
            <>
              <h2>입지 추천</h2>
              <p className="muted">
                예상 수요 = 500m~1.5km 주변 대여소 수요 (검증 R² {data.model.r2.toFixed(2)}, 지하철·버스·인구 회귀는 R² {data.model.features.r2_cv.toFixed(2)}로 근거로만 표시)
              </p>
              <h3><span className="sw" style={{ background: NEW_C }} />신규 후보</h3>
              <p className="muted">반경 {data.radius_m}m 안에 대여소가 없고 버스정류장 {data.min_bus}곳 이상 · 점수 = 예상 수요 × 공백 거리</p>
              <ol>
                {data.new.map((c) => (
                  <li key={c.rank}>
                    <button type="button" onClick={() => map?.flyTo([c.lat, c.lon], 16)}>
                      <span><b className="num" style={{ background: NEW_C }}>{c.rank}</b>예상 대여 {c.demand}회/일<br />
                        <small>가장 가까운 대여소 {c.nearest_m}m · 지하철 {c.subway} · 버스 {c.bus}{c.pop != null && ` · 인구 ${man(c.pop)}명/km²`}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
              <h3><span className="sw" style={{ background: EXP_C }} />증설 후보</h3>
              <p className="muted">기존 대여소 · 출근 순유출, 퇴근 반납 과잉, 거치대당 대여 (실제 이용 이력)</p>
              <ol>
                {data.expand.map((c) => (
                  <li key={c.rank}>
                    <button type="button" onClick={() => map?.flyTo([c.lat, c.lon], 17)}>
                      <span><b className="num" style={{ background: EXP_C }}>{c.rank}</b>{c.station_id}번 <small>{stById[c.station_id]?.gu}</small><br />
                        <small>출근 순유출 {c.am_out} · 퇴근 반납 과잉 {c.pm_in} (대/일) · 거치대당 대여 {c.per_dock}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
              <p className="muted source">출처: {data.source} · 생활인구 {data.pop_date}</p>
            </>
          ) : isUser ? (
            <>
              <h2>가까운 대여소</h2>
              <p className="muted">영등포·마포·강서구만 제공 · {pos ? '내 위치' : '지도 중심'} 기준</p>
              <input className="search" type="search" placeholder="대여소 이름 또는 번호" aria-label="대여소 검색"
                value={query} onChange={(e) => setQuery(e.target.value)} />
              <div className="counts">
                {Object.entries(AVAIL).map(([k, [c, label]]) => (
                  <span key={k}><span className="sw" style={{ background: c }} />{label}</span>
                ))}
              </div>
              <ol>
                {near.map((s) => {
                  const st = stById[s.station_id]
                  const a = avail(s)
                  return (
                    <li key={s.station_id}>
                      <button type="button" className="user-item" onClick={() => map?.flyTo([st.lat, st.lon], 17)}>
                        <span>
                          {s.name ?? `${s.station_id}번`} <small>{fmtKm(s.dist)}</small><br />
                          <small>{s.bikes == null ? '실시간 정보 없음'
                            : `지금 ${s.bikes}대 · ${untilH}시 예상 약 ${Math.max(0, Math.round(s.expected))}대`}</small>
                        </span>
                        <b className="chip" style={{ background: AVAIL[a][0], color: a === 'mid' || a === 'unknown' ? '#222' : '#fff' }}>
                          {AVAIL[a][1]}
                        </b>
                      </button>
                    </li>
                  )
                })}
              </ol>
              {data && near.length === 0 && <p className="muted">검색 결과가 없습니다.</p>}
            </>
          ) : isReb ? (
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
              <p className="muted">
                이동 {moves.length}건 · {moves.reduce((a, m) => a + m.bikes, 0)}대 · 트럭 {data.trucks}대, 1대당 최대 {data.capacity}대
                {data.failed ? ' · 경로를 계산하지 못했습니다'
                  : data.dropped > 0 && ` · 우선순위가 낮은 ${data.dropped}건은 경로에서 제외`}
              </p>
              {routes.map((r) => {
                const c = TRUCK[(r.truck - 1) % TRUCK.length]
                return (
                  <section key={r.truck} className="truck">
                    <button type="button" className="truck-head" onClick={() => flyTo(pts(r))}>
                      <span><span className="sw" style={{ background: c }} />트럭 {r.truck}</span>
                      <small>{r.stops.length}곳 · {r.path ? '도로' : '직선'} {r.distance_km}km</small>
                    </button>
                    <ol>
                      {r.stops.map((s, i) => {
                        const st = stById[s.station_id]
                        return (
                          <li key={i}>
                            <button type="button" onClick={() => st && map?.flyTo([st.lat, st.lon], 17)}>
                              <span><b className="num" style={{ background: c }}>{i + 1}</b>{stName(s.station_id)}</span>
                              <small className={s.action}>{s.bikes}대 {ACTION[s.action]}</small>
                            </button>
                          </li>
                        )
                      })}
                    </ol>
                  </section>
                )
              })}
              {moves.length === 0 && <p className="muted">추천할 이동이 없습니다.</p>}
            </>
          ) : (
            <>
              <h2>순유출 상위 10</h2>
              <p className="muted">자전거가 가장 많이 빠져나갈 대여소<br />(대여 − 반납)</p>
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
