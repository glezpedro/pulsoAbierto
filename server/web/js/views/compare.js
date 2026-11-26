// Comparar: dos periodos lado a lado (con qué ha mejorado o empeorado de verdad, no por azar) y
// «qué influye en ti»: entrenar, acostarse tarde, siestas, estrés y hábitos del diario frente a la
// noche y la mañana siguientes. Son correlaciones de tus propios datos, no causas.
import { html, useState } from '../../vendor/preact-htm.js';
import { useApi, n, hm, C } from '../core.js';
import { Card, Spinner } from '../ui.js';
import { Page } from '../layout.js';
import { Icon } from '../icons.js';

const pad = (x) => String(x).padStart(2, '0');
const clock = (m) => { if (m == null) return '–'; const t = ((Math.round(m) % 1440) + 1440) % 1440; return `${pad(Math.floor(t / 60))}:${pad(t % 60)}`; };
export function fmtVal(r, v) {
  if (v == null) return '–';
  if (r.kind === 'dur') return hm(v);
  if (r.kind === 'clock') return clock(v);
  return `${n(v, r.decimals)}${r.unit ? ` ${r.unit}` : ''}`;
}
function fmtDelta(r, d) {
  if (d == null) return '';
  const sign = d > 0 ? '+' : d < 0 ? '−' : '±';
  const a = Math.abs(d);
  if (r.kind === 'dur') return `${sign}${hm(a)}`;
  if (r.kind === 'clock') return `${Math.round(a)} min ${d > 0 ? 'más tarde' : 'antes'}`;
  return `${sign}${n(a, r.decimals)}${r.unit === '%' ? (r.key === 'efficiency' ? ' %' : ' puntos') : r.unit ? ` ${r.unit}` : ''}`;
}
const fmtRange = (p) => {
  const f = (k) => new Date(`${k}T12:00`).toLocaleDateString('es-ES', { day: 'numeric', month: 'short' });
  return p.from === p.to ? f(p.from) : `${f(p.from)} – ${f(p.to)}`;
};
const strength = (d) => (Math.abs(d) >= 0.8 ? 'claro' : Math.abs(d) >= 0.5 ? 'moderado' : 'leve');

export function CompareView() {
  return html`<${Page} title="Comparar">
    <div class="grid"><${Periods} /><${Influences} /></div>
  <//>`;
}

// ------------------------------------------------------------ two periods
function Periods() {
  const [preset, setPreset] = useState(() => { try { return sessionStorage.getItem('pulso.cmp') || '7v28'; } catch { return '7v28'; } });
  const [custom, setCustom] = useState(null);         // {a:[from,to], b:[from,to]}
  const url = preset === 'custom' && custom ? `/compare?a=${custom.a.join(':')}&b=${custom.b.join(':')}` : `/compare?preset=${preset === 'custom' ? '7v28' : preset}`;
  const r = useApi(url, [url]);
  const choose = (p) => { setPreset(p); try { sessionStorage.setItem('pulso.cmp', p); } catch { /* ignore */ } if (p === 'custom' && !custom && r.data) setCustom({ a: [r.data.a.from, r.data.a.to], b: [r.data.b.from, r.data.b.to] }); };
  const d = r.data;
  return html`
    <section class="card span-12">
      <div class="chips">${Object.entries(d?.presets || { '7v28': 'Últimos 7 días · tus 28 anteriores' }).map(([k, l]) => html`
        <button class=${`chip ${preset === k ? 'on' : ''}`} onClick=${() => choose(k)}>${l}</button>`)}
        <button class=${`chip ${preset === 'custom' ? 'on' : ''}`} onClick=${() => choose('custom')}>Elegir fechas</button></div>
      ${preset === 'custom' && custom && html`<${CustomRanges} value=${custom} onChange=${setCustom} />`}
      ${r.error && html`<div class="small" style="color:var(--red)">${r.error.message || r.error}</div>`}
      ${!d ? html`<${Spinner} />` : html`<${Summary} d=${d} />`}
    </section>
    ${d && html`<section class="card span-12" style="gap:0">${d.rows.map((row) => html`<${Row} r=${row} />`)}
      <div class="tiny faint" style="margin-top:10px">«Mejor» o «peor» solo aparece cuando la diferencia es grande comparada con lo que varías de un día a otro (y hay al menos 3 días con datos en cada periodo); si no, puede ser casualidad.</div></section>`}`;
}

function CustomRanges({ value, onChange }) {
  const set = (side, i, v) => { const x = { a: [...value.a], b: [...value.b] }; x[side][i] = v; if (x[side][0] && x[side][1] && x[side][0] <= x[side][1]) onChange(x); };
  const range = (side, label) => html`<div class="col" style="gap:4px"><span class="tiny muted">${label}</span>
    <div class="row" style="gap:6px"><input type="date" value=${value[side][0]} onChange=${(e) => set(side, 0, e.target.value)} />
    <span class="muted">→</span><input type="date" value=${value[side][1]} onChange=${(e) => set(side, 1, e.target.value)} /></div></div>`;
  return html`<div class="col" style="gap:8px">${range('a', 'Periodo A')}${range('b', 'Periodo B (referencia)')}</div>`;
}

function Summary({ d }) {
  const ta = d.a.training, tb = d.b.training;
  const perWeek = (t, p) => (p.days ? (t.sessions / p.days) * 7 : 0);
  return html`<div class="col" style="gap:10px">
    <div class="row between small"><span><b style="color:var(--accent)">A</b> ${fmtRange(d.a)} <span class="muted">· ${d.a.withData} de ${d.a.days} días con datos</span></span></div>
    <div class="row between small"><span><b class="muted">B</b> ${fmtRange(d.b)} <span class="muted">· ${d.b.withData} de ${d.b.days} días con datos</span></span></div>
    ${d.better.length || d.worse.length ? html`<div class="col" style="gap:4px">
      ${d.better.length ? html`<div class="small"><span class="pill green">Mejor</span> ${d.better.join(', ')}</div>` : null}
      ${d.worse.length ? html`<div class="small"><span class="pill red">Peor</span> ${d.worse.join(', ')}</div>` : null}</div>`
      : html`<div class="small muted">${d.a.withData < 3 || d.b.withData < 3 ? 'Faltan días con datos en alguno de los periodos para sacar conclusiones.' : 'Sin cambios claros entre los dos periodos: todo dentro de tu variación normal.'}</div>`}
    <div class="tiles">
      <div class="tile"><div class="t">Entrenos</div><div class="v">${ta.sessions}</div><div class="tiny muted">B: ${tb.sessions}</div></div>
      <div class="tile"><div class="t">Por semana</div><div class="v">${n(perWeek(ta, d.a), 1)}</div><div class="tiny muted">B: ${n(perWeek(tb, d.b), 1)}</div></div>
      <div class="tile"><div class="t">Tiempo</div><div class="v">${hm(ta.minutes)}</div><div class="tiny muted">B: ${hm(tb.minutes)}</div></div>
      ${ta.km || tb.km ? html`<div class="tile"><div class="t">Distancia</div><div class="v">${n(ta.km, 1)}<small>km</small></div><div class="tiny muted">B: ${n(tb.km, 1)} km</div></div>` : null}
    </div></div>`;
}

function Spark({ series, color }) {
  const pts = series.map((p, i) => [i, p.v]).filter((p) => p[1] != null);
  if (pts.length < 2) return null;
  const vs = pts.map((p) => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs), W = 84, H = 26;
  const x = (i) => (i / Math.max(1, series.length - 1)) * W;
  const y = (v) => H - 3 - ((v - lo) / Math.max(1e-9, hi - lo)) * (H - 6);
  return html`<svg width=${W} height=${H} style="flex:none"><polyline points=${pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')} fill="none" stroke=${color} stroke-width="1.6" stroke-linejoin="round" /></svg>`;
}

function Row({ r }) {
  const col = r.verdict === 'mejor' ? C.green : r.verdict === 'peor' ? C.red : 'var(--muted)';
  // the two averages on one scale, so the size of the change is visible at a glance
  const both = [r.a, r.b].filter((v) => v != null);
  const lo = r.kind === 'clock' ? Math.min(...both) - 60 : 0, hi = Math.max(...both) * (r.kind === 'clock' ? 1 : 1.05) + (r.kind === 'clock' ? 60 : 0);
  const w = (v) => (v == null || hi <= lo ? 0 : Math.max(2, ((v - lo) / (hi - lo)) * 100));
  return html`<div class="cmp-row">
    <div class="row between" style="gap:8px">
      <div class="col" style="gap:0;min-width:0"><b class="small">${r.label}</b>
        <span class="tiny muted">${fmtDelta(r, r.delta)}${r.pct != null && Math.abs(r.pct) >= 1 && r.unit !== '%' ? ` (${r.pct > 0 ? '+' : '−'}${n(Math.abs(r.pct))} %)` : ''}${r.verdict ? html` · <b style=${{ color: col }}>${r.verdict}</b>` : ''}</span></div>
      <${Spark} series=${r.seriesA} color=${r.verdict === 'peor' ? C.red : r.verdict === 'mejor' ? C.green : 'var(--accent)'} />
    </div>
    <div class="cmp-bars">
      <div class="cmp-bar"><span class="tiny" style="color:var(--accent);width:12px">A</span><div class="track"><i style=${{ width: `${w(r.a)}%`, background: 'var(--accent)' }}></i></div><b class="small num">${fmtVal(r, r.a)}</b></div>
      <div class="cmp-bar"><span class="tiny muted" style="width:12px">B</span><div class="track"><i style=${{ width: `${w(r.b)}%`, background: 'var(--muted)' }}></i></div><span class="small num muted">${fmtVal(r, r.b)}</span></div>
    </div></div>`;
}

// ------------------------------------------------------------ what goes with better or worse days
function Influences() {
  const [days, setDays] = useState(120);
  const r = useApi(`/influences?days=${days}`, [days]);
  const f = r.data?.factors || [];
  const ready = f.filter((x) => !x.pending && x.outcomes.some((o) => Math.abs(o.effect) >= 0.3));
  const weak = f.filter((x) => !x.pending && !x.outcomes.some((o) => Math.abs(o.effect) >= 0.3));
  const pending = f.filter((x) => x.pending);
  return html`<section class="card span-12">
    <div class="card-h"><h2 style="color:var(--fg)"><${Icon} n="spark" /> Qué influye en ti</h2>
      <select value=${days} onChange=${(e) => setDays(+e.target.value)} style="width:auto">${[[60, '2 meses'], [120, '4 meses'], [365, '1 año']].map(([v, l]) => html`<option value=${v}>${l}</option>`)}</select></div>
    <div class="small muted">Cómo son tu noche y tu mañana siguientes cuando haces (o no) cada cosa, con tus propios datos. Es una correlación, no una prueba de causa, y cuantos más días, más fiable.</div>
    ${!r.data ? html`<${Spinner} />` : html`
      ${ready.map((x) => html`<${Factor} x=${x} />`)}
      ${!ready.length && html`<div class="small muted">Todavía no hay diferencias claras. Hacen falta al menos 3 días con y 3 sin cada cosa (con la pulsera puesta esa noche). Llevas ${r.data.days} días con datos.</div>`}
      ${weak.length > 0 && html`<div class="tiny muted">Sin efecto apreciable por ahora: ${weak.map((x) => x.label.toLowerCase()).join(' · ')}.</div>`}
      ${pending.length > 0 && html`<div class="tiny faint">Aún faltan días para: ${pending.map((x) => `${x.label.toLowerCase()} (${x.n} con · ${x.nNo} sin)`).join(' · ')}.</div>`}`}
  </section>`;
}

function Factor({ x }) {
  const shown = x.outcomes.filter((o) => Math.abs(o.effect) >= 0.3).slice(0, 4);
  const when = x.when === 'same' ? 'esa misma noche' : 'la noche y la mañana siguientes';
  return html`<div class="cmp-row">
    <b class="small">${x.label}</b>
    <div class="tiny muted">${x.n} días con · ${x.nNo} sin · efecto en ${when}:</div>
    ${shown.map((o) => {
      const col = o.good == null ? 'var(--fg)' : o.good ? C.green : C.red;
      return html`<div class="row between" style="gap:10px;align-items:flex-start">
        <span class="col" style="gap:0;min-width:0"><span class="small">${o.label}</span><span class="tiny muted">efecto ${strength(o.effect)}</span></span>
        <span class="col" style="gap:0;align-items:flex-end;flex:none"><b class="small num" style=${{ color: col }}>${fmtDelta(o, o.delta)}</b>
          <span class="tiny muted num">${fmtVal(o, o.yes)} con · ${fmtVal(o, o.no)} sin</span></span></div>`;
    })}</div>`;
}
