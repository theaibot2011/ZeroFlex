/* ============================================================
   Zero Flex — front-end logic
   Talks to the Python API when inside pywebview; falls back to
   a JS demo generator when opened in a plain browser (preview).
   ============================================================ */

const RM = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/* ---------- API bridge (Python or JS fallback) ---------- */
const hasPy = () => !!(window.pywebview && window.pywebview.api);

const ZONES = [
  ['Rest', 0, 100, '#5BE8F0'],
  ['Fat burn', 100, 130, '#30D158'],
  ['Cardio', 130, 160, '#FF9F0A'],
  ['Peak', 160, 999, '#FF2D55'],
];

const mock = {
  _settings: { step_goal: 10000, monthly_goal: 300000, demo_mode: true, theme: 'midnight',
               device_name: "My Zero Flex", wrist: 'left', watch_face: 'rings', watch_photo: '',
               notif_master:true, notif_calls:true, notif_sms:true, notif_whatsapp:true,
               notif_instagram:false, notif_email:false, notif_other:false,
               hr_continuous:true, hr_interval:10, move_reminder:true, move_interval:60,
               brightness:70, screen_timeout:10, raise_wake:true, vibration:2, hourly_chime:false,
               time_24h:true, dnd:false, dnd_start:'22:00', dnd_end:'07:00',
               weather_push:true, units:'metric',
               alarms:[{time:'07:00',on:true,label:'Wake up'}] },
  _syncStep: 0,
  _seq: [[8,'Searching for watch…'],[22,'Connecting…'],[40,'Reading steps…'],
         [62,'Reading heart rate…'],[82,'Reading workouts…'],[100,'Done']],
  rnd(seed){ let x = Math.sin(seed) * 10000; return x - Math.floor(x); },
  stepsWeek(){
    const out = [];
    for (let i = 6; i >= 0; i--){
      const d = new Date(); d.setDate(d.getDate() - i);
      let base = 6200 + Math.floor(this.rnd(d.getDate()*7.3 + d.getMonth()*2.1 + 0.5) * 7200);
      if (d.getDay() === 0 || d.getDay() === 6) base += 1600;
      if (i === 0) base = Math.floor(base * 0.55);
      out.push({ date: d.toISOString().slice(0,10), steps: base,
                 calories: Math.floor(base*0.04), distance: Math.floor(base*0.72) });
    }
    return out;
  },
  hrSeries(){
    const out = [];
    for (let m = 0; m < 24*60; m += 5){
      const h = m/60;
      let b = 60 + 16*Math.sin((h-6)/24*2*Math.PI);
      if (h>=7.4 && h<=8.4)  b += 34*Math.exp(-Math.pow(h-7.9,2)/0.10);
      if (h>=12.2 && h<=13.0) b += 30*Math.exp(-Math.pow(h-12.6,2)/0.06);
      if (h>=17.7 && h<=19.0) b += 78*Math.exp(-Math.pow(h-18.3,2)/0.09);
      out.push({ t:`${String(Math.floor(m/60)).padStart(2,'0')}:${String(m%60).padStart(2,'0')}`,
                 bpm: Math.max(50, Math.round(b + (this.rnd(m)-0.5)*8)) });
    }
    return out;
  },
  hrWeek(){
    const out = [];
    for (let i = 6; i >= 0; i--){
      const d = new Date(); d.setDate(d.getDate() - i);
      const resting = 46 + Math.floor(this.rnd(d.getDate()*3.1 + i)*10);
      out.push({ date: d.toISOString().slice(0,10), resting, avg: resting + 14 + Math.floor(this.rnd(i)*12) });
    }
    return out;
  },
  zones(series){
    const c = [0,0,0,0];
    series.forEach(p=>{ for(let i=0;i<ZONES.length;i++){ if(p.bpm>=ZONES[i][1]&&p.bpm<ZONES[i][2]){c[i]++;break;} }});
    return ZONES.map((z,i)=>({name:z[0], minutes:c[i]*5, color:z[3]}));
  },
  stepsStats(week, goal){
    const steps = week.map(d=>d.steps);
    const past = steps.length>1 ? steps.slice(0,-1) : steps;
    const avg = Math.round(past.reduce((a,b)=>a+b,0)/past.length);
    const best = week.reduce((a,b)=> b.steps>a.steps?b:a, week[0]);
    return {
      daily_avg: avg,
      total: steps.reduce((a,b)=>a+b,0),
      distance_km: +(week.reduce((a,b)=>a+b.distance,0)/1000).toFixed(1),
      calories: week.reduce((a,b)=>a+b.calories,0),
      active_days: steps.filter(s=>s>=goal).length,
      best_steps: best.steps,
      best_day: new Date(best.date+'T00:00:00').toLocaleDateString(undefined,{weekday:'short'}),
      vs_avg: steps[steps.length-1] - avg,
    };
  },
  workouts(){
    const mk = (type,icon,ago,dur,avg,max,steps,cal,dist)=>{
      const d=new Date(); d.setDate(d.getDate()-ago);
      return {type,icon,duration_min:dur,avg_hr:avg,max_hr:max,steps,calories:cal,
              distance_km:dist,date:d.toISOString().slice(0,10),
              when:`${d.toISOString().slice(0,10)} 18:05`};
    };
    return [mk('Running','run',0,32,148,171,4120,286,4.6),
            mk('Football','football',2,74,156,184,7850,712,6.9),
            mk('Walk','walk',3,51,103,122,5600,198,4.1),
            mk('Running','run',5,27,151,169,3480,242,3.8)];
  },
  snapshot(){
    const week = this.stepsWeek(), hr = this.hrSeries();
    const today = week[week.length-1];
    const vals = hr.map(p=>p.bpm);
    const goal = this._settings.step_goal;
    const active = vals.filter(v=>v>=110).length;
    return {
      mode:'demo', settings:this._settings,
      supported_models:[
        {name:'Zero Lifestyle — Zero Flex', model:'MOY-LDB3', note:'Fully tested.'},
        {name:'Da Fit watches (generic)', model:'Moyoung V2', note:'Same protocol.'},
      ],
      device:{ name:this._settings.device_name, status:'demo', battery:72,
               mac:(this._settings.watch_mac||''), last_sync:new Date(Date.now()-8*60000).toISOString() },
      dashboard:{
        today_steps:today.steps, today_calories:today.calories, today_distance:today.distance,
        step_goal:goal,
        resting_hr:vals.length?Math.min(...vals):0,
        avg_hr:vals.length?Math.round(vals.reduce((a,b)=>a+b,0)/vals.length):0,
        max_hr:vals.length?Math.max(...vals):0,
        battery:72, last_sync:new Date(Date.now()-8*60000).toISOString(),
        rings:{ steps:Math.min(1,today.steps/goal), heart:Math.min(1,active*5/30),
                activity:Math.min(1,today.calories/500) }
      },
      hr, hr_week:this.hrWeek(), hr_zones:this.zones(hr),
      steps_week:week, steps_stats:this.stepsStats(week, goal),
      month:(()=>{ const t=new Date(); const avg=this.stepsStats(week,goal).daily_avg;
        return { total:Math.round(avg*t.getDate()*0.98), goal:this._settings.monthly_goal,
                 day:t.getDate(), month_name:t.toLocaleDateString(undefined,{month:'long'}) }; })(),
      workouts:this.workouts()
    };
  },
  pick_watch_photo(){ return {ok:false, message:'Use the file picker in the browser preview.'}; },
  start_sync(){ this._syncStep = 0; return {active:true}; },
  sync_status(){
    const s = this._seq[this._syncStep] || this._seq[this._seq.length-1];
    const done = this._syncStep >= this._seq.length-1;
    if (!done) this._syncStep++;
    return { active:!done, pct:s[0], label:s[1], done, error:'' };
  },
  save_settings(p){ Object.assign(this._settings, p); return this._settings; },
  set_watch(mac, model){ this._settings.watch_mac = mac||''; this._settings.watch_model = model||'';
    return {ok:true, settings:this._settings}; },
  scan_watches(){ return {ok:true, devices:[
    {address:'AA:BB:CC:11:22:33', name:'Zero Flex', rssi:-52, likely:true},
    {address:'DE:AD:BE:EF:00:01', name:'Mi Band 7', rssi:-71, likely:true},
    {address:'10:20:30:40:50:60', name:'Buds Pro', rssi:-80, likely:false},
  ]}; },
  set_demo(){ return this.snapshot(); },
  connect(){ return {ok:true, status:'demo'}; },
  buzz(){ return this.action('buzz'); },
  set_time(){ return this.action('set_time'); },
  action(name){
    const l = {buzz:'Find Watch — buzzing', set_time:'Time synced', camera:'Camera shutter',
               music:'Music control', find_phone:'Find My Phone'};
    return {ok:true, message:'Demo: '+(l[name]||name)+'.'};
  },
  export_csv(){ return {ok:true, path:'(data folder)'}; },
  faces_list(){ return []; },
  faces_backgrounds(){ return []; },
  face_preview(){ return {ok:false}; },
  face_custom_preview(){ return {ok:false}; },
  face_pick_photo(){ return {ok:false, message:'Photo faces work in the app.'}; },
  start_face_upload(){ this._faceStep = 0; return {active:true}; },
  start_custom_upload(){ this._faceStep = 0; return {active:true}; },
  face_status(){
    const seq=[[20,'Building…'],[55,'Sending…'],[85,'Sending…'],[100,'Done']];
    const s=seq[this._faceStep]||seq[seq.length-1];
    const done=this._faceStep>=seq.length-1; if(!done)this._faceStep++;
    return {active:!done, pct:s[0], label:s[1], done, error:''};
  },
};

async function call(method, ...args){
  if (hasPy()) return await window.pywebview.api[method](...args);
  return mock[method] ? mock[method](...args) : null;
}

/* ---------- helpers ---------- */
function countUp(el, to, dur = 1100, fmt = (n)=>Math.round(n).toLocaleString()){
  if (!el) return;
  if (RM){ el.textContent = fmt(to); return; }
  const from = 0, t0 = performance.now();
  (function tick(t){
    const p = Math.min(1,(t-t0)/dur);
    const e = 1 - Math.pow(1-p,3);
    el.textContent = fmt(from + (to-from)*e);
    if (p < 1) requestAnimationFrame(tick);
  })(t0);
}
function setRing(el, frac, r){
  if (!el) return;
  const C = 2*Math.PI*r;
  el.style.strokeDasharray = C;
  el.style.strokeDashoffset = C;
  requestAnimationFrame(()=>{ requestAnimationFrame(()=>{
    el.style.strokeDashoffset = C*(1-Math.min(1,Math.max(0,frac)));
  });});
}
function relTime(iso){
  const then = new Date(iso); const sec = (Date.now()-then)/1000;
  if (isNaN(sec)) return '';
  if (sec < 90) return 'just now';
  if (sec < 3600) return Math.round(sec/60)+' min ago';
  if (sec < 86400) return Math.round(sec/3600)+' h ago';
  return then.toLocaleDateString();
}

/* ---------- live watch clock ---------- */
function tickClock(){
  const now = new Date();
  const t = $('#wfTime'); if (t) t.textContent =
    now.toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit',hour12:false});
  const d = $('#wfDate'); if (d) d.textContent =
    now.toLocaleDateString(undefined,{weekday:'short'}).toUpperCase()+' '+now.getDate();
}

/* ---------- watch faces ---------- */
const HEART_SVG = '<svg class="wf-heart" viewBox="0 0 24 24"><path d="M12 20s-7-4.4-9.3-8.6C1 8 2.6 4.8 5.8 4.8c2 0 3.2 1.2 4.2 2.6 1-1.4 2.2-2.6 4.2-2.6 3.2 0 4.8 3.2 3.1 6.6C19 15.6 12 20 12 20z"/></svg>';
const RINGS_SVG = `<svg viewBox="0 0 120 120" class="wf-svg"><g transform="rotate(-90 60 60)">
    <circle class="ring-bg" cx="60" cy="60" r="50"/><circle class="ring-fg wf-ring" id="ringStep" cx="60" cy="60" r="50" stroke="url(#gStep)"/>
    <circle class="ring-bg" cx="60" cy="60" r="38"/><circle class="ring-fg wf-ring" id="ringHeart" cx="60" cy="60" r="38" stroke="url(#gHeart)"/>
    <circle class="ring-bg" cx="60" cy="60" r="26"/><circle class="ring-fg wf-ring" id="ringAct" cx="60" cy="60" r="26" stroke="url(#gAct)"/>
  </g></svg>`;

function faceMarkup(face, photo){
  if (face === 'minimal') return `
    <div class="wf wf-min">
      <svg class="wf-min-ring" viewBox="0 0 120 120"><g transform="rotate(-90 60 60)">
        <circle class="ring-bg" cx="60" cy="60" r="55"/>
        <circle class="ring-fg" id="ringStep" cx="60" cy="60" r="55" stroke="url(#gStep)"/>
      </g></svg>
      <span class="wf-date" id="wfDate"></span>
      <span class="wf-time" id="wfTime"></span>
      <span class="wf-min-foot">${HEART_SVG}<b id="wfHr">0</b>&nbsp;bpm&nbsp;·&nbsp;<b id="wfSteps">0</b></span>
    </div>`;
  if (face === 'photo') return `
    <div class="wf wf-photo" style="${photo?`background-image:url('${photo}')`:'background:linear-gradient(150deg,#2b4a86,#7a2f7e)'}">
      <div class="wf-scrim"></div>
      <svg class="wf-corner" viewBox="0 0 120 120"><g transform="rotate(-90 60 60)">
        <circle class="ring-bg" cx="60" cy="60" r="52"/>
        <circle class="ring-fg" id="ringStep" cx="60" cy="60" r="52" stroke="url(#gStep)"/>
      </g></svg>
      <span class="wf-date" id="wfDate"></span>
      <span class="wf-time" id="wfTime"></span>
      <b id="wfHr" hidden></b><b id="wfSteps" hidden></b>
    </div>`;
  return `
    <div class="wf wf-rings-face">
      <div class="wf-top"><span class="wf-date" id="wfDate"></span><span class="wf-time" id="wfTime"></span></div>
      <div class="wf-rings">${RINGS_SVG}<div class="wf-hr">${HEART_SVG}<b id="wfHr">0</b></div></div>
      <div class="wf-bottom">
        <div class="wf-stat"><svg class="wf-ico c" viewBox="0 0 24 24"><path d="M8 4a1.6 1.6 0 1 0 0 .1M7 20l1.5-4 2.5 1.5 1 3.5M9 15l-1.5-3 3-1.5"/></svg><b id="wfSteps">0</b></div>
        <div class="wf-stat"><svg class="wf-ico g" viewBox="0 0 24 24"><path d="M12 4l6 6M18 10c0 5-6 9-6 9s-6-4-6-9a4 4 0 0 1 8 0z"/></svg><b id="wfKcal">0</b></div>
      </div>
    </div>`;
}

const FACE_ICONS = {
  rings:'<svg viewBox="0 0 34 40"><g transform="translate(17 20)"><circle r="11" fill="none" stroke="#FF2D55" stroke-width="2.4" stroke-dasharray="52 100" transform="rotate(-90)"/><circle r="7.5" fill="none" stroke="#30D158" stroke-width="2.4" stroke-dasharray="30 100" transform="rotate(-90)"/><circle r="4" fill="none" stroke="#5AC8FF" stroke-width="2.4" stroke-dasharray="16 100" transform="rotate(-90)"/></g></svg>',
  minimal:'<svg viewBox="0 0 34 40"><text x="17" y="24" text-anchor="middle" fill="#fff" font-size="10" font-weight="700" font-family="sans-serif">9:08</text></svg>',
  photo:'<svg viewBox="0 0 34 40"><rect x="5" y="9" width="24" height="22" rx="4" fill="none" stroke="#9aa" stroke-width="2"/><circle cx="13" cy="16" r="2.4" fill="#9aa"/><path d="M8 28l6-6 4 3 4-5 4 8" fill="none" stroke="#9aa" stroke-width="2"/></svg>',
};
function renderFaceQuick(cur, sentImg){
  const wrap = $('#faceQuick'); if(!wrap) return;
  wrap.innerHTML = '';
  const faces = sentImg ? ['sent','rings','minimal','photo'] : ['rings','minimal','photo'];
  faces.forEach(f=>{
    const b = document.createElement('button');
    b.className = 'face-chip'+(f===cur?' on':'');
    if (f === 'sent'){ b.innerHTML = `<img class="chip-img" src="${sentImg}" alt="">`; b.title = 'Your watch face'; }
    else { b.innerHTML = FACE_ICONS[f]; b.title = f; }
    b.onclick = ()=> setFace(f);
    wrap.appendChild(b);
  });
}

function applyAppearance(settings){
  settings = settings || {};
  document.documentElement.setAttribute('data-theme', settings.theme || 'midnight');
  const scr = $('#watchScreen');
  if (scr){
    if (settings.active_face_img){
      // Mirror the real custom face we last sent to the watch.
      scr.innerHTML = `<div class="wf wf-sent" style="background-image:url('${settings.active_face_img}')"></div>`;
    } else {
      scr.innerHTML = faceMarkup('rings', '');
    }
  }
  syncSettingsUI(settings);
  tickClock();
}

function syncSettingsUI(s){
  s = s || {};
  $$('#themeSwatches .swatch').forEach(el=> el.classList.toggle('on', el.dataset.theme===(s.theme||'midnight')));
  const mf = $('#monField'); if (mf) mf.value = s.monthly_goal || 300000;
}

function renderMonth(m){
  if (!m) return;
  const pct = Math.min(100, Math.round((m.total/(m.goal||1))*100));
  $('#monthName').textContent = m.month_name || 'This month';
  countUp($('#monNow'), m.total);
  $('#monGoal').textContent = (m.goal||0).toLocaleString();
  setTimeout(()=>{ $('#monFill').style.width = pct+'%'; }, RM?0:150);
  countUp($('#monPct'), pct, 1100, n=>Math.round(n)+'%');
  const left = Math.max(0, (m.goal||0) - m.total);
  $('#monLeft').textContent = left ? `${left.toLocaleString()} to go` : 'Goal reached 🎉';
}

/* ---------- Sleep ---------- */
const hm = (min)=>{ const h=Math.floor((min||0)/60), m=(min||0)%60;
  return h ? `${h}<small>h</small> ${m}<small>m</small>` : `${m}<small>m</small>`; };
const hmShort = (min)=>{ const h=Math.floor((min||0)/60), m=(min||0)%60;
  return h ? (m?`${h}h ${m}m`:`${h}h`) : `${m}m`; };

function renderSleep(s){
  if (!$('#screen-sleep')) return;
  const week = s.sleep_week || [];
  const st = s.sleep_stats || {};
  const real = s.mode !== 'demo';

  // Top card — last night's breakdown
  $('#slpH').innerHTML = hm(st.last_total);
  $('#slpDeep').textContent  = hmShort(st.last_deep);
  $('#slpLight').textContent = hmShort(st.last_light);
  $('#slpRem').textContent   = hmShort(st.last_rem);
  $('#slpAwake').textContent = hmShort(st.last_awake);

  const stack = $('#sleepStack'); stack.innerHTML = '';
  const seg = [['#5E5CE6',st.last_deep],['#64D2FF',st.last_light],
               ['#BF5AF2',st.last_rem],['#48484A',st.last_awake]];
  const tot = seg.reduce((a,x)=>a+(x[1]||0),0) || 1;
  seg.forEach(([c,v])=>{ if(!v) return;
    const sp=document.createElement('span'); sp.style.background=c;
    sp.style.width=0; stack.appendChild(sp);
    setTimeout(()=>{ sp.style.width=(v/tot*100)+'%'; }, RM?0:160);
  });

  if (st.last_date){
    const dt = new Date(st.last_date+'T00:00:00');
    $('#sleepSub').textContent = 'Night of ' + dt.toLocaleDateString(undefined,{weekday:'long', month:'short', day:'numeric'});
  } else {
    $('#sleepSub').textContent = real ? 'No sleep recorded yet' : 'Last night';
  }

  // Weekly bars
  $('#slpAvg').textContent = hmShort(st.avg_total);
  drawBars('#sleepBars', week, {
    valueOf:x=>x.total, accent:'sleep',
    fmt:v=> v? (v/60).toFixed(1)+'h' : '–',
    labelOf:x=>{ const dt=new Date(x.date+'T00:00:00');
      return dt.toLocaleDateString(undefined,{weekday:'short'})+' <small>'+dt.getDate()+'</small>'; },
    tipOf:x=>{ const dt=new Date(x.date+'T00:00:00');
      return dt.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric'})
        + ' — ' + (x.total? hmShort(x.total)+' ('+hmShort(x.deep)+' deep)' : 'no data'); },
  });

  const note = $('#sleepNote');
  if (real && !st.nights){
    note.textContent = 'Nothing yet — wear the watch overnight, then hit Sync. It stores a few nights, so they’ll appear next sync.';
  } else if (real){
    note.textContent = `${st.nights} night${st.nights>1?'s':''} read from the watch.`;
  } else {
    note.textContent = 'Demo data — switch off demo mode and sync to see your real sleep.';
  }
}

/* ---------- device card ---------- */
function renderDevice(dev){
  if (!dev) return;
  $('#devName').textContent = dev.name || 'Zero Flex';
  const map = {
    demo:      ['Demo mode',       'demo'],
    connected: ['Connected',       'ok'],
    offline:   ['Not connected',   'off'],
  };
  const [label, cls] = map[dev.status] || map.offline;
  $('#devStatus').textContent = label;
  const dot = $('#devDot'); dot.className = 'dev-dot ' + cls;
  $('#devConnect').hidden = dev.status !== 'offline';

  if (dev.battery >= 0){
    $('#battText').textContent = dev.battery + '%';
    $('#battFill').setAttribute('width', Math.max(1, 10*dev.battery/100));
    $('#battFill').style.fill = dev.battery <= 20 ? '#FF375F' : '#30D158';
    $('#battText').parentElement.style.display = '';
  } else {
    $('#battText').textContent = '—'; $('#battFill').setAttribute('width',1);
  }
}

/* ---------- HR graph (smooth SVG area + hover tip) ---------- */
function drawHR(points){
  const wrap = $('#hrGraph'); wrap.innerHTML = '';
  if (!points.length){
    wrap.innerHTML = '<p class="sub" style="padding:40px 4px">No heart-rate data yet. Run a sync with the watch on.</p>';
    return;
  }
  const W = 1000, H = 300, pad = 24;
  const xs = points.map((_,i)=> pad + i*(W-2*pad)/(Math.max(1,points.length-1)));
  const lo = Math.min(...points.map(p=>p.bpm)) - 6;
  const hi = Math.max(...points.map(p=>p.bpm)) + 6;
  const y = v => H-pad - (v-lo)/Math.max(1,(hi-lo))*(H-2*pad);
  const ys = points.map(p=>y(p.bpm));
  let d = `M ${xs[0]} ${ys[0]}`;
  for (let i=0;i<points.length-1;i++){
    const x0=xs[i-1]??xs[i], y0=ys[i-1]??ys[i];
    const x1=xs[i], y1=ys[i], x2=xs[i+1], y2=ys[i+1];
    const x3=xs[i+2]??x2, y3=ys[i+2]??y2;
    d += ` C ${x1+(x2-x0)/6} ${y1+(y2-y0)/6} ${x2-(x3-x1)/6} ${y2-(y3-y1)/6} ${x2} ${y2}`;
  }
  const area = d + ` L ${xs[xs.length-1]} ${H-pad} L ${xs[0]} ${H-pad} Z`;
  wrap.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="hrArea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#FF2D55" stop-opacity=".45"/>
          <stop offset="1" stop-color="#FF2D55" stop-opacity="0"/>
        </linearGradient>
        <linearGradient id="hrLine" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stop-color="#FF6CA8"/><stop offset="1" stop-color="#FF2D55"/>
        </linearGradient>
      </defs>
      <path d="${area}" fill="url(#hrArea)"/>
      <path class="hr-line" d="${d}" fill="none" stroke="url(#hrLine)" stroke-width="3"
            stroke-linecap="round" stroke-linejoin="round"/>
      <circle id="hrDot" r="6" fill="#fff" stroke="#FF2D55" stroke-width="3" opacity="0"/>
    </svg>
    <div class="hr-tip" id="hrTip"></div>`;
  const line = $('.hr-line', wrap);
  if (!RM && line.getTotalLength){
    const L = line.getTotalLength();
    line.style.strokeDasharray = L; line.style.strokeDashoffset = L;
    line.getBoundingClientRect();
    line.style.transition = 'stroke-dashoffset 1.4s cubic-bezier(.22,1,.36,1)';
    line.style.strokeDashoffset = 0;
  }
  const tip = $('#hrTip', wrap), dot = $('#hrDot', wrap);
  wrap.onmousemove = (ev)=>{
    const rect = wrap.getBoundingClientRect();
    let idx = Math.round((ev.clientX-rect.left)/rect.width*(points.length-1));
    idx = Math.max(0, Math.min(points.length-1, idx));
    const px = xs[idx]/W*rect.width, py = ys[idx]/H*rect.height;
    dot.setAttribute('cx', xs[idx]); dot.setAttribute('cy', ys[idx]); dot.style.opacity = 1;
    tip.style.left = px+'px'; tip.style.top = py+'px'; tip.style.opacity = 1;
    tip.innerHTML = `${points[idx].bpm} bpm<small>${points[idx].t}</small>`;
  };
  wrap.onmouseleave = ()=>{ tip.style.opacity = 0; dot.style.opacity = 0; };
}

/* ---------- generic bar chart ---------- */
function drawBars(target, items, { valueOf, labelOf, fmt, tipOf = null, todayIdx = -1, accent = 'step' }){
  const wrap = typeof target === 'string' ? $(target) : target;
  wrap.innerHTML = '';
  const vals = items.map(valueOf);
  const max = Math.max(...vals, 1);
  const min = Math.min(...vals.filter(v=>v>0), max);
  items.forEach((it, i)=>{
    const v = valueOf(it);
    const col = document.createElement('div'); col.className = 'bar-col';
    if (tipOf) col.title = tipOf(it);
    const isToday = i === (todayIdx<0 ? items.length-1 : todayIdx);
    col.innerHTML = `<span class="bar-val">${fmt(v)}</span>
      <div class="bar ${accent}${isToday?' today':''}"></div>
      <span class="bar-day">${labelOf(it)}</span>`;
    wrap.appendChild(col);
    const bar = $('.bar', col);
    const h = v<=0 ? 3 : Math.max(10, 30 + (v-min)/Math.max(1,(max-min))*70);
    setTimeout(()=>{ bar.style.height = h+'%'; }, RM?0:120 + i*70);
  });
}

/* ---------- HR zones ---------- */
function drawZones(zones){
  const wrap = $('#hrZones'); wrap.innerHTML = '';
  const active = zones.slice(1).reduce((a,z)=>a+z.minutes,0);
  $('#hrZonesTotal').textContent = active ? `${active} active min` : '';
  const max = Math.max(...zones.map(z=>z.minutes), 1);
  zones.forEach((z,i)=>{
    const row = document.createElement('div'); row.className = 'zone-row';
    row.innerHTML = `
      <span class="zone-name"><i style="background:${z.color}"></i>${z.name}</span>
      <div class="zone-track"><span class="zone-fill" style="background:${z.color}"></span></div>
      <span class="zone-min">${z.minutes}<small>m</small></span>`;
    wrap.appendChild(row);
    const fill = $('.zone-fill', row);
    setTimeout(()=>{ fill.style.width = (z.minutes/max*100)+'%'; }, RM?0:150+i*90);
  });
}

/* ---------- workouts ---------- */
function drawWorkouts(list){
  const wrap = $('#workoutList'); wrap.innerHTML = '';
  if (!list.length){
    wrap.innerHTML = '<p class="sub" style="padding:20px 10px">No saved workouts yet.</p>';
    return;
  }
  const icons = {
    run:'<path d="M13 4a2 2 0 1 0 0-.1zM9 20l2-5 3 2 1 4M11 15l-2-4 4-2 3 2 3-1"/>',
    football:'<circle cx="12" cy="12" r="9"/><path d="M12 7l4 3-1.5 5h-5L8 10z"/>',
    walk:'<path d="M13 4a2 2 0 1 0 0-.1zM10 21l2-6-2-3 1-4 3 3 2 1M10 12l-2 4"/>',
  };
  list.forEach((w, i)=>{
    const c = document.createElement('div');
    c.className = 'wcard reveal';
    c.innerHTML = `
      <div class="wc-head">
        <div class="wc-ico ${w.icon}"><svg viewBox="0 0 24 24">${icons[w.icon]||icons.run}</svg></div>
        <div><div class="wc-title">${w.type}</div><div class="wc-when">${fmtWhen(w.when)}</div></div>
      </div>
      <div class="wc-grid">
        <div class="wc-stat"><b>${w.duration_min}<small style="font-size:13px"> min</small></b><span>Duration</span></div>
        <div class="wc-stat"><b>${w.avg_hr}</b><span>Avg HR</span></div>
        <div class="wc-stat"><b>${(w.steps||0).toLocaleString()}</b><span>Steps</span></div>
        <div class="wc-stat"><b>${w.distance_km??'—'}<small style="font-size:13px"> km</small></b><span>Distance</span></div>
      </div>`;
    wrap.appendChild(c);
    revealSoon(c, i);
  });
}
function fmtWhen(s){
  if (!s) return '';
  const d = new Date(s.replace(' ','T'));
  if (isNaN(d)) return s;
  return d.toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'}) +
         ' · ' + d.toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'});
}

/* ---------- reveal ---------- */
function revealSoon(el, i=0){
  if (RM){ el.classList.add('in'); return; }
  setTimeout(()=> el.classList.add('in'), 60 + i*70);
}
function revealScreen(screen){ $$('.reveal', screen).forEach((el,i)=> revealSoon(el,i)); }

/* ---------- island / toast ---------- */
function island(text, mode){
  $('#islandText').textContent = text;
  const isl = $('#island');
  isl.classList.toggle('busy', mode==='busy');
  isl.classList.toggle('ok', mode==='ok');
  $('#islandSpin').hidden = mode!=='busy';
}
let toastT;
function toast(msg){
  const t = $('#toast'); t.textContent = msg; t.hidden = false;
  requestAnimationFrame(()=> t.classList.add('show'));
  clearTimeout(toastT);
  toastT = setTimeout(()=>{ t.classList.remove('show'); setTimeout(()=>{ t.hidden = true; }, 400); }, 2600);
}

/* ---------- apply snapshot ---------- */
let STATE = null;
function applySnapshot(s){
  STATE = s;
  const d = s.dashboard, goal = d.step_goal || 10000;

  const hr = new Date().getHours();
  $('#helloText').textContent = hr<12?'Good morning':hr<18?'Good afternoon':'Good evening';
  $('#lastSyncText').textContent = d.last_sync ? 'Last synced ' + relTime(d.last_sync) : 'Not synced yet';

  renderDevice(s.device);
  applyAppearance(s.settings);

  // rings on the current watch face (radius read from the element -> works per face)
  const fillRing = (sel, frac)=>{ const el=$(sel); if (el) setRing(el, frac, parseFloat(el.getAttribute('r'))); };
  fillRing('#ringStep',  d.rings.steps);
  fillRing('#ringHeart', d.rings.heart);
  fillRing('#ringAct',   d.rings.activity);
  const setTxt = (sel,v)=>{ const el=$(sel); if (el) el.textContent = v; };
  setTxt('#wfSteps', (d.today_steps/1000).toFixed(1)+'k');
  setTxt('#wfKcal',  d.today_calories);
  setTxt('#wfHr',    d.avg_hr || d.resting_hr || 0);

  countUp($('#ringStepsNum'), d.today_steps);
  countUp($('#lgSteps'), d.today_steps);
  countUp($('#lgHeart'), Math.round(d.rings.heart*30));
  countUp($('#lgAct'),   d.today_calories);

  countUp($('#statDist'), d.today_distance/1000, 1100, n=>n.toFixed(2));
  countUp($('#statCal'),  d.today_calories);
  countUp($('#statRest'), d.resting_hr);
  countUp($('#statAvg'),  d.avg_hr);

  // heart
  $('#hrRest').innerHTML = d.resting_hr + '<small>bpm</small>';
  $('#hrAvg').innerHTML  = d.avg_hr + '<small>bpm</small>';
  $('#hrMax').innerHTML  = d.max_hr + '<small>bpm</small>';
  $('#hrRange').textContent = (d.resting_hr && d.max_hr) ? `${d.resting_hr}–${d.max_hr}` : '—';
  drawHR(s.hr || []);
  drawZones(s.hr_zones || []);
  drawBars('#hrWeekBars', s.hr_week || [], {
    valueOf: x=>x.resting, fmt: v=> v||'–', accent:'heart',
    labelOf: x=> new Date(x.date+'T00:00:00').toLocaleDateString(undefined,{weekday:'short'}).slice(0,1),
  });

  // steps
  const pct = Math.round(Math.min(1, d.today_steps/goal)*100);
  setRing($('#goalRing'), pct/100, 66);
  countUp($('#goalPct'), pct, 1100, n=>Math.round(n)+'%');
  $('#goalSteps').textContent = d.today_steps.toLocaleString();
  $('#goalTarget').textContent = goal.toLocaleString() + ' steps';
  const st = s.steps_stats || {};
  const vs = st.vs_avg || 0;
  $('#goalVs').innerHTML = vs>=0
    ? `<span class="up">▲ ${Math.abs(vs).toLocaleString()}</span> vs daily avg`
    : `<span class="down">▼ ${Math.abs(vs).toLocaleString()}</span> vs daily avg`;
  $('#barsAvg').textContent = (st.daily_avg||0).toLocaleString();
  drawBars('#stepBars', s.steps_week || [], {
    valueOf:x=>x.steps, fmt:v=>(v/1000).toFixed(1)+'k', accent:'step',
    labelOf:x=>{ const dt=new Date(x.date+'T00:00:00');
      return dt.toLocaleDateString(undefined,{weekday:'short'})+' <small>'+dt.getDate()+'</small>'; },
    tipOf:x=>{ const dt=new Date(x.date+'T00:00:00');
      return dt.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric'})
        +' — '+x.steps.toLocaleString()+' steps'; },
  });
  countUp($('#msAvg'),    st.daily_avg||0);
  countUp($('#msTotal'),  st.total||0);
  countUp($('#msDist'),   st.distance_km||0, 1100, n=>n.toFixed(1));
  countUp($('#msCals'),   st.calories||0);
  $('#msActive').textContent = st.active_days||0;
  countUp($('#msBest'),   st.best_steps||0);
  $('#msBestDay').textContent = st.best_day || '—';
  renderMonth(s.month);
  renderSleep(s);

  renderMyWatch(s);
  drawWorkouts(s.workouts || []);

  // settings reflect
  $('#goalField').value = goal;
  $('#nameField').value = (s.settings && s.settings.device_name) || 'Zero Flex';
  renderWatchSettings(s);
  $('#demoSwitch').checked = s.mode === 'demo';
  $('#demoSwitch2').checked = s.mode === 'demo';
  $('#syncHint').textContent = s.mode==='demo'
    ? 'Demo mode — showing sample data.'
    : 'Pull everything saved on your watch.';
}

/* ============================================================
   My Watch hub — device, faces, quick actions, control panels
   ============================================================ */
const ic = (inner)=> `<svg viewBox="0 0 24 24">${inner}</svg>`;
const I = {
  bell:'<path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9zM10 21a2 2 0 0 0 4 0"/>',
  heart:'<path d="M12 20s-7-4.4-9.3-8.6C1 8 2.6 4.8 5.8 4.8c2 0 3.2 1.2 4.2 2.6 1-1.4 2.2-2.6 4.2-2.6 3.2 0 4.8 3.2 3.1 6.6C19 15.6 12 20 12 20z"/>',
  walk:'<path d="M13 4.5a1.6 1.6 0 1 0 0-.1M10.5 21l1.7-5.5-2.2-2.8 1-4.2 3 3 2.2 1M9 13l-1.8 3.8"/>',
  alarm:'<circle cx="12" cy="13" r="8"/><path d="M12 9.5V13l2.5 1.6M5 4L2.5 6.5M19 4l2.5 2.5"/>',
  sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4 12H2M22 12h-2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4"/>',
  sound:'<path d="M4 9v6h4l5 4V5L8 9H4zM16.5 9a3.5 3.5 0 0 1 0 6M19 6.5a7 7 0 0 1 0 11"/>',
  moon:'<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  cloud:'<path d="M7 18a4 4 0 0 1 0-8 5 5 0 0 1 9.6-1.3A3.5 3.5 0 0 1 18 18H7z"/>',
  gear:'<circle cx="12" cy="12" r="3"/><path d="M19 13a7 7 0 0 0 0-2l2-1.5-2-3.5-2.4 1a8 8 0 0 0-1.7-1L14.5 3h-4l-.4 2.5a8 8 0 0 0-1.7 1l-2.4-1-2 3.5L4.6 11a7 7 0 0 0 0 2l-2 1.5 2 3.5 2.4-1a8 8 0 0 0 1.7 1l.4 2.5h4l.4-2.5a8 8 0 0 0 1.7-1l2.4 1 2-3.5z"/>',
  camera:'<rect x="3" y="7" width="18" height="13" rx="3"/><circle cx="12" cy="13.5" r="3.4"/><path d="M8 7l1.4-2.4h5.2L16 7"/>',
  music:'<path d="M9 18V5l10-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM19 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z"/>',
  phone:'<rect x="7" y="2" width="10" height="20" rx="3"/><path d="M11 18.5h2"/>',
  watch:'<rect x="7" y="6" width="10" height="12" rx="3.5"/><path d="M9.5 6l.4-1.8A1 1 0 0 1 10.9 3.4h2.2a1 1 0 0 1 1 .8l.4 1.8M9.5 18l.4 1.8a1 1 0 0 0 1 .8h2.2a1 1 0 0 0 1-.8l.4-1.8"/><circle cx="12" cy="12" r="2.2"/>',
  sync:'<path d="M21 12a9 9 0 1 1-2.6-6.4M21 4v4h-4"/>',
  face:'<rect x="6" y="4" width="12" height="16" rx="4"/><circle cx="12" cy="12" r="5"/><path d="M12 9.5V12l1.8 1.1"/>',
};

const FEATURES = [
  {id:'heart',name:'Heart Rate',color:'#FF2D55',icon:I.heart,
    sum:s=> s.hr_continuous?'Continuous':('Every '+s.hr_interval+' min'),
    rows:[
      {type:'toggle',key:'hr_continuous',label:'Continuous monitoring'},
      {type:'select',key:'hr_interval',label:'Measure every',opts:[[5,'5 minutes'],[10,'10 minutes'],[30,'30 minutes'],[60,'1 hour']]},
    ]},
  {id:'move',name:'Reminders to Move',color:'#30D158',icon:I.walk,
    sum:s=> s.move_reminder?('Every '+s.move_interval+' min'):'Off',
    rows:[
      {type:'toggle',key:'move_reminder',label:'Remind me to move'},
      {type:'select',key:'move_interval',label:'Remind every',opts:[[30,'30 minutes'],[60,'1 hour'],[90,'90 minutes'],[120,'2 hours']]},
    ]},
  {id:'alarms',name:'Alarms',color:'#FF9F0A',icon:I.alarm,
    sum:s=> ((s.alarms||[]).filter(a=>a.on).length)+' on'},
  {id:'display',name:'Display & Brightness',color:'#64D2FF',icon:I.sun,
    sum:s=> s.brightness+'%',
    rows:[
      {type:'range',key:'brightness',label:'Brightness',min:10,max:100,step:10,unit:'%'},
      {type:'select',key:'screen_timeout',label:'Screen off after',opts:[[5,'5 seconds'],[10,'10 seconds'],[15,'15 seconds'],[30,'30 seconds']]},
      {type:'toggle',key:'raise_wake',label:'Raise to wake'},
    ]},
  {id:'sounds',name:'Sounds & Haptics',color:'#BF5AF2',icon:I.sound,
    sum:s=> ['Silent','Light','Medium','Strong'][s.vibration]||'',
    rows:[
      {type:'select',key:'vibration',label:'Vibration',opts:[[0,'Off'],[1,'Light'],[2,'Medium'],[3,'Strong']]},
      {type:'toggle',key:'hourly_chime',label:'Hourly chime'},
    ]},
  {id:'dnd',name:'Do Not Disturb',color:'#5E5CE6',icon:I.moon,
    sum:s=> s.dnd?('On · '+s.dnd_start+'–'+s.dnd_end):'Off',
    rows:[
      {type:'toggle',key:'dnd',label:'Do Not Disturb'},
      {type:'time',key:'dnd_start',label:'From'},
      {type:'time',key:'dnd_end',label:'To'},
    ]},
  {id:'datetime',name:'Date & Time',color:'#0A84FF',icon:I.clock,
    sum:s=> s.time_24h?'24-hour':'12-hour',
    rows:[
      {type:'action',key:'set_time',label:'Sync time with this PC',action:'set_time',btn:'Sync'},
      {type:'toggle',key:'time_24h',label:'24-hour time'},
    ]},
  {id:'units',name:'Units',color:'#32ADE6',icon:I.gear,
    sum:s=> s.units==='metric'?'Metric':'Imperial',
    rows:[
      {type:'select',key:'units',label:'Measurement',opts:[['metric','Metric (km)'],['imperial','Imperial (mi)']]},
    ]},
  {id:'general',name:'General',color:'#8E8E93',icon:I.gear,
    sum:s=> s.device_name,
    rows:[
      {type:'text',key:'device_name',label:'Watch name'},
      {type:'select',key:'wrist',label:'Wrist',opts:[['left','Left'],['right','Right']]},
      {type:'info',label:'Model',valueOf:d=>d&&d.model||'MOY-LDB3'},
      {type:'info',label:'Firmware',valueOf:d=>d&&d.firmware||'2.0.3'},
      {type:'info',label:'Bluetooth',valueOf:d=>d&&d.mac||''},
    ]},
];

const QUICK = [
  ['buzz','Find Watch','#FF375F',I.bell],
  ['set_time','Set Time','#0A84FF',I.clock],
  ['sync','Sync Now','#30D158',I.sync],
];

async function saveKey(key, val){
  if (STATE && STATE.settings) STATE.settings[key] = val;
  if (key === 'device_name' && STATE && STATE.device) STATE.device.name = val;
  await call('save_settings', { [key]: val });
  if (['device_name','wrist','watch_face','watch_photo'].includes(key)){
    applyAppearance(STATE.settings);
    renderDevice(STATE.device);
    renderMwDevice(STATE.device);
  }
}

function renderMwDevice(dev){
  const el = $('#mwDevice'); if (!el || !dev) return;
  const map = { demo:['Demo mode','demo'], connected:['Connected','ok'], offline:['Not connected','off'] };
  const [label, cls] = map[dev.status] || map.offline;
  const batt = dev.battery >= 0 ? dev.battery + '%' : '—';
  el.innerHTML = `
    <div class="mwd-left">
      <div class="mwd-glyph">${ic(I.watch)}</div>
      <div class="mwd-info">
        <div class="mwd-name">${dev.name}</div>
        <div class="mwd-status"><span class="dev-dot ${cls}"></span><span>${label}</span></div>
        <div class="mwd-meta">${dev.model||''} · Battery ${batt}</div>
      </div>
    </div>
    <button class="mwd-btn ${dev.status==='connected'?'on':''}" id="mwConnect">
      ${dev.status==='connected'?'Connected ✓':'Connect'}
    </button>`;
  $('#mwConnect').onclick = ()=>{ go('home'); runSync(); };
}

function renderMwFaces(s){
  const wrap = $('#mwFaces'); if (!wrap) return;
  wrap.innerHTML = '';
  [['rings','Activity'],['minimal','Minimal'],['photo','Photo']].forEach(([f,name])=>{
    const sel = (s.watch_face||'rings')===f;
    const b = document.createElement('button');
    b.className = 'mw-face'+(sel?' on':'');
    const style = (f==='photo' && s.watch_photo) ? `style="background-image:url('${s.watch_photo}')"` : '';
    b.innerHTML = `<span class="mw-face-prev ${f}" ${style}>${f!=='photo'?FACE_ICONS[f]:''}</span><span class="mw-face-name">${name}</span>`;
    b.onclick = ()=> setFace(f);
    wrap.appendChild(b);
  });
}

function renderMwQuick(){
  const wrap = $('#mwQuick'); if (!wrap) return;
  wrap.innerHTML = '';
  QUICK.forEach(([action,name,color,icon])=>{
    const b = document.createElement('button'); b.className = 'mw-q';
    b.innerHTML = `<span class="mw-q-ic" style="background:${color}">${ic(icon)}</span><span>${name}</span>`;
    if (action === 'sync'){
      b.onclick = ()=>{ go('home'); runSync(); };
    } else {
      b.onclick = async ()=>{ const r = await call('action', action); toast(r.message); };
    }
    wrap.appendChild(b);
  });
}

function renderMwList(s){
  const wrap = $('#mwList'); if (!wrap) return;
  wrap.innerHTML = '';
  FEATURES.forEach(f=>{
    const r = document.createElement('button'); r.className = 'mw-row';
    r.innerHTML = `
      <span class="mw-ic" style="background:${f.color}">${ic(f.icon)}</span>
      <span class="mw-row-main"><b>${f.name}</b></span>
      <span class="mw-row-sum">${f.sum?f.sum(s):''}</span>
      <span class="mw-chev">›</span>`;
    r.onclick = ()=> openPanel(f.id);
    wrap.appendChild(r);
  });
}

function panelRow(row, s, dev){
  const wrap = document.createElement('div'); wrap.className = 'pnl-row';
  if (row.type === 'info'){
    wrap.innerHTML = `<span class="pnl-label">${row.label}</span>
      <span class="pnl-val dim">${row.valueOf?row.valueOf(dev):(row.value||'')}</span>`;
    return wrap;
  }
  const lab = document.createElement('span'); lab.className = 'pnl-label'; lab.textContent = row.label;
  wrap.appendChild(lab);
  const val = s[row.key];
  if (row.type === 'toggle'){
    const l = document.createElement('label'); l.className = 'demo-toggle big';
    l.innerHTML = `<input type="checkbox" ${val?'checked':''}><span class="switch"></span>`;
    l.querySelector('input').onchange = e=> saveKey(row.key, e.target.checked);
    wrap.appendChild(l);
  } else if (row.type === 'select'){
    const sel = document.createElement('select'); sel.className = 'mw-select';
    row.opts.forEach(([v,t])=>{ const o=document.createElement('option'); o.value=v; o.textContent=t;
      if (String(v)===String(val)) o.selected=true; sel.appendChild(o); });
    sel.onchange = e=>{ let v=e.target.value; if (!isNaN(+v) && v.trim()!=='') v=+v; saveKey(row.key, v); };
    wrap.appendChild(sel);
  } else if (row.type === 'range'){
    const box = document.createElement('div'); box.className = 'pnl-range';
    box.innerHTML = `<input type="range" min="${row.min}" max="${row.max}" step="${row.step}" value="${val}"><b>${val}${row.unit||''}</b>`;
    const inp = box.querySelector('input'), b = box.querySelector('b');
    inp.oninput = e=>{ b.textContent = e.target.value + (row.unit||''); };
    inp.onchange = e=> saveKey(row.key, +e.target.value);
    wrap.appendChild(box);
  } else if (row.type === 'time'){
    const t = document.createElement('input'); t.type='time'; t.value = val||'00:00'; t.className='mw-time';
    t.onchange = e=> saveKey(row.key, e.target.value);
    wrap.appendChild(t);
  } else if (row.type === 'text'){
    const t = document.createElement('input'); t.type='text'; t.value = val||''; t.className='name-input'; t.maxLength=28;
    t.onchange = e=> saveKey(row.key, (e.target.value||'').trim()||'Zero Flex');
    wrap.appendChild(t);
  } else if (row.type === 'action'){
    const b = document.createElement('button'); b.className='pill-btn'; b.textContent = row.btn||'Run';
    b.onclick = async ()=>{ const r = await call('action', row.action); toast(r.message); };
    wrap.appendChild(b);
  }
  return wrap;
}

function renderAlarms(body){
  body.innerHTML = '';
  const alarms = (STATE.settings.alarms || []).slice();
  if (!alarms.length) body.innerHTML = '<p class="sub" style="padding:6px 2px">No alarms yet.</p>';
  alarms.forEach((a,i)=>{
    const row = document.createElement('div'); row.className = 'pnl-row alarm-row';
    row.innerHTML = `
      <input type="time" class="mw-time" value="${a.time}">
      <span class="alarm-label">${a.label||'Alarm'}</span>
      <label class="demo-toggle big"><input type="checkbox" ${a.on?'checked':''}><span class="switch"></span></label>
      <button class="alarm-del" aria-label="Delete">✕</button>`;
    row.querySelector('input[type=time]').onchange = e=>{ alarms[i].time=e.target.value; saveKey('alarms', alarms); };
    row.querySelector('input[type=checkbox]').onchange = e=>{ alarms[i].on=e.target.checked; saveKey('alarms', alarms); };
    row.querySelector('.alarm-del').onclick = ()=>{ alarms.splice(i,1); saveKey('alarms', alarms); renderAlarms(body); };
    body.appendChild(row);
  });
  const add = document.createElement('button'); add.className = 'pill-btn alarm-add'; add.textContent = '＋ Add alarm';
  add.onclick = ()=>{ alarms.push({time:'08:00',on:true,label:'Alarm'}); saveKey('alarms', alarms); renderAlarms(body); };
  body.appendChild(add);
}

function openPanel(fid){
  const f = FEATURES.find(x=>x.id===fid); if (!f) return;
  const p = $('#mwPanel');
  p.innerHTML = `<div class="pnl-head"><button class="pnl-back" id="pnlBack"><svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg> My Watch</button><h2>${f.name}</h2></div><div class="pnl-body" id="pnlBody"></div>`;
  const body = $('#pnlBody', p);
  if (f.id === 'alarms') renderAlarms(body);
  else f.rows.forEach(r=> body.appendChild(panelRow(r, STATE.settings, STATE.device)));
  $('#pnlBack').onclick = closePanel;
  $('#mwHub').hidden = true; p.hidden = false; p.scrollTop = 0;
}
function closePanel(){ const p=$('#mwPanel'); if(p) p.hidden = true; const h=$('#mwHub'); if(h) h.hidden = false; }

const ACTIONS = [
  {id:'buzz',     name:'Find Watch', sub:'Make your watch buzz',               color:'#FF375F', icon:I.bell},
  {id:'set_time', name:'Set Time',   sub:'Sync the clock with this PC',        color:'#0A84FF', icon:I.clock},
  {id:'sync',     name:'Sync Now',   sub:'Pull steps, heart rate & workouts',  color:'#30D158', icon:I.sync},
  {id:'faces',    name:'Watch Face', sub:'Design & send a custom face',        color:'#BF5AF2', icon:I.face},
];

function renderMwActions(){
  const wrap = $('#mwActions'); if (!wrap) return;
  wrap.innerHTML = '';
  ACTIONS.forEach(a=>{
    const b = document.createElement('button');
    b.className = 'card mw-action reveal in';
    b.innerHTML = `<span class="mwa-ic" style="background:${a.color}">${ic(a.icon)}</span>` +
      `<span class="mwa-txt"><b>${a.name}</b><small>${a.sub}</small></span><span class="mw-chev">›</span>`;
    b.onclick = async ()=>{
      if (a.id === 'sync'){ go('home'); runSync(); return; }
      if (a.id === 'faces'){ go('faces'); if (!facesLoaded) loadFaces(); return; }
      b.classList.add('busy');
      const r = await call('action', a.id);
      b.classList.remove('busy');
      if (r && r.message) toast(r.message);
      if (a.id === 'set_time') applySnapshot(await call('snapshot'));
    };
    wrap.appendChild(b);
  });
}

function renderMyWatch(s){
  renderMwDevice(s.device);
  renderMwActions();
}

/* ---------- navigation ---------- */
function go(name){
  $$('.nav-btn').forEach(b=> b.classList.toggle('is-active', b.dataset.screen===name));
  $$('.screen').forEach(s=> s.classList.remove('is-active'));
  const screen = $('#screen-'+name);
  screen.classList.add('is-active');
  $$('.reveal', screen).forEach(el=> el.classList.remove('in'));
  revealScreen(screen);
  if (name === 'faces' && !facesLoaded) loadFaces();
}

/* ---------- watch faces — live builder ---------- */
let facesLoaded = false, faceUploading = false, facePrevTimer = null;
const faceOpts = { bg:'liquid', layout:'stack', style:'rounded', color:'#FFFFFF', color2:'#FF5A5A', darken:0, slot:'a' };
const FACE_COLORS = [['#FFFFFF','White'],['#FFD0A0','Peach'],['#FF5A5A','Red'],
  ['#5AC8FF','Blue'],['#30D158','Green'],['#BF5AF2','Purple'],['#FFD60A','Gold'],['#141414','Ink']];

const FACE_PRESETS = [
  { name:'Apple Peach', opts:{ bg:'black',  layout:'stack', style:'duo', color:'#FFCCA3', color2:'#FF6A5C' } },
  { name:'Noir',        opts:{ bg:'black',  layout:'stack', style:'rounded', color:'#FFFFFF' } },
  { name:'Platinum',    opts:{ bg:'mono',   layout:'row',   style:'thin',  color:'#F2F5FA', darken:1 } },
  { name:'Emerald',     opts:{ bg:'forest', layout:'stack', style:'duo', color:'#EAFBF0', color2:'#3AD17C', darken:1 } },
  { name:'Purple Glass',opts:{ bg:'liquid', layout:'stack', style:'glass' } },
  { name:'Sunset Duo',  opts:{ bg:'sunset', layout:'stack', style:'duo', color:'#FFD9A6', color2:'#FF5A5A', darken:1 } },
  { name:'Midnight',    opts:{ bg:'navy',   layout:'row',   style:'rounded', color:'#CFE6FF' } },
  { name:'Gold Bar',    opts:{ bg:'charcoal', layout:'stack', style:'duo', color:'#FFE08A', color2:'#FFB24C', darken:1 } },
];

function buildPresets(){
  const row = $('#presetRow'); if (!row) return;
  row.innerHTML = '';
  FACE_PRESETS.forEach(p=>{
    const b = document.createElement('button');
    b.className = 'preset-chip'; b.textContent = p.name;
    b.onclick = ()=> applyPreset(p);
    row.appendChild(b);
  });
}

function applyPreset(p){
  Object.assign(faceOpts, { color:'#FFFFFF', color2:'#FF5A5A' }, p.opts);
  syncBuilderControls();
  refreshFacePreview();
  toast(p.name);
}

function syncBuilderControls(){
  $$('#bgGrid .bg-opt').forEach(el=> el.classList.toggle('on', el.dataset.id===faceOpts.bg));
  $$('#layoutSeg .seg-btn').forEach(b=> b.classList.toggle('on', b.dataset.v===faceOpts.layout));
  $$('#styleSeg .seg-btn').forEach(b=> b.classList.toggle('on', b.dataset.v===faceOpts.style));
  $$('#darkenSeg .seg-btn').forEach(b=> b.classList.toggle('on', +b.dataset.v===(faceOpts.darken||0)));
  $$('#colorRow .color-sw').forEach(s=> s.classList.toggle('on', s.dataset.hex===faceOpts.color));
  $$('#colorRow2 .color-sw').forEach(s=> s.classList.toggle('on', s.dataset.hex===faceOpts.color2));
  updateBuilderVis();
}

/* ---------- Settings: your watch ---------- */
function renderWatchSettings(s){
  if (!$('#macField')) return;
  const mac = (s.settings && s.settings.watch_mac) || '';
  const name = (s.settings && s.settings.watch_model) || '';
  $('#macField').value = mac;
  $('#watchMacState').textContent = mac
    ? (name ? `${name} · ${mac}` : mac)
    : 'No watch selected — tap Scan';
  // Supported models list
  const ml = $('#modelsList');
  if (ml && !ml.dataset.filled){
    const models = s.supported_models || [];
    ml.innerHTML = models.map(m=>`<div class="model-row">
      <b>${m.name}</b><span class="mr-model">${m.model||''}</span>
      <p>${m.note||''}</p></div>`).join('');
    ml.dataset.filled = '1';
  }
}

async function saveWatchMac(mac){
  mac = (mac||'').trim().toUpperCase();
  await call('set_watch', mac, '');
  applySnapshot(await call('snapshot'));
  toast(mac ? 'Watch address saved' : 'Watch address cleared');
}

async function scanForWatches(){
  const btn = $('#scanBtn'), list = $('#scanList');
  btn.disabled = true; btn.textContent = 'Scanning…';
  island('Scanning for watches…','busy');
  const r = await call('scan_watches');
  btn.disabled = false; btn.textContent = 'Scan';
  island(STATE && STATE.mode==='demo' ? 'Demo mode' : 'Ready','idle');
  if (!r || !r.ok){ toast((r && r.message) || 'Scan failed'); return; }
  const devs = r.devices || [];
  if (!devs.length){ list.hidden = false; list.innerHTML =
    '<p class="sub" style="padding:8px">No devices found. Wake the watch, keep it close, and scan again.</p>';
    return; }
  const cur = ($('#macField').value||'').trim().toUpperCase();
  list.hidden = false;
  list.innerHTML = devs.map(d=>{
    const chosen = d.address.toUpperCase() === cur ? ' chosen' : '';
    const badge = d.likely ? '<span class="si-badge">likely watch</span>' : '';
    const rssi = d.rssi > -900 ? `${d.rssi} dBm` : '';
    return `<div class="scan-item${chosen}" data-mac="${d.address}" data-name="${(d.name||'').replace(/"/g,'')}">
      <div><div class="si-name">${d.name||'(unnamed)'} ${badge}</div>
      <div class="si-mac">${d.address}</div></div>
      <span class="si-rssi">${rssi}</span></div>`;
  }).join('');
  $$('#scanList .scan-item').forEach(it=> it.onclick = async ()=>{
    const mac = it.dataset.mac;
    $('#macField').value = mac;
    await call('set_watch', mac, it.dataset.name || '');
    $$('#scanList .scan-item').forEach(x=> x.classList.remove('chosen'));
    it.classList.add('chosen');
    applySnapshot(await call('snapshot'));
    toast('Watch selected ✓');
  });
}

function markOn(sel, el){ $$(sel).forEach(x=> x.classList.toggle('on', x===el)); }
function wireSeg(sel, cb){
  $$(sel+' .seg-btn').forEach(b=> b.onclick = ()=>{
    $$(sel+' .seg-btn').forEach(x=> x.classList.toggle('on', x===b));
    cb(b.dataset.v);
  });
}
function updateBuilderVis(){
  const noClock = faceOpts.layout === 'none';
  const sheet = faceOpts.style === 'glass' || faceOpts.style === 'apple';  // image digits, no color
  const duo = faceOpts.style === 'duo';
  const sg = $('#styleSeg'); if (sg) sg.closest('.bld-group').style.opacity = noClock ? .4 : 1;
  const cg = $('#colorGroup'); if (cg) cg.style.opacity = (noClock || sheet) ? .4 : 1;
  const cl = $('#colorLabel'); if (cl) cl.textContent = duo ? 'Hours colour' : 'Colour';
  const cg2 = $('#colorGroup2'); if (cg2) cg2.hidden = !(duo && !noClock);
}

function buildColorRow(sel, key){
  const cr = $(sel); if (!cr) return;
  cr.innerHTML = '';
  FACE_COLORS.forEach(([hex,name])=>{
    const s = document.createElement('button');
    s.className = 'color-sw' + (hex===faceOpts[key] ? ' on' : '');
    s.style.background = hex; s.title = name; s.dataset.hex = hex;
    s.onclick = ()=>{ faceOpts[key] = hex; markOn(sel+' .color-sw', s); refreshFacePreview(); };
    cr.appendChild(s);
  });
}

async function loadFaces(){
  const grid = $('#bgGrid'); if (!grid) return;
  buildPresets();
  const bgs = await call('faces_backgrounds');
  grid.innerHTML = '';
  (bgs||[]).forEach(b=>{
    const el = document.createElement('button');
    el.className = 'bg-opt' + (b.id===faceOpts.bg ? ' on' : '');
    el.dataset.id = b.id;
    el.innerHTML = `<img src="${b.thumb}" alt=""><span>${b.label}</span>`;
    el.onclick = ()=>{ faceOpts.bg = b.id; markOn('#bgGrid .bg-opt', el); refreshFacePreview(); };
    grid.appendChild(el);
  });
  buildColorRow('#colorRow', 'color');
  buildColorRow('#colorRow2', 'color2');
  wireSeg('#layoutSeg', v=>{ faceOpts.layout = v; updateBuilderVis(); refreshFacePreview(); });
  wireSeg('#styleSeg',  v=>{ faceOpts.style = v; updateBuilderVis(); refreshFacePreview(); });
  wireSeg('#darkenSeg', v=>{ faceOpts.darken = +v; refreshFacePreview(); });
  wireSeg('#slotSeg',   v=>{ faceOpts.slot = v; });
  facesLoaded = true;
  updateBuilderVis();
  refreshFacePreview();
}

function refreshFacePreview(){
  clearTimeout(facePrevTimer);
  facePrevTimer = setTimeout(async ()=>{
    const r = await call('face_custom_preview', faceOpts);
    if (r && r.ok && r.preview){ const img = $('#facePreviewImg'); if (img) img.src = r.preview; }
  }, 110);
}

async function pickFacePhoto(){
  const r = await call('face_pick_photo');
  if (r && r.ok){ faceOpts.bg = 'photo'; facesLoaded = false; await loadFaces(); toast('Photo added'); }
  else if (r && r.message){ toast(r.message); }
}

async function sendFace(){
  if (faceUploading) return;
  faceUploading = true;
  const btn = $('#faceSendBtn'), lab = $('#faceSendLabel');
  btn.classList.add('busy'); lab.textContent = 'Sending…'; island('Sending face…','busy');
  await call('start_custom_upload', faceOpts);
  const poll = setInterval(async ()=>{
    const st = await call('face_status');
    $('#faceFill').style.width = (st.pct||0)+'%';
    island(st.label || 'Sending…', st.done ? 'ok' : 'busy');
    lab.textContent = st.done ? 'Sent ✓' : `Sending ${st.pct||0}%`;
    if (st.done || st.error){
      clearInterval(poll);
      if (st.error){ island('Face failed','idle'); toast(st.error); }
      else { toast(st.label || 'Face sent to your watch'); }
      setTimeout(()=>{
        btn.classList.remove('busy'); lab.textContent = 'Send to Watch';
        $('#faceFill').style.width = '0%';
        island(STATE && STATE.device && STATE.device.status==='demo' ? 'Demo mode' : 'Connected','idle');
        faceUploading = false;
      }, 1600);
    }
  }, 400);
}

/* ---------- sync flow ---------- */
let syncing = false;
async function runSync(){
  if (syncing) return;
  syncing = true;
  const btn = $('#syncBtn');
  btn.classList.add('busy','pulse');
  $('#syncBtnLabel').textContent = 'Syncing…';
  island('Starting…','busy');
  await call('start_sync');
  const poll = setInterval(async ()=>{
    const st = await call('sync_status');
    $('#syncFill').style.width = (st.pct||0)+'%';
    island(st.label || 'Syncing…', st.done ? 'ok' : 'busy');
    $('#syncBtnLabel').textContent = st.done ? 'Done ✓' : `Syncing ${st.pct||0}%`;
    if (st.done || st.error){
      clearInterval(poll);
      if (st.error){ island('Sync failed','idle'); toast(st.error); }
      applySnapshot(await call('snapshot'));
      setTimeout(()=>{
        btn.classList.remove('busy','pulse');
        $('#syncBtnLabel').textContent = 'Sync now';
        $('#syncFill').style.width = '0%';
        island(STATE.device && STATE.device.status==='demo' ? 'Demo mode' : 'Connected','idle');
        syncing = false;
      }, 1400);
    }
  }, 350);
}

/* ---------- settings actions ---------- */
async function saveGoal(v){
  v = Math.max(1000, Math.min(50000, parseInt(v)||10000));
  $('#goalField').value = v;
  await call('save_settings', { step_goal: v });
  applySnapshot(await call('snapshot'));
}
async function saveName(v){
  v = (v||'').trim().slice(0,28) || 'Zero Flex';
  await call('save_settings', { device_name: v });
  applySnapshot(await call('snapshot'));
}
async function setDemo(on){
  await call('save_settings', { demo_mode: on });
  applySnapshot(await call('set_demo', on));
  island(on ? 'Demo mode' : 'Live mode', 'idle');
}
async function setTheme(t){ await call('save_settings', { theme:t }); applySnapshot(await call('snapshot')); }
async function setWrist(w){ await call('save_settings', { wrist:w }); applySnapshot(await call('snapshot')); }
async function setFace(f){
  await call('save_settings', { watch_face:f }); applySnapshot(await call('snapshot'));
}
async function saveMonthly(v){
  v = Math.max(30000, Math.min(1500000, parseInt(v)||300000));
  $('#monField').value = v;
  await call('save_settings', { monthly_goal:v }); applySnapshot(await call('snapshot'));
}
async function pickPhoto(){
  if (hasPy()){
    const r = await call('pick_watch_photo');
    if (r && r.ok) applySnapshot(await call('snapshot'));
    else if (r && r.message) toast(r.message);
    return;
  }
  $('#facePhotoInput').click();   // browser preview path
}

/* ---------- wire up ---------- */
function bind(){
  $$('.nav-btn').forEach(b=> b.onclick = ()=> go(b.dataset.screen));
  $('#syncBtn').onclick = runSync;
  $('#devConnect').onclick = ()=>{ go('home'); runSync(); };
  $('#faceSendBtn').onclick = sendFace;
  $('#facePhotoPick').onclick = pickFacePhoto;
  $('#goalField').onchange = e => saveGoal(e.target.value);
  $('#goalMinus').onclick = ()=> saveGoal((+$('#goalField').value) - 500);
  $('#goalPlus').onclick  = ()=> saveGoal((+$('#goalField').value) + 500);
  $('#nameField').onchange = e => saveName(e.target.value);
  $('#scanBtn').onclick = scanForWatches;
  $('#macSaveBtn').onclick = ()=> saveWatchMac($('#macField').value);
  $('#macField').onchange = e => saveWatchMac(e.target.value);
  $('#exportBtn').onclick = async ()=>{ const r = await call('export_csv');
    toast(r.ok ? 'Opened your data folder' : 'Could not open folder'); };
  $('#demoSwitch').onchange  = e => setDemo(e.target.checked);
  $('#demoSwitch2').onchange = e => setDemo(e.target.checked);

  $$('#themeSwatches .swatch').forEach(b=> b.onclick = ()=> setTheme(b.dataset.theme));
  $('#monField').onchange = e => saveMonthly(e.target.value);
  $('#monMinus').onclick = ()=> saveMonthly((+$('#monField').value) - 10000);
  $('#monPlus').onclick  = ()=> saveMonthly((+$('#monField').value) + 10000);

  $('#motionState').textContent = RM ? 'On (reduced)' : 'Off';
  island('Ready','idle');
  tickClock(); setInterval(tickClock, 1000);
}

async function boot(){
  bind();
  applySnapshot(await call('snapshot'));
  revealScreen($('#screen-home'));
  island(STATE.mode==='demo' ? 'Demo mode' : 'Ready','idle');
}

if (hasPy()) boot();
else {
  window.addEventListener('pywebviewready', boot, { once:true });
  setTimeout(()=>{ if (!STATE) boot(); }, 350);
}
