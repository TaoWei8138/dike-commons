'use strict';
const en = document.documentElement.lang === 'en';
const t = (zh, english) => en ? english : zh;
const all = selector => document.querySelectorAll(selector);
const get = id => document.getElementById(id);
for (const tab of all('[data-tab]')) {
  tab.onclick = () => {
    for (const other of all('[data-tab]')) {
      const active = tab === other;
      get(other.dataset.tab).hidden = !active;
      other.setAttribute('aria-pressed', String(active));
    }
    get(tab.dataset.tab).elements.login.focus();
  };
}
for (const element of all('time[datetime]')) {
  const date = new Date(element.dateTime);
  element.textContent = date.toLocaleString(en ? 'en' : 'zh-CN', {dateStyle:'medium',timeStyle:'short'});
}
for (const node of all('[data-back]')) node.onclick = () => history.back();
for (const form of all('[data-confirm]')) {
  form.onsubmit = event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  };
}
for (const button of all('[data-copy]')) {
  button.onclick = async () => {
    const node = get(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(node.textContent);
      button.textContent = t('已复制','Copied');
    } catch {
      window.getSelection().selectAllChildren(node);
      button.textContent = t('已选中，请复制','Selected. Copy now');
    }
  };
}
const sample = get('sample');
if (sample) {
  const examples = [
    ['food', 1, 2, true, t('临时工作停了，米只够两天。预计两个月后能复工，每月需要一份食品包。','Work stopped and I have two days of rice left. I expect to return in two months and need one food parcel each month.')],
    ['care', 2, 1, false, t('家中进水，两个人临时搬去亲友家，日用品需要补充。','Two of us moved in with relatives after a flood. We need to replace basic supplies.')],
    ['warm', 2, 1, true, t('寒潮刚到，借住处缺少两套保暖用品。下周就能搬回原来的住所。','A cold snap arrived and our temporary home lacks warm clothing for two. We can move back next week.')],
    ['food', 2, 3, false, t('照护家人后工时减少，三个人中已有一人获得供餐，另两人还需要三个月食品。','My hours fell while caring for family. One of us already receives meals. The other two need food for three months.')]
  ];
  const form = get('application');
  let next = 0;
  let previous = '';
  sample.onclick = () => {
    const f = form.elements;
    if ((f.statement.value && f.statement.value !== previous || f.evidence.value) &&
        !window.confirm(t('用虚构案例替换当前填写的内容？','Replace the current details with an example?'))) return;
    const [item, units, months, urgent, text] = examples[next++ % examples.length];
    f.namedItem('item').value = item;
    f.units.value = String(units);
    f.months.value = String(months);
    f.statement.value = previous = text;
    f.evidence.value = '';
    f.urgent.checked = urgent;
    for (const box of form.querySelectorAll('input[type=checkbox]:not([name=urgent])')) box.checked = false;
    sample.textContent = t('换一个案例','Another example');
    get('sample-note').textContent = t('已填入，请核对后自行提交。','Example added. Check the details before sending.');
    form.dispatchEvent(new Event('input',{bubbles:true}));
  };
}
const gift = get('gift-form');
if (gift) {
  const update = () => {
    const f = gift.elements;
    const target = f.namedItem('target');
    const item = f.namedItem('item');
    const units = f.namedItem('units');
    const term = Number(f.namedItem('months').value);
    for (const opt of item.options) opt.disabled = !!target.value && opt.value !== target.selectedOptions[0].dataset.item;
    if (target.value) {
      item.value = target.selectedOptions[0].dataset.item;
      units.value = '1';
    }
    units.readOnly = !!target.value;
    const amount = units.valueAsNumber || 0;
    const name = item.selectedOptions[0].text;
    get('gift-summary').textContent = t(
      name + ' · 本期 ' + amount + ' 单位，' + term + ' 期最多 ' + (term*amount) + ' 单位。',
      name + ' · ' + amount + ' now, up to ' + (term*amount) + ' over ' + term + ' period(s).'
    );
  };
  gift.oninput = update;
  update();
}
let edited = false;
document.addEventListener('input', () => {edited=true});
for (const button of all('[data-toggle]')) {
  button.onclick = () => {
    const panel = get(button.dataset.toggle);
    panel.hidden = !panel.hidden;
    button.setAttribute('aria-expanded', String(!panel.hidden));
    if (!panel.hidden && panel.getBoundingClientRect().bottom > innerHeight)
      panel.scrollIntoView({block:'nearest'});
  };
}
for (const input of all('[data-search]')) {
  let flag = 'all';
  const picks = all('[data-pick]');
  const filter = () => {
    const pattern = input.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const row of all(input.dataset.search)) {
      const match = row.dataset.audit.toLocaleLowerCase().includes(pattern);
      row.hidden = !match || (flag !== 'all' && !row.dataset.flags.split(' ').includes(flag));
      if (!row.hidden) visible++;
    }
    get('no-results').hidden = visible !== 0;
  };
  input.oninput = filter;
  for (const pick of picks) {
    pick.onclick = () => {
      for (const other of picks) other.setAttribute('aria-pressed',String(other===pick));
      flag=pick.dataset.pick;
      filter();
    };
  }
  if (input.value) filter();
}
const currentPick=document.querySelector('.pick[aria-current]');
if (currentPick) {
  const list=currentPick.parentElement;
  const item=currentPick.getBoundingClientRect(), box=list.getBoundingClientRect();
  if (item.right>box.right) list.scrollLeft+=item.left-box.left-10;
  if (item.bottom>box.bottom) list.scrollTop+=item.top-box.top-10;
}
if (document.body.dataset.version && !get('live-room')) {
  async function poll() {
    if (document.hidden) return;
    try {
      const state = await fetch('/status',{cache:'no-store'}).then(r=>r.json());
      if (state.member !== document.body.dataset.member) {
        location.replace('/');
        return;
      }
      if (String(state.version) === document.body.dataset.version) return;
      if (edited || location.pathname === '/action' || get('handover-value') || document.querySelector('.desk, [name=code]') ||
          document.activeElement.matches('input,textarea,select')) {
        get('changed').hidden=false;
      } else {
        location.reload();
      }
    } catch {
      // A stopped local server is not a signal to resubmit a form.
    }
  }
  setInterval(poll,4500);
  document.addEventListener('visibilitychange',poll);
  window.addEventListener('pageshow',e=>{if(e.persisted)poll()});
}
