// Diario de hábitos: lo que hiciste cada día (sí/no o cantidad), agrupado, personalizable, con guardado
// visible, y su efecto en tu recuperación de la mañana siguiente.
import { html, useState, useEffect, useRef } from '../../vendor/preact-htm.js';
import { useApi, api, toast, store, n, todayKey, addDays, keyDate, isToday, C } from '../core.js';
import { Card, Empty, Modal } from '../ui.js';
import { Page } from '../layout.js';
import { Icon } from '../icons.js';

const dayLabel = (k) => {
  if (isToday(k)) return 'Hoy';
  if (k === addDays(todayKey(), -1)) return 'Ayer';
  const s = keyDate(k).toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'short' });
  return s.charAt(0).toUpperCase() + s.slice(1);
};
// times are decimal hours; after midnight they continue from 24 (00:30 → 24.5) so a late dinner sorts as late
const toClock = (v) => { const m = Math.round((v % 24) * 60); return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; };
const fromClock = (s) => { const [h, m] = s.split(':').map(Number); if (Number.isNaN(h)) return 0; const v = h + (m || 0) / 60; return v < 5 ? v + 24 : v; };
const fmtVal = (h, v) => (h.kind === 'num' ? `${n(v, h.unit === 'litros' ? 1 : 0)} ${h.unit}` : h.kind === 'hora' ? toClock(v) : 'Sí');

export function JournalView() {
  const [day, setDay] = useState(todayKey());
  const cat = useApi('/journal/habits');
  const entries = useApi('/journal?days=400');
  const impact = useApi('/journal/impact');
  const [ans, setAns] = useState({});
  const [notes, setNotes] = useState('');
  const [state, setState] = useState('idle');     // idle | dirty | saving | saved | error
  const [savedAt, setSavedAt] = useState(null);
  const [editing, setEditing] = useState(false);
  const timer = useRef(null);
  const entry = (entries.data || []).find((e) => e.day === day);
  // load the day's entry when the day changes or the list first arrives — not after every save (it
  // would overwrite taps made while saving)
  const loaded = !!entries.data;
  useEffect(() => { setAns(entry?.answers || {}); setNotes(entry?.notes || ''); setState(entry ? 'saved' : 'idle'); setSavedAt(null); }, [day, loaded]);

  const habits = (cat.data?.habits || []);
  const active = habits.filter((h) => h.active);
  const groups = (cat.data?.groups || []).map((g) => [g, active.filter((h) => h.group === g)]).filter(([, hs]) => hs.length);

  const save = async (a = ans, nt = notes) => {
    clearTimeout(timer.current);
    setState('saving');
    try {
      await api(`/journal/${day}`, { method: 'PUT', json: { answers: a, notes: nt } });
      setState('saved'); setSavedAt(new Date());
      entries.reload(); impact.reload();
    } catch (e) { setState('error'); toast(`No se pudo guardar: ${e.message}`); }
  };
  // every tap is saved straight away (shortly after, so several taps go in one save)
  const change = (a) => { setAns(a); setState('dirty'); clearTimeout(timer.current); timer.current = setTimeout(() => save(a, notes), 600); };
  const set = (h, v) => change({ ...ans, [h.key]: v });

  const marked = active.filter((h) => (ans[h.key] || 0) > 0).length;
  return html`<${Page} title="Diario de hábitos">
    <div class="grid">
      <section class="card span-7 journal">
        <div class="row between" style="flex-wrap:nowrap">
          <button class="btn small icon" aria-label="Día anterior" onClick=${() => setDay(addDays(day, -1))}><${Icon} n="chevl" /></button>
          <div class="col" style="gap:0;align-items:center"><b style="font-size:1.1rem">${dayLabel(day)}</b>
            <span class="tiny muted">${keyDate(day).toLocaleDateString('es-ES', { day: 'numeric', month: 'long', year: 'numeric' })}</span></div>
          <button class="btn small icon" aria-label="Día siguiente" disabled=${day >= todayKey()} onClick=${() => setDay(addDays(day, 1))}><${Icon} n="chev" /></button>
        </div>
        <div class="small muted">Marca lo que hiciste. Pulso lo compara con tu recuperación de la mañana siguiente para ver qué te sienta bien.</div>
        ${!cat.data ? html`<div class="small muted">Cargando…</div>` : groups.map(([g, hs]) => html`
          <div class="col" style="gap:0">
            <span class="bh-label" style="margin:8px 0 2px">${g}</span>
            ${hs.map((h) => html`<${HabitRow} h=${h} v=${ans[h.key] || 0} onSet=${(v) => set(h, v)} />`)}
          </div>`)}
        <div class="col" style="gap:6px">
          <span class="bh-label">Notas</span>
          <textarea placeholder="Cómo te sentiste, qué cenaste, molestias…" value=${notes} onInput=${(e) => { setNotes(e.target.value); setState('dirty'); }}></textarea>
        </div>
        <div class="row between" style="flex-wrap:nowrap">
          <span class=${`small ${state === 'error' ? 'bad' : state === 'saved' ? 'good' : 'muted'}`}>${
            state === 'saving' ? 'Guardando…' : state === 'dirty' ? 'Cambios sin guardar' : state === 'error' ? 'No se pudo guardar'
              : state === 'saved' ? `✓ Guardado${savedAt ? ` a las ${savedAt.toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' })}` : ''}` : 'Sin anotar'}
            ${marked ? html`<span class="muted"> · ${marked} marcados</span>` : ''}</span>
          <div class="row" style="gap:6px;flex-wrap:nowrap">
            <button class="btn small" onClick=${() => setEditing(true)}><${Icon} n="gear" /> Personalizar</button>
            <button class="btn small primary" disabled=${state === 'saving'} onClick=${() => save()}>Guardar</button>
          </div>
        </div>
      </section>
      <${Card} span="5" title="Qué te sienta bien" icon=${html`<${Icon} n="trend" />`} color="var(--green)">
        ${impact.data?.length ? impact.data.map((x) => html`<div class="col" style="gap:3px">
          <div class="row between small"><span>${x.label}</span><span class=${`num ${x.delta >= 0 ? 'good' : 'bad'}`}><b>${x.delta > 0 ? '+' : ''}${n(x.delta)} puntos</b> <span class="muted">(${x.n} días)</span></span></div>
          <div style="position:relative;height:6px;background:var(--panel-2);border-radius:99px"><div style=${{ position: 'absolute', top: 0, bottom: 0, borderRadius: '99px', background: x.delta >= 0 ? C.green : C.red, left: x.delta >= 0 ? '50%' : `${50 + Math.max(-50, x.delta * 2)}%`, width: `${Math.min(50, Math.abs(x.delta) * 2)}%` }}></div></div></div>`)
          : html`<${Empty} icon="📓" title="Aún sin conclusiones">Cuando un hábito tenga al menos 3 días con y 3 sin anotar, verás aquí cómo cambia tu recuperación del día siguiente.<//>`}
        <div class="tiny faint">Diferencia media de recuperación a la mañana siguiente entre los días con y sin el hábito. Es una asociación, no prueba que sea la causa.</div>
        <a class="small" href="#/comparar">Ver el efecto en el sueño, la VFC y la FC en reposo →</a><//>
      <${Card} span="12" title="Últimos días" icon=${html`<${Icon} n="calendar" />`}>
        ${(entries.data || []).length ? html`<div class="col" style="gap:0">${(entries.data || []).slice(0, 21).map((e) => {
          const done = habits.filter((h) => (e.answers[h.key] || 0) > 0);
          return html`<a class="plan-row" href="#" onClick=${(ev) => { ev.preventDefault(); setDay(e.day); scrollTo(0, 0); }}>
            <span class="col grow" style="gap:0"><b>${dayLabel(e.day)}</b><span class="tiny muted">${done.map((h) => (h.kind !== 'si' ? `${h.label} ${fmtVal(h, e.answers[h.key])}` : h.label)).join(' · ') || 'Nada marcado'}${e.notes ? ` · «${e.notes.slice(0, 60)}${e.notes.length > 60 ? '…' : ''}»` : ''}</span></span>
            <span class="muted"><${Icon} n="chev" /></span></a>`;
        })}</div>` : html`<div class="small muted">Aún no has anotado ningún día.</div>`}<//>
    </div>
    <${HabitEditor} open=${editing} onClose=${() => setEditing(false)} cat=${cat} />
  <//>`;
}

function HabitRow({ h, v, onSet }) {
  const on = v > 0;
  if (h.kind === 'hora') {
    return html`<div class=${`habit ${on ? 'on' : ''}`}>
      <span class="hb-ic"><${Icon} n=${h.icon} size=${17} /></span><span class="grow">${h.label}</span>
      <input type="time" class="habit-time" value=${on ? toClock(v) : ''} onChange=${(e) => onSet(e.target.value ? fromClock(e.target.value) : 0)} aria-label=${h.label} />
      ${on ? html`<button class="btn small" aria-label="Borrar hora" onClick=${() => onSet(0)}>×</button>` : html`<span style="width:34px"></span>`}
    </div>`;
  }
  if (h.kind === 'num') {
    const step = h.unit === 'litros' ? 0.5 : 1;
    return html`<div class=${`habit ${on ? 'on' : ''}`}>
      <span class="hb-ic"><${Icon} n=${h.icon} size=${17} /></span><span class="grow">${h.label}</span>
      <div class="stepper"><button aria-label="Menos" disabled=${!on} onClick=${() => onSet(Math.max(0, +(v - step).toFixed(1)))}>−</button>
        <b class="num">${on ? n(v, step < 1 ? 1 : 0) : '0'}</b><button aria-label="Más" onClick=${() => onSet(+(v + step).toFixed(1))}>+</button></div>
      <span class="tiny muted" style="width:44px">${h.unit}</span>
    </div>`;
  }
  return html`<button class=${`habit ${on ? 'on' : ''}`} onClick=${() => onSet(on ? 0 : 1)} aria-pressed=${on}>
    <span class="hb-ic"><${Icon} n=${h.icon} size=${17} /></span><span class="grow" style="text-align:left">${h.label}</span>
    <span class="hb-check">${on ? '✓' : ''}</span>
  </button>`;
}

function HabitEditor({ open, onClose, cat }) {
  const [active, setActive] = useState([]);
  const [custom, setCustom] = useState([]);
  const [label, setLabel] = useState('');
  const [kind, setKind] = useState('si');
  const [unit, setUnit] = useState('');
  useEffect(() => {
    if (!open || !cat.data) return;
    setActive(cat.data.habits.filter((h) => h.active).map((h) => h.key));
    setCustom(cat.data.habits.filter((h) => h.custom).map((h) => ({ key: h.key, label: h.label, kind: h.kind, unit: h.unit })));
  }, [open, cat.data]);
  if (!open || !cat.data) return null;
  const builtIn = cat.data.habits.filter((h) => !h.custom);
  const toggle = (k) => setActive(active.includes(k) ? active.filter((x) => x !== k) : [...active, k]);
  const add = () => {
    const l = label.trim();
    if (!l) return;
    const key = `c_${l.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 30)}`;
    if (custom.some((c) => c.key === key)) { toast('Ya tienes ese hábito'); return; }
    setCustom([...custom, { key, label: l, kind, unit: kind === 'num' ? unit : '' }]);
    setActive([...active, key]);
    setLabel(''); setUnit('');
  };
  const save = async () => {
    try {
      await api('/journal/habits', { method: 'PUT', json: { active, custom } });
      cat.reload(); store.bump(); toast('Hábitos guardados'); onClose();
    } catch (e) { toast(e.message); }
  };
  return html`<${Modal} open=${true} onClose=${onClose} title="Personalizar hábitos">
    <div class="small muted">Elige qué quieres anotar cada día. Lo ya anotado no se borra aunque ocultes un hábito.</div>
    ${cat.data.groups.filter((g) => g !== 'Mis hábitos').map((g) => html`<div class="col" style="gap:0">
      <span class="bh-label" style="margin:6px 0 2px">${g}</span>
      ${builtIn.filter((h) => h.group === g).map((h) => html`<label class="switch"><span><${Icon} n=${h.icon} size=${15} /> ${h.label}${h.kind === 'num' ? html` <span class="tiny muted">(${h.unit})</span>` : h.kind === 'hora' ? html` <span class="tiny muted">(hora)</span>` : ''}</span>
        <input type="checkbox" checked=${active.includes(h.key)} onChange=${() => toggle(h.key)} /></label>`)}
    </div>`)}
    <div class="col" style="gap:6px">
      <span class="bh-label">Mis hábitos</span>
      ${custom.map((c) => html`<div class="switch"><span>${c.label}${c.kind === 'num' ? html` <span class="tiny muted">(${c.unit || 'cantidad'})</span>` : ''}</span>
        <span class="row" style="gap:6px;flex-wrap:nowrap"><input type="checkbox" checked=${active.includes(c.key)} onChange=${() => toggle(c.key)} />
        <button class="btn small danger" onClick=${() => { setCustom(custom.filter((x) => x.key !== c.key)); setActive(active.filter((x) => x !== c.key)); }}>Quitar</button></span></div>`)}
      <div class="row" style="gap:6px">
        <input type="text" placeholder="Nuevo hábito (p. ej. Gimnasio, Fútbol, Ashwagandha)" value=${label} onInput=${(e) => setLabel(e.target.value)} class="grow" style="flex:1;min-width:180px" maxlength="40" />
        <select value=${kind} onChange=${(e) => setKind(e.target.value)} style="width:auto"><option value="si">Sí / no</option><option value="num">Cantidad</option><option value="hora">Hora</option></select>
        ${kind === 'num' && html`<input type="text" placeholder="unidad" value=${unit} onInput=${(e) => setUnit(e.target.value)} style="width:90px" maxlength="12" />`}
        <button class="btn small" onClick=${add} disabled=${!label.trim()}>Añadir</button>
      </div>
    </div>
    <div class="row" style="justify-content:flex-end;gap:6px"><button class="btn small" onClick=${onClose}>Cancelar</button><button class="btn small primary" onClick=${save}>Guardar</button></div>
  <//>`;
}
