'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const local = document.body.dataset.backend;
const subjects = {
  math: ['Math', 'M4 5h16M9 5 6 20m10-15v12q0 4 4 1'],
  physics: ['Physics', 'M12 11v2m-8-9C-3 11 18 27 20 20S9 0 4 4Zm16 0C13-2-2 18 4 20S26 8 20 4Z'],
  chemistry: ['Chemistry', 'M8 3h8m-6 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8'],
  informatics: ['Computer science', 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16']
};
let data, current, options, compare, request;
const fields = ['task', 'student', 'correct'];
const content = () => ({
  subject: current.subject, language: current.language, task: $('task').value.trim(),
  student_answer: $('student').value.trim(), correct_answer: $('correct').value.trim()
});

function card(answer, name, timing, version = '') {
  return `<article class="panel result ${version}" lang="${current.language}">
    <div class="toolbar" lang="en"><h2><img src="./mark.svg" alt="">${esc(name)}</h2>
    <span class="timing">${esc(timing)}</span></div>
    <div class="diagnosis"><h3 lang="en">Diagnosis</h3><p>${esc(answer.diagnosis)}</p></div>
    <div><h3 lang="en">Step-by-step hints</h3><ol>${answer.hint_steps.map(h => '<li>'+esc(h)+'</li>').join('')}</ol></div>
    <div class="check"><h3 lang="en">Check your understanding</h3><p>${esc(answer.check_question)}</p></div>
  </article>`;
}

function matchesScope(r) {
  if (!compare) return true;
  const scope = $('scope').value;
  if (scope === 'all') return true;
  if (scope === 'check') return r.dataset === 'check';
  return r.dataset !== 'check' && (scope === 'eval' || r.language === scope);
}

function select(row) {
  if (request) request.abort();
  $('submit').disabled = false;
  current = row;
  options = data.rows.filter(r => r.subject === row.subject && r.language === row.language && matchesScope(r));
  $('examples').replaceChildren(...options.map(r => new Option(
    r.id + ' · ' + r.task.slice(0, 34) + (r.task.length > 34 ? '…' : ''), r.id)));
  $('examples').value = row.id;
  for (const button of document.querySelectorAll('.tabs button')) {
    const active = button.dataset.lang === row.language || button.dataset.subject === row.subject;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  }
  $('task').value = row.task;
  $('student').value = row.student_answer;
  $('correct').value = row.correct_answer;
  const live = local && !compare;
  fields.forEach(id => { $(id).readOnly = !live; $(id).lang = row.language; });
  $('task').style.height = 'auto';
  $('task').style.height = ($('task').scrollHeight + 3) + 'px';
  $('mode').textContent = live ? (local === 'rule' ? 'Template mode' : 'Local inference') :
    (row.dataset === 'check' ? 'Familiar topic' : 'Outside pool');
  $('submit').innerHTML = (live ? 'Generate feedback' : 'Compare with v4') + ' <span>→</span>';
  $('foot').innerHTML = live ? 'Edit the example or enter your own problem. Check generated hints for errors.' :
    'Recorded model outputs · '+options.length+' examples in this selection. '+(local ? '' : '<a href="https://github.com/bigmac0056/ai-hackathon-macwin#run-locally">Run your own</a>');
  $('answers').innerHTML = (compare ? ['v4','v5'] : ['v5']).map(k =>
    card(row[k], 'Tutor '+k, 'Recorded · '+row[k].seconds.toFixed(2)+' s', k)).join('');
  history.replaceState(null,'','#'+(compare?'benchmarks':'tutor')+'/'+row.id);
}

function graphs() {
  const {v4, v5} = data.summary[$('scope').value];
  const scores = [['Mean latency','s',v4.avg,v5.avg],['95th percentile','s',v4.p95,v5.p95],
    ['Decode rate','tok/s',v4.tps,v5.tps],['Model size','MiB',501450336/2**20,436582176/2**20]];
  $('graphs').innerHTML = scores.map(([label,unit,a,b]) => {
    const bar = (k,v) => `<p>${k}<b style="width:${68*v/Math.max(a,b)}%"></b>${+v.toFixed(2)}</p>`;
    return `<div class="graph"><h3>${label} · ${unit}</h3><strong>${+b.toFixed(2)}</strong>
    <small>${b>a?'+':''}${(100*(b/a-1)).toFixed(1)}%</small>${bar('v4',a)}${bar('v5',b)}</div>`;
  }).join('');
  const metrics = {n:'Problems',raw:'First call in format',valid:'Final output in format',
    retry:'Problems retried',fallback:'Full fallback matches',leak:'Leaks flagged',lang:'Language heuristic passed',tokens:'Tokens per problem'};
  $('metrics').innerHTML = '<table><tr><th>Measure</th><th>v4</th><th>v5</th></tr>'+
    Object.entries(metrics).map(([k,label])=>`<tr><td>${label}</td><td>${v4[k]}</td><td>${v5[k]}</td></tr>`).join('')+'</table>';
}

function route() {
  const [view,id] = location.hash.slice(1).split('/');
  compare = view === 'benchmarks';
  document.body.classList.toggle('compare', compare);
  $('home').classList.toggle('active', !compare);
  $('bench').classList.toggle('active', compare);
  $('scores').hidden = !compare;
  $('title').textContent = compare ? 'Model benchmarks' : 'Tutor playground';
  $('sub').textContent = compare ? 'Compare two releases on the same 160 problems, one answer at a time.' :
    'Explore how a small language model explains mistakes in Russian and Kazakh.';
  $('scope').value = 'all';
  if (compare) graphs();
  select(data.rows.find(r => r.id === id) || current || data.rows.find(r => r.id === 'v13'));
}

function choose(subject, lang) {
  if (compare && ['ru','kk'].includes($('scope').value)) {
    $('scope').value = lang;
    graphs();
  }
  select(data.rows.find(r=>matchesScope(r) && r.subject===subject && r.language===lang));
}

async function submit(event) {
  event.preventDefault();
  if (!local) { location.hash = 'benchmarks/'+current.id; return; }
  const body = content();
  if (Object.values(body).some(v=>!v)) { $('foot').textContent = 'Fill in the question and both answers.'; return; }
  const controller = request = new AbortController();
  $('submit').disabled = true;
  $('answers').innerHTML = '<div class="panel" role="status">Preparing feedback…</div>';
  const start = performance.now();
  try {
    const res = await fetch('/tutor', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body),signal:controller.signal});
    if (!res.ok) throw Error();
    const answer = await res.json();
    const mode = res.headers.get('X-Tutor-Source') || local;
    $('answers').innerHTML = card(answer, mode === 'template' ? 'Template feedback' : 'Tutor feedback',
      mode+' · '+((performance.now()-start)/1000).toFixed(2)+' s');
  } catch (error) {
    if (!controller.signal.aborted) $('answers').innerHTML = '<div class="panel">Could not reach the tutor. Check the local server and try again.</div>';
  } finally {
    if (controller === request) $('submit').disabled = false;
  }
}

async function init() {
  const response = await fetch('./examples.json');
  data = await response.json();
  for (const [id,[text,path]] of Object.entries(subjects)) {
    const button = document.createElement('button');
    button.dataset.subject = id;
    button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>${text}`;
    button.onclick = () => choose(id,current.language);
    $('subjects').append(button);
  }
  for (const b of $('langs').children) b.onclick = () => choose(current.subject,b.dataset.lang);
  $('examples').onchange = () => select(options[$('examples').selectedIndex]);
  const move = step => select(options[($('examples').selectedIndex+step+options.length)%options.length]);
  $('prev').onclick = () => move(-1);
  $('next').onclick = () => move(1);
  $('scope').onchange = () => {
    graphs();
    const lang = ['ru','kk'].includes($('scope').value) ? $('scope').value : current.language;
    if (!matchesScope(current)) choose(current.subject,lang);
  };
  $('problem').onsubmit = submit;
  for (const id of fields) $(id).oninput = () => {
    if (request) request.abort();
    $('submit').disabled = false;
    $('answers').innerHTML = '<div class="panel">Generate feedback to see a diagnosis, hints and a follow-up question for your edits.</div>';
  };
  $('load').hidden = true;
  $('workspace').hidden = false;
  window.onhashchange = route;
  route();
}
init().catch(error => {
  console.error(error);
  $('load').hidden = false;
  $('load').textContent = 'Could not load examples. Reload the page or check the server.';
});
