'use strict';
(() => {
  const el = id => document.getElementById(id);
  const modes = document.querySelectorAll('[data-mode]');
  for (const button of modes) button.onclick = () => {
    for (const other of modes) {
      const chosen = button === other;
      other.setAttribute('aria-pressed', String(chosen));
      el(other.dataset.mode).hidden = !chosen;
    }
  };
  let fetching = false, leaving = false, controlling = false;
  const update = async (response, controlled = false) => {
    if (!response.ok) throw Error();
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    if (leaving || (controlling && !controlled)) return;
    if (doc.body.dataset.member !== document.body.dataset.member) return location.replace('/');
    if (Number(doc.body.dataset.version) < Number(document.body.dataset.version)) return;
    document.getElementById('village').dispatchEvent(new CustomEvent('ledger', {detail:doc.getElementById('scene-feed')}));
    // Keep the editable sections mounted even when pausing or changing the clock.
    for (const id of ['clock','work','pool','stream','receipts']) {
      const before = el(id), after = doc.getElementById(id);
      if (id === 'clock') {
        const btn = after.querySelector('[data-toggle]');
        btn.setAttribute('aria-expanded', String(!el('config').hidden));
        btn.onclick = () => {
          el('config').hidden = !el('config').hidden;
          btn.setAttribute('aria-expanded', String(!el('config').hidden));
        };
      }
      for (const time of after.querySelectorAll('time')) time.textContent = new Date(time.dateTime).toLocaleTimeString();
      const scroll = before.querySelector('.live-cases')?.scrollTop;
      const active = document.activeElement;
      const focus = before.contains(active) ? Array.from(after.querySelectorAll('a,button')).find(
        node => node.tagName === active.tagName && (node.href ? node.href === active.href : node.value === active.value)
      ) : null;
      before.replaceWith(after);
      if (scroll) after.querySelector('.live-cases').scrollTop = scroll;
      focus?.focus({preventScroll:true});
    }
    if (controlled || el('config').hidden) el('config').replaceWith(doc.getElementById('config'));
    if (controlled) el('clock').querySelector('[data-toggle]').setAttribute('aria-expanded','false');
    const period = doc.querySelector('#contribute [name=period]').value;
    for (const id of ['contribute','ask']) {
      const form = el(id), field = form.elements.namedItem('period');
      if (field.value !== period) {
        field.value = period;
        if (form.dataset.edited) form.dataset.changed = period;
      }
    }
    document.body.dataset.version = doc.body.dataset.version;
  };
  document.addEventListener('submit', async event => {
    const form = event.target;
    if (form.elements.namedItem('action')?.value !== 'run') {
      leaving = !event.defaultPrevented;
      return;
    }
    event.preventDefault();
    if (controlling) return;
    controlling = true;
    const body = new URLSearchParams(new FormData(form, event.submitter));
    try {
      await update(await fetch('/action', {method:'POST',body}), true);
      el('network').hidden = true;
    } catch {
      el('network').hidden = false;
    } finally {
      controlling = false;
    }
  });
  const poll = async () => {
    if (fetching || document.hidden || leaving || controlling) return;
    fetching = true;
    try {
      const result = await fetch('/status',{cache:'no-store'});
      if (!result.ok) throw Error();
      const state = await result.json();
      if (state.member !== document.body.dataset.member) return location.replace('/');
      if (String(state.version) !== document.body.dataset.version) {
        await update(await fetch('/live',{headers:{'X-Live-Refresh':'1'},cache:'no-store'}));
      }
      el('network').hidden = true;
    } catch {
      el('network').hidden = false;
    } finally {
      fetching = false;
    }
  };
  for (const id of ['contribute','ask']) {
    const form = el(id);
    form.addEventListener('input', () => {form.dataset.edited = '1';});
    form.addEventListener('submit', event => {
      if (form.dataset.changed && !confirm(document.documentElement.lang === 'en'
        ? 'A new simulated month has started. Submit for this month?'
        : '已进入新的模拟月份。确认提交到新月份吗？')) event.preventDefault();
    });
  }
  setInterval(poll,1400);
  window.addEventListener('pageshow', () => {leaving = false; poll();});
  document.addEventListener('visibilitychange',poll);
})();

// The village is a view of the transaction journal. Replaying never submits an action.
(() => {
  const get = id => document.getElementById(id);
  const village = get('village');
  if (!village) return;
  const english = document.documentElement.lang === 'en';
  const label = (zh, en) => english ? en : zh;
  const track = get('track'), signal = get('signal'), map = village.querySelector('.village-map');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const people = ['giver','courier','resident','neighbor'].map(get);
  const neighborhoods = {
    food: {door:[681,195],delivery:'M519 278 Q575 289 618 238',filing:'M681 195 Q615 285 519 278 Q504 306 453 348 Q358 389 284 466'},
    care: {door:[751,453],delivery:'M519 278 Q482 337 453 348 Q583 406 620 411 Q667 411 683 423',filing:'M751 453 Q686 412 620 411 Q543 394 453 348 Q358 389 284 466'},
    warm: {door:[537,559],delivery:'M519 278 Q487 329 453 348 Q358 389 284 466 Q335 554 464 558',filing:'M537 559 Q357 580 284 466'}
  };
  const route = get('route');
  let area = neighborhoods.food;
  const set = (node, x, y) => node.setAttribute('transform','translate('+x+' '+y+')');
  let animation, timer, events = [], queue = [], pinned = false, shown, running;
  function perform(event) {
    cancelAnimationFrame(animation);
    const k = event.kind;
    const trip = ['allocate','due','release'].includes(k);
    const applying = k === 'submitted';
    const carrier = k === 'deposit' ? 0 : applying ? 2 : trip ? 1 : -1;
    area = neighborhoods[event.item] || area;
    const [hx,hy] = area.door;
    const home = [[201,241],[519,278],[hx,hy],[hx+53,hy+8]];
    const path = carrier === 0 ? 'M201 241 Q287 190 394 263' : applying ? area.filing : area.delivery;
    route.setAttribute('d',carrier < 0 ? '' : path);
    const distance = carrier < 0 ? 0 : route.getTotalLength();
    const target = get('destination');
    target.style.display = carrier < 0 ? 'none' : '';
    if (carrier>=0) {
      const end = route.getPointAtLength(k==='release'?0:distance);
      set(target,end.x,end.y);
    }
    const walking = carrier >= 0 && !reduced.matches;
    const length = Math.min(distance * 6 + 500, 2750, 4600 / (1 + queue.length));
    const start = performance.now();
    people.forEach((p,i) => {
      set(p,...home[i]);
      p.classList.toggle('walking',walking && i===carrier);
      p.classList.toggle('box',i===carrier && !applying);
      p.classList.toggle('paper',i===carrier && applying);
    });
    if (applying) set(get('courier'),407,252);
    const reviewing = ['decision','finding','blocked'].includes(k);
    const badge = reviewing ? (event.result==='fund'?'✓':event.result==='bridge'?'1':'?')
      : k==='receive'?'♥':k==='reserve'?'◷':k==='deposit'?'+':applying?'…':trip?'↗':'–';
    signal.querySelector('text').textContent = k==='release'?'↩':badge;
    set(signal,reviewing?193:k==='reserve'?443:hx,reviewing?373:k==='reserve'?169:hy-105);
    get('clerk').classList.toggle('checking',reviewing);
    function frame(now) {
      const t = walking ? Math.min(1,Math.max(0,(now-start)/length)) : 1;
      if (carrier>=0) {
        const p = k==='release'?1-t:t;
        const {x,y} = route.getPointAtLength(distance*p);
        if (trip) {
          const before = route.getPointAtLength(Math.max(0,distance*p-8));
          const after = route.getPointAtLength(Math.min(distance,distance*p+8));
          const flip = (before.x>after.x) !== (k==='release');
          get('courier').firstElementChild.setAttribute('transform',flip?'scale(-.76 .76)':'scale(.76)');
        }
        set(people[carrier],x,y);
        set(signal,x,y-105);
      }
      if(t<1) animation=requestAnimationFrame(frame);
      else if(carrier>=0) people[carrier].classList.remove('walking');
    }
    frame(start);
  }
  const filtered = () => events.filter(e=>!track.value || e.case===track.value);
  function show(event) {
    if (!event) return;
    shown = event;
    const rows = filtered(), index = rows.indexOf(event);
    const link = get('story-link');
    link.textContent = (pinned?label('回看','Review'):label('流水','Event'))+' #'+event.seq+' · '+event.label+' ↗';
    link.href = event.href;
    get('story-explain').textContent = event.period + ' · ' + event.note;
    get('earlier').disabled = index<=0;
    get('later').disabled = index>=rows.length-1;
    get('follow').disabled = !pinned && !track.value;
    get('follow').textContent = pinned || track.value ? label('回到实时','Go live') : running ? label('实时','Live') : label('已暂停','Paused');
    for (const id of ['resident','neighbor']) {
      get(id).classList.toggle('selectable',Boolean(event.case));
    }
    perform(event);
  }
  function play() {
    clearTimeout(timer);
    if (pinned || !queue.length) return;
    show(queue.shift());
    if (queue.length) timer = setTimeout(play,Math.min(2300,5800/(1+queue.length)));
  }
  function jump(event,hold=true) {
    clearTimeout(timer);
    queue = [];
    pinned = hold;
    show(event);
  }
  function sync(feed) {
    running = feed.dataset.running==='1';
    village.classList.toggle('still',!running);
    get('public-count').textContent = feed.dataset.stock;
    Array.from(get('shelf').children).forEach((unit,i)=>{unit.style.display=i<Number(feed.dataset.stock)?'':'none';});
    const old = events.at(-1)?.seq;
    const additions = Array.from(feed.children).reverse().filter(e=>Number(e.dataset.seq)>Number(old||0))
      .map(e=>({...e.dataset,note:e.textContent.trim()}));
    if (additions.length) {
      events = [...events,...additions].slice(-120);
      if ((pinned || track.value) && shown && !events.includes(shown)) events.unshift(shown);
      const families = new Map();
      for (const e of events.slice().reverse()) if(e.case) families.set(e.case,e.family);
      const selection = track.value;
      track.replaceChildren(new Option(label('最近动态','Recent activity'),''));
      for (const [key,name] of families) track.add(new Option(name+' · '+key.slice(-4),key));
      track.value = families.has(selection)?selection:'';
      if (pinned) {
        get('later').disabled = filtered().at(-1)===shown;
        get('earlier').disabled = filtered()[0]===shown;
      } else {
        // Keep up with busy months. Every omitted movement remains in the full ledger.
        const relevant = additions.filter(e=>!track.value || e.case===track.value);
        if (relevant.length) {
          queue = relevant.slice(!old || !running || reduced.matches ? -1 : -3);
          if (!old && feed.dataset.gift && !reduced.matches) {
            const posted = relevant.find(e=>e.deposit===feed.dataset.gift && e.kind==='deposit');
            if (posted && posted!==queue[0]) queue.unshift(posted);
          }
          play();
        }
      }
    }
    if (!pinned && !track.value) get('follow').textContent = running ? label('实时','Live') : label('已暂停','Paused');
  }
  function selectFamily() {jump(filtered().at(-1),false);}
  track.onchange = selectFamily;
  get('giver').onclick = () => map.querySelector('[data-place=contribute]').click();
  get('clerk').onclick = () => location.assign('/manage/practice');
  get('courier').onclick = () => location.assign('/manage/practice?view=rounds');
  for (const id of ['resident','neighbor']) get(id).onclick = () => {
    if (shown?.case) {track.value = shown.case; selectFamily();}
  };
  get('earlier').onclick = () => {const rows=filtered(); jump(rows[rows.indexOf(shown)-1]);};
  get('later').onclick = () => {const rows=filtered(); jump(rows[rows.indexOf(shown)+1]);};
  get('follow').onclick = () => {track.value=''; selectFamily();};
  get('again').onclick = () => jump(shown);
  for (const button of map.querySelectorAll('[data-place]')) button.onclick = () => {
    const tab=document.querySelector('[data-mode="'+button.dataset.place+'"]');
    tab.click();
    tab.focus({preventScroll:true});
    tab.closest('section').scrollIntoView({block:'start',behavior:reduced.matches?'instant':'smooth'});
  };
  village.addEventListener('ledger',e=>sync(e.detail));
  sync(get('scene-feed'));
})();
