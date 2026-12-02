'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safe = value => /^https?:\/\//i.test(value || '') ? esc(value) : '#';
let topicId = localStorage.getItem('live-topic') || '';
let topics = [], cards = [], tasks = [], currentStory = null, kind = '', section = 'feed', offset = 0, hasMore = false;
let feedSignature = '', taskSignature = '', storySignature = '', polling = false;
const date = value => value ? new Date(value).toLocaleString('en-IN',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}) : 'Time unavailable';
async function api(path, body, method='POST') {
  const response = await fetch('/api'+path, body === undefined ? {} : {method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if (!response.ok) {
    const text = await response.text();
    let message = text;
    try { const error = JSON.parse(text); message = typeof error.detail === 'string' ? error.detail : 'Please check the entered fields.'; } catch {}
    throw new Error(message.slice(0,500));
  }
  return response.json();
}
function status(message) { $('status').textContent = message; }
async function perform(button, callback) {
  button.disabled = true;
  try { await callback(); } catch (error) { status(error.message); }
  finally { button.disabled = false; await refresh(); }
}
async function loadTopics() {
  topics = await api('/topics');
  if (topicId && !topics.some(t=>t.id===topicId)) topicId='';
  $('topic-tabs').innerHTML = '<button data-topic="" class="'+(!topicId?'selected':'')+'">All interests</button>'+topics.map(t=>`<button data-topic="${esc(t.id)}" class="${topicId===t.id?'selected':''}">${esc(t.name)}${t.demo?' · replay':''}</button>`).join('')+'<button id="another-topic">+ Add interest</button>';
  $('topic-tabs').querySelectorAll('[data-topic]').forEach(button=>button.onclick=()=>chooseTopic(button.dataset.topic));
  $('another-topic').onclick=()=>$('topic-dialog').showModal();
}
async function chooseTopic(id) {
  topicId=id; offset=0;cards=[];feedSignature='';taskSignature='';
  localStorage.setItem('live-topic',id);
  await loadTopics();await refresh();
}
function cardMarkup(card) {
  return `<article class="news-card ${card.kind==='paper'?'paper-card':''}" data-id="${esc(card.id)}">
    ${card.stale?'<div class="stale-banner">Source changed. This short needs an update.</div>':''}
    <div class="card-heading"><div class="card-type"><span class="${card.kind==='paper'?'paper-tag':''}">${esc(card.kind==='paper'?'Research paper':card.kind==='context'?'Original document':'News & developments')}</span>${card.demo?'<span class="badge">Fictional replay</span>':''}${!card.ready?'<span class="badge">Research pending</span>':''}</div><h3><button data-open="${esc(card.id)}">${esc(card.title)}</button></h3></div>
    <div class="card-body"><p class="card-summary">${esc(card.summary)}</p><p class="access-label">${esc(card.access)} · ${card.source_count} source${card.source_count===1?'':'s'}</p><p class="card-publisher">${esc(card.publisher)} · ${esc(date(card.published_at || card.updated_at))}</p></div>
    <div class="card-bottom"><button data-open="${esc(card.id)}">Investigate this story ↗</button><button data-dismiss="${esc(card.id)}" aria-label="Hide this item as not relevant">Not relevant</button><button class="save-button" data-save="${esc(card.id)}" aria-pressed="${Boolean(card.saved)}">${card.saved?'Saved ✓':'Save +'}</button></div></article>`;
}
function renderCards() {
  $('result-count').textContent=`${cards.length} ${cards.length===1?'item':'items'}`;
  $('cards').innerHTML=cards.map(cardMarkup).join('') || `<div class="empty"><h3>${section==='saved'?'Keep the stories worth returning to.':section==='following'?'Follow a story as it develops.':'A feed shaped by your curiosity.'}</h3><p>${section==='saved'?'Save a card and it will appear here, with its sources.':section==='following'?'Open a story and choose Follow to keep it in this collection.':'Choose a topic to research live news and papers, or try the guided correction demo. Results appear as the agent works.'}</p><button class="primary" id="empty-start">${section==='feed'||section==='explore'?'Choose a topic →':'Explore your feed →'}</button></div>`;
  $('cards').querySelectorAll('[data-open]').forEach(button=>button.onclick=()=>openStory(button.dataset.open));
  $('cards').querySelectorAll('[data-save]').forEach(button=>button.onclick=()=>perform(button,async()=>{
    const card=cards.find(c=>c.id===button.dataset.save);
    await api('/cards/'+card.id,{saved:!card.saved},'PATCH');feedSignature='';
  }));
  $('cards').querySelectorAll('[data-dismiss]').forEach(button=>button.onclick=()=>perform(button,async()=>{await api('/cards/'+button.dataset.dismiss,{dismissed:true},'PATCH');feedSignature='';status('Hidden from this demo feed. Your topic and exclusions are unchanged.');}));
  if ($('empty-start')) $('empty-start').onclick=()=>section==='feed'||section==='explore'?$('topic-dialog').showModal():navigate('feed');
  $('more').hidden=!hasMore;
  $('feed-end').textContent=cards.length&&!hasMore?'You’re caught up with the retrieved results. Research updates to look for more.':'';
}
function renderTasks() {
  const task=tasks[0];
  if (!task) { $('task-panel').innerHTML='<p class="muted">Choose a topic or start the demo to see the agent at work.</p>';return; }
  const state=task.state;
  const visible=task.events.filter(e=>!['model','model_result'].includes(e.kind));
  $('task-panel').innerHTML=`<p class="task-heading">${esc(task.status.replaceAll('_',' '))}</p><p class="task-budget">${state.calls}/${state.max_calls} model calls · ${state.tools} tools · ${Math.round(state.elapsed)}s · ${state.tokens} tokens</p><div class="progress-track ${['running','queued'].includes(task.status)?'running':''}"></div>${task.error?`<p class="form-error">${esc(task.error)}</p>`:''}<div class="task-controls">${['running','queued'].includes(task.status)?'<button data-control="pause">Pause</button>':''}${['paused','failed'].includes(task.status)?'<button data-control="resume">Resume</button>':''}${['queued','running','paused'].includes(task.status)?'<button data-control="cancel">Stop</button>':''}</div>${visible.slice(-7).map(e=>`<div class="task-event"><p>${esc(e.message)}</p><details><summary>Source details</summary><pre>${esc(JSON.stringify(e.detail,null,2))}</pre></details></div>`).join('')}<details><summary class="footnote">Full research trace</summary><pre class="source-text">${esc(JSON.stringify(task.events,null,2))}</pre></details>`;
  $('task-panel').querySelectorAll('[data-control]').forEach(button=>button.onclick=()=>perform(button,async()=>{await api('/tasks/'+task.id+'/'+button.dataset.control,{});taskSignature='';}));
}
async function refresh(loadMore=false) {
  if (polling) return;
  polling=true;
  const selected=topicId;
  try {
    const params=new URLSearchParams({topic_id:selected,kind,offset:loadMore?String(offset):'0',limit:loadMore?'12':String(Math.min(Math.max(cards.length,12),30))});
    if(section==='saved')params.set('saved','true');if(section==='following')params.set('followed','true');
    const [feed,research]=await Promise.all([api('/feed?'+params),api('/tasks?topic_id='+encodeURIComponent(selected))]);
    if(selected!==topicId)return;
    const next=loadMore?cards.concat(feed.items):feed.items;
    const signature=JSON.stringify(next);
    cards=next;hasMore=feed.has_more;offset=feed.next_offset;
    if(signature!==feedSignature){feedSignature=signature;renderCards();}
    tasks=research;
    const taskKey=JSON.stringify(tasks.map(t=>[t.id,t.status,t.state.calls,t.events.length,t.error]));
    if(taskKey!==taskSignature){taskSignature=taskKey;renderTasks();}
    const active=tasks.some(t=>['running','queued','paused'].includes(t.status));
    $('refresh').disabled=!topicId||active;
    if(currentStory){
      const story=await api('/cards/'+currentStory.id);
      const related=tasks.find(t=>t.topic_id===story.topic_id);
      const mark=JSON.stringify([story.edition_count,story.stale,story.saved,story.followed,story.answers.length,related?.status,related?.events.length]);
      if(mark!==storySignature){currentStory=story;storySignature=mark;renderStory();}
    }
  } catch(error){status(error.message);}finally{polling=false;}
}
function citationsMarkup(body) {
  return body.citations.map(c=>`<blockquote class="evidence-quote">${esc(c.quote)}</blockquote><p class="source-url"><a href="${safe(c.url)}" target="_blank" rel="noopener">${esc(c.publisher)} ↗</a> · snapshot ${esc(c.source_id)} · characters ${c.start}–${c.end}</p>`).join('');
}
function renderStory() {
  const savedQuestion=$('question')?.value||'';
  const questionFocused=document.activeElement?.id==='question';
  const c=currentStory, latest=c.editions[0], previous=c.editions[1];
  const alreadyCorrected=c.sources.some(s=>s.url.endsWith('notice-17')&&s.revision>1);
  const activeTask=tasks.find(t=>t.topic_id===c.topic_id&&['running','queued','paused'].includes(t.status));
  const active=Boolean(activeTask);
  $('story-content').innerHTML=`${activeTask?`<section class="story-progress" role="status"><strong>Research ${esc(activeTask.status)}</strong><p>${esc(activeTask.events.filter(e=>!['model','model_result'].includes(e.kind)).at(-1)?.message||'Preparing the next research action.')}</p><span>${activeTask.state.calls} model calls · ${activeTask.state.tools} tool calls · evidence saved at checkpoints</span><div class="progress-track running"></div></section>`:''}<section class="story-hero"><div class="card-type">${esc(c.kind)} ${c.demo?' / FICTIONAL REPLAY':''} · ${esc(c.access)}</div><h2>${esc(c.title)}</h2><p class="story-summary">${esc(c.summary)}</p><p class="footnote">${esc(c.publisher)} · Updated ${esc(date(c.updated_at))}</p>${c.stale?'<div class="stale-banner">This edition is outdated because a source changed. Research the update before relying on it.</div>':''}<div class="story-actions">${c.pdf_url?`<a href="${safe(c.pdf_url)}" target="_blank" rel="noopener">Open arXiv PDF ↗</a>`:''}<button id="story-save">${c.saved?'Saved ✓':'Save story +'}</button><button id="story-follow">${c.followed?'Following ✓':'Follow story +'}</button><button id="story-refresh" ${active?'disabled':''}>Research this document ↻</button></div></section>
    ${c.demo?`<section class="correction-panel"><strong>A correction before airtime</strong><p>Three publications repeat one announcement, with ${c.origin_count} recorded origin. ${alreadyCorrected?'The revised notice changes the date and adds exemptions.':'Introduce a revised notice to see the harness mark this edition as outdated.'}</p><button id="story-correction" ${alreadyCorrected||active||!c.ready?'disabled':''}>Introduce correction →</button>${c.stale?'<button id="story-update">Research the revised notice →</button>':''}</section>`:''}
    ${previous?`<section class="story-section"><h3>What changed?</h3><div class="comparison"><div><small>PREVIOUS EDITION</small>${esc(previous.body.summary)}</div><div><small>CURRENT EDITION</small>${esc(latest.body.summary)}</div></div></section>`:''}
    <section class="story-section"><h3>Ask the next question</h3><form class="question-form" id="ask-form"><label class="skip" for="question">Your question</label><input id="question" required maxlength="500" placeholder="What is still unclear about this story?"><button class="primary" ${active?'disabled':''}>Investigate →</button></form><p id="ask-error" role="alert" class="form-error"></p>${c.answers.map(a=>`<article class="answer"><strong>${esc(a.question)}</strong><p>${esc(a.body.summary)}</p><details><summary class="footnote">Supporting evidence</summary>${citationsMarkup(a.body)}</details></article>`).join('')}</section>
    ${latest?`<section class="story-section"><h3>Behind the short</h3>${citationsMarkup(latest.body)}</section><section class="story-section"><h3>Limitations & open questions</h3><ul>${latest.body.limitations.concat(latest.body.questions).map(x=>`<li>${esc(x)}</li>`).join('')||'<li>No additional limitations were identified by the model. Review the original sources.</li>'}</ul></section>`:''}
    <section class="story-section"><h3>Story timeline</h3>${c.editions.map((e,i)=>`<details class="version"><summary>Edition ${c.editions.length-i} · ${esc(date(e.created_at))}</summary><blockquote>${esc(e.body.summary)}</blockquote>${citationsMarkup(e.body)}</details>`).join('')||'<p>Waiting for the first researched edition.</p>'}</section>
    <section class="story-section"><h3>Captured source documents</h3>${c.sources.map(s=>`<details class="source-details"><summary>${esc(s.title)} · source version ${s.revision}</summary><p class="source-url"><a href="${safe(s.url)}" target="_blank" rel="noopener">${esc(s.url)}</a></p><p class="footnote">Captured ${esc(date(s.captured_at))} · Publication time ${esc(s.published_at||'unavailable')}</p><div class="source-text">${esc(s.content)}</div></details>`).join('')}</section>`;
  for(const [id,key] of [['story-save','saved'],['story-follow','followed']]) $(id).onclick=()=>perform($(id),async()=>{await api('/cards/'+c.id,{[key]:!c[key]},'PATCH');storySignature='';feedSignature='';});
  const research=async()=>{const task=await api('/cards/'+c.id+'/research',{});status('Research queued. The evidence and task progress are saved on the server.');taskSignature='';};
  $('story-refresh').onclick=()=>perform($('story-refresh'),research);
  if($('story-update'))$('story-update').onclick=()=>perform($('story-update'),research);
  if($('story-correction'))$('story-correction').onclick=()=>perform($('story-correction'),async()=>{await api('/cards/'+c.id+'/correction',{});storySignature='';status('Revised notice captured. The old summary is now flagged as outdated.');});
  $('question').value=savedQuestion;
  if(questionFocused)$('question').focus({preventScroll:true});
  $('ask-form').onsubmit=async event=>{event.preventDefault();const button=event.currentTarget.querySelector('button');button.disabled=true;try{await api('/cards/'+c.id+'/research',{question:$('question').value});status('Follow-up research started.');$('question').value='';taskSignature='';await refresh();}catch(error){$('ask-error').textContent=error.message;}finally{button.disabled=false;}};
}
async function openStory(id){try{currentStory=await api('/cards/'+id);storySignature='';renderStory();$('story-dialog').showModal();}catch(error){status(error.message);}}
function navigate(next){section=next;cards=[];offset=0;feedSignature='';document.querySelectorAll('[data-nav]').forEach(b=>b.classList.toggle('nav-active',b.dataset.nav===next));$('feed-title').textContent={feed:'A fresh perspective.',explore:'Follow your curiosity.',following:'The stories you’re following.',saved:'Worth returning to.'}[next];$('view-label').textContent=next==='feed'?'YOUR READING ROOM':next.toUpperCase();refresh();if(next==='explore')$('topic-dialog').showModal();}
$('add-topic').onclick=()=>$('topic-dialog').showModal();$('settings').onclick=()=>$('settings-dialog').showModal();
$('demo').onclick=()=>perform($('demo'),async()=>{const result=await api('/demo',{});await chooseTopic(result.topic.id);await openStory(result.story_id);status('Fictional replay started with real local-model research.');});
$('refresh').onclick=()=>perform($('refresh'),async()=>{await api('/topics/'+topicId+'/research',{});status('Researching fresh news and paper abstracts. Source availability and access limits will be shown.');});
$('more').onclick=()=>refresh(true);
$('topic-form').onsubmit=async event=>{event.preventDefault();const form=event.currentTarget,button=form.querySelector('button[type=submit]');button.disabled=true;form.querySelector('.form-error').textContent='';try{const result=await api('/topics',{name:$('topic-name').value,exclusions:$('exclusions').value,language:$('language').value});await chooseTopic(result.id);await api('/topics/'+result.id+'/research',{});$('topic-dialog').close();form.reset();status('Topic followed. Your agent is searching news and research sources.');await refresh();}catch(error){form.querySelector('.form-error').textContent=error.message;}finally{button.disabled=false;}};
for(const button of document.querySelectorAll('[data-preset]'))button.onclick=()=>{$('topic-name').value=button.dataset.preset;};
for(const button of document.querySelectorAll('[data-close]'))button.onclick=()=>$(button.dataset.close).close();
$('story-dialog').addEventListener('close',()=>{currentStory=null;storySignature='';});
for(const button of document.querySelectorAll('[data-kind]'))button.onclick=()=>{kind=button.dataset.kind;cards=[];offset=0;feedSignature='';document.querySelectorAll('[data-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));refresh();};
for(const button of document.querySelectorAll('[data-nav]'))button.onclick=()=>navigate(button.dataset.nav);
for(const button of document.querySelectorAll('[data-export]'))button.onclick=()=>{if(!topicId){status('Select one topic to export its briefing.');return;}window.open('/api/topics/'+topicId+'/export.'+button.dataset.export,'_blank','noopener');};
$('text-size').value=localStorage.getItem('reading-size')||'standard';document.body.classList.toggle('large-text',$('text-size').value==='large');
$('text-size').onchange=()=>{localStorage.setItem('reading-size',$('text-size').value);document.body.classList.toggle('large-text',$('text-size').value==='large');};
$('motion-off').checked=localStorage.getItem('reduce-motion')==='yes';document.body.classList.toggle('no-motion',$('motion-off').checked);
$('motion-off').onchange=()=>{localStorage.setItem('reduce-motion',$('motion-off').checked?'yes':'no');document.body.classList.toggle('no-motion',$('motion-off').checked);};
$('date').textContent=new Date().toLocaleDateString('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'Asia/Kolkata'});
async function init(){try{const health=await api('/health');$('health').textContent=health.model.available?'Local research model connected':'Model unavailable · saved editions available';await loadTopics();await refresh();}catch(error){status(error.message);}}
init();setInterval(()=>{if(!document.hidden)refresh();},2200);

// Original synthesized ambient loop. Audio only starts after a deliberate reader gesture.
let audioContext = null, musicTimer = null, musicOn = false, musicStep = 0;
function musicNote(frequency, time, duration, gainValue) {
  const oscillator = audioContext.createOscillator();
  const volume = audioContext.createGain();
  oscillator.type = 'sine'; oscillator.frequency.value = frequency;
  volume.gain.setValueAtTime(0, time);
  volume.gain.linearRampToValueAtTime(gainValue, time + .2);
  volume.gain.exponentialRampToValueAtTime(.0001, time + duration);
  oscillator.connect(volume); volume.connect(audioContext.destination);
  oscillator.start(time); oscillator.stop(time + duration + .1);
}
function scheduleMusic() {
  if(!musicOn || !audioContext)return;
  const chords=[[130.81,164.81,196],[110,130.81,164.81],[87.31,110,130.81],[98,123.47,146.83]];
  const chord=chords[musicStep%chords.length], start=audioContext.currentTime+.05;
  chord.forEach((frequency,index)=>musicNote(frequency,start+index*.25,3.6,.012));
  musicNote(chord[2]*2,start+1.1,1.5,.009);
  musicStep++;
}
async function setMusic(enabled) {
  if(enabled){
    if(!audioContext)audioContext=new (window.AudioContext||window.webkitAudioContext)();
    await audioContext.resume();musicOn=true;scheduleMusic();musicTimer=setInterval(scheduleMusic,4000);
  }else{
    musicOn=false;clearInterval(musicTimer);musicTimer=null;
    if(audioContext)await audioContext.suspend();
  }
  $('music').textContent=musicOn?'Music on ♫':'Music off';$('music').setAttribute('aria-pressed',String(musicOn));
}
function enterHome(withMusic){
  $('landing').hidden=true;$('app-shell').hidden=false;
  history.replaceState(null,'','/home');
  if(withMusic)setMusic(true).catch(()=>status('Audio unavailable. You can continue reading.'));
  window.scrollTo(0,0);
}
$('enter').onclick=()=>enterHome(true);
$('landing-skip').onclick=()=>enterHome(false);
$('music').onclick=()=>setMusic(!musicOn);
if(location.pathname==='/home'){ $('landing').hidden=true;$('app-shell').hidden=false; }

$('landing-demo').onclick=()=>{enterHome(false);$('demo').click();};
$('guide-demo').onclick=()=>$('demo').click();
const feedObserver = new IntersectionObserver(entries=>{
  if(entries.some(entry=>entry.isIntersecting)&&hasMore&&!polling&&!$('app-shell').hidden)refresh(true);
},{rootMargin:'180px'});
feedObserver.observe($('more'));
