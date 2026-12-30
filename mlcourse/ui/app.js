import {exerciseBlock,prepStatus,prepPractice,prepFeedback,setupPrep} from './prep.js'
import {illustration,setupFigures} from './reading.js'
import {illustrate} from './derivations.js'
import {frame} from './steps.js'
import {plotView,snapshotView} from './viewport.js'
import {esc,num,charts,renderCharts,cartesian,isIsometric,table,color,surface} from './plots.js'
import {note,enter,apiCall,changeView,pythonBusy,leave,flush,trace,configureJournal,beginPrint,finishPrint} from './journal.js'
import {modeChoice,journalPanel,mountJournal} from './journal-panel.js'
import {mountEditor,parseTraceback} from './editor.js'
const $=q=>document.querySelector(q), all=q=>[...document.querySelectorAll(q)]
const root=$('#root'),dlg=$('#dialog')
let course,current,tab='theory',busy=false,play,saveTimer,sceneTimer,sceneAbort,toastTimer,serial=0,renderSeq=0
const views=new Map()
// The ravine runs along x: looking across it keeps the floor and the path in view.
const VIEW_ANGLE=64
let lastRead,restoreReading=false,navEpoch=0,cachedPrintCss=null
const draftKey=c=>['mlcourse.draft.v2',c.owner,c.unit.id,c.attempt.revision,c.attempt.id].join('.')
history.scrollRestoration='manual'
const titles=['Изучается','Первый расчёт','Практика выполнена','Освоено']
const status=n=>n===-1?'Нужна повторная проверка':titles[n]||'Не начато'
// Durations above 90 minutes read better in hours and minutes.
const dur=m=>{m=Math.round(m);if(m<=90)return m+' мин';const h=Math.floor(m/60),r=m%60;return h+' ч'+(r?' '+r+' мин':'')}
const pct=(n,total)=>`<div class="progress"><div style="width:${100*n/total}%"></div></div>`
const formula=(s,block=true)=>{try{return katex.renderToString(s,{displayMode:block,throwOnError:true,trust:false})}catch(e){console.warn(e);note('katex',{stage:'render'});return esc(s)}}
const box=s=>`<div class="mathbox" tabindex="0" title="Прокрутите длинную формулу или нажмите для увеличения">${formula(s)}</div>`
// Keep code and math opaque while pairing emphasis across token boundaries.
export function inline(s){
 const parts=s.split(/(\$[^$\n]+\$|`[^`\n]+`|\*\*)/g)
 let opening=-1
 const output=parts.map((part,i)=>{
   if(i%2&&part==='**'){
     if(opening<0){opening=i;return '**'}
     parts[opening]=null
     opening=-1
     return '</strong>'
   }
   if(i%2&&part.startsWith('$'))return formula(part.slice(1,-1),false)
   if(i%2&&!/^`#cases\/[a-z0-9_]+`$/i.test(part))return '<code>'+esc(part.slice(1,-1))+'</code>'
   return esc(part).replace(/`?(#cases\/([a-z0-9_]+))`?/gi,'<a href="$1">$1</a>')
 })
 return output.map((token,i)=>parts[i]===null?'<strong>':token).join('')
}
export function paper(s){
 const body=[],snippet=[],items=[],rows=[]
 function flush(){
   if(snippet.length)body.push('<pre class="script"><code>'+esc(snippet.splice(0).join('\n'))+'</code></pre>')
   if(items.length)body.push('<ul class="points">'+items.splice(0).map(i=>'<li>'+inline(i)+'</li>').join('')+'</ul>')
   if(rows.length){
     const cells=r=>{
       const parts=['']
       let quote=''
       for(const atom of r.slice(1).replace(/\|$/,'').match(/\\.|./gu)||[]){
         if(atom==='$'||atom==='`')quote=quote===atom?'':quote||atom
         if(atom==='|'&&!quote)parts.push('')
         else parts[parts.length-1]+=atom
       }
       return parts.map(x=>x.trim())
     }
     const [head,...rest]=rows.splice(0).filter(r=>!/^\|[\s:|-]+\|$/.test(r)).map(cells)
     body.push('<div class="tablewrap"><table class="plain"><thead><tr>'+head.map(h=>'<th>'+inline(h)+'</th>').join('')+'</tr></thead><tbody>'+
       rest.map(r=>'<tr>'+r.map(x=>'<td>'+inline(x)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>')
   }
 }
 for(const l of s.split('\n')){
   if(l.startsWith('@@')){snippet.push(l.slice(2));continue}
   if(l.startsWith('- ')&&!rows.length){if(snippet.length)flush();items.push(l.slice(2));continue}
   if(l.startsWith('|')&&!items.length){if(snippet.length)flush();rows.push(l);continue}
   flush()
   if(l.startsWith('%% ')){
     const [name,caption='']=l.slice(3).split(' | ')
     body.push(`<figure class="sketch"><img src="fig/${encodeURIComponent(name.trim())}.svg" alt="${esc(caption)}"><figcaption>${inline(caption)}</figcaption></figure>`)
     continue
   }
   if(l)body.push(l.startsWith('$$')?box(l.slice(2).replace(/\$\$$/,'')):l.startsWith('### ')?'<h3>'+inline(l.slice(4))+'</h3>':'<p>'+inline(l)+'</p>')
 }
 flush()
 return body.join('')
}
function selfCheck(title,question,answer){
 return `<div class="selfcheck"><strong>${esc(title)}</strong><p>${inline(question)}</p>
 <p class="compact muted">Сформулируйте ответ мысленно, затем откройте разбор.</p>
 <details class="reason"><summary>Показать ответ и пояснение</summary><p>${inline(answer)}</p></details></div>`
}
function derivation(d){
 return `<section class="derivation"><h3>${esc(d.title)}</h3>
 ${paper(d.body)}
 ${selfCheck('Вопрос к разделу',d.question,d.answer)}</section>`
}
function toast(s){let t=$('#toast');t.textContent=s;t.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,5500)}
async function api(op,b={},opts={}){
 apiCall(op)
 let res,data
 try{
   res=await fetch('/api/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-MLCourse':$('meta[name=session]').content},body:JSON.stringify(op==='journal'?b:{...b,_trace:trace()}),keepalive:op==='remember'||op==='update-page'||op==='draft'&&JSON.stringify(b).length<16000,signal:opts.signal})
   data=await res.json()
 }catch(e){
   if(e.name==='AbortError'){e.logged=true;throw e}
   note('api-error',{op,code:'Error'});e.logged=true;throw e
 }
 if(data.error||!res.ok){
   const e=Error(data.error||'Ошибка сервиса');e.logged=true;e.code=data.code
   note('api-error',{op,http:res.status})
   throw e
 }
 return data
}
async function call(op,body={},c=current,opts={}){
 if(['check','reflection','run','save'].includes(op)&&!await flushDraft(c)){
   if(c.conflict)compareDraft(c)
   throw Error('Сначала подтвердите сохранение черновика.')
 }
 try{
   return await api(op,{unit:c.unit.id,aid:c.attempt.id,profileId:c.owner,...(c.prep?{slot:c.prep.slot}:{}),...body},opts)
 }catch(e){
   if(e.code==='attempt_changed'&&current===c){
     c.conflict={attempt:e.message}
     draftStatus(c,e.message,()=>compareDraft(c))
     if(op!=='draft')compareDraft(c)
   }
   throw e
 }
}
window.addEventListener('unhandledrejection',e=>{if(e.reason?.name==='AbortError')return;toast(e.reason.message);console.error(e.reason)})
function download(name,data,type='application/json'){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([data],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function modal(title,html){
 dlg.innerHTML=`<div class="row spread"><h2 id="modalTitle">${esc(title)}</h2><button id="closeDialog" aria-label="Закрыть">✕</button></div>${html}`
 dlg.setAttribute('aria-labelledby','modalTitle')
 $('#closeDialog').onclick=()=>dlg.close()
 if(!dlg.open){
   const opener=document.activeElement
   dlg.showModal()
   dlg.addEventListener('close',()=>{
     if(dlg.open)return
     dlg.removeAttribute('aria-labelledby')
     if(opener?.isConnected&&document.activeElement===document.body)opener.focus({preventScroll:true})
   },{once:true})
 }
 dlg.querySelectorAll('a[href^="#"]').forEach(a=>a.onclick=()=>dlg.close())
}
function uiConfirm(title,msg,okLabel='Продолжить'){
 return new Promise(resolve=>{
   let settled=false
   const finish=val=>{
     if(settled)return
     settled=true;dlg.oncancel=null
     if(dlg.open)dlg.close()
     resolve(val)
   }
   dlg.innerHTML=`<form class="dlgForm"><h2>${esc(title)}</h2><p>${esc(msg)}</p><div class="row dlgActions"><button type="submit" class="primary" id="dlgOk">${esc(okLabel)}</button><button type="button" id="dlgCancel">Отмена</button></div></form>`
   dlg.oncancel=e=>{e.preventDefault();finish(false)}
   $('#dlgCancel').onclick=()=>finish(false)
   $('.dlgForm').onsubmit=e=>{e.preventDefault();finish(true)}
   if(!dlg.open)dlg.showModal()
   $('#dlgOk').focus()
 })
}
function uiPrompt(title,msg,defaultVal='',validator=null,okLabel='Сохранить'){
 return new Promise(resolve=>{
   let settled=false
   const finish=val=>{
     if(settled)return
     settled=true;dlg.oncancel=null
     if(dlg.open)dlg.close()
     resolve(val)
   }
   dlg.innerHTML=`<form class="dlgForm"><h2>${esc(title)}</h2><p>${esc(msg)}</p><input id="dlgInput" value="${esc(defaultVal)}"><p id="dlgError" class="feedback bad" role="status" hidden></p><div class="row dlgActions"><button type="submit" class="primary" id="dlgOk">${esc(okLabel)}</button><button type="button" id="dlgCancel">Отмена</button></div></form>`
   dlg.oncancel=e=>{e.preventDefault();finish(null)}
   $('#dlgCancel').onclick=()=>finish(null)
   $('.dlgForm').onsubmit=e=>{
     e.preventDefault()
     const val=$('#dlgInput').value
     const err=validator?validator(val):''
     if(err){$('#dlgError').textContent=err;$('#dlgError').hidden=false;$('#dlgInput').focus();return}
     finish(val)
   }
   if(!dlg.open)dlg.showModal()
   const inp=$('#dlgInput');inp.focus();inp.select()
 })
}
// Annotate only prose, never formula markup, code, existing links or form labels.
let compiledGlossary=null
function glossaryMatcher(){
 if(compiledGlossary)return compiledGlossary
 const forms=Array.isArray(course.glossaryForms)&&course.glossaryForms.length
   ?[...course.glossaryForms].sort((a,b)=>(b.words-a.words)||(b.length-a.length)||a.term.localeCompare(b.term))
   :Object.keys(course.glossary).map(term=>({
     term,
     pattern:term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&').replace(/\s+/g,'\\s+'),
     words:term.trim().split(/\s+/).length,
     length:term.length
   })).sort((a,b)=>(b.words-a.words)||(b.length-a.length))
 const entries=[]
 for(const f of forms){
   try{
     entries.push({term:f.term,pattern:f.pattern,exactRe:new RegExp('^(?:'+f.pattern+')$','iu')})
   }catch(e){console.warn('glossary regex',f.term,e)}
 }
 const combinedRe=entries.length
   ?new RegExp('(?<![\\p{L}\\d])(?:'+entries.map(v=>v.pattern).join('|')+')(?![\\p{L}\\d])','giu')
   :null
 compiledGlossary={entries,combinedRe}
 return compiledGlossary
}
function inlineTerms(){
 const {entries,combinedRe}=glossaryMatcher()
 if(!combinedRe)return
 // A term opens its definition once per page; later occurrences stay plain text.
 const seen={theory:new Set(),tasks:new Set()}
 for(const block of all('#theory .lead,#explanation p,#explanation li,#explanation td,.derivation p,.takeaway p,#tasks p')){
   const page=block.closest('[data-page]')?.id==='tasks'?seen.tasks:seen.theory
   const walker=document.createTreeWalker(block,NodeFilter.SHOW_TEXT)
   const nodes=[]
   while(walker.nextNode())if(!walker.currentNode.parentElement.closest('button,a,pre,code,.katex,.definition'))nodes.push(walker.currentNode)
   for(const node of nodes){
     const text=node.data
     combinedRe.lastIndex=0
     let m,last=0,changed=false
     const out=[]
     while((m=combinedRe.exec(text))!==null){
       const matched=m[0]
       const entry=entries.find(e=>e.exactRe.test(matched))
       if(!entry||page.has(entry.term))continue
       page.add(entry.term)
       if(m.index>last)out.push(text.slice(last,m.index))
       const el=document.createElement('button')
       el.type='button';el.className='definition';el.textContent=matched
       el.title='Открыть определение · '+entry.term
       el.onclick=()=>modal(entry.term,'<p>'+inline(course.glossary[entry.term])+'</p>')
       out.push(el)
       last=m.index+matched.length
       changed=true
     }
     if(changed){
       if(last<text.length)out.push(text.slice(last))
       node.replaceWith(...out)
     }
   }
 }
}
function unit(id){return course.units.find(u=>u.id===id)}
function line(u,where='lesson',target=null,annotate=false){
 let phase=course.progress[u.id]
 return `<a class="item ${current?.unit.id===u.id?'current':''}" href="${target||'#'+where+'/'+u.id}"><span class="num">${u.id}</span><span>${esc(u.title)}${annotate&&u.lead?`<span class="synopsis">${inline(u.lead)}</span>`:''}</span><small>${phase===3?'✓ ':''}${course.prepCounts?.[u.id]?prepStatus(course.prepCounts[u.id])+' · ':phase!=null?status(phase)+' · ':''}${dur(u.minutes)}</small></a>`
}
const group=m=>course.units.filter(u=>u.id.split('.')[0]===m)
function spark(i){
 const g=color(0),o=color(1),slate='#617b78'
 const dot=(x,y,k=0,r=2.6)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${color(k)}"/>`
 const line=(d,stroke=slate,opts='')=>`<path d="${d}" stroke="${stroke}" stroke-width="1.55" fill="none" ${opts}/>`
 const ring=(x,y,r)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="#087a6910" stroke="${g}" stroke-dasharray="3 2"/>`
 const cluster=(x,y,k)=>[[0,-5],[6,2],[-7,5],[-10,-4],[14,-3]].map(([u,v])=>dot(x+u,y+v,k)).join('')
 const net=([x,a],[y,b])=>a.map(t=>b.map(v=>line(`M${x} ${t}L${y} ${v}`,'#9bafad')).join('')).join('')
 const a=[20,[13,35]],b=[53,[6,24,42]],c=[86,[24]]
 const icons=[
  cluster(25,27,0)+cluster(80,19,1)+line('M6 39C24 7 62 44 97 5'),
  ring(53,23,20)+cluster(47,20,0)+dot(68,16,1)+cluster(83,34,1)+line('M50 24h9M54.5 19.5v9'),
  line('M9 5Q52 78 94 5',g)+line('M16 15L88 43',o)+dot(37,23,1,3.8),
  cluster(25,19,0)+cluster(78,29,1)+line('M66 3L35 45')+line('M53 3L22 45M79 3L48 45',slate,'stroke-dasharray="3 2"'),
  line('M53 5L28 23M53 5L78 23M15 42L28 23L41 42M65 42L78 23L91 42')+[[53,5],[28,23],[78,23],[15,42],[41,42],[65,42],[91,42]].map(([x,y],j)=>dot(x,y,j>4?1:0,4)).join(''),
  line('M3 42C29 42 21 5 38 5S48 42 79 42',g)+line('M28 42C52 42 53 12 70 12S80 42 104 42',o),
  ring(26,26,17)+ring(79,20,17)+cluster(25,26,0)+cluster(78,20,1),
  line('M5 38H32V30H55V17H76V9H101',g)+line('M5 31H24V22H49V25H82V15H101',o)+line('M5 42L98 4',slate,'stroke-dasharray="3 2"'),
  net(a,b)+net(b,c)+[a,b,c].map(([x,ys],j)=>ys.map(y=>dot(x,y,j%2,4.2)).join('')).join('')
 ]
 return `<svg viewBox="0 0 106 48" aria-hidden="true">${icons[i]}</svg>`
}
function hero(){
 let dots=''
 for(let i=0;i<76;i++){
 const x=25+(i*137)%395,y=21+((i*71+i*i*13)%232)
 const v=y-152-65*Math.cos(x/62)
 if(Math.abs(v)<13)continue
 dots+=v<0?`<circle cx="${x}" cy="${y}" r="${i%4+3}" fill="#93ddbb" opacity=".85"/>`:`<rect x="${x}" y="${y}" width="9" height="9" rx="1" transform="rotate(45 ${x} ${y})" fill="#ffb584"/>`
 }
 return `<svg viewBox="0 0 450 280" aria-hidden="true"><defs><pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M0 32V0H32" fill="none" stroke="#fff" opacity=".12"/></pattern></defs><rect width="450" height="280" fill="url(#grid)"/>${dots}<path fill="none" stroke="#f9faf3" stroke-width="3" d="M0 217 C96 217 98 87 195 87 S290 217 390 217 Q425 217 450 185"/><g stroke="#c1f3c9" stroke-width="1.4" fill="none"><circle cx="266" cy="127" r="44"/><circle cx="266" cy="127" r="67" stroke-dasharray="4 5"/></g><path d="M255 127h22M266 116v22" stroke="white" stroke-width="3"/></svg>`
}
const core=()=>course.units.filter(u=>u.route==='core')
const diagInline=s=>String(s||'').split(/(`[^`]+`)/g).map((seg,i)=>i%2?`<code>${esc(seg.slice(1,-1))}</code>`:inline(seg)).join('')
function unitState(u){
 if(course.progress[u.id]===3)return 'done'
 if((u.requires||[]).every(d=>course.progress[d]===3))return 'ready'
 return 'locked'
}
function prepLinks(d){
 const recommended=d?.recommended
 return '<div class="row"><a href="#lesson/00.01">Программирую на другом языке · Python с 00.01</a>'+
   (recommended!=='00.03'&&d?.summary?.includes('00.03')?'<a href="#lesson/00.03">Оси NumPy · 00.03</a>':'')+
   (recommended!=='01.01'?'<a href="#lesson/01.01">Сразу к 01.01</a>':'')+'</div>'
}
function diagnosticLabel(d){
 const n=Object.keys(d.answers||{}).length
 return n?`Правильных ответов — ${d.score} из ${n}`:'Все вопросы пропущены'
}
function diagCardHtml(){
 const d=course.diagnostic
 if(d?.completed){
   const b=d.breakdown||{},rec=unit(d.recommended)
   return `<div class="row spread"><div><div class="eyebrow">Входная диагностика</div>
   <div class="row"><span class="diagBadge">${diagnosticLabel(d)}</span><span class="diagRecBadge">Рекомендуемый старт: ${esc(d.recommended)}${rec?' · '+esc(rec.title):''}</span></div>
   <p class="muted diagSummary">${esc(d.summary||'')}</p>${prepLinks(d)}
   <div class="row diagTopics">${[['py','Python/NumPy',b.python],['la','Линейная алгебра',b.linalg],['pr','Вероятность',b.prob]].map(([prefix,label,score])=>{const n=Object.keys(d.answers||{}).filter(k=>k.startsWith(prefix)).length;return `<small>${label} · ${n?(score??0)+' из '+n:'пропущено'}</small>`}).join('')}</div></div>
   <div class="row"><a class="btn primary" href="#lesson/${esc(d.recommended)}">Начать с ${esc(d.recommended)} →</a><button type="button" id="openDiagnostic">Пройти снова</button></div></div>`
 }
 return `<div class="row spread diagLine"><span>С чего начать: шесть вопросов по Python, линейной алгебре и вероятности подскажут, нужен ли модуль 00.</span><button type="button" id="openDiagnostic">Пройти диагностику</button></div>${prepLinks()}`
}
async function openDiagnosticQuiz(){
 const data=await api('diagnostic')
 const qs=data.questions||[],prev=data.diagnostic||course.diagnostic
 const topicBadge={python:'Python и NumPy',linalg:'Линейная алгебра',prob:'Вероятность'}
 modal('Входная диагностика · 6 вопросов',`<form id="diagForm" class="stack">
 ${prev?.completed?`<details><summary>Предыдущая попытка · ${diagnosticLabel(prev)}</summary>${qs.map(q=>`<p>${diagInline(q.question)} — ${diagInline(q.options[prev.answers[q.id]]||'Пропущен')}</p>`).join('')}</details>`:''}
 <p class="muted">Ответьте на знакомые вопросы без калькулятора. Можно пропустить любой вопрос. Пропущенные навыки не оцениваются.</p>
 ${qs.map((q,i)=>`<div class="task choice diagQ"><strong>${i+1}. <span class="diagTopicTag">${esc(q.topicTitle||topicBadge[q.topic]||'')}</span> ${diagInline(q.question)}</strong>
 <div class="stack">${q.options.map((_,idx)=>{const j=(idx+[1,0,3,2,0,2][i%6])%q.options.length,o=q.options[j];return `<label><input type="radio" name="diag_${esc(q.id)}" value="${j}"><span>${diagInline(o)}</span></label>`}).join('')}</div>
 <div id="diagWhy_${esc(q.id)}" class="feedback" role="status"></div></div>`).join('')}
 <div id="diagOutcome" role="status"></div>
 <div class="row"><button type="submit" class="primary" id="diagSubmit">Получить рекомендацию</button><button type="button" id="diagCancel">Закрыть</button></div></form>`)
 $('#diagCancel').onclick=()=>dlg.close()
 $('#diagForm').onsubmit=async e=>{
   e.preventDefault()
   const answers={}
   for(const q of qs){
     const picked=$(`input[name="diag_${q.id}"]:checked`)?.value
     const whyEl=$(`#diagWhy_${q.id}`)
     if(picked==null){
       if(whyEl){whyEl.className='feedback';whyEl.textContent='Пропущено.'}
     }else{
       answers[q.id]=Number(picked)
       if(whyEl){whyEl.className='feedback';whyEl.textContent=''}
     }
   }
   const res=await api('diagnostic',{answers})
   course.diagnostic=res.diagnostic
   qs.forEach((q,i)=>{
     const ok=Boolean(res.verdict?.[i]),whyEl=$(`#diagWhy_${q.id}`)
     if(whyEl){whyEl.className='feedback'+(ok||!(q.id in answers)?'':' bad');whyEl.innerHTML=(ok?'✓ ':'')+diagInline(res.why?.[i]||'')}
   })
   const d=res.diagnostic
   $('#diagOutcome').innerHTML=`<div class="note"><strong>${diagnosticLabel(d)} · Рекомендовано начать с ${esc(d.recommended)}</strong><p>${esc(d.summary)}</p>${prepLinks(d)}<div class="row"><a class="btn primary" href="#lesson/${esc(d.recommended)}">Перейти к ${esc(d.recommended)} →</a><a href="#lesson/03.13">Матрицы</a><a href="#lesson/06.01">Вероятности</a></div></div>`
   all('#diagOutcome a').forEach(el=>el.onclick=()=>dlg.close())
   if($('#diagCard')){$('#diagCard').innerHTML=diagCardHtml();if($('#openDiagnostic'))$('#openDiagnostic').onclick=openDiagnosticQuiz}
 }
}
function renderDagSection(host){
 const chapOrder=['00','01','02','03','04','05','06','07','08','11','X','P']
 const chapNames={'00':'Python и NumPy','01':'Введение','02':'Метрические','03':'Линейные','04':'SVM','05':'Логические','06':'Байес','07':'Кластеризация','08':'Композиции','11':'Нейросети','X':'Углубление','P':'Лабораторные'}
 const pos={
   '00':[20,22],'01':[20,112],'02':[184,22],'03':[184,112],'P':[184,206],
   '04':[348,112],'11':[348,206],'05':[512,112],'06':[672,112],'X':[672,206],
   '07':[826,54],'08':[826,156]
 }
 const W=122,H=52
 const chapEdges=new Set()
 for(const u of course.units){
   const to=u.id.split('.')[0]
   for(const d of (u.requires||[])){
     const fr=d.split('.')[0]
     if(fr!==to&&pos[fr]&&pos[to])chapEdges.add(fr+'>'+to)
   }
 }
 // Keep the filter and all three scroll positions with this history entry.
 const restored=history.state?.mapChapter
 let activeChap=chapOrder.includes(restored)?restored:'all'
 const saveMapView=()=>{
   if(!host.isConnected||location.hash!=='#map')return
   const mapScroll={y:window.scrollY,overview:overview.scrollLeft,board:boardWrap.scrollLeft}
   history.replaceState({...history.state,mapChapter:activeChap,mapScroll},'')
 }
 const selectChapter=chapter=>{
   activeChap=chapter
   // Keep the focused button or SVG node in the tab order across selections.
   for(const node of host.querySelectorAll('[data-chap]')){
     const active=node.dataset.chap===chapter
     node.classList.toggle('is-selected',active)
     node.setAttribute('aria-pressed',String(active))
   }
   for(const button of host.querySelectorAll('[data-filter]')){
     const active=button.dataset.filter===chapter
     button.classList.toggle('primary',active)
     button.setAttribute('aria-pressed',String(active))
   }
   if(document.activeElement?.matches('[data-open-chap]'))host.querySelector(`[data-filter="${chapter}"]`).focus({preventScroll:true})
   drawBoard()
   boardWrap.scrollLeft=0
   saveMapView()
 }
 const states=course.units.map(unitState)
 const doneN=states.filter(s=>s==='done').length,readyN=states.filter(s=>s==='ready').length,lockedN=states.filter(s=>s==='locked').length
 host.innerHTML=`<div class="row spread"><div><h1>Карта курса</h1><p class="muted">Стрелка ведёт от занятия к тем, что на него опираются. Все занятия открыты; карта подсказывает удобный порядок.</p><small>Освоено ${doneN} из ${course.units.length} · Можно начинать: ${readyN} · Сначала пройти предыдущие: ${lockedN}</small></div>
 <div class="dagLegend"><span class="dagChip done">✓ Освоено</span><span class="dagChip ready">● Можно начинать</span><span class="dagChip locked">○ Сначала предыдущие</span></div></div>
 <div class="dagOverviewWrap"><svg id="dagOverviewSvg" class="dagOverviewSvg" viewBox="0 0 960 278" role="group" aria-label="Схема зависимостей глав курса"></svg></div>
 <div class="row dagFilters" id="dagFilters"></div>
 <div id="dagBoardWrap" class="dagBoardWrap"><div id="dagBoard" class="dagBoard"></div></div>
 <p id="dagHint" class="muted compact">Нажмите на главу вверху или на узел занятия ниже, чтобы перейти к нему; наведение подсвечивает связи.</p>`

 const drawOverview=()=>{
   const svg=$('#dagOverviewSvg')
   if(!svg)return
   const edgePaths=[...chapEdges].map(e=>{
     const [a,b]=e.split('>'),[x1,y1]=pos[a],[x2,y2]=pos[b]
     const aux=b==='P'||b==='X'
     let sx=x1+W,sy=y1+H/2,tx=x2,ty=y2+H/2
     if(x1===x2){sx=x1+W/2;tx=x2+W/2;sy=y1<y2?y1+H:y1;ty=y1<y2?y2:y2+H}
     else if(x1>x2){sx=x1+W/2;sy=y1+H;tx=x2+W/2;ty=y2}
     const cx1=sx+(tx-sx)*0.45,cx2=tx-(tx-sx)*0.45
     return `<path class="dagChapEdge ${aux?'aux':''}" d="M${sx} ${sy} C${cx1} ${sy} ${cx2} ${ty} ${tx} ${ty}" marker-end="url(#dagArrow)"/>`
   }).join('')
   const nodes=chapOrder.map(m=>{
     const items=group(m),[x,y]=pos[m]
     const n=items.filter(u=>course.progress[u.id]===3).length
     const hasReady=items.some(u=>unitState(u)==='ready')
     const st=n===items.length&&items.length?'done':(hasReady||n>0)?'ready':'locked'
     const fillW=items.length?Math.round((W-16)*n/items.length):0
     const sel=activeChap===m
     return `<g class="dagChapNode state-${st} ${sel?'is-selected':''}" data-chap="${m}" tabindex="0" role="button" aria-pressed="${sel}" aria-label="Глава ${m} ${esc(chapNames[m])}, освоено ${n} из ${items.length}">
       <rect x="${x}" y="${y}" width="${W}" height="${H}" rx="10"/>
       <text x="${x+9}" y="${y+18}" class="dagChapId">${m} · ${n}/${items.length}</text>
       <text x="${x+9}" y="${y+34}" class="dagChapTitle">${esc(chapNames[m])}</text>
       <rect x="${x+8}" y="${y+41}" width="${W-16}" height="4" rx="2" class="dagBarBg"/>
       <rect x="${x+8}" y="${y+41}" width="${fillW}" height="4" rx="2" class="dagBarFg"/>
     </g>`
   }).join('')
   svg.innerHTML=`<defs><marker id="dagArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 1L9 5L0 9z" fill="#6d8c86"/></marker></defs>${edgePaths}${nodes}`
   svg.querySelectorAll('.dagChapNode').forEach(g=>{
     const pick=()=>selectChapter(activeChap===g.dataset.chap?'all':g.dataset.chap)
     g.onclick=pick
     g.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pick()}}
   })
 }
 const drawFilters=()=>{
   const bar=$('#dagFilters')
   if(!bar)return
   bar.innerHTML=[['all','Все главы'],...chapOrder.map(m=>[m,m])].map(([k,label])=>`<button type="button" class="dagFilterBtn ${activeChap===k?'primary':''}" data-filter="${k}">${esc(label)}</button>`).join('')
   bar.querySelectorAll('button').forEach(b=>{
     b.setAttribute('aria-pressed',String(b.dataset.filter===activeChap))
     b.onclick=()=>selectChapter(b.dataset.filter)
   })
 }
 const wireEdgeOverlay=(board,edges)=>{
   board._dagRo?.disconnect()
   board._dagRo=null
   const svg=board.querySelector('.dagBoardSvg')
   if(!svg)return
   let activeFocus=null
   const paint=(focusId=activeFocus)=>{
     if(!svg.isConnected)return
     activeFocus=focusId
     svg.style.width='0px';svg.style.height='0px'
     const br=board.getBoundingClientRect()
     const w=Math.max(board.scrollWidth,board.clientWidth),h=Math.max(board.scrollHeight,board.clientHeight)
     svg.setAttribute('viewBox',`0 0 ${w} ${h}`)
     svg.style.width=w+'px';svg.style.height=h+'px'
     const boxes=new Map()
     board.querySelectorAll('.dagNode[data-unit]').forEach(el=>{
       const r=el.getBoundingClientRect()
       boxes.set(el.dataset.unit,{l:r.left-br.left,r:r.right-br.left,t:r.top-br.top,b:r.bottom-br.top,cx:(r.left+r.right)/2-br.left,cy:(r.top+r.bottom)/2-br.top})
     })
     const paths=[]
     for(const [from,to] of edges){
       const a=boxes.get(from),b=boxes.get(to)
       if(!a||!b)continue
       const lit=focusId&&(from===focusId||to===focusId)
       const dim=focusId&&!lit
       const sameRow=Math.abs(a.cy-b.cy)<20
       const sx=sameRow?a.r:a.cx,sy=sameRow?a.cy:(a.cy<b.cy?a.b:a.t)
       const tx=sameRow?b.l:b.cx,ty=sameRow?b.cy:(a.cy<b.cy?b.t:b.b)
       const dx=(tx-sx)*0.45,dy=(ty-sy)*0.45
       const d=sameRow?`M${sx} ${sy} C${sx+dx} ${sy} ${tx-dx} ${ty} ${tx} ${ty}`:`M${sx} ${sy} C${sx} ${sy+dy} ${tx} ${ty-dy} ${tx} ${ty}`
       paths.push(`<path class="dagEdge ${lit?'lit':''} ${dim?'dim':''}" d="${d}" marker-end="url(#${lit?'dagEdgeArrowLit':'dagEdgeArrow'})"/>`)
     }
     svg.innerHTML=`<defs>
       <marker id="dagEdgeArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 1L9 5L0 9z" fill="#7c9893"/></marker>
       <marker id="dagEdgeArrowLit" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 1L9 5L0 9z" fill="#106459"/></marker>
     </defs>${paths.join('')}`
   }
   requestAnimationFrame(()=>paint(null))
   if(typeof ResizeObserver==='function'){
     const ro=new ResizeObserver(()=>{
       if(!board.isConnected||!svg.isConnected){ro.disconnect();if(board._dagRo===ro)board._dagRo=null;return}
       paint(activeFocus)
     })
     board._dagRo=ro
     ro.observe(board)
   }
   board.querySelectorAll('.dagNode[data-unit]').forEach(el=>{
     const uid=el.dataset.unit,u=unit(uid)
     const missing=(u?.requires||[]).filter(d=>course.progress[d]!==3)
     const explain=()=>{
       paint(uid)
       if($('#dagHint'))$('#dagHint').textContent=`${uid} · ${u.title} — ${unitState(u)==='done'?'освоено':unitState(u)==='ready'?'можно начинать':'сначала пройти: '+(missing.join(', ')||'—')}`
     }
     el.onmouseenter=explain
     el.onfocus=explain
     el.onmouseleave=()=>paint(null)
     el.onblur=()=>paint(null)
   })
 }
 const drawBoard=()=>{
   const board=$('#dagBoard')
   if(!board)return
   const edges=[]
   if(activeChap==='all'){
     const lanes=chapOrder.map(m=>{
       const items=group(m),n=items.filter(u=>course.progress[u.id]===3).length
       for(const u of items){
         for(const d of (u.requires||[]))edges.push([d,u.id])
       }
       const chips=items.map(u=>{
         const st=unitState(u),reqs=(u.requires||[]).join(', ')
         const missing=(u.requires||[]).filter(d=>course.progress[d]!==3)
         const tip=`${u.id} · ${u.title}${reqs?' · опирается на: '+reqs:''}${missing.length?' (не пройдены: '+missing.join(', ')+')':''}`
         return `<a class="dagNode compact state-${st}" data-unit="${u.id}" href="#lesson/${u.id}" title="${esc(tip)}"><span class="dagDot"></span><b>${u.id}</b><span>${esc(u.title)}</span></a>`
       }).join('')
       return `<div class="dagLane"><button type="button" class="dagLaneHead" data-open-chap="${m}"><strong>${m} · ${esc(chapNames[m])}</strong><small>${n}/${items.length}</small></button><div class="dagLaneNodes">${chips}</div></div>`
     }).join('')
     board.className='dagBoard is-all'
     board.innerHTML=`<svg class="dagBoardSvg" aria-hidden="true"></svg><div class="dagLanes">${lanes}</div>`
     board.querySelectorAll('[data-open-chap]').forEach(btn=>btn.onclick=()=>selectChapter(btn.dataset.openChap))
     wireEdgeOverlay(board,edges)
   }else{
     const items=group(activeChap),inSet=new Set(items.map(u=>u.id))
     const depth=new Map()
     const calcDepth=id=>{
       if(depth.has(id))return depth.get(id)
       const u=unit(id),deps=(u?.requires||[]).filter(d=>inSet.has(d))
       const d=deps.length?1+Math.max(...deps.map(calcDepth)):0
       depth.set(id,d);return d
     }
     items.forEach(u=>calcDepth(u.id))
     const maxD=Math.max(0,...items.map(u=>depth.get(u.id)||0))
     const cols=Array.from({length:maxD+1},(_,colIdx)=>items.filter(u=>depth.get(u.id)===colIdx))
     for(const u of items){
       for(const d of (u.requires||[]))if(inSet.has(d))edges.push([d,u.id])
     }
     board.className='dagBoard is-chap'
     board.innerHTML=`<svg class="dagBoardSvg" aria-hidden="true"></svg><div class="dagCols">${cols.map(col=>`<div class="dagCol">${col.map(u=>{
       const st=unitState(u),ext=(u.requires||[]).filter(d=>!inSet.has(d))
       return `<div class="dagCardCell">${ext.length?`<div class="dagExtReqs">${ext.map(d=>`<a class="dagExtLink ${course.progress[d]===3?'done':''}" href="#lesson/${d}" title="Сначала пройти ${d}">← ${d}</a>`).join('')}</div>`:''}<a class="dagNode detailed state-${st}" data-unit="${u.id}" href="#lesson/${u.id}"><div class="row spread"><b>${u.id}</b><small>${st==='done'?'✓ Освоено':st==='ready'?'Можно начинать':'Сначала предыдущие'}</small></div><span>${esc(u.title)}</span><small class="muted">${dur(u.minutes)}</small></a></div>`
     }).join('')}</div>`).join('')}</div>`
     wireEdgeOverlay(board,edges)
   }
 }
 const overview=host.querySelector('.dagOverviewWrap'),boardWrap=host.querySelector('#dagBoardWrap')
 drawOverview();drawFilters();drawBoard()
 const position=history.state?.mapScroll
 if(position){
   overview.scrollLeft=position.overview
   boardWrap.scrollLeft=position.board
   window.scrollTo(0,position.y)
 }
 // A lesson link may be activated before the last scroll event is delivered.
 host.addEventListener('click',e=>{if(e.target.closest('a'))saveMapView()},true)
 const scope=new AbortController()
 window.addEventListener('hashchange',()=>scope.abort(),{once:true})
 window.addEventListener('scrollend',saveMapView,{capture:true,signal:scope.signal})
 window.addEventListener('pagehide',saveMapView,{signal:scope.signal})
}
function home(){
 let list=core(),done=list.filter(u=>course.progress[u.id]===3).length
 const changed=course.units.filter(u=>course.progress[u.id]===-1)
 let next=list.find(u=>course.progress[u.id]!==3&&u.requires.every(d=>course.progress[d]===3))||list[0]
 let modules=[...new Set(list.map(u=>u.id.slice(0,2)))]
 root.innerHTML=`<div class="wrap"><section class="hero"><div><div class="eyebrow">Интерактивный курс　 /　${modules.length} лекций</div><h1>Машинное обучение</h1><p>Меняйте данные, вычисляйте прогноз и проверяйте свои гипотезы на работающих моделях.</p><a class="btn" href="#lesson/${next.id}">${done===list.length?'Повторить':Object.keys(course.progress).length?'Продолжить':'Начать курс'}　${next.id}　→</a></div>${hero()}</section>
 ${changed.length?`<section class="panel section" id="changedLessons"><h2>Изменились условия проверки</h2>
 <p>Здесь собраны и начатые, и сданные ранее занятия. Прежние попытки остались в отчёте. Откройте занятие, чтобы посмотреть старый черновик и пройти новую проверку.</p>
 <details><summary>Нужна повторная проверка · ${changed.length}</summary>${changed.map(u=>line(u)).join('')}</details></section>`:''}
 <section class="panel section diagCard" id="diagCard">${diagCardHtml()}</section>
 <div class="row spread section"><h2>Основной курс</h2><div class="row"><small>${done} из ${list.length} · ${dur(list.reduce((t,v)=>t+v.minutes,0))}</small><a class="btn" href="#map">Карта курса</a><button id="routes">Маршруты по темам</button></div></div>
 <div class="grid">${modules.map((m,i)=>{
 let items=group(m),n=items.filter(u=>course.progress[u.id]===3).length
 return `<a class="card" href="#chapter/${m}"><div class="row spread"><span class="num">Лекция ${m}</span>${spark(i)}</div><h3>${items[0].module}</h3><div class="foot"><div class="row spread"><small>${items.length} зан. · ${dur(items.reduce((x,v)=>x+v.minutes,0))}</small><small>${n} / ${items.length}</small></div>${pct(n,items.length)}</div></a>`}).join('')}</div>
 <h2 class="section">Дополнительные занятия</h2><div class="grid">${['00','X','P'].map(m=>{
   const items=group(m),n=items.filter(u=>course.progress[u.id]===3).length,mins=items.reduce((x,v)=>x+v.minutes,0)
   return `<a class="card" href="${m==='P'?'#labs':'#chapter/'+m}"><div class="row spread"><span class="num">${m==='P'?'Лабораторные':m==='X'?'Углубление':'Старт · 00'}</span><small>${n} / ${items.length}</small></div><h3>${m==='P'?'Лабораторные работы':m==='X'?'Математика и углубление':m+' · '+items[0].module}</h3><div class="foot"><div class="row spread"><small>${items.length} ${m==='P'?'работ':'зан.'} · ${dur(mins)}</small><small>${items.length?Math.round(100*n/items.length):0}%</small></div>${pct(n,items.length)}</div></a>`
 }).join('')}</div>
 </div>`
 if(lastRead) $('.hero>div').insertAdjacentHTML('beforeend',`<a class="resume" href="${esc(lastRead)}">К открытому занятию ${unit(lastRead.split('/')[1]).id} ↩</a>`)
 if($('#openDiagnostic'))$('#openDiagnostic').onclick=openDiagnosticQuiz
 $('#routes').onclick=()=>modal('Тематические маршруты',Object.entries(course.routes).map(([k,v],i)=>`<details class="chapter"><summary>${k}</summary><p>${routeNotes[i]}</p>${v.split(' ').map(id=>line(unit(id),'lesson','#lesson/'+id+'/'+i)).join('')}</details>`).join(''))
}
function courseMap(){
 root.innerHTML=`<div class="wrap"><a href="#home">← Курс</a><section class="panel section dagSection" id="dagMap"></section></div>`
 renderDagSection($('#dagMap'))
}
function chapter(m){
 const items=group(m)
 root.innerHTML=`<div class="wrap"><a href="#home">← Курс</a><h1 class="section">${m==='P'?'Лабораторные работы':items[0].module}</h1><p>${m==='P'?'Выберите работу. На вкладке «Задание» разберите условие и пример. На вкладке «Код и отчёт» проверьте функцию и запишите результаты. Ссылки на занятия курса есть в начале обеих вкладок.':items[0].route==='core'?'В теории разберите примеры и иллюстрации. В практике вас ждут задания, вопросы на понимание и Python.':'Дополнительные занятия не влияют на результат основного курса.'}</p><div class="panel annotated">${items.map(u=>line(u)+(u.lead?`<p class="annotation">${inline(u.lead)}</p>`:'')).join('')}</div></div>`
 if(m==='X'){
   $('.annotated').insertAdjacentHTML('beforebegin','<p>Идите в порядке списка. Постоянные коды тем могут идти с пропусками. Тема <a href="#lesson/X.09">X.09 о CART и усечении деревьев</a> теперь входит в 05.07.</p>')
   all('.annotated .num').forEach((el,i)=>el.nextElementSibling.insertAdjacentHTML('afterbegin',`<small>${i+1} из ${items.length} · </small>`))
 }
}
function demos(){
 root.innerHTML=`<div class="wrap"><h1>Демонстрации преподавателя</h1><p>Демонстрация начинается с исходных настроек. Расчёты и изменения не сохраняются в профиле студента.</p>${lastRead?`<a class="btn" href="${esc(lastRead)}">← Вернуться к занятию ${unit(lastRead.split('/')[1]).id}</a>`:''}<p>Выберите тему для демонстрации.</p>
 ${[...new Set(course.units.map(u=>u.id.split('.')[0]))].map(m=>`<details class="chapter" ${group(m)[0].route==='core'?'open':''}><summary>${m} · ${group(m)[0].module}</summary>${group(m).map(u=>line(u,'demo')).join('')}</details>`).join('')}</div>`
}
function help(){
 root.innerHTML=`<div class="wrap">${lastRead?`<a href="${esc(lastRead)}">← Вернуться к занятию ${unit(lastRead.split('/')[1]).id}</a>`:''}<h1>Справочник</h1><div class="panel section"><h2>Работа с курсом</h2>
 <p>Основное занятие состоит из двух частей «Теория» и «Практика». Переключатель частей находится в верхней панели рядом с кнопками «Назад» и «Далее». «Далее» открывает следующее занятие. Список «Разделы занятия» в начале теории ведёт к нужному разделу и к интерактиву.</p>
 <p>В занятиях с интерактивом перед ним сказано, что показано на графике, и дано задание. Стрелки делают один шаг, «Пуск» проигрывает шаги подряд. Измените один параметр и нажмите «Сохранить результат», чтобы сравнить два состояния. Кнопка «Прогноз» предлагает угадать, как изменится показатель. Термин с пунктирным подчёркиванием открывает определение. Подсказка стоит у первого упоминания термина на странице.</p>
 <p>Сформулируйте ответ на вопрос в конце теории и раскройте «Сверить свой ответ». Практика начинается с тренировки. Запустите пример и измените параметр или решите короткую задачу до просмотра решения. Для зачёта выполните три задания и ответьте на все вопросы занятия. В отдельных занятиях третье задание требует запустить исправленную функцию. Вводите числа с точкой или запятой. Подсказки открываются по одной. «Проверить» даёт пояснение к одному ответу. Для записи результата нажмите «Проверить всё и сохранить результат». Внизу практики можно получить другой вариант и сохранить наблюдения для отчёта. </p>
 <p>В модуле 00 для зачёта занятия решите две разные обязательные задачи. Третья задача, вопросы и наблюдения добровольны. В углублениях ответьте на вопросы и запишите наблюдение.</p>
 <p>В разделе «Лабораторные» откройте нужную работу. На вкладке «Задание» изучите условие, на вкладке «Код и отчёт» проверьте функцию на новых данных и внесите измерения и выводы. В начале обеих вкладок есть блок «Теория к работе». Выберите тему, а после чтения нажмите «Вернуться к лабораторной» над заголовком занятия. Частично заполненную форму можно сохранить как черновик.</p>
 <p>В «Отчёте» выберите, включать ли контакты, ответы, код и результаты экспериментов. Предпросмотр обновится перед скачиванием. В разделе «Данные» можно сравнить запуски на выбранном наборе или скачать всю историю.</p>
 <p>В разделе «Курс» кнопка «Пройти диагностику» подскажет, с какого модуля начать, а «Карта курса» покажет, на какие занятия опирается каждое следующее. Все занятия открыты. Дополнительные занятия и лабораторные работы не влияют на результат основного курса. В «Содержании» можно найти занятие по номеру или по теме. В меню «Демонстрация» открывается отдельный режим для преподавателя.</p>
 <p>Редактор запускает локальный Python с правами вашего пользователя. Работайте только с понятным вам кодом. В настройках ⚙ доступны профиль, служебный журнал и выход. Для разбора сбоя выберите запуск, проверьте состав файла и нажмите «Скачать журнал». Передача только вручную. Для сдачи работы откройте «Отчёт». Файлы Python доступны в редакторе.</p>
 <h2>Словарь</h2><input id="search" placeholder="Например, отступ" aria-label="Поиск термина"><div id="terms"></div></div>
 <div class="panel"><h2>Данные и источники</h2>${Object.entries(course.sources).map(([id,s])=>`<p>${readingLink(id,course.references[id],esc)} · ${esc(s.license)}<br><small>${esc(s.change)}</small></p>`).join('')}<p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · <a href="https://creativecommons.org/publicdomain/zero/1.0/">CC0</a></p><h3>Компоненты программы</h3><p><a href="/notices">Уведомления</a> · <a href="/katex/LICENSE">KaTeX — вывод формул, лицензия библиотеки</a></p></div></div>`
 $('#search').oninput=()=>$('#terms').innerHTML=Object.entries(course.glossary).filter(row=>row.join(' ').toLowerCase().includes($('#search').value.toLowerCase())).map(([term,meaning])=>`<p><strong>${esc(term)}</strong>　${inline(meaning)}</p>`).join('')
 $('#search').oninput()
}
import {attachCheck} from './checkpoints.js'
import {selectReport,shownAnswers,composition,caseAssessment,caseSnapshot,caseAnswer,reportSection} from './report.js'
import {labPages,readLabSummary,summaryBlock,labForm,restoreLabDraft,validateLab} from './labforms.js'
async function remember(c=current){
 if(!c||c.demo||!c.state)return
 clearTimeout(saveTimer)
 // Wait for this tab's preceding write before choosing the base for a new one.
 while(c.remembering)if(await c.remembering===false)return false
 if(current!==c)return
 c.remembering=rememberNow(c)
 try{return await c.remembering}finally{c.remembering=null}
}
async function rememberNow(c){
 if(!await flushDraft(c)){if(c.conflict)compareDraft(c);else toast('Сначала сохраните черновик.');return false}
 if(c.experimentConflict){compareExperiment(c);return false}
 // Parameter previews and brush strokes may last longer than the autosave delay.
 const state=c.gesture?.before??c.state,key=JSON.stringify(state)
 try{
   const r=await call('remember',{state,owner:c.owner,stateVersion:c.stateVersion,stateEdited:key!==c.savedState},c)
   if(r.conflict){
     c.experimentConflict=r
     compareExperiment(c)
     return false
   }
   if(r.stateVersion){c.stateVersion=r.stateVersion;c.savedState=key}
 }catch(e){
   if(e.code!=='attempt_changed')toast('Не удалось сохранить состояние занятия. Повторите попытку.')
   return false
 }
}
let displayedEntry,displayedPosition=0,returningToEditor
const confirmDeparture=()=>uiConfirm('Несохранённый код','В редакторе есть несохранённый код. Перейти, оставив изменения в черновике?','Перейти')
async function visitLink(hash,state){
 const prev=current
 if(busy)return toast('Остановите программу перед переходом.')
 if(prev?.dirty&&!await confirmDeparture())return
 if(current!==prev)return
 history.pushState(state,'',hash)
 await navigate(prev)
}
// Confirm a fresh click before the browser appends an entry. Otherwise Cancel
// would leave two identical lesson entries and discard the Forward history.
document.addEventListener('click',e=>{
 if((!current?.dirty&&!busy)||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
 const link=e.target.closest('a[href^="#"]')
 if(!link||!link.hash||link.hash===location.hash||link.target||link.hasAttribute('download'))return
 e.preventDefault()
 void visitLink(link.hash,null)
})
function cancelNavigation(prev){
 // Back/Forward has already moved. Restore the live editor and leave the
 // destination's filter and scroll state intact, including without Navigation API.
 const destination=window.navigation?.currentEntry
 const delta=destination&&displayedEntry?.index>=0?
   displayedEntry.index-destination.index:displayedPosition-(history.state?.position??displayedPosition+1)
 if(delta){
   returningToEditor=prev
   history.go(delta)
 }else history.replaceState({...history.state,position:displayedPosition},'',prev.hash)
 viewsForBack=false
}
async function navigate(approved){
 if(!course)return
 if(returningToEditor){
   const restored=current===returningToEditor&&location.hash===current.hash
   returningToEditor=null
   if(restored){viewsForBack=false;return}
 }
 if(busy){toast('Остановите программу перед переходом.');return cancelNavigation(current)}
 let prev=current
 if(prev?.dirty&&prev!==approved&&!await confirmDeparture())return cancelNavigation(prev)
 const n=++navEpoch
 prev?.gesture?.cancel()
 stop();clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null;capture(prev)
 restoreReading=!!(lastRead===location.hash||prev?.labOrigin===location.hash||prev?.returnTo?.hash===location.hash||viewsForBack)
 viewsForBack=false
 if(prev&&await remember(prev)===false)return cancelNavigation(prev)
 if(navEpoch!==n)return
 let [where,key]=location.hash.slice(1).split('/')
 if((where==='lesson'||where==='demo')&&key==='X.09'){
   key='05.07'
   history.replaceState({...history.state,movedFrom:'X.09'},'','#'+where+'/'+key)
 }
 prev?.pyEditor?.destroy()
 current=null;serial++;dlg.close();root.className='';root.replaceChildren();window.scrollTo(0,0)
 // A return to a lab belongs to this history entry, not every later visit to the topic.
 const origin=history.state?.labOrigin
 const lab=origin?.startsWith('#lesson/')&&unit(origin.split('/')[1])
 const labOrigin=where==='lesson'&&lab?.lab_topics?.includes(key)?origin:null
 const {returnTo,restore}=history.state||{}
 const {mapChapter,mapScroll}=where==='map'&&history.state||{}
 displayedPosition=history.state?.position??displayedPosition+1
 history.replaceState({visited:true,position:displayedPosition,labOrigin,returnTo,restore,mapChapter,mapScroll,movedFrom:history.state?.movedFrom},'',location.href)
 displayedEntry=window.navigation?.currentEntry
 enter(location.hash||'#home')
 document.title='ML Course · Машинное обучение'
 const inLabs=where==='lesson'&&unit(key)?.route==='lab'||where==='chapter'&&key==='P'
 const section=inLabs?'labs':['cases','labs','demo','history','help'].includes(where)?where:'home'
 for(const a of all('header nav a')){
   const active=a.hash==='#'+section
   a.classList.toggle('active',active)
   if(active)a.setAttribute('aria-current','page')
   else a.removeAttribute('aria-current')
 }
 note('screen',{menu:$('header nav a[aria-current]')?.hash.slice(1),demo:where==='demo'})
 if(where!=='demo'&&document.fullscreenElement)await document.exitFullscreen()
 if(where==='cases')return applied(key)
 if(where==='labs')return chapter('P')
 if(where==='map')return courseMap()
 if(where==='chapter'&&group(key).length)return chapter(key)
 if(where==='demo'&&!key)return demos()
 if(where==='help')return help()
 if(where==='history')return report()
 if((where==='lesson'||where==='demo')&&unit(key))return openLesson(key,where==='demo')
 home()
}
window.onbeforeunload=e=>{if(current?.pending||current?.dirty||current?.experimentConflict||caseDrafts.size){e.preventDefault();e.returnValue=''}}
window.onpagehide=()=>{remember().catch(()=>{})}
let viewsForBack=false
window.addEventListener('popstate',e=>{viewsForBack=!!e.state?.visited})
window.onhashchange=navigate
function enlarge(e){
 const el=e.target.closest('.mathbox')
 if(el&&root.contains(el))modal('Формула','<div class="mathbox" style="font-size:1.25em;overflow:auto" tabindex="0">'+el.innerHTML+'</div>')
}
root.addEventListener('click',enlarge)
root.addEventListener('keydown',e=>{
 if(e.key==='Enter'&&e.target.closest('.mathbox')){e.preventDefault();enlarge(e)}
 if(e.key==='Escape'&&root.classList.contains('full')&&!document.fullscreenElement)$('#zoom').click()
})

const PLAY_ICONS={
 play:'<svg class="play-ico" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><polygon points="2,1 11,6 2,11" fill="currentColor"/></svg>',
 pause:'<svg class="play-ico" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="1" width="3" height="10" rx=".7" fill="currentColor"/><rect x="7" y="1" width="3" height="10" rx=".7" fill="currentColor"/></svg>',
 replay:'<svg class="play-ico" width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><path d="M11.5 7A4.5 4.5 0 1 1 10 3.7M10 1.5v2.7H7.3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
}
function playLabel(){
 const el=$('#play')
 if(!el)return
 const end=+$('#step').value>=+$('#step').max
 el.innerHTML=play?`${PLAY_ICONS.pause}<span>Пауза</span>`:end?`${PLAY_ICONS.replay}<span>Повтор</span>`:`${PLAY_ICONS.play}<span>Пуск</span>`
 el.title=play?'Приостановить':end?'Повторить с начала':'Воспроизвести шаги'
}
function stop(){clearInterval(play);play=null;playLabel()}
function disabled(b){busy=b;pythonBusy(b);for(let el of all('#codeActions button,#submit,[data-review],#another,[data-tab],#source'))el.disabled=b;if($('#halt'))$('#halt').disabled=!b}
function rerender(delay=90,keepView=false){
 const c=current
 if($('#liveBonus')){
   if($('#bonusDone'))$('#bonusDone').hidden=true
   if($('#bonusResult'))$('#bonusResult').textContent=''
   if($('#tryBonus'))$('#tryBonus').disabled=true
   if(c.bonusState){c.bonusState=null;saveDraft(c)}
 }
 clearTimeout(sceneTimer)
 sceneAbort?.abort();sceneAbort=null
 const n=++serial
 sceneTimer=setTimeout(async()=>{
    const controller=sceneAbort=new AbortController()
    try{
       const result=await call('scene',{state:c.state},c,{signal:controller.signal})
       if(sceneAbort===controller)sceneAbort=null
       if(serial!==n||current!==c)return
       showResult(c,result,keepView)
       if($('#liveBonus #tryBonus'))$('#tryBonus').disabled=false
    }catch(e){
       if(sceneAbort===controller)sceneAbort=null
       if(e.name==='AbortError')return
       if(serial===n){stop();c.state=structuredClone(c.scene.state);updateKnobs();toast(e.message);if($('#liveBonus #tryBonus'))$('#tryBonus').disabled=false}
    }
 },delay)
}
function updateKnobs(){
 const s=current.state
 for(let el of all('[data-key]')){
   const k=el.dataset.key;el.value=s.params[k]
   if(el.tagName==='INPUT')$('#val-'+k).value=num(+el.value)
 }
 const last=current.scene.stepLimit??current.unit.steps
 $('#step').max=last;$('#step').value=s.t;$('#stepNumber').textContent=s.t+' / '+last
 $('.player').hidden=last===0
 $('#play').disabled=last===0;$('#step').disabled=last===0
 playLabel()
 $('#previous').disabled=s.t===0;$('#next').disabled=s.t>=last
}
function move(t,manual=true,delay=0){
 if(manual)stop()
 current.state.t=Math.min(current.scene.stepLimit??current.unit.steps,Math.max(0,+t))
 const {sweep:key,controls,descending,steps}=current.unit
 if(key){
   const spec=controls[key],pos=descending?steps-current.state.t:current.state.t
   current.state.params[key]=+(spec[2]+pos*spec[4]).toFixed(9)
 }
 const values=current.scene.sweepValues
 if(values)current.state.params[values.key]=values.values[Math.min(current.state.t,values.values.length-1)]
 updateKnobs();rerender(delay)
}
const locked={
 'P.07':['labels','compare'],'07.02':['labels','compare'],'11.09':['mode','f','output']
}
function renderMetrics(c,s){
 const noStump=['adaboost','comboost'].includes(c.unit.engine)&&!s.metrics['Пней']
 const labels=c.unit.engine==='knn'?{'Решение':'Итог по всем k','Перевес A':'Итоговый перевес A'}:
   c.unit.id==='03.12'?{'Без штрафа':'Лучший w без штрафа','Минимум по w':'Лучший w со штрафом','Сумма':'Q при выбранном w'}:{}
 const pinAIdx=$('#pinA')?+$('#pinA').value:-1
 const pinBIdx=$('#pinB')?+$('#pinB').value:-1
 const baseMetrics=(c.pins.length&&pinBIdx===-1&&c.pins[pinAIdx]?.metrics)?c.pins[pinAIdx].metrics:c.initialMetrics
 $('#metrics').innerHTML=Object.entries(s.metrics).filter(([,v])=>!noStump||v!=null).map(([k,v])=>{
   const baseVal=baseMetrics?.[k]
   let deltaHtml=''
   if(typeof v==='number'&&Number.isFinite(v)&&typeof baseVal==='number'&&Number.isFinite(baseVal)){
     const diff=v-baseVal
     if(Math.abs(diff)>1e-12){
       const cls=diff>0?'up':'down',sign=diff>0?'+':'−'
       deltaHtml=`<span class="metricDelta ${cls}">было ${num(baseVal)} · Δ ${sign}${num(Math.abs(diff))}</span>`
     }else{
       deltaHtml=`<span class="metricDelta flat">база ${num(baseVal)} · Δ 0</span>`
     }
   }
   return `<div><small>${esc(labels[k]??k)}</small><strong>${num(v)}</strong>${deltaHtml}</div>`
 }).join('')
}
// Columns supplied to the exercise. A demonstration can mask derived cells
// without throwing away the input table or its row/point interactions.
const givenColumns={
 memorize:['№','x','Измерение'],tasks:['x₁','x₂','Класс'],errors:['x','y'],
 folds:['Блок','Обучение','Проверка'],robot:['Метка','Решение','Объектов'],
 metric:['Объект','x₁','x₂'],knn:['№','Класс','d'],cv:['№','Блок','Класс'],
 parzen:['№','Класс','d/h'],potentials:['№','Класс','γ'],nw:['x','y'],robust:['x','v','y'],
 sg_full:['Шаг','Объекты'],logistic_plane:['Объект','y'],softmax_ovr:['Класс','s'],
 roc_auc:['Балл','Факт'],linreg:['x','y'],svm:['№','y'],allocation:['w₁','w₂'],svr:['x','y'],
 rule:['Порог','p','n'],information:['Ветвь','A','B'],
 split_1d:['Порог','B слева','Слева','B справа','Справа'],
 bayes:['Класс','Априорная','Плотность'],naive:['Признак','P при A','P при B'],
 density:['x','h'],lda:['Класс','μ₁','μ₂','Σ₁₁','Σ₁₂','Σ₂₂'],lda_qda:['Класс','μ₁','μ₂','Σ₁₁','Σ₁₂','Σ₂₂'],
 lw_properties:['Расстояние','α_U','α_V','β','γ'],pca_digits:['j','λ_j'],
 voting:['№','I','II','III'],adaboost:['№','y','F','Вес до'],comboost:['№','y','F','Вес до'],
 gradient:['x','y','F'],mixture_steps:['Эксперт','Сдвиг','Наклон'],
 neuron:['x₁','x₂','Цель'],playground:['Слой','Нейронов'],backprop:['Параметр','Исходный'],
 conv:['Вход','Вес'],graph:['Узел','Вход'],memory:['t','Вход'],embedding:['Слово','Частота'],
 records:['Индекс','Ключ','Значение','Файл','Строки'],arrays:['Индекс','Было'],
 first_fit:['x','Исходный y','Переданный y','Часть'],least:['x','y'],platt:['Балл','p'],
 tree:['k','A слева','B слева','A справа','B справа'],svd:['№','s'],spike:['t','Вход'],
 duplicate_columns:['w₁','w₂'],image_lab:['Вход','Вес']
}
function drawExperiment(c,s){
 const view=c.plotView,angle=$('#angle')
 renderCharts($('#graphic'),s,c.unit.editable,c.unit.id,angle?+angle.value:undefined,++renderSeq,view)
 const names={main:'График',comparison:'Сравнение',inset:'Вставка'}
 const directions=['слева','справа','снизу','сверху']
 const message=view.exits.map(({slot,exits,outside})=>
   names[slot]+' · за границами '+exits.map(i=>directions[i]).join(', ')+' — '+outside.join(', ')+'.').join(' ')
 const notice=$('#plotNotice')
 const description=view.overview?'Обзор всего графика. Параметры опыта не изменились.':message
 if(notice.textContent!==description)notice.textContent=description
 $('#plotTools').hidden=!message&&!view.overview
 $('#plotFit').textContent=view.overview?'Вернуть масштаб':'Показать всё'
 $('#plotFit').setAttribute('aria-pressed',String(view.overview))
}
function showResult(c,s,keepView=false){
 const renderStart=performance.now()
 c.scene=s;c.state=structuredClone(s.state)
 if(c.pinScenes){
   const sk=JSON.stringify(s.state)
   c.pinScenes.delete(sk);c.pinScenes.set(sk,s)
   if(c.pinScenes.size>24)c.pinScenes.delete(c.pinScenes.keys().next().value)
 }
 c.compare?.()
 $('#modelTitle').textContent=s.title
 const [action,detail]=s.caption||frame(c.unit.engine,s)
 $('#frameTitle').textContent=action
 $('#frameDetail').textContent=detail
 const last=s.stepLimit??c.unit.steps
 $('#frameEnd').textContent=last===0?'Измените настройки под графиком.':s.state.t===last?'Последний шаг.':''
 const angle=$('#angle')
 if(!c.gesture&&!keepView)c.plotView.overview=false
 drawExperiment(c,s)
 if(angle)angle.oninput=()=>{$('#graphic .mesh').innerHTML=surface(c.scene,+angle.value)}
 $('#exportPic').hidden=!$('#graphic svg')
 all('#graphic .ribbon button[data-step]').forEach(el=>el.onclick=()=>move(+el.dataset.step))
 for(const el of all('[data-key]')){
   const k=el.dataset.key,p=s.state.params,engine=c.unit.engine
   if(k==='adapt'&&s.windowRank)el.options[1].textContent='До '+s.windowRank+'-го соседа'
   const hidden=(engine==='bandwidth'&&k==='k'&&!p.adapt)||
       (engine==='expert'&&s.state.t>0&&['a','b'].includes(k))||locked[c.unit.id]?.includes(k)||
       (engine==='generalize'&&p.task===1&&['n','noise','truth','sample','final'].includes(k))||
       (engine==='linreg'&&((p.view===0&&['rho','rank','lam'].includes(k))||(p.view===1&&['a','b','lam'].includes(k))||(p.view===2&&['a','b','rank'].includes(k))||(p.view===3&&['a','b','rank','lam'].includes(k))))||
       (engine==='pn_plane'&&p.mode===0&&['p1','n1','p2','n2'].includes(k))||
       (['optimize','lr_schedule'].includes(engine)&&['noise','batch'].includes(k)&&![1,2,3].includes(p.mode))||
       (engine==='memory'&&((!p.mode&&k==='f')||(p.mode!==2&&k==='reset')||(p.mode!==1&&k==='output')))||
       (['deep','dropout'].includes(engine)&&((p.kind!==3&&k==='slope')||(!p.train&&k==='drop')))||
       (engine==='density'&&p.adapt&&k==='h')||
       (engine==='multi'&&p.mode===0&&['a','b','c'].includes(k))||
       (['adaboost','comboost'].includes(engine)&&p.kind!==1&&['lo','hi'].includes(k))||
       (engine==='robust'&&p.mode!==2&&k==='q')||
       (engine==='svm'&&p.line===0&&['angle','bias'].includes(k))||
       (engine==='quadratic'&&((p.kind!==3&&k==='degree')||(p.kind<2&&k==='gamma')))||
       (engine==='conv'&&(p.source?k==='pixel':k==='digit'))||
       (engine==='logistic_plane'&&!p.mode&&k==='y')||
       (engine==='embedding'&&(p.part?['window','target','eta']:['neg','rate']).includes(k))||
       (engine==='semi'&&!p.mode&&['target','subgroup'].includes(k))||
       (engine==='folds'&&p.mode===1&&k==='blocks')||
       (engine==='tasks'&&((p.kind!==0&&k==='theta')||(p.kind!==3&&k==='k')))
   el.closest('label').hidden=Boolean(hidden)
 }
 const more=$('#moreKnobs')
 if(more){
   const vis=more.querySelectorAll('label:not([hidden])').length
   more.hidden=vis===0
   const badge=more.querySelector('summary small')
   if(badge)badge.textContent=vis?`(${vis})`:''
 }
 $('#settingsTitle').textContent=all('#knobs label:not([hidden]),#moreKnobsList label:not([hidden])').length?'Настройки интерактива':'Результат шага'
 const noStump=['adaboost','comboost'].includes(c.unit.engine)&&!s.metrics['Пней']
 renderMetrics(c,s)
 $('#formula').innerHTML=box(s.formula)
 $('#explain').textContent=s.summary
 const count=c.unit.engine==='backprop'?Math.max(2,s.state.t):s.columns.length
 const visible=row=>noStump?[...row.slice(0,4),row===s.columns?'Начальный вес':row.at(-1)]:c.unit.engine==='robust'&&![1,4].includes(s.state.params.mode)?[row[0],row[2],row[3],row[5]]:c.unit.engine==='memory'&&s.state.params.mode!==1?row.filter((_,i)=>i!==2):row.slice(0,count)
 const conceal=c.demo&&$('#conceal')
 if(conceal)conceal.hidden=!(Object.keys(s.metrics).length||s.summary||s.formula||s.rows.length)
 const inputs=conceal?(givenColumns[c.unit.engine]||[]):null
 $('#computation').innerHTML=(s.rows.length?table(visible(s.columns),s.rows.map(visible),s.activeRow??s.active,inputs):'')+(s.corpus?'<p>'+s.corpus.map(esc).join(' · ')+'</p>':'')
 if(s.historyTable?.rows.length){
    const h=s.historyTable
    $('#computation').insertAdjacentHTML('beforeend','<h3>'+esc(h.title)+'</h3>'+table(h.columns,h.rows,h.active??h.rows.length-1))
 }
 $('#tablePanel').hidden=!!s.preview||(!s.rows.length&&!s.corpus&&!s.historyTable)
 updateKnobs()
 for(const data of all('#computation .scroll')){
   const row=data.querySelector('tr.active')
   if(row){
     const reveal=()=>{data.scrollTop=Math.max(0,row.getBoundingClientRect().top-data.getBoundingClientRect().top+data.scrollTop-100)}
     if(data.clientHeight)reveal()
     else requestAnimationFrame(reveal)
   }
 }
 const linked=s.activeRow==null&&s.points?.length===s.rows.length
 if(linked)for(let el of all('#computation .scroll:first-of-type tr[data-i]')){
   el.onmouseenter=()=>highlight(s.rowPoints?.[el.dataset.i]??+el.dataset.i)
   el.onmouseleave=()=>highlight(-1)
 }
 function highlight(i){
   if(!s.clusterMode)all('#graphic [data-slot="main"] .dot').forEach((el,j)=>{el.style.strokeWidth=i===j?4:'';el.style.stroke=i===j?'#0c1826':''})
 }
 if(s.network?.playground){
   all('#graphic .net-node[data-flat-id]').forEach(g=>{
     const pick=()=>{
       stop()
       const id=Number(g.dataset.flatId),param=s.network.neuronParam||'neuron'
       c.state.params[param]=c.state.params[param]===id?-1:id
       updateKnobs();rerender(0)
     }
     g.onclick=pick
     g.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pick()}}
   })
   all('#graphic .net-features [data-toggle-key]').forEach(btn=>{
     btn.onclick=()=>{
       stop()
       const k=btn.dataset.toggleKey
       c.state.params[k]=c.state.params[k]?0:1
       updateKnobs();rerender(0)
     }
   })
 }
 if(s.outputBox){
   const outMat=$('#graphic [data-output-matrix]')
   if(outMat)outMat.querySelectorAll('tr').forEach((tr,r)=>tr.querySelectorAll('td').forEach((td,col)=>{
     td.classList.add('output-cell');td.tabIndex=0;td.title='Выбрать это окно'
     td.onclick=()=>{const ncols=tr.querySelectorAll('td').length;move(r*ncols+col,true,0)}
     td.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();td.click()}}
   }))
 }
 if(s.pixelEditor){
    const tables=all('#graphic .matrix table')
    if(tables[0]){
      const t0=tables[0]
      t0.querySelectorAll('td').forEach((cell,j)=>{
        cell.classList.add('pixel','pixel-brush');cell.dataset.pixelId=String(j)
        cell.tabIndex=0;cell.title='Нажмите или проведите кистью, чтобы переключить пиксель'
        cell.onkeydown=e=>{
          if(e.key==='Enter'||e.key===' '){
            e.preventDefault();stop()
            const curVal=Number(cell.textContent.replace(',','.'))||0,nextVal=curVal>0.5?0:1
            c.undo.push(structuredClone(c.state));$('#undo').disabled=false
            c.state.edits[j]=[nextVal,0,0];rerender(0)
          }
        }
      })
      t0.onpointerdown=e=>{
        const cell=e.target.closest('td.pixel-brush')
        if(!cell||c.gesture||e.button!==0||!e.isPrimary)return
        const curVal=Number(cell.textContent.replace(',','.'))||0,paintVal=curVal>0.5?0:1
        const painted=new Map()
        const paint=td=>{
          if(painted.has(td))return
          painted.set(td,[td.textContent,td.style.background])
          td.textContent=num(paintVal)
          td.style.background=paintVal?'#69caa5c8':'#69caa514'
        }
        trackGesture(c,t0,e,ev=>{
          const hit=document.elementFromPoint(ev.clientX,ev.clientY)?.closest('td.pixel-brush')
          if(hit&&t0.contains(hit))paint(hit)
        },()=>{
          c.undo.push(structuredClone(c.state));$('#undo').disabled=false
          for(const td of painted.keys())c.state.edits[td.dataset.pixelId]=[paintVal,0,0]
          rerender(0)
        },()=>{
          for(const [td,[label,background]] of painted){
            td.textContent=label;td.style.background=background
          }
        })
        paint(cell)
      }
    }
    if(tables[1]){
      tables[1].querySelectorAll('td').forEach((cell,j)=>{
        const id=49+j
        cell.classList.add('pixel');cell.tabIndex=0;cell.title='Изменить значение ядра'
        cell.onclick=async()=>{
          const input=await uiPrompt('Коэффициент ядра','Введите коэффициент от −9 до 9',cell.textContent,val=>{
            const v=Number(val.replace(',','.'))
            return(!Number.isFinite(v)||v<-9||v>9)?'Введите число от −9 до 9':''
          })
          if(input==null)return
          const value=Number(input.replace(',','.'))
          stop();c.undo.push(structuredClone(c.state));$('#undo').disabled=false
          c.state.edits[id]=[value,0,0];rerender(0)
        }
        cell.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();cell.click()}}
      })
    }
 }
 attachPlotGestures(c,s)
 if(linked)all('#graphic [data-slot="main"] .dot').forEach((el,i)=>{
   const j=s.rowPoints?s.rowPoints.indexOf(i):i
   const row=$('#computation tr[data-i="'+j+'"]')
   el.onmouseenter=()=>row?.classList.add('active')
   el.onmouseleave=()=>{if(j!==s.active)row?.classList.remove('active')}
 })
 clearTimeout(saveTimer)
 saveTimer=setTimeout(()=>remember(c),600)
 note('render',{unit:c.unit.id,step:s.state.t,ms:Math.round(performance.now()-renderStart),shown:c===current})
}
// One pointer owns a gesture. A cancelled event may have no useful coordinates.
// In particular, never turn (0,0) from pointercancel into a corner of the graph.
function trackGesture(c,node,event,onMove,onRelease,cleanup){
 event.preventDefault()
 stop()
 const id=event.pointerId,before=structuredClone(c.state)
 const wrap=node.closest('.plot-wrap')
 if(wrap){wrap._dragging=true;wrap._hideCrosshair?.()}
 // In overview a live preview can change the data extent. Hold every panel's
 // coordinate frame until release, so the pointer stays over the same value.
 if(c.plotView.overview){
   c.plotView.frozen=new Map(all('#graphic .plot-wrap').filter(w=>w._plotMeta)
     .map(w=>[w.dataset.slot,w._plotMeta.bounds.slice(0,4)]))
 }
 // Invalidate pending responses from the previous edit before capturing this one.
 clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null
 const seq=++serial
 const controller=new AbortController()
 const listen=(type,fn)=>window.addEventListener(type,fn,{capture:true,signal:controller.signal})
 const finish=release=>{
   controller.abort()
   c.gesture=null
   delete c.plotView.frozen
   if(wrap)wrap._dragging=false
   if(node.hasPointerCapture(id))node.releasePointerCapture(id)
   cleanup?.()
   if(c!==current)return
   // A tap or cancellation must not swallow a pending slider update.
   const pending=JSON.stringify(before)!==JSON.stringify(c.scene.state)
   if(release){
     onRelease(release)
     if(seq===serial&&pending)rerender(0)
   }else if(seq!==serial||pending){
     c.state=before
     updateKnobs()
     rerender(0,true)
   }
 }
 const cancel=()=>finish(null)
 c.gesture={before,cancel}
 node.setPointerCapture(id)
 listen('pointermove',e=>{if(e.pointerId===id)node.isConnected?onMove?.(e):cancel()})
 listen('pointerup',e=>{if(e.pointerId===id)finish(node.isConnected?e:null)})
 listen('pointercancel',e=>{if(e.pointerId===id)cancel()})
 listen('lostpointercapture',e=>{if(e.pointerId===id)cancel()})
 listen('blur',e=>{if(e.target===window)cancel()})
 listen('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();cancel()}})
}
function attachPlotGestures(c,s){
 const quantize=(k,val)=>{
   const spec=c.unit.controls[k]
   if(!spec)return val
   if(spec.length===3)return Math.min(spec[2].length-1,Math.max(0,Math.round(val)))
   const [,,lo,hi,step]=spec
   const v=Math.min(hi,Math.max(lo,lo+step*Math.round((val-lo)/step)))
   return step===1?Math.round(v):+v.toFixed(9)
 }
 const setParam=(k,val)=>{
   const v=quantize(k,val)
   c.state.params[k]=v
   if(c.unit.sweep===k){
     const [,,lo,,step]=c.unit.controls[k]
     const pos=Math.round((v-lo)/step)
     c.state.t=c.unit.descending?c.unit.steps-pos:pos
   }
 }
 const applyGrid=(spec,xVal,delay)=>{
   if(typeof spec==='string'){
     if(spec==='__t__')move(Math.round(xVal),true,delay)
     else{setParam(spec,xVal);updateKnobs();rerender(delay)}
   }else if(spec&&typeof spec==='object'){
     if(spec.log10){
       setParam(spec.param,Math.pow(10,xVal));updateKnobs();rerender(delay)
     }else if(Array.isArray(spec.values)&&spec.values.length){
       let best=0,bestD=Infinity
       for(let i=0;i<spec.values.length;i++){const d=Math.abs(spec.values[i]-xVal);if(d<bestD){bestD=d;best=i}}
       if(spec.param==='__t__')move(best,true,delay)
       else{setParam(spec.param,spec.values[best]);updateKnobs();rerender(delay)}
     }
   }
 }
 const modeSelect=$('#editMode')
 const canEdit=$('#graphic [data-slot="main"] svg.edit')&&s.points?.length&&s.editableCount!==0&&!s.pointDragParams
 $('#editRow').hidden=!canEdit&&!s.pixelEditor
 modeSelect.hidden=!canEdit
 if(canEdit){
   const flip=s.dotAction==='flip'
   const options=[['move',flip?'Сменить метку':'Двигать точки'],['A',s.regression?'Добавить точку':'Добавить A']]
   if(!s.regression)options.push(['B','Добавить B'])
   if(!s.regression&&!flip)options.push(['swap',s.clusterMode?'Сменить эталонную метку':'Сменить класс'])
   options.push(['drop','Убрать точку'])
   if(s.clusterMode)s.centers.forEach((v,j)=>options.push(['center'+j,'Задать центр '+(j+1)]))
   const choice=modeSelect.value
   modeSelect.replaceChildren(...options.map(([key,label])=>new Option(label,key)))
   if(options.some(([key])=>key===choice))modeSelect.value=choice
 }
 for(const wrap of all('#graphic .plot-wrap')){
   const svgEl=wrap.querySelector('svg.plot'),meta=wrap._plotMeta
   if(!svgEl||!meta)continue
   const sub=meta.sub
   const pos=event=>{
     const bounds=meta.bounds
     const u=new DOMPoint(event.clientX,event.clientY).matrixTransform(svgEl.getScreenCTM().inverse())
     return [bounds[0]+(bounds[1]-bounds[0])*Math.max(0,Math.min(1,(u.x-bounds[4])/bounds[5])),bounds[2]+(bounds[3]-bounds[2])*Math.max(0,Math.min(1,(bounds[6]-u.y)/bounds[7]))]
   }
   const isMainEdit=wrap.dataset.slot==='main'&&canEdit
   svgEl.onpointerdown=event=>{
     if(c.gesture||event.button!==0||!event.isPrimary)return
     const lh=event.target.closest('.line-handle')
     const rh=event.target.closest('.radius-handle')
     const ch=event.target.closest('.cursor-hit,.cursor-grip')
     const fh=event.target.closest('.focus-handle')
     const dot=event.target.closest('.dot')
     const mode=isMainEdit?$('#editMode').value:null
     const startDrag=(onMove,onUp,cleanup)=>trackGesture(c,svgEl,event,onMove,onUp,cleanup)
     const selectPoint=i=>{
       const spec=sub.dotParam
       if(!spec)return
       const map=spec.map??sub.dotMap
       const idx=map?map[i]:i
       if(idx!=null)applyGrid(spec.map?spec.param:spec,idx,0)
     }
     if(lh&&sub.lineHandles){
       const hIdx=+lh.dataset.handle,cfg=sub.lineHandles
       const other=hIdx===0?cfg.p2:cfg.p1
       const applyLine=(e,delay)=>{
         const cur=pos(e),q1=hIdx===0?cur:other,q2=hIdx===0?other:cur
         // Draw the two handles from the actual quantized line on every preview.
         // Raw cursor pixels may be outside the chart or outside parameter limits.
         if(Math.hypot(q2[0]-q1[0],q2[1]-q1[1])<1e-8)return
         if(cfg.kind==='normal_bias'){
           const dx=q2[0]-q1[0],dy=q2[1]-q1[1],len=Math.hypot(dx,dy)||1
           let wx=-dy/len,wy=dx/len
           if(wx<0){wx=-wx;wy=-wy}
           setParam(cfg.params[0],Math.atan2(wy,wx)*180/Math.PI)
           setParam(cfg.params[1],-(wx*q1[0]+wy*q1[1]))
         }else{
           const dx=Math.abs(q2[0]-q1[0])<1e-4?(q2[0]>=q1[0]?1e-4:-1e-4):(q2[0]-q1[0])
           const sl=(q2[1]-q1[1])/dx
           setParam(cfg.params[0],sl);setParam(cfg.params[1],q1[1]-sl*q1[0])
         }
         if(cfg.activate)for(const [ak,av] of Object.entries(cfg.activate))setParam(ak,av)
         updateKnobs();rerender(delay)
       }
       startDrag(e=>applyLine(e,45),e=>applyLine(e,0));return
     }
     if(rh&&sub.radiusParam&&sub.radiusCenter){
       const [cx,cy]=sub.radiusCenter
       const applyRad=(e,delay)=>{
         const [px,py]=pos(e),r=Math.hypot(px-cx,py-cy)
         setParam(sub.radiusParam,r);updateKnobs();rerender(delay)
       }
       startDrag(e=>applyRad(e,45),e=>applyRad(e,0));return
     }
     if(ch&&sub.cursorParam){
       const applyCur=(e,delay)=>{
         applyGrid(sub.cursorParam,pos(e)[0],delay)
       }
       startDrag(e=>applyCur(e,45),e=>applyCur(e,0));return
     }
     if(fh&&sub.focusParam){
       const applyFocus=(e,delay)=>{
         const [px,py]=pos(e)
         if(Array.isArray(sub.focusParam)){setParam(sub.focusParam[0],px);setParam(sub.focusParam[1],py);updateKnobs();rerender(delay)}
         else applyGrid(sub.focusParam,px,delay)
       }
       startDrag(e=>applyFocus(e,45),e=>applyFocus(e,0));return
     }
     const editPoint=(id,value,center=false)=>{
       c.undo.push(structuredClone(c.state));$('#undo').disabled=false
       if(center)c.state.t=0
       c.state.edits[id]=value
       rerender(0)
     }
     if(isMainEdit&&(mode==='A'||mode==='B'||mode.startsWith('center'))){
       const ids=sub.ids||sub.points.map((_,k)=>k)
       const center=mode.startsWith('center')
       // 01.05 appends read-only validation points (1000+) after the training set.
       // Reserve all possible training rows so changing n cannot replace a new point.
       const limit=ids[sub.editableCount]??Infinity
       const reserved=sub.reservedIds??(limit<Infinity?c.unit.controls.n?.[3]??0:0)
       const used=[...ids,...Object.keys(c.state.edits).map(Number)].filter(i=>i<limit)
       const id=center?-1-Number(mode.slice(6)):1+Math.max(reserved-1,...used)
       if(id>=limit)return toast('Добавить точку нельзя. Удалите лишние правки.')
       return startDrag(null,e=>editPoint(id,[...pos(e),Number(mode==='B')],center))
     }
     if(dot){
       const i=+dot.dataset.point
       if(sub.pointDragParams&&i<(sub.pointDragParams.params?.length||0)){
         const cfg=sub.pointDragParams,[pxKey,pyKey]=cfg.params[i]
         const applyPt=(e,delay)=>{
           const [px,py]=pos(e)
           setParam(pxKey,px);setParam(pyKey,py)
           if(cfg.activate)for(const [ak,av] of Object.entries(cfg.activate))setParam(ak,av)
           updateKnobs();rerender(delay)
         }
         startDrag(e=>applyPt(e,45),e=>applyPt(e,0));return
       }
       if(sub.dotAction==='flip'&&(!isMainEdit||mode==='move')){
         const pt=sub.points[i]
         return startDrag(null,()=>editPoint(sub.ids?.[i]??i,[pt[0],pt[1],1-pt[2]]))
       }
       if(isMainEdit){
         let point=sub.points[i]
         if(sub.clusterMode&&point)point=[point[0],point[1],sub.originalLabels[i]]
         const id=sub.ids?.[i]??i
         if(sub.editableCount!=null&&i>=sub.editableCount){
           if(mode==='move'&&sub.dotParam)startDrag(null,()=>selectPoint(i))
           return
         }
         if(mode==='drop'&&point){
           const editableTotal=sub.editableCount??sub.points.length
           if(editableTotal>2)startDrag(null,()=>editPoint(id,null))
           return
         }
         if(mode==='swap'&&point)return startDrag(null,()=>editPoint(id,[point[0],point[1],1-point[2]]))
         if(mode==='move'&&point){
           const sx=event.clientX,sy=event.clientY;let moved=false
           const circle=document.createElementNS('http://www.w3.org/2000/svg','circle')
           circle.setAttribute('r',7);circle.setAttribute('fill',color(point[2]));circle.style.display='none';svgEl.append(circle)
           startDrag(e=>{
             if(!moved&&Math.hypot(e.clientX-sx,e.clientY-sy)>=4){moved=true;circle.style.display=''}
             if(moved){
               const [x,y]=pos(e)
               circle.setAttribute('cx',meta.X(x));circle.setAttribute('cy',meta.Y(y))
             }
           },e=>{
             if(moved)editPoint(id,[...pos(e),point[2]])
             else selectPoint(i)
           },()=>circle.remove())
           return
         }
       }else if(sub.dotParam){
         return startDrag(null,()=>selectPoint(i))
       }
     }
     if(sub.clickStart){
       const applyStart=(e,delay)=>{const [px,py]=pos(e);setParam(sub.clickStart[0],px);setParam(sub.clickStart[1],py);updateKnobs();rerender(delay)}
       startDrag(e=>applyStart(e,45),e=>applyStart(e,0));return
     }
     if(sub.focusParam&&(!isMainEdit||mode==='move')){
       const applyFocus=(e,delay)=>{
         const [px,py]=pos(e)
         if(Array.isArray(sub.focusParam)){setParam(sub.focusParam[0],px);setParam(sub.focusParam[1],py);updateKnobs();rerender(delay)}
         else applyGrid(sub.focusParam,px,delay)
       }
       startDrag(e=>applyFocus(e,45),e=>applyFocus(e,0));return
     }
     if(wrap.dataset.slot==='comparison'&&sub.cursorParam){
       const applyCur=(e,delay)=>applyGrid(sub.cursorParam,pos(e)[0],delay)
       startDrag(e=>applyCur(e,45),e=>applyCur(e,0))
     }
   }
 }
}
function controls(c){
 $('#plotFit').onclick=()=>{
   if(c.gesture)return
   stop()
   c.plotView.overview=!c.plotView.overview
   drawExperiment(c,c.scene)
   attachPlotGestures(c,c.scene)
 }
 const u=c.unit,lockedKeys=locked[u.id]||[],entries=Object.entries(u.controls)
 const unlocked=entries.filter(([k])=>!lockedKeys.includes(k)),lockedEntries=entries.filter(([k])=>lockedKeys.includes(k))
 const primary=unlocked.slice(0,3),secondary=[...unlocked.slice(3),...lockedEntries]
 const mkLabel=([k,a])=>`<label>${esc(a[0])} ${a.length===3?`<select data-key="${k}">${a[2].map((x,i)=>`<option value="${i}">${esc(x)}</option>`).join('')}</select>`:`<output id="val-${k}"></output><input data-key="${k}" type="range" min="${a[2]}" max="${a[3]}" step="${a[4]}">`}</label>`
 $('#knobs').innerHTML=primary.map(mkLabel).join('')
 $('#moreKnobsList').innerHTML=secondary.map(mkLabel).join('')
 $('#moreKnobs').hidden=!secondary.length
 for(let el of all('[data-key]'))el.oninput=()=>{
    stop()
    if(c.scene.clusterMode&&el.dataset.key==='start')for(let j=1;j<=5;j++)delete c.state.edits[-j]
    if(c.scene.pixelEditor){
      if(el.dataset.key==='pixel')delete c.state.edits[24]
      if(el.dataset.key==='kind')for(let i=49;i<58;i++)delete c.state.edits[i]
    }
    c.state.params[el.dataset.key]=Number(el.value);updateKnobs();rerender(el.tagName==='SELECT'?0:90)
 }
 $('#step').oninput=e=>move(e.target.value,true,90)
 $('#previous').onclick=()=>move(c.state.t-1)
 $('#next').onclick=()=>move(c.state.t+1)
 $('#play').onclick=()=>{
   if(play)return stop()
   if(c.state.t>=(c.scene.stepLimit??u.steps))move(0)
   const tick=()=>{
     if(c.state.t>=(c.scene.stepLimit??u.steps))return stop()
     if(c.state.t===c.scene.state.t)move(c.state.t+1,false)
   }
   play=setInterval(tick,Number($('#speed').value));playLabel()
   $('#speed').onchange=()=>{if(play){clearInterval(play);play=setInterval(tick,Number($('#speed').value))}}
 }
 $('#reset').onclick=()=>{stop();if($('#angle'))$('#angle').value=VIEW_ANGLE;c.state=structuredClone(c.initial);c.undo=[];$('#undo').disabled=true;updateKnobs();rerender(0)}
 $('#undo').onclick=()=>{if(c.undo.length){c.state=c.undo.pop();rerender(0)}$('#undo').disabled=!c.undo.length}
 $('#zoom').onclick=()=>{
   const before=scrollY
   const full=root.classList.toggle('full'),lab=$('.lab')
   $('#zoom').textContent=full?'Вернуться к тексту':'Крупнее'
   if(full){
     c.readY=before;c.placeholder=document.createComment('place')
     lab.before(c.placeholder);$('.study').append(lab);lab.scrollIntoView({block:'start'})
   }else{c.placeholder.replaceWith(lab);scrollTo(0,c.readY)}
   $('#zoom').focus({preventScroll:true})
 }
 $('#exportData').onclick=()=>download(u.id+'-experiment.json',JSON.stringify({...c.scene,unit:u.id,version:course.version},null,2))
 $('#importData').onclick=()=>$('#importFile').click()
 $('#importFile').onchange=async e=>{
   const f=e.target.files[0];if(!f)return
   e.target.value=''
   if(f.size>4000000)return toast('Выберите JSON одного эксперимента.')
   const before=serial
   c.importFile=f
   let record
   try{record=JSON.parse(await f.text())}catch{if(current===c&&c.importFile===f)toast('Некорректный JSON.');return}
   if(c!==current||c.importFile!==f||serial!==before)return
   if(record?.unit!==u.id||!record.state)return toast('Нужны данные этого занятия.')
   // Imports and slider previews compete for the same scene. Invalidate
   // older responses even if the request has already left the network.
   stop();clearTimeout(sceneTimer);sceneAbort?.abort()
   const n=++serial,controller=sceneAbort=new AbortController()
   try{
     const s=await call('scene',{state:record.state},c,{signal:controller.signal})
     if(c!==current||serial!==n)return
     c.undo.push(c.state);$('#undo').disabled=false;showResult(c,s)
     toast(record.version===course.version?'Настройки восстановлены':'Другая версия. Сверьте результат.')
   }catch(error){
     if(c===current&&serial===n&&error.name!=='AbortError'){
       c.state=structuredClone(c.scene.state);updateKnobs();toast(error.message)
     }
   }finally{if(sceneAbort===controller)sceneAbort=null}
 }
 $('#exportPic').onclick=()=>{
   let item=$('#graphic svg')
   if(!item)return toast('Для этой таблицы доступна выгрузка данных.')
   const copy=item.cloneNode(true);copy.setAttribute('xmlns','http://www.w3.org/2000/svg')
   download(u.id+'.svg',copy.outerHTML,'image/svg+xml')
 }
 $('#pin').onclick=async()=>{
   let label=await uiPrompt('Сохранить результат','Как назвать результат?',`Результат ${c.pins.length+1}`,v=>v.trim()?'':'Введите название результата')
   if(!label)return
   label=label.trim()
   if(c.pinScenes)c.pinScenes.set(JSON.stringify(c.scene.state),c.scene)
   if(c.demo)c.pins.unshift({label,state:structuredClone(c.scene.state),metrics:c.scene.metrics})
   else c.pins=(await call('pin',{label,state:c.scene.state})).pins
   pins(c);toast('Состояние и результаты сохранены')
 }
 pins(c)
}
function sameResult(a,b){
 return Object.keys(a.metrics).every(k=>Object.hasOwn(b.metrics,k)&&num(a.metrics[k])===num(b.metrics[k]))
}
function pins(c){
 const box=$('#pins')
 box.hidden=!c.pins.length
 box.innerHTML=`<h3>Сравнение</h3><div class="row"><select id="pinA" aria-label="Первый результат"></select><select id="pinB" aria-label="Второй результат"></select><button id="recover">Восстановить первый</button><button id="unpin">Удалить первый</button></div><div id="pinCharts" class="pinCompare"></div><div id="differences"></div>`
 if(!c.pins.length)return
 const options=c.pins.map((p,i)=>`<option value="${i}">${esc(p.label)}</option>`).join('')
 $('#pinA').innerHTML=options;$('#pinB').innerHTML='<option value="-1">Текущий</option>'+options
 let compareEpoch=0
 const iso=isIsometric(c.unit.id)
 const miniPlot=(sc,view)=>cartesian(sc,false,iso,view)||charts(sc,false,c.unit.id)
 const resolveScene=async(pin,isCurrent)=>{
   if(isCurrent)return c.scene
   if(pin.archived)return null
   const key=JSON.stringify(pin.state)
   if(c.pinScenes?.has(key))return c.pinScenes.get(key)
   try{
     const sc=await call('scene',{state:pin.state},c)
     c.pinScenes?.set(key,sc)
     return sc
   }catch{return null}
 }
 const compare=async()=>{
   const mine=++compareEpoch
   let a=c.pins[+$('#pinA').value],b=c.pins[+$('#pinB').value]||c.scene,bIsCur=$('#pinB').value==='-1'
   if(!a||!b)return
   $('#differences').innerHTML=table(['Показатель',a.label,b.label||'Текущий'],[...Object.keys(a.metrics).map(k=>[k,a.metrics[k],b.metrics[k]]),...Object.keys(a.state.params).map(k=>[c.unit.controls[k]?.[0]??k,a.state.params[k],b.state.params[k]])])
   if(c.scene)renderMetrics(c,c.scene)
   const [sa,sb]=await Promise.all([resolveScene(a,false),resolveScene(b,bIsCur)])
   if(mine!==compareEpoch||c!==current||!$('#pinCharts'))return
   if(!sa||!sb){$('#pinCharts').innerHTML='';return}
   let sbOverlay=sb
   const shareAxes=!sa.diagram&&!sb.diagram&&sa.lines?.length&&sb.lines?.length&&(!sa.axes||!sb.axes||(sa.axes[0]===sb.axes[0]&&sa.axes[1]===sb.axes[1]))
   if(shareAxes){
     sbOverlay={...sb,lines:[...sb.lines,...sa.lines.map(l=>({...l,label:`${a.label}: ${l.label}`,dashed:true}))]}
   }
   const shared=shareAxes?snapshotView(sa,sb,iso):undefined
   $('#pinCharts').innerHTML=`<div class="pinCard"><h4>${esc(a.label)}</h4>${miniPlot(sa,shared)}</div><div class="pinCard"><h4>${esc(b.label||'Текущий')}${shareAxes?' · с пунктиром первого':''}</h4>${miniPlot(sbOverlay,shared)}</div>`
 }
 $('#pinA').onchange=$('#pinB').onchange=compare
 $('#recover').onclick=async()=>{
   stop();clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null
   const n=++serial,pin=c.pins[+$('#pinA').value]
   if(pin.archived)return toast('Снимок из другой версии. Доступны исходные значения в таблице.')
   const result=await call('scene',{state:pin.state},c)
   if(c!==current||n!==serial)return
   showResult(c,result)
   if(!sameResult(pin,result))toast('Интерактив обновлён. На графике новый расчёт, в сравнении остались сохранённые числа.')
 }
 $('#unpin').onclick=async()=>{
   const idx=+$('#pinA').value,pin=c.pins[idx]
   if(!pin)return
   if(!(await uiConfirm('Удалить результат',`Удалить сохранённый результат «${pin.label}» из сравнения?`,'Удалить')))return
   if(c.demo)c.pins.splice(idx,1)
   else c.pins=(await call('unpin',{id:pin.id},c)).pins
   pins(c)
   if(c.scene)renderMetrics(c,c.scene)
   toast('Сохранённый результат удалён')
 }
 c.compare=compare;compare()
}
const routeNotes=[
 'Объект задаётся вектором признаков. Сначала измерим расстояния, затем свяжем расстояние до плоскости с шириной разделяющей полосы.',
 'Средний риск — средняя потеря на объектах. При логистической потере оптимизируем оценку до сигмоиды, то есть логит.',
 'От условной вероятности перейдём к плотности. Сначала сравним разные ковариации классов в QDA, затем общую в LDA.',
 'Настройки выбирайте на валидации. Для метода соседей исключайте сам проверяемый объект из кандидатов.',
 'Начните с признаков и цены ошибок. Затем сравните модели на одном разбиении и сохраните условия сравнения.',
 'Понадобятся операции NumPy по строкам и столбцам. Для каждой функции ниже указано, какую формулу стоит повторить.'
]
function routePrep(c){
 const {custom,list,at}=itinerary(c)
 if(!custom||c.demo)return ''
 const missing=c.unit.recap.filter(r=>!list.slice(0,at).some(u=>u.id===r.id))
 return `<details class="compact" ${missing.length?'open':''}><summary>Перед этим шагом маршрута</summary><p>${routeNotes[Number(c.hash.split('/')[2])]}</p>${missing.map(r=>line(unit(r.id))+'<p>'+inline(r.body)+'</p>').join('')}</details>`
}
// Stable fragment names also work when a link is reopened in another browser.
function lessonSection(c){
 const name=c.hash.split('/')[2]
 const sections={'11.10':{lstm:0,gru:1},'11.11':{softmax:1,negative:2}}
 const entries=Object.entries(sections[c.unit.id]||{})
 const headings=all('#explanation>h3')
 for(const [key,i] of entries){
   if(!headings[i])continue
   headings[i].id='part-'+key
   if(key===name)return headings[i]
 }
}
function slideActions(c){
 const suffix=c.hash.split('/').at(-1)
 const active=c.unit.slideActions.find(x=>suffix==='s'+x.slide.replace('/','-'))
 if(!active)return ''
 return `<section class="note" id="slideTask" tabindex="-1"><h3>${esc(active.slide)} · ${esc(active.topic)}</h3>
 <p>${esc(active.action)}</p>${active.owner!==c.unit.id?`<a class="item" href="#lesson/${active.owner}">Место в курсе · ${active.owner}</a>`:''}</section>`
}
function chapterText(u){
 let out='',lines=[]
 function flush(){if(lines.length)out+=paper(lines.splice(0).join('\n'))}
 for(const {kind,content} of u.blocks){
   if(kind==='figure'){flush();out+=illustration(content,course.widgets)}
   if(kind==='scheme'){flush();out+='<p class="schemeQuestion">'+inline(u.reading.schemeQuestion)+'</p><ol class="scheme">'+content.map(step=>'<li>'+esc(step)+'</li>').join('')+'</ol>'}
   if(['heading','text','formula'].includes(kind))lines.push(content)
 }
 flush()
 return out
}
function observeWidths(){
 const selector='.mathbox,.tablewrap,.reading pre:not(.py-highlight),.reading p:has(.katex),#graphic .plot-wrap,.mini .picture:has(svg),.reading .scroll,#computation .scroll'
 function plotControls(el,hint){
   // Dragging the SVG already edits the model. Keep panning outside it.
   const controls=document.createElement('span')
   controls.className='plotPan'
   const buttons=[-1,1].map(direction=>{
     const button=document.createElement('button')
     button.type='button'
     button.textContent=direction<0?'← Влево':'Вправо →'
     button.setAttribute('aria-label',direction<0?'Прокрутить рисунок влево':'Прокрутить рисунок вправо')
     button.onclick=()=>{
       if(button.getAttribute('aria-disabled')!=='true')el.scrollBy({left:direction*Math.ceil(el.clientWidth*.8)})
     }
     controls.append(button)
     return button
   })
   hint.append(controls)
   const sync=()=>{
     buttons[0].setAttribute('aria-disabled',String(el.scrollLeft<1))
     buttons[1].setAttribute('aria-disabled',String(el.scrollLeft+el.clientWidth>=el.scrollWidth-1))
   }
   el.addEventListener('scroll',sync)
   hint.syncPan=sync
   hint.removePan=()=>el.removeEventListener('scroll',sync)
   sync()
 }
 let queued=false
 function resize(){
   queued=false
   for(const el of all(selector)){
     if(el.closest('dialog')||!el.isConnected)continue
     const wide=el.clientWidth>0&&el.scrollWidth>el.clientWidth+3
     let hint=el.previousElementSibling
     if(!hint?.classList.contains('scrollHint'))hint=null
     if(!wide){
       if(hint){hint.removePan?.();hint.remove()}
       if(el.classList.contains('hasScrollHint')){
         el.classList.remove('hasScrollHint')
         if(!el.matches('.mathbox'))el.removeAttribute('tabindex')
       }
     }else if(!hint){
       el.tabIndex=0;el.classList.add('hasScrollHint')
       const label=document.createElement('span')
       label.className='scrollHint'
       label.textContent='Прокрутите по горизонтали или используйте ← →'
       el.before(label)
       if(el.matches('.plot-wrap,.picture'))plotControls(el,label)
     }else hint.syncPan?.()
   }
 }
 const refresh=()=>{if(!queued){queued=true;requestAnimationFrame(resize)}}
 document.addEventListener('toggle',refresh,true)
 document.addEventListener('click',e=>{if(e.target.closest('#zoom,.mini .expand'))refresh()})
 window.addEventListener('resize',refresh)
 new ResizeObserver(refresh).observe(root)
 document.fonts.ready.then(refresh)
}
observeWidths()
// Tabbing to a term can leave most of its label outside a wide table on a
// phone. Scroll this container only, preserving the reader's vertical position.
root.addEventListener('focusin',event=>{
 const el=event.target
 const table=el.closest('.tablewrap')
 if(!table||el===table||table.scrollWidth<=table.clientWidth)return
 const bounds=table.getBoundingClientRect(),box=el.getBoundingClientRect()
 const left=bounds.left+5,right=bounds.right-5
 if(box.left<left)table.scrollLeft+=box.left-left
 else if(box.right>right)table.scrollLeft+=Math.min(box.right-right,box.left-left)
})
function placeSections(c){
 const u=c.unit
 if(c.demo)return
 const lab=$('.lab'),ex=$('#explanation')
 if(lab)$('#insertLab').append(lab)
 setupFigures(ex,course.widgets,c.miniAnswers)
 const toc=$('#localContents')
 const headings=all('#explanation>h3,#explanation>.mini h3,#explanation>.derivation>h3,#modelTitle,#conclusion')
 headings.forEach((el,i)=>{
   const button=document.createElement('button')
   button.textContent=el.id==='modelTitle'?'Интерактив':el.textContent
   button.onclick=()=>{toc.open=false;el.scrollIntoView({block:'start'});el.tabIndex=-1;el.focus({preventScroll:true})}
   const deepLinks={'11.10':['lstm','gru'],'11.11':[null,'softmax','negative']}
   const slug=deepLinks[c.unit.id]?.[all('#explanation>h3').indexOf(el)]
   if(slug&&!itinerary(c).custom){
     const link=document.createElement('a')
     link.textContent=button.textContent
     link.className='sectionLink'
     link.href=`#lesson/${c.unit.id}/${slug}`
     link.onclick=()=>{toc.open=false;if(c.hash===link.hash)button.onclick()}
     toc.append(link)
   }else toc.append(button)
 })
}
// Never store answers or code in browser history. The owner and attempt
// identify the draft. Only restore view state for that exact visit.
function returnPoint(c,kind){
 capture(c)
 const {tab,y,caret,positions,focus,open,illustrations}=views.get(c.attempt.id)||{}
 return {kind,hash:c.hash,owner:c.owner,draft:draftKey(c),view:{tab,y,caret,positions,focus,open,illustrations}}
}
function followTopic(e,c){
 if(c.demo||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
 const dest=e.currentTarget.hash
 if(!dest.startsWith('#lesson/')||dest===c.hash)return
 const {custom,list}=itinerary(c)
 if(custom&&list.some(u=>u.id===dest.split('/')[1]))return
 const route=c.returnTo?.kind==='route'
 if(!custom&&!route&&c.unit.lab)return
 e.preventDefault()
 const returnTo=route?c.returnTo:returnPoint(c,custom?'route':'topic')
 void visitLink(dest,{returnTo})
}
function restoreTopic(e,c){
 if(!c.returnTo||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
 e.preventDefault()
 void visitLink(e.currentTarget.hash,{restore:c.returnTo})
}
function followLabTopic(e){
 // Preserve native open-in-new-tab behaviour. Only this visit has a lab to return to.
 if(e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
 e.preventDefault()
 void visitLink(e.currentTarget.hash,{labOrigin:current.hash,returnTo:returnPoint(current,'lab')})
}
function labTopics(u){
 const [main,...related]=u.lab_topics
 const link=id=>`<a href="#lesson/${id}"><b>${id}</b> ${esc(unit(id).title)}</a>`
 return `<nav class="labLinks" aria-label="Теория к работе">
 <strong>Теория к работе</strong><div>${link(main)}</div>
 ${related.length?`<small>Также пригодится</small><div>${related.map(link).join('')}</div>`:''}
 </nav>`
}
// Pages of a lesson. Python lives inside the practice page; demos keep a separate code page.
function pagesOf(c){
 const u=c.unit
 return c.demo?[['theory','Сценарий'],['code','Python']]:u.lab?Object.entries(labPages):[['theory','Теория'],['tasks','Практика']]
}
function fullscreenLabel(){
 const button=$('#fullscreen')
 if(button)button.textContent=document.fullscreenElement?'Выйти из полноэкранного режима':'На весь экран'
}
document.addEventListener('fullscreenchange',fullscreenLabel)
import {readingLink,enableSources} from './sources.js'
enableSources()
function sourcesLine(u){
 const own=course.references[u.id]
 return `<p class="sources">${own?`По теме · ${readingLink(u.id,own,esc)} · `:''}<a href="#help">Все источники и лицензии</a></p>`
}
async function openLesson(key,demo=false,newTry=false){
 const expected=location.hash
 let r
 try{r=newTry?await call('new'):await api(demo?'demo':'open',{unit:key})}
 catch(e){if(e.code==='attempt_changed')return;throw e}
 if(location.hash!==expected)return
 if(r.progress)course.progress=r.progress
 if(newTry)current?.pyEditor?.destroy()
 const c=current={...r,demo,hash:location.hash,undo:[],pinScenes:new Map()},u=c.unit,a=c.attempt

 const interactive=u.interactive!==false
 let result
 if(interactive){
   const initial=await call('scene',{state:{seed:demo?0:a.seed}},c)
   if(current!==c||location.hash!==expected)return
   c.initial=structuredClone(initial.state)
   c.plotView=plotView(initial,u.steps)
   c.initialMetrics=structuredClone(initial.metrics)
   c.pinScenes.set(JSON.stringify(initial.state),initial)
   result=Object.keys(a.state).length?await call('scene',{state:a.state},c):initial
   c.pinScenes.set(JSON.stringify(result.state),result)
 }
 if(current!==c)return
 const {part:m,custom,title,list,at}=itinerary(c)
 document.title=key+' · '+u.title+' — ML Course'
 const {returnTo,restore}=history.state||{}
 if(!demo&&restore?.hash===c.hash&&restore.draft===draftKey(c)&&restore.view?.tab){
   views.set(a.id,{...views.get(a.id),...restore.view})
   history.replaceState({...history.state,restore:null},'',location.href)
   restoreReading=true
 }
 if(!demo&&returnTo?.owner===c.owner&&returnTo?.hash?.startsWith('#lesson/')&&unit(returnTo.hash.split('/')[1])){
   if(returnTo.kind!=='lab'||history.state.labOrigin===returnTo.hash)c.returnTo=returnTo
 }
 c.labOrigin=c.returnTo?.kind==='lab'?c.returnTo.hash:null
 const back=c.returnTo?.hash
 const backUnit=back&&unit(back.split('/')[1])
 const returnText=c.returnTo?.kind==='route'?'↩ Вернуться в маршрут':backUnit?`↩ Вернуться к ${backUnit.route==='lab'?'лабораторной ':''}${backUnit.id}`:''
 root.className=demo?(interactive?'demo':'demo staticLesson'):''
 root.innerHTML=`${directions(c)}<div class="row spread breadcrumb"><a class="crumbLink" href="${demo?'#demo':m==='P'?'#labs':'#chapter/'+m}">← ${demo?'Демонстрации':esc(u.module)}</a>
 ${(custom||m==='X')&&!demo?`<span class="routeContext">${esc(title)} · ${at+1} из ${list.length}</span>`:''}
 <div class="row">${back?`<a id="lessonReturn" href="${esc(back)}">${returnText}</a>`:''}
 ${custom?`<a href="#${demo?'demo':'lesson'}/${key}">Выйти из маршрута</a>`:''}${demo?`<a class="btn" id="leaveDemo" href="${esc(lastRead||'#lesson/'+key)}">← ${lastRead?'К занятию '+lastRead.split('/')[1]:'Открыть занятие '+key}</a><button id="fullscreen">На весь экран</button>`:''}</div></div>
 <div class="row spread intro"><h1>${key}　${esc(u.title)}</h1><span class="muted" id="phase">${demo?'Демонстрация · без сохранения':status(course.progress[key])+' · '+dur(u.minutes)}</span></div>
 ${history.state?.movedFrom==='X.09'&&key==='05.07'?'<p class="note" role="status">Тема X.09 о CART и усечении деревьев перенесена в основное занятие 05.07. Зачёт один.</p>':''}
 ${!demo&&c.previousEditions?.length?`<div class="row"><button id="oldWork">Прежние редакции · ${c.previousEditions.length}</button><span class="compact">Чтение черновиков и файлов без изменения текущей работы.</span></div>`:''}
 <div class="study">${demo?'':`<aside id="rail" aria-label="Занятия раздела">${rail(c)}</aside>`}<div class="reading" tabindex="-1"><div class="panel">
 ${u.lab&&!demo?labTopics(u):''}
 <div id="theory" data-page>
 ${!demo?`<details id="localContents"><summary>Разделы занятия</summary></details>`:''}
 ${routePrep(c)}${slideActions(c)}
 ${!demo&&!custom&&u.recap.length?`<details class="compact"><summary>${u.lab?'Краткое напоминание':'Полезно вспомнить · '+u.recap.length}</summary>${u.recap.map(d=>(u.lab?'':line(unit(d.id)))+'<p>'+inline(d.body)+'</p>').join('')}</details>`:''}
 ${u.lab?`<p class="lead">${inline(u.lead)}</p><h2>Задание</h2><p>${esc(u.lab)}</p>`:''}
 ${demo&&interactive?`<details class="compact"><summary>Подготовка демонстрации · 3–7 мин</summary><p>Перед демонстрацией повторите ${u.requires.join(', ')||'входные понятия'}. 1 мин на обсуждение, 2–4 мин на эксперимент, 1 мин на проверку по формуле. Сравните с другим набором параметров и обсудите частую ошибку.</p></details>
 <section id="demoTask"><h3>Исходные данные</h3><p>${inline(u.reading.guide)}</p>${u.experiment?'<h3>Задание</h3><p>'+inline(u.experiment)+'</p>':''}<button class="inspectModel">Перейти к интерактиву</button></section>
 ${u.predict?selfCheck('Вопрос для обсуждения',u.predict,u.reading.answer):''}
 <button id="reveal" aria-controls="explanation" aria-expanded="false">Показать теорию</button>`:''}
 <div class="paper" id="explanation" ${demo&&interactive?'hidden':''}>${chapterText(u)}
 ${demo||!interactive?'':`<section class="studyGuide"><h3 id="guideTitle">Интерактив · что проверить</h3><p>${inline(u.reading.guide)}</p>${u.experiment?'<p><strong>Ход работы.</strong> '+inline(u.experiment)+'</p>':''}</section><div id="insertLab"></div>`}
 ${u.details.map(derivation).join("")}
 ${u.pitfall?`<div class="warn"><strong>Частая ошибка</strong><p>${inline(u.pitfall)}</p></div>`:''}</div>
 ${u.predict&&(!demo||!interactive)?selfCheck(demo?'Вопрос для обсуждения':'Вопрос для самопроверки',u.predict,u.reading.answer):''}
 ${!demo?`<section class="takeaway"><h3 id="conclusion">Итоги занятия</h3><p>${inline(u.reading.result)}</p></section>${sourcesLine(u)}
 <div class="row"><button class="primary toPractice" data-goto="tasks">${u.lab?'К коду и отчёту →':'К практике →'}</button>
 ${c.labOrigin?`<a class="btn noprint" id="labReturn" href="${esc(back)}">${returnText}</a>`:''}</div>`:''}
 </div>
 ${demo?'<div id="code" data-page hidden></div>':'<div id="tasks" data-page hidden></div>'}</div>
 </div>${interactive?`<aside class="lab" tabindex="-1"><div class="panel">
 <div class="eyebrow">Интерактив</div>
 <div class="row spread"><h2 id="modelTitle"></h2><div class="row">${demo&&(u.experiment||u.predict)?'<button id="conceal" aria-controls="metrics computation explain" aria-expanded="true">Скрыть результаты</button>':''}<button id="zoom">Крупнее</button><button id="reset">Сначала</button></div></div>
 <section class="timeline"><div class="player"><button id="previous" title="Шаг назад" aria-label="Шаг назад">‹</button><button id="play" title="Воспроизвести шаги">▶ Пуск</button><button id="next" title="Шаг вперёд" aria-label="Шаг вперёд">›</button><input id="step" aria-label="Шаг интерактива" type="range" min="0" max="${u.steps}"><small id="stepNumber"></small><select id="speed" aria-label="Скорость"><option value="2400">½×</option><option value="1200" selected>1×</option><option value="600">2×</option></select></div>
 <div class="frame"><strong id="frameTitle"></strong> <span id="frameDetail"></span> <small id="frameEnd"></small></div></section>
 <div class="figure" id="graphic"></div>
 <div id="plotTools" class="row" hidden><span id="plotNotice" role="status"></span><button type="button" id="plotFit" aria-controls="graphic">Показать всё</button></div>
 ${['optimize','lr_schedule'].includes(u.engine)||result?.surface?`<label class="rotate">Повернуть поверхность<input id="angle" type="range" min="-180" max="180" value="${VIEW_ANGLE}"></label>`:''}
 <div class="row" id="editRow" hidden><select id="editMode" aria-label="Редактирование"></select><button id="undo" disabled>Отменить правку</button></div>
 <h3 id="settingsTitle" tabindex="-1">Параметры</h3>
 <div class="knobs" id="knobs"></div><details class="moreKnobs" id="moreKnobs" hidden><summary>Дополнительно <small></small></summary><div class="knobs" id="moreKnobsList"></div></details>
 ${demo?'<h3 class="demoResultTitle">Результаты шага</h3>':''}<div id="formula"></div><div class="metrics" id="metrics"></div><p id="explain" class="muted"></p>
 ${!demo&&u.tasks.length?'<div id="predictBox"><button id="predict">Прогноз</button><div id="forecast"></div></div>':''}
 ${!demo&&u.bonus?.live?'<div id="liveBonus"></div>':''}
 <details id="tablePanel" open><summary>${demo?'Данные и вычисления':'Вычисления'}</summary><div id="computation"></div></details>
 <div class="row"><button id="pin">Сохранить результат</button><button id="exportData">Данные ↓</button><button id="importData">Воспроизвести</button><input id="importFile" type="file" accept=".json" hidden><button id="exportPic">График ↓</button></div><div id="pins"></div>
 </div></aside>`:''}</div>`
 c.miniAnswers=demo?{}:views.get(a.id)?.miniAnswers||{}
 placeSections(c)
 if(demo)setupFigures($('#explanation'),course.widgets,c.miniAnswers)
 all('#explanation .derivation').forEach((section,idx)=>illustrate(key,section,idx,course.widgets,c.miniAnswers))
 $('#contents').onclick=()=>contents(c)
 if($('#oldWork'))$('#oldWork').onclick=()=>previousWork(c)
 if(demo){
   $('#fullscreen').hidden=!document.fullscreenEnabled
   fullscreenLabel()
   $('#fullscreen').onclick=async()=>{
     if(document.fullscreenElement)await document.exitFullscreen()
     else await document.body.requestFullscreen()
   }
 }
 const heading=$('.intro h1')
 heading.tabIndex=-1
 $('#topLesson').onclick=()=>{window.scrollTo(0,0);heading.focus({preventScroll:true})}
 function jump(target){
   const el=$(target)
   el.scrollIntoView({block:'start'});el.focus({preventScroll:true})
   el.getAnimations().forEach(a=>a.cancel())
   if(!matchMedia('(prefers-reduced-motion: reduce)').matches)el.animate([{outline:'3px solid #228778'},{outline:'3px solid transparent'}],{duration:1200})
 }
 if($('.inspectModel'))$('.inspectModel').onclick=()=>jump('.lab')
 alignRail()
 if($('#conceal'))$('#conceal').onclick=()=>{
   const hidden=root.classList.toggle('conceal')
   $('#conceal').textContent=hidden?'Показать результаты':'Скрыть результаты'
   $('#conceal').setAttribute('aria-expanded',String(!hidden))
 }
 if(demo&&interactive)$('#reveal').onclick=()=>{
   const visible=$('#explanation').hidden
   $('#explanation').hidden=!visible
   $('#reveal').textContent=visible?'Скрыть теорию':'Показать теорию'
   $('#reveal').setAttribute('aria-expanded',String(visible))
 }
 c.state=result?.state??{}
 c.savedState=JSON.stringify(c.state)
 if(interactive){
   c.scene=result
   controls(c);showResult(c,result)
 }
 tasks(c);editor(c);inlineTerms()
 if(!demo&&u.lab){
   for(const link of all('.labLinks a,#theory .item,#tasks a[href^="#lesson/"]')){
     if(u.lab_topics.includes(link.hash.split('/')[1]))link.onclick=followLabTopic
   }
 }else if(!demo)all('#theory .item,#matrixPrep').forEach(el=>el.onclick=e=>followTopic(e,c))
 if(!demo){
   for(const link of all('#lessonReturn,#labReturn'))link.onclick=e=>restoreTopic(e,c)
   for(const link of all('#lessonPrev,#lessonNext,#rail a'))if(c.returnTo?.kind==='route')link.onclick=e=>followTopic(e,c)
 }
 if($('#predict')){$('#predict').hidden=!c.scene?.poe;$('#predict').onclick=()=>predict(c)}
 if($('#another'))$('#another').onclick=async()=>{if(c.dirty)return toast('Сохраните программу перед сменой варианта.');if(!(await uiConfirm('Новый вариант заданий','Начать новый вариант заданий? Текущая попытка сохранится в отчёте, статус занятия не изменится.','Начать')))return;if(await remember()===false)return;stop();await openLesson(key,false,true)}
 all('[data-tab]').forEach(x=>x.onclick=()=>{if(root.classList.contains('full'))$('#zoom').click();if(!busy)switchView(x.dataset.tab)})
 all('[data-goto]').forEach(x=>x.onclick=()=>switchView(x.dataset.goto))
 goTab(newTry?'tasks':'theory')
 if(newTry)$('.intro').scrollIntoView({block:'start'})
 else {
   resumeView(c)
   const destination=$('#slideTask')||(!c.demo&&lessonSection(c))
   if(destination&&!(u.lab&&restoreReading&&views.has(a.id))){
     goTab('theory');destination.tabIndex=-1
     destination.focus({preventScroll:true});destination.scrollIntoView({block:'center'})
   }else if(demo||!restoreReading||!views.has(a.id))heading.focus({preventScroll:true})
 }
}
function switchView(name){
 if(name===tab)return
 stop()
 const y=current.positions??={}
 y[tab]=scrollY
 goTab(name)
 if(y[name]!=null)scrollTo(0,y[name])
 else $('.intro').scrollIntoView({block:'start'})
}
function goTab(name){
 changeView(name)
 tab=name
 all('[data-page]').forEach(x=>x.hidden=x.id!==name)
 all('[data-tab]').forEach(x=>{x.classList.toggle('current',x.dataset.tab===name);x.setAttribute('aria-pressed',x.dataset.tab===name)})
}


function progress(c,values){
 course.progress=values
 if($('#rail')){$('#rail').innerHTML=rail(c);alignRail()}
 $('#phase').textContent=status(values[c.unit.id])+' · '+dur(c.unit.minutes)
}
function editor(c){
 const u=c.unit,required=u.tasks.find(q=>q.codeRequired)
 // In a lesson the editor sits inside the practice page: in the warm-up or under the required task.
 const host=c.demo?$('#code'):$('#pythonBox')
 const isTemplate=Boolean(required||u.lab)
 const guided=u.example&&!u.reading.code&&!required&&!c.demo&&!u.lab
 const original=c.prep?null:isTemplate?(c.source?.starter??null):(guided?u.example.code:u.reading.code)
 const origLabel=isTemplate?'Исходный шаблон':'Исходный пример'
 const intro=c.prep?'':c.demo?'<p>'+inline(u.reading.python||u.reading.guide||u.reading.result)+'</p>':
   u.lab?'':required?'<p>В функции solve замените None выражением через аргументы. При запуске проверим ещё три набора значений.</p>':
   guided?`<p>${esc(u.example.story)} ${esc(u.example.question)}</p><p>Оцените результат, затем запустите программу. Измените одно исходное число и проверьте, как оно влияет на результат.</p>`:
   '<p>'+inline(u.reading.python||'Запустите расчёт, затем измените один входной параметр и объясните изменение числа в выводе.')+'</p>'
 host.innerHTML=`${intro}
 <textarea id="source" class="code" spellcheck="false" wrap="off" aria-label="Программа Python" ${c.demo?'readonly':'aria-describedby="editorTabHint"'}></textarea>
 ${c.demo?'':'<small id="editorTabHint">Tab вставляет отступ. Чтобы выйти из редактора, нажмите Esc, затем Tab.</small>'}
 ${c.demo?'':`<div id="codeActions" class="row"><button id="run" class="primary">▶ Запустить</button>${c.prep?'<button id="assess">Проверить задачу</button>':u.lab?'<button id="assess">Проверить функцию</button>':''}<button id="halt" disabled>Стоп</button><button id="save">Сохранить</button><button id="reload">Перечитать</button><button id="folder">Папка</button><button id="selectEdit">К правке</button>${original?`<button id="originalCode" hidden>${origLabel}</button>`:``}</div>
 <small id="file"></small><p class="compact">Программа выполняется с вашими правами на этом компьютере. Запускайте только знакомый код. Лимит ${c.runTimeLimit} с.</p>
 <pre class="script" id="console" role="status">Здесь появится результат запуска.</pre>
 <div id="tracebackBar" class="tb-bar" hidden></div>
 <div id="labPlots" hidden></div>
 <div class="row outputActions"><button id="outputFolder" hidden>Файлы запуска</button></div>
 ${guided?`<details class="reason"><summary>Сверить исходный расчёт</summary><p>${esc(u.example.reason)} Для исходных чисел получается ${esc(u.example.answer)}.</p></details>`:''}`}`
 const area=$('#source')
 area.value=c.source.text
 if(!c.demo&&!required&&!u.lab)area.style.height=Math.min(16,area.value.trimEnd().split('\n').length+1)*23+28+'px'
 const pyEd=mountEditor(area,{readOnly:Boolean(c.demo)})
 c.pyEditor=pyEd
 if(c.demo)return
 const update=()=>{
    c.dirty=area.value!==c.source.text
    if(c.prep)prepFeedback(c)
    if(original)$('#originalCode').hidden=area.value===original
    $('#file').textContent=(c.dirty?'Есть изменения · ':'')+c.source.path
    if(required&&$('#codeStatus')){
      if(c.dirty)$('#codeStatus').textContent='Есть несохранённые изменения. Запустите программу.'
      else if(c.codePassed)$('#codeStatus').textContent='Есть сохранённый результат. Проверьте ответы.'
    }
 }
 area.addEventListener('input',update);update()
 if(original)$('#originalCode').onclick=async()=>{
   const msg=isTemplate?'Вернуть исходный шаблон задачи в редактор? При запуске или сохранении он заменит вашу программу на диске.':'Вернуть исходный пример в редактор? При запуске или сохранении он заменит вашу программу на диске.'
   if(!(await uiConfirm(origLabel,msg,'Вернуть')))return
   area.value=original;area.dispatchEvent(new Event('input',{bubbles:true}))
 }
 const select=()=>{
    const i=area.value.search(/None|raise NotImplementedError|# TODO|result = |state\["t"\]/)
    if(i<0)return area.focus()
    area.focus();area.setSelectionRange(i,area.value.startsWith('None',i)?i+4:area.value.indexOf('\n',i))
    area.scrollTop=Math.max(0,(area.value.substring(0,i).split('\n').length-6)*22)
    pyEd.refresh()
 }
 $('#selectEdit').onclick=select
 $('#folder').onclick=()=>call('folder')
 $('#outputFolder').onclick=()=>call('folder',{job:c.job})
 $('#reload').onclick=async()=>{
    if(c.dirty&&!(await uiConfirm('Перечитать файл','Заменить изменения текстом с диска?','Заменить')))return
    c.source=await call('source');area.value=c.source.text;update();pyEd.refresh();saveDraft(c)
 }
 const save=async()=>{
    const src=await call('save',{text:area.value,hash:c.source.hash},c)
    c.source=src;update();saveDraft(c);await flushDraft(c)
 }
 $('#save').onclick=async()=>{await save();toast('Программа сохранена')}
 const renderOutput=(log,header,output)=>{
    const tb=parseTraceback(output||'')
    let html=esc(header),pos=0
    for(const f of tb.frames){
      if(f.index<pos)continue
      html+=esc(output.slice(pos,f.index))
      const raw=output.slice(f.index,f.index+f.length)
      html+=f.isSolution?`<button type="button" class="tb-jump" data-tb-line="${f.line}" title="Перейти к строке ${f.line}">${esc(raw)}</button>`:esc(raw)
      pos=f.index+f.length
    }
    html+=esc(output.slice(pos))
    log.innerHTML=html
    log.querySelectorAll('.tb-jump').forEach(btn=>btn.onclick=()=>{
      pyEd.jumpToLine(Number(btn.dataset.tbLine),{highlightError:true,focus:true})
      area.scrollIntoView({block:'center'})
    })
    const tbBar=$('#tracebackBar')
    if(tb.primaryLine!=null){
      pyEd.setErrorLine(tb.primaryLine)
      tbBar.innerHTML=`<span>Ошибка в строке ${tb.primaryLine}</span><button type="button" id="tbJumpBtn">Перейти к строке ${tb.primaryLine}</button>`
      tbBar.hidden=false
      $('#tbJumpBtn').onclick=()=>{
        pyEd.jumpToLine(tb.primaryLine,{highlightError:true,focus:true})
        area.scrollIntoView({block:'center'})
      }
    }else{
      pyEd.setErrorLine(null)
      tbBar.hidden=true;tbBar.replaceChildren()
    }
 }
 const run=async (checking,example=false)=>{
   const slot=c.prep?.slot
   if(busy||c.prepChanging)return
   // The editor and its file hash form a pair until the server captures
   // the submitted text. Switching exercises is safe while polling the job.
   const lockSelection=value=>{
      if(slot)all('#prepList button,#prepNew').forEach(button=>button.disabled=value)
   }
   lockSelection(true)
   disabled(true)
   const log=$('#console'),plotsEl=$('#labPlots'),tbBar=$('#tracebackBar')
   try{
     if(!example)await save()
     $('#outputFolder').hidden=true
     tbBar.hidden=true;tbBar.replaceChildren()
     plotsEl.hidden=true;plotsEl.replaceChildren()
     pyEd.setErrorLine(null)
     let j=await call('run',{checking,hash:c.source.hash,...(slot?{slot,example}:{})},c)
     c.job=j.id
     lockSelection(false)
     while(j.status==='running'){
       if(!example&&slot===c.prep?.slot)log.textContent='Выполняется…\n'+j.output
       await new Promise(resolve=>setTimeout(resolve,200))
       j=await call('job',{job:c.job},c)
     }
     if(c.prep)return await c.prepFinish(j,slot,example)
     let state={ok:'Готово',timeout:'Время истекло',cancelled:'Остановлено',error:'Ошибка'}[j.status]
     renderOutput(log,state+' · '+j.duration+' с\n',j.output||'')
     $('#outputFolder').hidden=false
     if(Array.isArray(j.plots)&&j.plots.length){
       plotsEl.innerHTML=j.plots.map(fn=>{
         const src=`/job-files/${encodeURIComponent(u.id)}/${encodeURIComponent(c.job)}/${encodeURIComponent(fn)}`
         return `<figure><img src="${src}" alt="${esc(fn)}"><figcaption>${esc(fn)}</figcaption></figure>`
       }).join('')
       plotsEl.hidden=false
     }
     if(j.passed){
       c.labNeedsCheck=false
       c.attempt.phase=Math.max(c.attempt.phase||0,j.phase||2)
       progress(c,(await api('course')).progress)
       if($('#labStatus'))$('#labStatus').textContent=c.attempt.phase>=3?'✓ Функция проверена и отчёт сохранён. Лабораторная работа освоена.':'✓ Функция прошла проверку. Заполните сводку и наблюдения (от 50 знаков) для завершения.'
       toast(c.attempt.phase>=3?'Лабораторная работа освоена.':'Функция прошла проверку. Заполните сводку и наблюдения для завершения.')
     }
     if(required){
       c.codePassed=j.status==='ok'
       $('#codeStatus').textContent=j.status==='ok'?'Есть результат. Проверьте ответы.':'Исправьте программу и запустите ещё раз.'
     }
   }catch(e){
     if(!e.logged)throw e
     if(current===c&&slot===c.prep?.slot){
       log.textContent=e.message
       toast(e.message)
     }
   }finally{lockSelection(false);disabled(false)}
 }
 $('#run').onclick=()=>run(false)
 if(u.lab||c.prep)$('#assess').onclick=()=>run(true)
 if(c.prep)setupPrep(c,{
   call,flushDraft,update,confirm:uiConfirm,progress,run,modal,active:()=>current===c,
   counts:counts=>course.prepCounts=counts,conflict:()=>compareDraft(c),
   clear(){
     $('#console').textContent='Здесь появится результат запуска.'
     $('#tracebackBar').hidden=true
     $('#outputFolder').hidden=true
   },
   display(job){
     const label=job.passed?'Задача зачтена':job.status==='ok'?'Запуск без проверки':
       job.status==='cancelled'?'Остановлено':job.category==='technical'||job.status==='timeout'?
       'Не удалось завершить проверку. Повторите запуск':'Исправьте программу и повторите проверку'
     renderOutput($('#console'),label+'\n',job.output||'')
     $('#outputFolder').hidden=false
     $('#outputFolder').onclick=()=>call('folder',{job:job.id},c)
   }
 })
 $('#halt').onclick=()=>c.job&&call('stop',{job:c.job})
}
function tasks(c){
 if(c.demo)return
 const begun=new Set()
 $('#tasks').addEventListener('input',event=>{
   const el=event.target
   const n=/^answer(\d{1,2})$/.exec(el.id),q=/^choice(\d{1,2})$/.exec(el.name)
   const item=n?'number'+n[1]:q?'choice'+q[1]:null
   if(item&&!begun.has(item)&&course.journal?.mode==='full'){
     begun.add(item)
     note('task_start',{unit:c.unit.id,item,skill:n?'calculation':'concept',variant:c.journalVariant,revision:c.attempt.revision,required:!c.prep})
   }
 })
 const u=c.unit,a=c.attempt,{list,at,to}=itinerary(c),next=list[at+1]
 const required=u.tasks.find(q=>q.codeRequired)
 const labReportHtml=u.lab?labForm(course.labForms[u.id],a,c.labNeedsCheck):''
 const notes=u.lab?labReportHtml:`<section class="notes"><h3>Наблюдения</h3><p>Опишите, что вы изменили, как поменялся результат и почему. Текст сохраняется на этом компьютере и входит в отчёт.</p><textarea maxlength="6000" id="note" rows="7" aria-label="Наблюдения"></textarea>
 ${u.route==='extra'&&!c.prep?'<div class="row"><button class="primary" id="reflect">Завершить занятие</button></div><p id="reflectOutcome" role="status"></p>':'<button id="writeNote">Сохранить наблюдения</button>'}</section>`
 const warmup=required?`<section class="warmup"><h3>Попробуйте посчитать самостоятельно</h3>
   ${u.warmup?`<h4>Шаг перед функцией solve</h4><p>${inline(u.warmup.guide)}</p>
   <pre class="script">${esc(u.warmup.code)}</pre><details><summary>Проверить промежуточный результат</summary><pre class="script">${esc(u.warmup.output)}</pre></details>`:''}
   <p>${esc(u.example.story)} <strong>${esc(u.example.question)}</strong></p>
   <details class="reason"><summary>Сверить решение на этих числах</summary><p>${esc(u.example.reason)}</p><pre class="script">${esc(u.example.code)}</pre><p>Результат — ${esc(u.example.answer)}.</p></details></section>`:
   `<section class="warmup"><h3>Попробуйте в Python</h3><div id="pythonBox"></div></section>`
 const extraChoices=!u.tasks.length&&!u.lab&&(u.choices||[]).length?`<section id="extraChoices"><h3>Вопросы для самопроверки</h3><p class="compact">${c.prep?'Эти вопросы помогают повторить материал. Решайте по желанию.':'Ответьте на вопросы по материалу и запишите наблюдение ниже.'}</p>${u.choices.map((q,i)=>`<div class="task choice"><h4>${i+1} · Выберите ответ</h4><p><strong>${inline(q.question)}</strong></p><div class="stack">${q.options.map((o,j)=>`<label><input type="radio" name="choice${i}" value="${j}" ${String(a.answers['c'+i])===String(j)?'checked':''}><span>${inline(o)}</span></label>`).join('')}</div><button type="button" data-review="${i}">Проверить</button><div id="why${i}" role="status"></div></div>`).join('')}</section>`:''
 if(!u.tasks.length){
   $('#tasks').innerHTML=c.prep?prepPractice(c)+extraChoices+notes:u.lab?`<h2>Напишите и проверьте функцию</h2><p>${esc(u.lab)}</p>
     ${u.id==='P.01'?'<p>Перед реализацией откройте второй шаг интерактива. В коллекции «Измерения» второй файл содержит строку data и пустую строку. Переключитесь на «С пустым файлом». Сколько строк исчезло и почему изменился минимум длины?</p>':''}
     ${u.id==='P.02'?'<p>Перед реализацией откройте пример с тремя точками в <a href="#lesson/02.02">занятии 02.02</a>. Оставьте равные веса и увеличьте k с 1 до 3. Объясните смену класса по меткам выбранных соседей. Те же действия выполнит ваша функция.</p>':''}
     ${u.id==='P.09'?'<p>Истинные метки приведены только для проверки принятых ответов. Не передавайте их в solve. Поменяйте порог и сравните охват и ошибки на тех же строках.</p>':''}<p>Замените return None в solve и запустите пример. Кнопка «Проверить функцию» проверит форму и значения на новых данных.</p><div id="pythonBox"></div><p>${inline(u.reading.result)}</p>${notes}`:
     `<h2>Сравните результаты и объясните различие</h2><p>${inline(u.experiment)}</p><p>${u.interactive!==false?'Сохраните в теории два состояния интерактива или измените параметр в программе. ':''}Для завершения ${extraChoices?'ответьте на вопросы для самопроверки и ':''}запишите наблюдение и его причину (не меньше 20 знаков).</p>${warmup}${extraChoices}${notes}`
 }else{
   const commonStory=u.tasks.every(q=>q.story===u.tasks[0].story)?u.tasks[0].story:''
   $('#tasks').innerHTML=`<div class="practiceIntro"><h2>${esc(u.reading.practice)}</h2>
   <p>${required?'Сначала потренируйтесь на примере. В третьем задании нужно дописать и запустить функцию.':'Начните с короткого расчёта в Python или сразу переходите к заданиям.'} Для зачёта выполните все задания (${u.tasks.length}) и ответьте верно на все вопросы (${u.choices.length}).</p>
   <button id="toExercises">К самостоятельным заданиям ↓</button></div>
   ${u.id==='01.02'?`<section><h3>Какую ось выбрать?</h3>
   <p>Если нужно, <a id="matrixPrep" href="#lesson/00.03">повторите оси и центрирование в 00.03</a>. Вернуться сюда можно по ссылке над заголовком.</p>
   <p>Возьмите строки (3, 3, 4), (1, 3, 4), (2, 5, 4), (2, 1, 4). До запуска назовите размер результата каждого шага. Сравните среднюю длину центрированных строк и длину их среднего.</p>
   <details id="axisCheck"><summary>Проверить рассуждение · без зачёта</summary>
   <fieldset><legend>Какие оси нужны в NumPy для среднего по объектам и затем для длины каждой центрированной строки?</legend>
    <label><input type="radio" name="matrixAxis" value="10"> Сначала axis=1, затем axis=0.</label>
    <label><input type="radio" name="matrixAxis" value="01"> Сначала axis=0, затем axis=1.</label></fieldset>
   <fieldset><legend>Почему результаты двух способов усреднения различаются?</legend>
    <label><input type="radio" name="matrixReason" value="cancel"> Противоположные отклонения взаимно уничтожаются. Их длины при сложении остаются положительными.</label>
    <label><input type="radio" name="matrixReason" value="equal"> Длина всегда сохраняется при усреднении. Разница возникает только из-за округления.</label></fieldset>
   <button type="button" id="checkAxes">Проверить объяснение</button><p role="status" id="axisFeedback"></p>
   </details></section>`:''}
   ${warmup}
   <section id="exercises"><h2 tabindex="-1">Самостоятельные задания</h2>
   ${u.reading.bridge?'<p>'+inline(u.reading.bridge)+'</p>':''}
   ${commonStory?`<p class="taskStory">${esc(commonStory)}</p>`:''}
   <p>Для обычных дробей достаточно четырёх знаков после запятой. Учитывайте подсказку к каждому ответу. В конце нажмите «Проверить всё и сохранить результат».</p>`+u.tasks.map((q,i)=>`<div class="task">
   <h3>${i+1} · ${q.codeRequired?'Завершите программу':['Вычислите ответ','Объясните результат','Примените метод'][i]}</h3>
   ${commonStory?'':`<p class="taskStory">${esc(q.story)}</p>`}<p><strong>${esc(q.question)}</strong>${i===1?' Объясните себе, чем определяется результат. При желании запишите объяснение в наблюдениях.':''}</p>
   ${q.answerSpec?.label?`<p class="compact">${esc(q.answerSpec.label)}</p>`:''}
   ${q.codeRequired?'<div id="pythonBox"></div>':''}<div class="row">
   ${q.codeRequired?`<small id="codeStatus">${c.codePassed?'Есть сохранённый результат. Проверьте ответы.':'Запустите программу для этого варианта.'}</small>`:`<label class="numberAnswer">Ваш ответ<input id="answer${i}" aria-label="Ответ ${i+1}" aria-describedby="precision${i}" placeholder="Число" value="${esc(a.answers[i]??'')}"><small id="precision${i}">Дробный ответ можно округлить до 4 знаков после запятой. Подойдут точка и запятая.</small></label>`}
   <button data-review="${i}">Проверить</button><button data-hint="${i}">Подсказка</button></div><div id="hint${i}"></div><div id="result${i}" role="status"></div></div>`).join('')+
   (u.choices||[]).map((q,i)=>`<div class="task choice"><h3>${4+i} · Выберите ответ</h3><p><strong>${inline(q.question)}</strong></p><div class="stack">${q.options.map((o,j)=>`<label><input type="radio" name="choice${i}" value="${j}" ${String(a.answers['c'+i])===String(j)?'checked':''}><span>${inline(o)}</span></label>`).join('')}</div><button data-review="${u.tasks.length+i}">Проверить</button><div id="why${i}" role="status"></div></div>`).join('')+
   `<button class="primary" id="submit">Проверить всё и сохранить результат</button><div id="afterCheck" role="status"></div></section>
   <div class="variant row"><button id="another">Новый вариант заданий</button><small>Изменятся числа в заданиях. Статус занятия и прошлые попытки сохранятся.</small></div>${notes}`
   attachCheck(u.id,$('.warmup'))
   if($('#axisCheck')){
     const feedback=$('#axisFeedback')
     $('#axisCheck').onchange=()=>{feedback.textContent=''}
     $('#checkAxes').onclick=()=>{
       const axis=$('input[name=matrixAxis]:checked')?.value
       const reason=$('input[name=matrixReason]:checked')?.value
       feedback.textContent=!axis||!reason?'Выберите ответ в каждом из двух вопросов.':
         axis!=='01'?'Проверьте оси. Центр должен содержать три координаты, а длин строк должно получиться четыре.':
         reason!=='cancel'?'Оси верны. Сравните сумму векторов (1, 0, 0) и (−1, 0, 0) с суммой их длин.':
         'Верно. Среднее по столбцам с axis=0 даёт три числа (2, 3, 4). После вычитания центра размер остаётся 4 × 3. Нормы по axis=1 равны 1, 1, 2, 2. Их среднее равно 1,5. Сами отклонения попарно компенсируются, поэтому норма среднего равна нулю.'
     }
   }
   $('#toExercises').onclick=()=>{
     const heading=$('#exercises h2')
     heading.scrollIntoView({block:'start'});heading.focus({preventScroll:true})
   }
 }
 $('#note').value=a.note
 const syncLabCounter=()=>{
   if($('#labNoteCount')){
     const len=$('#note').value.trim().length
     $('#labNoteCount').textContent=`${len} / 50 знаков`
   }
 }
 syncLabCounter()
 $('#note').oninput=e=>{a.note=e.target.value;syncLabCounter();clearTimeout(saveTimer);saveTimer=setTimeout(()=>remember(c),600)}
 if(u.lab){
   all('#labReportSection input').forEach(inp=>inp.addEventListener('input',()=>{
     inp.setCustomValidity('');inp.removeAttribute('aria-invalid')
     $('#'+inp.id+'-error').textContent=''
     $('#labOutcome').textContent=''
     c.attempt.labSummary=readLabSummary()
     clearTimeout(saveTimer);saveTimer=setTimeout(()=>remember(c),600)
   }))
   $('#labSubmit').onclick=async()=>{
     const summary=readLabSummary()
     const form=course.labForms[u.id]
     const outcome=$('#labOutcome')
     if((c.attempt.phase||0)<2||c.labNeedsCheck){
       outcome.className='feedback bad';outcome.textContent='Сначала пройдите проверку функции кнопкой «Проверить функцию».'
       return toast('Сначала проверьте функцию.')
     }
     const problem=validateLab(form,summary)
     if(problem){outcome.className='feedback bad';outcome.textContent=problem;return}
     if(a.note.trim().length<50){
       outcome.className='feedback bad';outcome.textContent=`Запишите наблюдения и выводы: сейчас ${a.note.trim().length} из 50 знаков.`
       $('#note').focus();return toast('Нужно не меньше 50 знаков в наблюдениях.')
     }
     let r
     try{r=await call('reflection',{note:a.note,summary,dirty:c.dirty},c)}
     catch(err){
       if(c!==current)return
       outcome.className='feedback bad';outcome.textContent=validateLab(form,summary,err.message)
       return
     }
     if(c!==current)return
     a.answers.summary=r.summary
     c.attempt.phase=r.phase||3;c.attempt.labSummary=summary
     progress(c,r.progress)
     $('#labStatus').textContent='✓ Функция проверена и отчёт сохранён. Лабораторная работа освоена.'
     outcome.className='feedback';outcome.textContent='✓ Отчёт сохранён. Лабораторная работа освоена.'
     saveDraft(c);toast('Лабораторная работа освоена.')
   }
 }
 all('#extraChoices .task').forEach(el=>el.addEventListener('change',()=>{
   const fb=el.querySelector('[id^=why]')
   if(fb){fb.className='';fb.textContent=''}
   if($('#reflectOutcome')){$('#reflectOutcome').className='';$('#reflectOutcome').textContent=''}
 }))
 all('#extraChoices [data-review]').forEach(btn=>btn.onclick=async()=>{
   const idx=Number(btn.dataset.review)
   const picked=Object.fromEntries((u.choices||[]).map((_,i)=>[i,$(`input[name=choice${i}]:checked`)?.value]).filter(([,v])=>v!=null))
   const r=await call('review',{answers:{},choices:picked,only:idx},c)
   if(current!==c)return
   const ok=Boolean(r.choices?.[idx]),el=$('#why'+idx)
   if(el){el.className='feedback'+(ok?'':' bad');el.innerHTML=(ok?'✓ ':'')+inline(r.why?.[idx]||'')}
 })
 if($('#reflect'))$('#reflect').onclick=async()=>{
   const picked=Object.fromEntries((u.choices||[]).map((_,i)=>[i,$(`input[name=choice${i}]:checked`)?.value]).filter(([,v])=>v!=null))
   const out=$('#reflectOutcome'),noteText=a.note.trim()
   if((u.choices||[]).length&&Object.keys(picked).length<u.choices.length){
     u.choices.forEach((_,i)=>{if(picked[i]==null){const el=$('#why'+i);if(el){el.className='feedback bad';el.textContent='Выберите вариант ответа.'}}})
     if(out){out.className='feedback bad';out.textContent='Ответьте на все вопросы для самопроверки.'}
     return toast('Ответьте на все вопросы для самопроверки.')
   }
   if(noteText.length<20){
     if(out){out.className='feedback bad';out.textContent=`Нужно не меньше 20 знаков в наблюдении (сейчас ${noteText.length}).`}
     $('#note').focus();return toast('Запишите наблюдение и его причину. Нужно хотя бы 20 знаков.')
   }
   try{
     if((u.choices||[]).length){
       const rev=await call('review',{answers:{},choices:picked},c)
       if(current!==c)return
       ;(rev.choices||[]).forEach((ok,i)=>{const el=$('#why'+i);if(el){el.className='feedback'+(ok?'':' bad');el.innerHTML=(ok?'✓ ':'')+inline(rev.why?.[i]||'')}})
       if(!(rev.choices||[]).every(Boolean)){
         if(out){out.className='feedback bad';out.textContent='Ответьте верно на все вопросы для самопроверки перед завершением занятия.'}
         return toast('Ответьте верно на все вопросы для самопроверки.')
       }
     }
     const r=await call('reflection',{note:a.note,choices:picked,answers:picked},c)
     if(current!==c)return
     ;(r.choices||[]).forEach((ok,i)=>{const el=$('#why'+i);if(el){el.className='feedback'+(ok?'':' bad');el.innerHTML=(ok?'✓ ':'')+inline(r.why?.[i]||'')}})
     c.attempt.phase=r.phase||3
     progress(c,r.progress)
     if(out){out.className='feedback';out.textContent='✓ Наблюдение и ответы проверены. Занятие освоено.'}
     saveDraft(c);toast('Наблюдение записано')
   }catch(err){
     if(out){out.className='feedback bad';out.textContent=err.message}
     toast(err.message)
   }
 }
 if($('#writeNote'))$('#writeNote').onclick=async()=>{if(await remember()!==false)toast('Наблюдения сохранены')}
 $('#tasks').insertAdjacentHTML('afterbegin','<div id="draftStatus" role="status" class="compact"></div>')
 $('#tasks').addEventListener('input',()=>saveDraft(c))
 $('#tasks').addEventListener('change',()=>saveDraft(c))
 if(u.bonus?.live)bonus(c,u.bonus)
 if(!u.tasks.length)return
 if(u.bonus&&!u.bonus.live)bonus(c,u.bonus)
 $('#tasks').append($('#tasks .notes'),$('.variant'))
 all('#exercises .task').forEach(el=>el.addEventListener('input',()=>{
    const feedback=el.querySelector('[id^=result],[id^=why]')
    feedback.className='';feedback.textContent=''
    $('#afterCheck').replaceChildren()
 }))
 all('[data-hint]').forEach(button=>{
   const i=button.dataset.hint, box=$('#hint'+i)
   const labels=['С чего начать','Действие','Ход вычисления','Пример на других данных']
   const actions=['Подсказка','Подсказать действие','Проверить подстановку','Пример на других данных','Все подсказки открыты']
   let hints=c.revealedHints?.[i]||[]
   function showHints(){
     button.textContent=actions[hints.length]
     button.disabled=hints.length===labels.length
     box.innerHTML=hints.map((text,j)=>{
       const content=j<2?inline(text):esc(text)
       return `<div class="note"><strong>${labels[j]} · ${j+1} из 4</strong><p style="white-space:pre-wrap;overflow-wrap:anywhere">${content}</p></div>`
     }).join('')
   }
   showHints()
   button.onclick=async()=>{
     if(button.hasAttribute('aria-busy'))return
     button.setAttribute('aria-busy','true')
     try{
       const response=await call('hint',{stage:i,level:hints.length+1},c)
       if(current!==c)return
       hints=response.revealed
       showHints()
     }catch(e){
       if(current===c&&e.code!=='attempt_changed')toast('Не удалось получить подсказку. Повторите попытку.')
     }finally{button.removeAttribute('aria-busy')}
   }
 })
 // Local feedback is formative. Only a full check records progress.
 all('[data-review]').forEach(x=>x.onclick=()=>checkAnswers(Number(x.dataset.review)))
 $('#submit').onclick=()=>checkAnswers()
 async function checkAnswers(only=null){
   let answers=Object.fromEntries(u.tasks.map((q,i)=>[i,$('#answer'+i)?.value||'']))
   let picked=Object.fromEntries((u.choices||[]).map((q,i)=>[i,$(`input[name=choice${i}]:checked`)?.value]).filter(([,v])=>v!=null))
   let r=await call(only===null?'check':'review',{answers,choices:picked,only,dirty:c.dirty,job:c.dirty?null:c.job},c)
   if(current!==c)return
   ;(r.choices||[]).forEach((v,i)=>{
      if(only!==null&&only!==i+u.tasks.length)return
      const el=$('#why'+i)
      el.className='feedback'+(v?'':' bad')
      el.innerHTML=(v?'✓ ':'')+inline(r.why[i]||'Выберите ответ.')
   })
   r.verdict.forEach((v,i)=>{
      if(only!==null&&only!==i)return
      const el=$('#result'+i)
      el.className='feedback'+(v?'':' bad')
      el.innerHTML=v?'✓ Верно. '+inline(r.reasoning[i]):inline(r.diagnostics?.[i]||'Проверьте расчёт.')
      el.dataset.reason=r.categories?.[i]||''
   })
   if(only!==null)return
   progress(c,r.progress)
   saveDraft(c)
   const done=r.verdict.every(Boolean)&&(r.choices||[]).every(Boolean)
   $('#afterCheck').innerHTML=done?`<p class="feedback">Все ответы верны. Занятие освоено.</p>${next?`<a class="btn primary" href="${to(next.id)}">Следующее занятие · ${next.id} →</a>`:'<a class="btn primary" href="#home">К курсу →</a>'}`:''
   if(done)toast('Все ответы верны. Занятие освоено.')
   else{
     const pending=all('#exercises .task:has(.bad)')
     $('#afterCheck').innerHTML=`<button id="retry">Вернуться к заданию ${all('#exercises .task').indexOf(pending[0])+1} ↑</button> Осталось выполнить заданий — ${pending.length}.`
     $('#retry').onclick=()=>{pending[0].scrollIntoView();pending[0].querySelector('input,textarea').focus({preventScroll:true})}
   }
 }
}
async function getPrintCss(){
 if(cachedPrintCss!==null)return cachedPrintCss
 try{
   const res=await fetch('/app.css')
   if(res.ok){cachedPrintCss=(await res.text()).replace(/<\/style/gi,'<\\/style');return cachedPrintCss}
 }catch{}
 cachedPrintCss=''
 return cachedPrintCss
}
function reportBody(data){
 let n=core().filter(u=>data.progress[u.id]===3).length
 const date=t=>new Date(t*1000).toLocaleString('ru-RU')
 const who=data.profile?.name?`<p><strong>Обучающийся:</strong> ${esc(data.profile.name)}${data.profile.email?' · '+esc(data.profile.email):''}</p>`:''
 const caseRuns=data.caseRuns||[]
 const casesHtml=reportSection('casesOpt',()=>{
   if(!caseRuns.length)return ''
   const rows=caseRuns.map(r=>{
     const check=r.type==='check'
     const passed=r.verdict?.passed??null
     const result=passed===null?'Нет результата':passed?'Все верны':'Есть ошибки'
     return [date(r.created),course.cases[r.name]?.[0]||r.name,check?(r.previousEdition?'Вопросы · Прежняя редакция':'Вопросы'):(r.kind||'сравнение'),
       check?result:`Контроль ${num(r.metrics?.['Контроль'])}`]
   })
   const answers=caseRuns.filter(r=>Object.keys(r.answers||{}).length).map(r=>
     '<h3>'+esc(course.cases[r.name]?.[0]||r.name)+' · '+date(r.created)+(r.previousEdition?' · Прежняя редакция':'')+'</h3>'+
     shownAnswers(r,r.params.questions??course.caseQuestions[r.name]))
   return `<h2 class="section">Инженерные задачи · ${caseRuns.length}</h2><section class="panel">${table(['Дата','Набор','Тип','Итог'],rows)}</section>`+answers.join('')
 })
 const diagnostic=reportSection('diagnosticOpt',()=>{
   const diagInfo=data.diagnostic?.completed?`<p><strong>Входная диагностика</strong> · верно ${data.diagnostic.score} из ${data.diagnostic.total} · дано ответов ${data.diagnostic.answered} · рекомендация ${esc(data.diagnostic.recommended)}</p>`:''
   return diagInfo+shownAnswers(data.diagnostic)
 })
 const attempts=reportSection('attemptsOpt',()=>{
   if(!data.attempts.length)return ''
   return `<h2 class="section">Попытки · ${data.attempts.length}</h2>${data.attempts.map(a=>
     `<section class="panel"><h3>${a.unit} · ${esc(a.title||'Прежняя редакция')}${a.archived?' · Архив':''}</h3><small>${date(a.created)} · №${a.id} · вариант ${a.seed} · ${status(a.phase)} · версия ${esc(a.revision)}${a.accepted_job?' · Проверенная программа '+esc(a.accepted_job):''}</small><p>Уровни подсказок по пунктам　${[0,1,2].map(i=>JSON.parse(a.hints)[i]||0).join(' / ')}</p>${summaryBlock(a.answers?.summary,course.labForms[a.unit])}${shownAnswers(a)}${exerciseBlock(a)}<p style="white-space:pre-wrap">${esc(a.note)}</p>${a.code?`<pre class="script">${esc(a.code)}</pre>`:""}</section>`).join('')}`
 })
 const pins=reportSection('drawOpt',()=>{
   if(!data.pins.length)return ''
   return `<h2 class="section">Сохранённые результаты</h2>${data.pins.map(p=>
     `<section class="panel"><h3>${esc(p.unit)} · ${esc(p.label)}</h3><p>${date(p.created)} · шаг ${p.state.t} · вариант ${p.state.seed}</p><p>${esc(Object.entries(p.state.params).map(([k,v])=>k+' = '+num(v)).join(', '))}</p>${table(['Показатель','Значение'],Object.entries(p.metrics))}${p.figure?`<div class="shot">${p.figure}</div>`:''}</section>`).join('')}`
 })
 return `<h1>Машинное обучение · отчёт</h1>${who}<p>ML Course ${course.version} · ${new Date().toLocaleDateString('ru-RU')} · основная программа ${n} из ${core().length}</p>${diagnostic}
 <div class="panel reportProgress"><h2>Прогресс</h2>${table(['Занятие','Тема','Результат'],course.units.filter(i=>i.route==='core'||i.id in data.progress).map(i=>[i.id,i.title,status(data.progress[i.id])]))}</div>
 ${attempts}${casesHtml}${pins}`
}
const sessionResults=new Map(),caseDrafts=new Map(),caseOrder=new Map()
let caseGeneration=0
function mergeCaseRuns(runs){
 // A quiz snapshot and a comparison may arrive out of commit order.
 const entries=new Map((course.caseRuns||[]).map(r=>[r.id,r]))
 for(const r of runs)entries.set(r.id,r)
 course.caseRuns=[...entries.values()].sort((a,b)=>b.id-a.id)
 // The learner may have reopened the data page while the request was pending.
 $('#caseScope')?.dispatchEvent(new Event('change'))
}
const caseDraftKey='mlcourse.case-drafts.v1'
function caseHistory(name){
 const last=course.caseRuns.find(r=>r.type==='check'&&r.name===name)
 const questions=caseSnapshot(last),{verdict}=caseAssessment(last?.verdict)
 return course.caseQuestions[name].map((q,i)=>{
   const idx=questions.length?questions.findIndex(item=>item.id===q.id):i
   const prior=questions[idx],ok=verdict[idx]
   let value=String(last?.answers?.[q.id]??'')
   const matches=prior?.type===q.type&&prior.prompt===q.prompt&&
     (q.type!=='choice'||JSON.stringify(prior.options)===JSON.stringify(q.options))
   let status=!last?'':ok==null?'Нет результата':ok?'✓ Верно':'Ответ не совпал'
   if(!matches&&(value||ok!=null)){
     const answer=value&&caseAnswer(value,prior??q,!prior)
     status=['Проверено в прежней редакции',answer,status].filter(Boolean).join(' · ')
     // Keep the old result visible without pre-filling a changed question.
     value=''
   }
   // Older APIs also accepted the option text instead of its original index.
   if(q.type==='choice'&&q.options.includes(value))value=String(q.options.indexOf(value))
   return {id:q.id,value,ok,status}
 })
}
function savedCaseAnswers(name){
 return Object.fromEntries(caseHistory(name).map(item=>[item.id,item.value]))
}
function saveCaseDraft(name,answers){
 const saved=savedCaseAnswers(name)
 if(answers&&Object.keys(saved).some(k=>saved[k]!==answers[k]))caseDrafts.set(name,answers)
 else caseDrafts.delete(name)
 try{
   if(caseDrafts.size)sessionStorage.setItem(caseDraftKey,JSON.stringify({run:course.run,items:[...caseDrafts]}))
   else sessionStorage.removeItem(caseDraftKey)
 }catch{if(caseDrafts.size)toast('Не удалось записать черновик. Проверьте ответы перед перезагрузкой.')}
}
function prepareCases(){
 // Each display position receives each original index once per complete
 // group of like-sized questions. Only the original index goes to the API.
 const rotations=new Map()
 const shuffle=items=>{
   for(let i=items.length-1;i>0;i--){
     const j=Math.floor(Math.random()*(i+1))
     ;[items[i],items[j]]=[items[j],items[i]]
   }
   return items
 }
 for(const q of Object.values(course.caseQuestions).flat()){
   if(q.type!=='choice')continue
   const n=q.options.length,indices=q.options.map((_,i)=>i)
   if(!rotations.get(n)?.length){
     const order=shuffle(indices.slice())
     rotations.set(n,shuffle(indices.map(i=>order.slice(i).concat(order.slice(0,i)))))
   }
   caseOrder.set(q,rotations.get(n).pop())
 }
 // Browser drafts belong to this tab and service run. An installer may
 // close both, so a draft cannot count as a saved check at the update barrier.
 try{
   const draft=JSON.parse(sessionStorage.getItem(caseDraftKey))
   if(draft?.run===course.run){
     for(const [name,answers] of draft.items){
       if(Object.hasOwn(course.caseQuestions,name))saveCaseDraft(name,answers)
     }
   }else sessionStorage.removeItem(caseDraftKey)
 }catch{}
}
async function report(){
 let ready=null,epoch=0
 const cssPromise=getPrintCss()
 root.innerHTML=`<div class="wrap report"><div class="panel noprint" id="reportOptions">
 <h2>Учебный отчёт</h2><p>Проверьте содержимое перед передачей. Выбор действует для HTML, печати и JSON. Журнал для диагностики можно скачать отдельно в настройках.</p>
 <div class="row"><label><input id="profileOpt" type="checkbox" checked> Имя и почта</label>
 <label><input id="also" type="checkbox" checked> Дополнения и работы</label>
 <label><input id="attemptsOpt" type="checkbox" checked> Попытки</label>
 <label><input id="diagnosticOpt" type="checkbox" checked> Входная диагностика</label>
 <label><input id="casesOpt" type="checkbox" checked> Инженерные задачи</label>
 <label><input id="notesOpt" type="checkbox" checked> Наблюдения, поля лабораторных и подписи снимков</label>
 <label><input id="answersOpt" type="checkbox"> Мои ответы на задания и вопросы</label>
 <label><input type="checkbox" id="codeOpt"> Мой код</label><label><input type="checkbox" id="drawOpt" checked> Результаты с графиками</label></div>
 <p id="fileFields" class="compact" role="status"></p>
 <div id="reportError" class="warn" hidden><p role="alert"></p>
 <div class="row"><button id="reportRetry">Повторить</button><button id="reportExclude">Исключить раздел</button></div></div>
 <div class="row section"><button id="html">Скачать HTML</button><button id="json">JSON с состояниями</button><button id="print">Печать / PDF</button></div></div><div id="preview"></div></div>`
 const preview=$('#preview'), buttons=all('#html,#json,#print'), fields=$('#fileFields')
 const errorBox=$('#reportError'), exclude=$('#reportExclude')
 const refresh=async()=>{
    const mine=++epoch
    ready=null
    errorBox.hidden=true
    buttons.forEach(el=>el.disabled=true)
    const opt={extra:$('#also').checked}
    for(const k of ['notes','code','draw','profile','answers','cases','diagnostic','attempts'])opt[k]=$('#'+k+'Opt').checked
    preview.replaceChildren()
    fields.textContent='Готовим предварительный просмотр…'
    try{
      const raw=await api('report',{code:opt.attempts&&opt.code})
      if(epoch!==mine||!preview.isConnected)return
      const selected=selectReport(raw,opt,id=>opt.extra||unit(id)?.route==='core')
      const {pins}=selected
      const CONCURRENCY=5
      let idx=0
      const worker=async()=>{
        while(idx<pins.length){
          if(epoch!==mine||!preview.isConnected)return
          const p=pins[idx++]
          if(p.archived){p.figure='Архивный снимок. Приведены исходные значения.';continue}
          try{
            const s=await api('scene',{unit:p.unit,state:p.state})
            p.figure=sameResult(p,s)?charts(s,false,p.unit):'Интерактив изменился. Сохранены исходные числа без повторно рассчитанного графика.'
          }catch{p.figure='Состояние создано в другой версии.'}
        }
      }
      await Promise.all(Array.from({length:Math.min(CONCURRENCY,pins.length)},worker))
      if(epoch!==mine||!preview.isConnected)return
      const body=reportBody(selected)
      fields.textContent=composition(selected,opt)
      preview.innerHTML=body
      ready={body,data:selected}
      buttons.forEach(el=>el.disabled=false)
    }catch(error){
      if(epoch!==mine||!preview.isConnected)return
      fields.textContent=''
      const option=error.section&&document.getElementById(error.section)
      const section=option?'раздел «'+option.labels[0].textContent.trim()+'»':'учебный отчёт'
      errorBox.querySelector('p').textContent='Не удалось подготовить '+section+'. Повторите попытку'+(option?' или исключите этот раздел.':'.')
      exclude.hidden=!option
      exclude.onclick=()=>{option.checked=false;refresh()}
      errorBox.hidden=false
    }
 }
 $('#reportOptions').onchange=refresh
 $('#reportRetry').onclick=refresh
 $('#print').onclick=()=>{
   if(!ready)return
   beginPrint()
   try{window.print()}finally{finishPrint()}
 }
 $('#json').onclick=()=>{if(ready)download('MLCourse.json',JSON.stringify({version:course.version,...ready.data},(k,v)=>k==='figure'?undefined:v,2))}
 $('#html').onclick=async()=>{
   const snapshot=ready
   const css=await cssPromise
   if(!snapshot||snapshot!==ready||!preview.isConnected)return
   download('MLCourse.html',`<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Отчёт ML Course</title><style>${css}\nbody{background:#fff}main{width:min(960px,100%);margin:24px auto}</style></head><body><main class="wrap report">${snapshot.body}</main></body></html>`,'text/html')
 }
 await refresh()
}
$('#options').onclick=async()=>{
 if(busy||current?.dirty)return toast('Закончите запуск и сохраните программу.')
 const {preview}=await api('storage'),log=await api('journal',{action:'info'}),me=course.profile||{}
 modal('ML Course　'+course.version,`<h3>Профиль</h3><p>${esc(me.name||'Не указан')}${me.email?' · '+esc(me.email):''}　<button id="editProfile">Изменить</button></p>
 ${journalPanel(log)}

 <h3>Данные курса</h3>${course.tray?'<p><strong>ML Course работает в области уведомлений Windows.</strong> Если закрыть вкладку, курс можно открыть двойным щелчком по значку у часов. Значок может быть под стрелкой. Правый щелчок открывает меню управления.</p>':''}<p>Рабочие файлы хранятся локально. При сбросе создаётся резервная копия базы. Программы и файлы запусков остаются на диске.</p>
 <details><summary>Предыдущие запуски · ${preview.length} · ${num(preview.reduce((s,p)=>s+p[2],0)/1024)} КБ</summary>
 ${table(['Занятие','Запуск','Байт'],preview)}<button id="clean">Удалить копии программ и результатов запусков</button></details>
 <div class="row section"><button id="clear">Сбросить прогресс</button><button id="exit">Завершить сервис</button></div>`)
 $('#editProfile').onclick=()=>profileForm(false)
 mountJournal(log,{api,download,uiPrompt,toast})

 $('#clean').onclick=async()=>{if(await uiConfirm('Очистить копии запусков','Удалить копии кода и вывод перечисленных запусков?','Удалить')){const r=await api('storage',{preview,delete:true});toast(r.deleted===undefined?'Список изменился. Откройте настройки снова.':'Очищено запусков　'+r.deleted)}}
 $('#clear').onclick=async()=>{
   const word=await uiPrompt('Сброс прогресса','Введите СБРОС, чтобы обнулить учебные результаты. Профиль и служебный журнал сохранятся.','',v=>v==='СБРОС'?'':'Для подтверждения введите СБРОС','Сбросить')
   if(word!=='СБРОС')return
   if(await remember()===false)return
   current=null;stop()
   const r=await api('reset',{confirm:word})
   configureJournal(r.journal,true)
   course.progress={};course.prepCounts={};course.caseRuns=[];course.diagnostic=null
   caseGeneration++
   caseDrafts.clear()
   try{sessionStorage.removeItem(caseDraftKey)}catch{}
   sessionResults.clear();views.clear();lastRead=null
   history.replaceState(null,'','#home');await navigate();toast('Копия сохранена　'+r.backup)
 }
 $('#exit').onclick=async()=>{if(await remember()===false)return;stop();current=null;leave();await flush();await api('shutdown');dlg.close();document.body.innerHTML='<main><h1>Работа завершена</h1><p>Можно закрыть эту вкладку.</p></main>'}
}
async function watchInstaller(){
 const tab=crypto.randomUUID()
 let preparing='',leaving=false
 const banner=document.createElement('p')
 banner.className='updateBanner';banner.hidden=true;banner.setAttribute('role','status')
 document.body.append(banner)
 const freeze=flag=>{
   root.inert=flag;dlg.inert=flag;$('header').inert=flag
   banner.hidden=!flag
   banner.textContent='Сохраняем работу перед обновлением ML Course…'
 }
 const pulse=async()=>{
   try{
     if(leaving)return
     const {request}=await api('update-page',{tab,ack:preparing})
     if(leaving)return
     if(!request){if(preparing||!banner.hidden)freeze(false);preparing='';return}
     if(preparing===request)return
     // The editor text is stored in the draft. Do not overwrite an external file.
     const c=current
     if(busy)return
     // Blurring a number field may fire a final change event on this tab.
     document.activeElement?.blur()
     freeze(true)
     if(!await flushDraft(c)||c!==current||c?.dirty&&(await call('source',{},c)).hash!==c.source.hash||
         dlg.open&&dlg.querySelector('input,textarea')||caseDrafts.size){
       freeze(false)
       if(caseDrafts.size){
         const name=caseDrafts.keys().next().value
         banner.innerHTML=`Перед обновлением проверьте ответы или сбросьте черновик в наборе <a href="#cases/${name}">${esc(course.cases[name][0])}</a>.`
         banner.hidden=false
       }
       await api('update-page',{tab,ack:'conflict'})
       return
     }
     const remembered=c&&!c.demo&&c.state?await remember(c):true
     if(remembered===false||current!==c||!await flushDraft(c)||c?.conflict){
       freeze(false)
       await api('update-page',{tab,ack:'conflict'})
       return
     }
     banner.textContent='Работа сохранена. После обновления откройте ML Course через ярлык.'
     preparing=request
     await api('update-page',{tab,ack:request})
   }catch{
     if(preparing){banner.textContent='Нет связи с курсом. После обновления откройте ML Course через ярлык.'}
     else freeze(false)
   }
 }
 await pulse()
 let polling=false
 setInterval(async()=>{if(!polling){polling=true;try{await pulse()}finally{polling=false}}},900)
 window.addEventListener('pagehide',()=>{
   leaving=true
   if(!current?.pending&&!current?.conflict)api('update-page',{tab,leave:true}).catch(()=>{})
   else flushDraft(current).then(ok=>{if(ok)return api('update-page',{tab,leave:true})}).catch(()=>{})
 })
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
}
course=await api('course')
prepareCases()
configureJournal(course.journal)
window.addEventListener('ml-journal',e=>{course.journal=e.detail})
if(course.tray)await watchInstaller()
showLearner()
$('#learner').onclick=()=>profileForm(false)
if(!course.profile?.name||!course.journal.chosen)await profileForm(true)
await navigate()


function showLearner(){
 const p=course.profile||{},el=$('#learner')
 el.textContent=p.name||'';el.hidden=!p.name
}
// The first start asks for a name; the e-mail is optional. Both stay on this computer.
function profileForm(first){
 const p=course.profile||{}
 return new Promise(done=>{
   dlg.innerHTML=`<form id="profileForm" class="profile"><h2>${first?'Знакомство':'Профиль'}</h2>
   <p>Имя и почта подписывают ваш учебный отчёт. В диагностическую выгрузку их можно добавить отдельно при скачивании. Для другого учащегося нужен отдельный каталог данных.</p>
   <label>Имя<input id="learnerName" required maxlength="80" autocomplete="name" value="${esc(p.name||'')}"></label>
   <label>Электронная почта · необязательно<input id="learnerEmail" type="email" maxlength="120" autocomplete="email" value="${esc(p.email||'')}"></label>
   ${first&&!course.journal.chosen?modeChoice(course.journal):''}
   <p id="profileError" class="feedback bad" role="status" hidden></p>
   <div class="row"><button class="primary">${first?'Начать':'Сохранить'}</button>${first?'':'<button type="button" id="profileCancel">Отмена</button>'}</div></form>`
   dlg.oncancel=e=>{if(first)e.preventDefault();else done()}
   if(!first)$('#profileCancel').onclick=()=>{dlg.close();done()}
   $('#profileForm').onsubmit=async e=>{
     e.preventDefault()
     try{
       const r=await api('profile',{name:$('#learnerName').value,email:$('#learnerEmail').value})
       if($('#journalMode'))configureJournal(await api('journal',{action:'configure',mode:$('#journalMode').value,epoch:course.journal.epoch}),true)
       course.profile=r.profile;showLearner();dlg.oncancel=null;dlg.close();done()
     }catch(err){$('#profileError').textContent=err.message;$('#profileError').hidden=false}
   }
   if(!dlg.open)dlg.showModal()
   $('#learnerName').focus()
 })
}
async function predict(c){
 stop()
 let base=c.scene,controls=c.unit.controls
 const panel=$('#forecast')
 const n=c.challenge=(c.challenge||0)+1
 if(!base.poe){panel.textContent='Для этой темы используйте вопросы в практике.';return}
 // A slow redraw from the last slider movement must not replace the fixed
 // prediction scene. Keep the requested settings for Undo, even mid-redraw.
 const originalState=structuredClone(c.state)
 clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null
 const request=++serial
 panel.innerHTML='<p>Готовим фиксированный пример…</p>'
 const {before:beforeScene,after:future}=await call('forecast',{},c)
 if(!panel.isConnected||n!==c.challenge)return
 if(base!==c.scene||request!==serial){
   panel.textContent='Условия изменились. Запросите новый прогноз.'
   return
 }
 const poe=beforeScene.poe
 const name=poe.metric
 const param=poe.targetParam
 const spec=controls[param]
 const display=scene=>{
   if(!param)return 'кадр '+scene.state.t
   const value=scene.state.params[param]
   return spec.length===3?esc(spec[2][value]):num(value)
 }
 const promptText=`${param?'«'+esc(spec[0])+'»':'Переход'} · ${display(beforeScene)} → ${display(future)}`
 const before=beforeScene.metrics[name],after=future.metrics[name]
 const options=['Уменьшится','Сохранится','Увеличится']
 const direction=(a,b)=>num(a)===num(b)?1:b>a?2:0
 const good=direction(before,after)
 const second=poe.secondMetric
 const secondBefore=beforeScene.metrics[second],secondAfter=future.metrics[second]
 showResult(c,beforeScene)
 base=c.scene
 panel.innerHTML=`<div class="note" id="poeCard"><div class="poeStep">Шаг 1 из 3 · Прогноз</div>
 <p>Фиксированный пример. ${promptText}. ${esc(poe.question)}</p>
 ${second?`<label>${esc(second)} · сейчас ${num(secondBefore)} <select id="secondPrediction"><option value="">Выберите прогноз</option>${options.map((v,i)=>`<option value="${i}">${v}</option>`).join('')}</select></label>`:''}
 <p>${esc(name)} · сейчас ${num(before)}. Как изменится показатель?</p>
 <div class="row">${options.map((v,i)=>`<button type="button" data-v="${i}">${v}</button>`).join('')}</div><div id="judgement"></div></div>`
 panel.querySelectorAll('button[data-v]').forEach(el=>el.onclick=async()=>{
    if(base!==c.scene)return toast('Условия изменились. Запросите новый прогноз.')
    const choice=$('#secondPrediction')
    if(choice&&choice.value===''){choice.focus();return toast('Выберите прогноз по числу ошибок.')}
    if(choice)choice.disabled=true
    const secondOK=!choice||+choice.value===direction(secondBefore,secondAfter)
    panel.querySelectorAll('button[data-v]').forEach(btn=>btn.disabled=true)
    const right=+el.dataset.v===good&&secondOK
    stop();clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null;serial++
    c.undo.push(originalState);$('#undo').disabled=false
    c.pinScenes?.set(JSON.stringify(beforeScene.state),beforeScene)
    c.pinScenes?.set(JSON.stringify(future.state),future)
    if(c.demo){
      const key=JSON.stringify(beforeScene.state)
      c.pins=c.pins.filter(p=>!(p.label==='До прогноза'&&JSON.stringify(p.state)===key))
      c.pins.unshift({state:structuredClone(beforeScene.state),label:'До прогноза',metrics:beforeScene.metrics})
    }
    else c.pins=(await call('pin',{label:'До прогноза',state:beforeScene.state},c)).pins
    if(!panel.isConnected||n!==c.challenge)return
    pins(c);showResult(c,future)
    note('poe',{unit:c.unit.id,step_type:'predict',outcome:right?'correct':'wrong'})
    const diff=after-before,sign=diff>0?'+':diff<0?'−':''
    const explainList=(poe?.explain?.length===3)?poe.explain:[
      'Новое значение параметра изменило баланс модели и сдвинуло показатель.',
      'В данной конфигурации изменение не затронуло расчёт этого показателя.',
      'Случайный разброс перекрыл влияние настройки.'
    ]
    const correctExplain=(poe?.explain?.length===3&&poe.correctExplain!=null)?poe.correctExplain:(good===1?1:0)
    const whyText=poe?.why||`Показатель «${name}» ${options[good].toLowerCase()}: с ${num(before)} до ${num(after)}.`
    $('#judgement').innerHTML=`<div class="poeStep" style="margin-top:10px">Шаг 2 из 3 · Наблюдение</div>
    <p><b>${right?'Прогноз совпал.':'Сверьте с расчётом.'}</b> ${esc(name)} · ${options[good]}: было ${num(before)}, стало ${num(after)}${Math.abs(diff)>1e-12?` (Δ ${sign}${num(Math.abs(diff))})`:''}. ${second?esc(second)+" · "+num(secondBefore)+" → "+num(secondAfter)+(secondOK?" ✓. ":" — сверьте ответ. "):""}Исходное состояние сохранено в «До прогноза».</p>
    <div class="poeStep">Шаг 3 из 3 · Объяснение</div><p>Выберите точную причину такого изменения:</p>
    <div class="poeExplain">${explainList.map((txt,idx)=>`<button type="button" data-explain="${idx}">${esc(txt)}</button>`).join('')}</div>
    <div id="explainOutcome"></div>`
    $('#judgement').querySelectorAll('button[data-explain]').forEach(btn=>btn.onclick=()=>{
      const chosen=+btn.dataset.explain,explainRight=chosen===correctExplain
      $('#judgement').querySelectorAll('button[data-explain]').forEach((b,idx)=>{
        b.disabled=true
        if(idx===correctExplain)b.classList.add('good')
        else if(idx===chosen)b.classList.add('wrong')
      })
      note('poe',{unit:c.unit.id,step_type:'explain',outcome:explainRight?'correct':'wrong'})
      $('#explainOutcome').innerHTML=`<p class="feedback ${explainRight?'':'bad'}" style="margin-top:8px">${explainRight?'✓ Верное объяснение. ':'Сверьте причину. '}${esc(whyText)}</p>`
    })
 })
}


// A practice report uses only comparisons made on this page. Historical
// runs may have been produced by a different version of the model.
function failureStudy(){
 const box=$('#failureStudy')
 const steps=[['const',.5,8],['forest',.5,8],['forest',.2,8],['forest',.2,1],['forest',.5,1]]
 const runs=new Map()
 const describe=([kind,t,c])=>[kind==='const'?'Постоянный класс':'Лес',String(t).replace('.',','),c]
 box.innerHTML=`<summary>Мини-проект · когда оправдана лишняя тревога?</summary>
   <p>Необязательная работа на синтетических данных AI4I. Сначала сделайте прогноз. Поменяется ли выбор порога, если пропуск отказа станет стоить столько же, сколько ложная тревога?</p>
   <ol><li>Выберите настройки первой строки и нажмите «Проверить на пяти блоках». По матрице ошибок постоянного класса определите число объектов и долю отказов. Объясните, почему исключены идентификаторы и признаки видов отказа.</li>
   <li>Выполните сравнения из таблицы на тех же пяти блоках. Стоимость равна FP + c × FN, где c — цена одного пропуска. Сопоставьте стоимость с долей верных ответов.</li>
   <li>Скачайте заготовку и допишите вывод. В неё войдут последние результаты для каждой строки с открытия этой страницы. После ухода со страницы останется общая история запусков.</li></ol>
   <div id="studyRows"></div><div class="row"><button id="studySave" disabled>Скачать заготовку отчёта</button><span id="studyCount" role="status"></span></div>
   <p class="compact" id="studyDraft" hidden>Есть непроверенный черновик. Сверните мини-проект, чтобы проверить или сбросить ответы.</p>
   <p class="compact" id="studyReturn">Чтобы вернуться к вопросам по набору, сверните мини-проект.</p>`
 function render(){
   box.hidden=$('#dataset').value!=='ai4i'
   if(box.hidden)return
   const head=['Модель','Порог','Цена пропуска','FP','FN','Стоимость','Доля верных','Полнота']
   const rows=steps.map((step,i)=>{
     const m=runs.get(i)
     return [...describe(step),...(m?[m.FP,m.FN,m['Стоимость'],num(m['Контроль']),num(m['Recall отказов'])]:Array(5).fill('—'))]
   })
   $('#studyRows').innerHTML=table(head,rows)
   $('#studyCount').textContent=`Сравнений выполнено · ${runs.size} из ${steps.length}`
   $('#studySave').disabled=runs.size!==steps.length
   $('#studySave').onclick=()=>{
     const lines=[`# Диагностика отказов · AI4I · ML Course ${course.version}`,'',
       'Синтетические данные. Пять стратифицированных блоков с перемешиванием, random_state=42. В лесу 60 деревьев.',
       'Стоимость = FP + цена пропуска × FN. Полнота относится к отказам.','',
       [head,head.map(()=>'---'),...rows].map(row=>'| '+row.join(' | ')+' |').join('\n'),'',
       '1. Сколько наблюдений и отказов? Какие поля нельзя использовать для прогноза и почему?',
       '2. Запишите исходную гипотезу. Чему равна цена молчания при цене пропуска 8?',
       '3. Какой из двух порогов выгоднее при каждой цене? Проверьте стоимость вручную.',
       '4. При какой цене пропуска затраты для этих двух порогов равны?',
       '5. Как проверить вывод на независимых данных до применения модели?','']
     download('MLCourse-AI4I.md',lines.join('\n'),'text/markdown;charset=utf-8')
   }
 }
 return {render,record(args,metrics){
   if(args.name!=='ai4i'||args.split!=='random')return
   const i=steps.findIndex(([k,t,c])=>args.kind===k&&args.threshold===t&&args.cost===c)
   if(i>=0){runs.set(i,metrics);render()}
 }}
}

function applied(initialCase=null){
 let shownDataset=null
 const methods={const:'Постоянный класс',tree:'Дерево',forest:'Лес · 60 деревьев',knn:'5 соседей',logit:'Логистическая регрессия',lda:'LDA · автоматическое сжатие',qda:'QDA · добавка 0,2'}
 const splitLabels={random:'Стратификация',group:'Группы',time:'Порядок'}
 const opts=d=>Object.entries(d).map(([v,t])=>`<option value="${v}">${esc(t)}</option>`).join('')
 root.innerHTML=`<div class="wrap"><h1>Инженерные задачи</h1><p>Сравнивайте модели на одних и тех же контрольных блоках. Результаты сравнений и проверок сохраняются в вашем профиле.</p>
 <div class="panel"><div class="knobs"><label>Данные<select id="dataset">${opts(Object.fromEntries(Object.entries(course.cases).map(([k,a])=>[k,a[0]])))}</select></label>
 <label>Модель<select id="estimator">${opts(methods)}</select></label>
 <label id="splitGroup">Разбиение<select id="split"><option value="random">Случайное</option><option value="group">Группы одинаковых измерений</option><option value="time">По порядку наблюдений</option></select></label>
 <label id="depthGroup">Макс. глубина<input type="number" id="depth" min="1" max="10" value="5"></label>
 <label id="cutoffGroup">Порог тревоги<input id="cutoff" type="number" value="0.5" min="0" max="1" step="0.05"></label>
 <label id="penaltyGroup">Цена пропуска<input id="penalty" type="number" value="8" min="1" max="100" step="1"></label></div>
 <details id="failureStudy" hidden></details>
 <div id="caseInfo"></div><div class="row"><button id="estimate" class="primary">Проверить на пяти блоках</button><label>Сравнение и выгрузка <select id="caseScope"><option value="dataset">Выбранный набор</option><option value="session">Этот набор с открытия вкладки</option><option value="all">Вся история по наборам</option></select></label><button id="caseSave" disabled>Скачать сравнение</button></div>
 <p class="muted" id="caseJob"></p></div><div id="caseHistory"></div><div id="caseResult"></div></div>`
 const casePanel=$('#caseInfo')
 const study=failureStudy()
 if(initialCase&&course.cases[initialCase])$('#dataset').value=initialCase
 const comparisons=()=> (course.caseRuns||[]).filter(r=>r.type==='compare'&&(
    $('#caseScope').value==='all'||(r.name===$('#dataset').value&&
      ($('#caseScope').value!=='session'||sessionResults.has(r.id)))))
 const renderHistory=()=>{
   const saved=comparisons()
   $('#caseSave').disabled=!saved.length
   $('#caseSave').textContent='Скачать сравнение · '+saved.length
   if(!saved.length){$('#caseHistory').innerHTML='<p class="compact">В выбранной истории запусков пока нет.</p>';return}
   const blocks=new Map()
   for(const r of saved){
     const key=JSON.stringify([r.name,r.split,Object.keys(r.metrics).sort()])
     if(!blocks.has(key))blocks.set(key,new Map())
     const block=blocks.get(key)
     const params=r.params||{}
     const match=JSON.stringify([r.kind,r.kind==='tree'?params.depth:null,
       r.name==='ai4i'?[params.threshold,params.cost]:null,Object.entries(r.metrics).sort()])
     if(!block.has(match))block.set(match,[])
     block.get(match).push(r)
   }
   const row=r=>{
     const {depth,threshold,cost}=r.params||{}
     return [r.id,(methods[r.kind]||r.kind)+(r.kind==='tree'?' · '+depth:''),
       r.name==='ai4i'?threshold:'—',r.name==='ai4i'?cost:'—',r.metrics['Обучение'],
       r.metrics['Контроль'],r.metrics['Macro-F1'],r.metrics['Стоимость']??'—']
   }
   const head=['№','Модель','Порог','Цена пропуска','Обучение','Контроль','F1 макро','Стоимость']
   $('#caseHistory').innerHTML=[...blocks.values()].map(block=>{
     const groups=[...block.values()],first=groups[0][0]
     const title=course.cases[first.name]?.[0]||first.name
     return `<section class="panel"><h2>${esc(title)} · ${esc(splitLabels[first.split]||first.split)}</h2>
       ${table([...head,'Запусков'],groups.map(g=>[...row(g[0]),g.length]))}
       ${groups.filter(g=>g.length>1).map(g=>`<details><summary>Совпадающие запуски · № ${g[0].id} и ещё ${g.length-1}</summary>
       ${table([...head,'Когда'],g.map(r=>[...row(r),new Date(r.created*1000).toLocaleString('ru-RU')]))}</details>`).join('')}</section>`
   }).join('')
 }
 const renderQuiz=k=>{
   const qs=course.caseQuestions?.[k]||[]
   if(!qs.length)return ''
   const history=caseHistory(k),draft=caseDrafts.get(k)
   return `<div class="caseQuiz"><h3>Проверка понимания набора</h3>${qs.map((q,idx)=>{
     const prev=draft?.[q.id]??history[idx].value
     const control=q.type==='choice'
       ?`<div class="stack">${caseOrder.get(q).map(j=>`<label><input type="radio" name="case_q_${esc(q.id)}" value="${j}" ${String(prev)===String(j)?'checked':''}><span>${inline(q.options[j])}</span></label>`).join('')}</div>`
       :`<label class="stack">${esc(q.answerSpec?.label||'Числовой ответ')}<input type="text" data-case-q="${esc(q.id)}" placeholder="Число" value="${esc(prev??'')}"></label>`
     const {ok:v,status:statusLine}=history[idx]
     return `<div class="caseQuestion"><p><strong>${idx+1}. ${inline(q.prompt)}</strong></p>${control}<div id="caseWhy_${esc(q.id)}" class="feedback ${v===false?'bad':''}" role="status">${esc(statusLine)}</div></div>`
   }).join('')}<div class="row"><button type="button" id="caseCheckBtn">Проверить ответы по набору</button>
   <button type="button" id="caseDiscard" hidden>Сбросить черновик</button></div>
   <p class="compact" id="caseDraft" hidden>Ответы пока только в этой вкладке. Для сохранения в профиле проверьте их.</p>
   <div id="caseCheckStatus" role="status"></div></div>`
 }
 const draw=()=>{
    const k=$('#dataset').value,[title,links,question]=course.cases[k]
    study.render()
    if(location.hash!=='#cases/'+k)history.replaceState(null,'','#cases/'+k)
    if(shownDataset!==k){
      shownDataset=k
      enter('#cases/'+k);note('dataset',{dataset:k})
    }
    $('#splitGroup').hidden=!k.startsWith('robot')
    $('#depthGroup').hidden=$('#estimator').value!=='tree'
    $('#cutoffGroup').hidden=$('#penaltyGroup').hidden=k!=='ai4i'
    $('#caseInfo').innerHTML=`<p>${esc(question)}</p><p class="row">Связанные занятия　${links.split(' ').map(id=>`<a href="#lesson/${id}">${id}</a>`).join('')}</p>${renderQuiz(k)}`
    const quiz=$('.caseQuiz'),qs=course.caseQuestions[k]
    if(!quiz)return
    const read=()=>Object.fromEntries(qs.map(q=>[q.id,quiz.querySelector(q.type==='choice'?
      `input[name="case_q_${q.id}"]:checked`:`[data-case-q="${q.id}"]`)?.value??'']))
    const showDraft=()=>{
      const dirty=caseDrafts.has(k)
      if(k==='ai4i'){
        $('#studyDraft').hidden=!dirty
        $('#studyReturn').hidden=dirty
      }
      $('#caseDraft').hidden=$('#caseDiscard').hidden=!dirty
      for(const el of quiz.querySelectorAll('[id^=caseWhy_],#caseCheckStatus'))el.hidden=dirty
    }
    showDraft()
    quiz.oninput=()=>{saveCaseDraft(k,read());showDraft()}
    $('#caseDiscard').onclick=()=>{saveCaseDraft(k,null);draw()}
    $('#caseCheckBtn').onclick=async()=>{
      const answers=read(),generation=caseGeneration
      const controls=quiz.querySelectorAll('input,button')
      controls.forEach(el=>el.disabled=true)
      let res
      try{res=await api('case_check',{name:k,answers})}
      catch(error){toast(error.message);return}
      finally{controls.forEach(el=>el.disabled=false)}
      if(generation!==caseGeneration)return
      if(res.caseRuns)mergeCaseRuns(res.caseRuns)
      // The learner may have changed datasets or typed a new answer in a
      // redrawn form while the service was committing this check.
      saveCaseDraft(k,caseDrafts.get(k))
      if(!quiz.isConnected){
        if(casePanel.isConnected&&shownDataset===k)draw()
        return
      }
      showDraft()
      qs.forEach((q,idx)=>{
        const el=$(`#caseWhy_${q.id}`),ok=Boolean(res.verdict?.[idx])
        el.className='feedback'+(ok?'':' bad')
        el.innerHTML=(ok?'✓ ':'')+inline(res.why?.[idx]||'')
      })
      const st=$('#caseCheckStatus')
      st.className='feedback'+(res.passed?'':' bad')
      st.textContent=res.passed?'✓ Все ответы по набору верны.':'Проверьте отмеченные пункты.'
    }
 }
 $('#dataset').onchange=$('#estimator').onchange=()=>{
   $('#caseResult').replaceChildren()
   $('#caseJob').textContent=''
   draw();renderHistory()
 }
 $('#caseScope').onchange=renderHistory
 for(const field of ['#depth','#cutoff','#penalty','#split']){
   $(field).oninput=()=>{
     $('#caseResult').replaceChildren()
     if(!$('#estimate').disabled)$('#caseJob').textContent=''
   }
 }
 draw();renderHistory()
 $('#caseSave').onclick=()=>{
   const runs=comparisons().map(({id,created,name,kind,split,params,metrics})=>
     ({id,created,name,kind,split,params,metrics,result:sessionResults.get(id)}))
   const scope=$('#caseScope').value
   const payload={scope,dataset:scope==='all'?null:$('#dataset').value,runs}
   download('MLCourse-сравнение.json',JSON.stringify(payload,null,2))
 }
 $('#estimate').onclick=async()=>{
    const name=$('#dataset').value,kind=$('#estimator').value,split=name.startsWith('robot')?$('#split').value:'random'
    const numbers=all('.knobs label:not([hidden]) input')
    if(!numbers.every(el=>el.value&&el.reportValidity()))return toast('Проверьте параметры.')
    const args={name,kind,split,depth:+$('#depth').value,threshold:+$('#cutoff').value,cost:+$('#penalty').value}
    const currentJob=$('#caseJob'),button=$('#estimate'),generation=caseGeneration
    button.disabled=true;currentJob.textContent='Обучаем пять моделей на CPU…'
    try{
       const r=await api('case',args)
       if(generation!==caseGeneration)return
       sessionResults.set(r.runId,r)
       mergeCaseRuns([{id:r.runId,created:Math.floor(Date.now()/1000),type:'compare',name,kind,split,params:args,metrics:r.metrics}])
       if(!currentJob.isConnected)return
       const title=course.cases[name][0],desc=methods[kind]+(kind==='tree'?' · '+args.depth:'')
       const source=course.sources[r.source]
       currentJob.textContent='Готово. Для следующего сравнения измените один параметр.'
       study.record(args,r.metrics)
       if($('#dataset').value!==name||$('#estimator').value!==kind||
          (name==='ai4i'&&(args.threshold!==+$('#cutoff').value||args.cost!==+$('#penalty').value))||
          (kind==='tree'&&args.depth!==+$('#depth').value)||
          (name.startsWith('robot')&&split!==$('#split').value)){
         currentJob.textContent='Готово. Запуск с прежними настройками сохранён в истории.';return
       }
       $('#caseResult').innerHTML=`<div class="panel"><h2>${title} · ${desc}</h2>${r.lowRank?'<p class="warn">В одном или нескольких классах недостаточно независимых наблюдений для оценки полной ковариации. Сравните с LDA и проверьте устойчивость QDA.</p>':''}<p>Среднее по пяти блокам. ${{random:'Стратификация с перемешиванием, random_state=42.',group:'Одинаковые векторы признаков остаются в одном блоке.',time:'Обучаемся на прошлом и проверяем на следующих строках.'}[split]} Стандартизация для kNN, логистической модели и дискриминантного анализа оценивается на обучающей части каждого блока.</p>
       <div class="metrics">${Object.entries(r.metrics).map(([k,v])=>`<div><small>${esc(k)}</small><strong>${num(v)}</strong></div>`).join('')}</div>
       ${table(['Блок','В обучении','В контроле','Accuracy обучения','Accuracy контроля','F1 макро'],r.rows)}
       <h3>Матрица ошибок · только контроль</h3>${charts({matrix:r.matrix,matrixLabels:r.classes},false,'')}
       ${r.rules?`<details><summary>Первые уровни дерева из блока 1</summary><pre class="script">${esc(r.rules)}</pre></details>`:''}
       <p>Если для класса нет верных положительных ответов, вклад в F1 здесь равен нулю. Повторный выбор настроек по этим блокам требует дополнительной независимой проверки.</p>
       ${readingLink(r.source,course.references[r.source],esc)} · ${esc(source.license)}</div>`
    }finally{button.disabled=false}
 }
}


function bonus(c,q){
 let controls=''
 if(q.options)controls=`<div class="stack">${q.options.map((v,i)=>`<label><input name="variant" value="${i}" type="radio"> ${esc(v)}</label>`).join('')}</div>`
 if(q.count)controls=`<div class="bonusFields" style="grid-template-columns:repeat(${q.cols},1fr)">${Array.from({length:q.count},(_,i)=>`<input aria-label="Ячейка ${i+1}">`).join('')}</div>`
 const host=q.live&&$('#liveBonus')?$('#liveBonus'):$('#tasks')
 const heading=q.live?'Дополнительно · проверьте свои настройки':'Дополнительная задача'
 host.insertAdjacentHTML('beforeend',`<div class="note" id="bonus"><div class="row spread"><strong>${heading}</strong><span id="bonusDone" class="bonusDone" hidden>Выполнено ✓</span></div><p style="white-space:pre-line">${esc(q.prompt)}</p>${controls}
 <button id="tryBonus">${q.live?'Проверить настройки':'Сверить решение'}</button><p id="bonusResult" role="status"></p></div>`)
 const readValues=()=>all(q.options?'#bonus input:checked':'#bonus input').map(x=>x.value)
 if(!q.live){
   const onEdit=()=>{
     if($('#bonusDone'))$('#bonusDone').hidden=true
     if($('#bonusResult')){$('#bonusResult').textContent='';$('#bonusResult').className=''}
     const vals=readValues()
     c.bonusState=vals.some(v=>v!=='')?{values:vals}:null
     saveDraft(c)
   }
   $('#bonus').addEventListener('input',onEdit)
   $('#bonus').addEventListener('change',onEdit)
 }
 $('#tryBonus').onclick=async()=>{
    const values=readValues()
    const version=serial
    const result=await call('transfer',{values,state:c.state})
    if(current!==c||q.live&&version!==serial)return
    const target=$('#bonusResult')
    target.textContent=(result.correct?'Верно. ':'Пока не получилось. ')+result.why
    target.className=result.correct?'feedback':'feedback bad'
    if($('#bonusDone'))$('#bonusDone').hidden=!result.correct
    c.bonusState=q.live?{passed:Boolean(result.correct),why:result.why||'',state:structuredClone(c.state)}:{values,passed:Boolean(result.correct),why:result.why||''}
    saveDraft(c)
 }
}


// The URL identifies the route. Drafts and reading positions belong to this tab.
function itinerary(c){
 const k=c.unit.id,part=k.split('.')[0],slug=c.hash.split('/')[2]
 const pair=/^\d+$/.test(slug)?Object.entries(course.routes)[Number(slug)]:null,custom=pair?.[1].split(' ').includes(k)
 const list=custom?pair[1].split(' ').map(unit):c.unit.route==='core'?core():group(part)
 const at=list.findIndex(i=>i.id===k),to=id=>'#'+(c.demo?'demo':'lesson')+'/'+id+(custom&&list.some(u=>u.id===id)?'/'+slug:'')
 const title=c.demo?'Демонстрация':custom?pair[0]:c.unit.route==='core'?'Основной курс':part==='P'?'Лабораторные работы':part==='X'?'Углубление':'Дополнение '+part
 return {list,at,part,custom,title,to}
}
function directions(c){
 const {list,at,title,to,custom,part}=itinerary(c)
 const link=(dir,id,label)=>{
   const u=list[at+dir],caption=u?label+' занятие · '+u.id+' '+u.title:''
   if(!u)return dir<0?'':`<a id="lessonNext" class="btn primary" href="${c.demo?'#demo':part==='P'&&!custom?'#labs':'#home'}">К списку ↑</a>`
   return `<a id="${id}" class="btn ${dir>0?'primary':''}" aria-label="${esc(caption)}" title="${esc(caption)}" href="${to(u.id)}">${dir<0?'← Назад':''}<span>${u.id}</span>${dir>0?'Далее →':''}</a>`
 }
 const place=c.demo?title:part==='X'||part==='P'||custom?title:'Лекция '+part
 return `<div class="journey noprint" role="navigation" aria-label="Навигация по занятиям">
 <button id="contents" aria-haspopup="dialog">☰ Содержание</button>
 <button id="topLesson" title="К заголовку занятия"><strong>${esc(place)}</strong><span>${at+1} из ${list.length}</span><b>${c.unit.id}</b></button>
 <div class="switch" role="group" aria-label="Часть занятия">${pagesOf(c).map(([k,name])=>`<button data-tab="${k}" aria-pressed="false">${name}</button>`).join('')}</div>
 ${link(-1,'lessonPrev','Предыдущее')}${link(1,'lessonNext','Следующее')}</div>`
}
function rail(c){
 const {list,at,title,to,custom,part}=itinerary(c),section=custom?list:group(part)
 const n=section.filter(u=>course.progress[u.id]===3).length
 const name=custom?title:part==='X'||part==='P'?title:'Лекция '+part
 return `<div class="sidehead"><b>${esc(name)}</b> <small>${n} / ${section.length}</small></div>${pct(n,section.length)}
 <div class="outline">${section.map(u=>`<a href="${to(u.id)}" ${u.id===list[at].id?'aria-current="page"':''}><b>${course.progress[u.id]===3?'✓ ':''}${u.id}</b>${esc(u.title)}</a>`).join('')}</div>
 <div class="sidelinks">${custom?`<a href="#lesson/${c.unit.id}">Выйти из маршрута</a>`:''}<a href="#help">Словарь и источники</a><a href="#home">Курс</a></div>`
}
function alignRail(){
 const a=$('.outline [aria-current]'),box=$('.outline')
 if(!a||!box?.clientHeight)return
 const bottom=a.offsetTop+a.offsetHeight
 if(a.offsetTop>=box.scrollTop&&bottom<=box.scrollTop+box.clientHeight)return
 const previous=a.previousElementSibling
 const anchor=previous&&bottom-previous.offsetTop<=box.clientHeight?previous:a
 box.scrollTop=anchor.offsetTop-2
}
function previousWork(c){
 modal('Прежние редакции · '+c.unit.id,`<p>Это архив. Черновики не входят в отчёт и не заменяют текущую попытку.</p>
   <label>Попытка <select id="editionPicker">${c.previousEditions.map(a=>`<option value="${a.id}">№${a.id} · ${new Date(a.created*1000).toLocaleString('ru-RU')} · ${esc(a.revision)}</option>`).join('')}</select></label>
   <div id="oldFiles" aria-live="polite"></div>`)
 const picker=$('#editionPicker'),box=$('#oldFiles')
 picker.onchange=async()=>{
   const previous=Number(picker.value)
   box.textContent='Читаем архив…'
   try{
     const record=await call('previous_edition',{previous},c)
     if(!box.isConnected||Number(picker.value)!==previous)return
     const {draft,source}=record
     const {editor,...fields}=draft
     const show=(title,value)=>value==null?'':`<h3>${title}</h3><pre class="script">${esc(value)}</pre>`
     box.innerHTML=`<p>Редакция ${esc(record.revision)} · ${status(record.phase)} на момент сохранения</p>`+
       show('Код в черновике',editor?.text)+show('Последний сохранённый файл',source)+
       show('Поля черновика',Object.keys(fields).length?JSON.stringify(fields,null,2):null)
     if(!box.querySelector('pre'))box.insertAdjacentHTML('beforeend','<p>Черновика и файла для этой попытки нет.</p>')
   }catch(error){if(Number(picker.value)===previous)box.textContent=error.message}
 }
 picker.onchange()
}
function contents(c){
 const {list,to,part,custom,title}=itinerary(c),mode=c.demo?'demo':'lesson'
 const sections=[...new Set(course.units.map(u=>u.id.split('.')[0]))]
 modal('Содержание курса',`<input type="search" id="findLesson" placeholder="Тема, занятие или слайд 07/24" aria-label="Поиск занятия">
 <div class="row spread compact"><a href="#${c.demo?'demo':'home'}">${c.demo?'Все демонстрации':'Курс'}</a>${custom?`<a href="#${mode}/${c.unit.id}">Выйти из маршрута</a>`:''}<a href="#help">Справочник</a></div><div id="found"></div>`)
 const input=$('#findLesson')
 input.oninput=()=>{
    const q=input.value.toLowerCase().trim()
    const html=(items,name,open)=>{
      const matches=items.filter(u=>[u.id,u.title,u.lead,name,...(course.detailTitles[u.id]||[]),
        u.id==='05.07'?'X.09 CART усечение':''].join(' ').toLowerCase().includes(q))
      if(!matches.length)return ''
      return `<details class="chapter" ${open||q?'open':''}><summary>${esc(name)} · ${matches.length}</summary>${matches.map(u=>line(u,mode,to(u.id),true)).join('')}</details>`
    }
    const pos=q.match(/^(\d{1,2})\s*\/\s*(\d*)$/)
    const deck=pos?.[1].padStart(2,'0')
    const hits=q?Object.entries(course.slides).filter(([page,[,topic]])=>pos?
       page.startsWith(deck+'/')&&(!pos[2]||Number(page.split('/')[1])===Number(pos[2])):
       q.length>=3&&topic.toLowerCase().includes(q)):[]
    const pages=hits.length?`<details class="chapter" ${pos?'open':''}><summary>Слайды · ${hits.length}</summary>${hits.map(([page,[study,topic,shown,owner]])=>{
       const u=unit(study==='-'?owner:study)
       const tags=[shown?'':'скрытый',study==='-'?'без отдельного разбора':'',u.route==='extra'?'дополнение':''].filter(Boolean)
       if(custom&&!list.includes(u))tags.push('вне маршрута')
       return `<a class="item" href="${to(u.id)}${course.slideActions.includes(page)?'/s'+page.replace('/','-'):''}"><span class="num">${page}</span><span>${esc(topic)}<br><small>${esc(u.title)}${tags.length?' · '+tags.join(' · '):''}</small></span><b>${u.id}</b></a>`
    }).join('')}</details>`:''
    const chapters=sections.map(s=>html(group(s).filter(u=>!custom||!list.includes(u)),(custom?'Вне маршрута · ':'')+s+' · '+group(s)[0].module,!custom&&s===part)).join('')
    $('#found').innerHTML=((custom?html(list,title,true):'')+chapters+pages)||'<p>Совпадений нет.</p>'
    all('#found a').forEach(a=>a.onclick=e=>{
       dlg.close()
       followTopic(e,c)
    })
 }
 input.oninput();input.focus()
}
function draftStatus(c,message,action){
 if(c!==current)return
 const el=$('#draftStatus')
 if(!el)return
 el.textContent=message
 if(action){
   const b=document.createElement('button')
   b.textContent='Разобраться';b.onclick=action;el.append(' ',b)
 }
}
function compareExperiment(c){
 if(c!==current)return
 const conflict=c.experimentConflict
 modal('Опыт изменён в другой вкладке',`<p>Ваши изменения не заменили сохранённый опыт. Перед загрузкой сохранённой версии можно скачать свою и позже открыть её через импорт данных.</p>
 <div class="row"><button id="keepExperiment">Скачать свой опыт</button>
 <button id="readExperiment">Загрузить сохранённый опыт</button></div>`)
 $('#keepExperiment').onclick=()=>download(c.unit.id+'-experiment.json',JSON.stringify({
   unit:c.unit.id,version:course.version,state:c.gesture?.before??c.state
 }))
 $('#readExperiment').onclick=async()=>{
   try{
     stop();clearTimeout(sceneTimer);sceneAbort?.abort();sceneAbort=null
     const n=++serial,result=await call('scene',{state:conflict.state},c)
     if(c!==current||n!==serial)return
     c.experimentConflict=null
     c.stateVersion=conflict.stateVersion
     c.savedState=JSON.stringify(result.state)
     c.undo=[];$('#undo').disabled=true
     showResult(c,result)
     dlg.close()
   }catch{toast('Не удалось загрузить сохранённый опыт. Повторите попытку.')}
 }
}
function compareDraft(c){
 if(c!==current)return
 const changed=c.conflict.attempt
 modal(changed?'Попытка изменилась':'Две версии черновика',`<p>${changed?esc(changed)+' ':''}Прежде чем перечитать изменения, скопируйте нужные данные из своей версии.</p>
 <label>Моя версия<textarea id="mine" rows="6" readonly></textarea></label>
  <label ${changed?'hidden':''}>Сохранённая версия<textarea id="theirs" rows="6" readonly></textarea></label>
  <div class="row"><button id="copyDraft">Скопировать свою</button><button id="readDraft">${changed?'Открыть актуальную попытку':'Перечитать сохранённую'}</button></div>`)
 const mine=changed?{unit:c.unit.id,state:c.gesture?.before??c.state,draft:c.pending??c.draft}:c.pending
 $('#mine').value=JSON.stringify(mine,null,2)
 if(!changed)$('#theirs').value=JSON.stringify(c.conflict.draft,null,2)
 $('#copyDraft').onclick=async()=>{
   try{await navigator.clipboard.writeText($('#mine').value);toast('Скопировано')}
   catch{$('#mine').select();toast('Скопируйте выделенный текст с клавиатуры.')}
 }
 $('#readDraft').onclick=async()=>{
   if(changed){
     clearTimeout(c.draftTimer);clearTimeout(saveTimer)
     try{sessionStorage.removeItem(draftKey(c))}catch{}
     current=null
     location.reload()
     return
   }
   if(c.conflict.file){
     const draft={...c.draft,editor:undefined}
     if(c.prep&&draft.editors)delete draft.editors[c.prep.slot]
     const result=await call('draft',{draft,owner:c.owner,version:c.version},c)
     if(result.conflict){c.conflict=result;return compareDraft(c)}
   }
   sessionStorage.removeItem(draftKey(c));c.pending=null;c.conflict=null;c.dirty=false
   dlg.close();views.delete(c.attempt.id);openLesson(c.unit.id)
 }
}
function saveDraft(c){
 if(c!==current||!c?.owner||!c.attempt?.id)return
 const answers=Object.fromEntries(all('#tasks input[id^=answer]').map(el=>[el.id,el.value]))
 const picks=all('#tasks input[type=radio]:checked').map(el=>[el.name,el.value])
 const draft={answers,picks,note:$('#note')?.value??c.attempt.note,labSummary:c.unit.lab?readLabSummary():null,...(c.bonusState?{bonus:c.bonusState}:{})}
 if(c.prep){
   const slot=c.prep.slot
   draft.editors={...(c.pending||c.draft)?.editors}
   if(c.dirty)draft.editors[slot]={text:$('#source').value,base:c.source.hash}
   else delete draft.editors[slot]
 }else if(c.dirty)draft.editor={text:$('#source').value,base:c.source.hash}
 // A delayed change event on blur must not replace a more recent draft from another tab.
 if(!c.pending&&JSON.stringify(draft)===JSON.stringify(c.draft))return
 c.pending=draft
 try{sessionStorage.setItem(draftKey(c),JSON.stringify({version:c.version,draft}))}catch{}
 if(c.conflict)return
 draftStatus(c,'Сохраняем черновик…')
 clearTimeout(c.draftTimer);c.draftTimer=setTimeout(()=>flushDraft(c),300)
}
async function flushDraft(c){
 if(!c?.owner)return true
 clearTimeout(c.draftTimer)
 if(c.writing)return c.writing
 c.writing=(async()=>{
   try{
     while(c.pending&&!c.conflict){
       const draft=c.pending
       const r=await call('draft',{draft,version:c.version,owner:c.owner},c)
       if(r.conflict){
         c.conflict=r
         draftStatus(c,'Есть изменения в другой вкладке.',()=>compareDraft(c))
         break
       }
       c.version=r.version;c.draft=draft
       if(c.pending===draft){
          c.pending=null
          try{sessionStorage.removeItem(draftKey(c))}catch{}
          draftStatus(c,'Черновик сохранён в профиле')
       }
     }
     return !c.pending&&!c.conflict
   }catch(e){
     if(e.code==='attempt_changed')return false
     draftStatus(c,'Черновик не сохранён. Проверьте соединение.',()=>flushDraft(c))
     return false
   }
 })()
 try{return await c.writing}finally{c.writing=null}
}
function capture(c){
 if(c?.demo||!c?.state||c!==current)return
 const answers=Object.fromEntries(all('#tasks input[id^=answer]').map(el=>[el.id,el.value]))
 const illustrations=all('.mathExplore input').map(el=>el.value)
 const focus=root.contains(document.activeElement)?document.activeElement.id:null
 const area=$('#source')
 const caret=area&&tab==='tasks'?{start:area.selectionStart,end:area.selectionEnd,direction:area.selectionDirection,
   top:area.scrollTop,left:area.scrollLeft,slot:c.prep?.slot}:null
 views.set(c.attempt.id,{focus,caret,miniAnswers:c.miniAnswers,positions:c.positions,picks:all('#tasks input[type=radio]:checked').map(el=>[el.name,el.value]),illustration:illustrations[0],illustrations,answers,tab,y:scrollY,job:c.job,open:all('.reading details').map(d=>d.open)})
}
function resumeView(c){
 if(c.demo)return
 const v=views.get(c.attempt.id)
 let draft=c.draft||{}
 try{
   const unsent=JSON.parse(sessionStorage.getItem(draftKey(c))||'null')
   if(unsent){
     c.pending=unsent.draft
     if(unsent.version!==c.version){
       c.conflict={draft};draftStatus(c,'Осталась несохранённая версия.',()=>compareDraft(c))
     }else draft=c.pending
     if(!c.conflict)draftStatus(c,'Черновик ожидает сохранения.',()=>flushDraft(c))
   }
 }catch{}
 if(c.prep)draft={...draft,editor:draft.editors?.[c.prep.slot]}
 if(draft.editor&&$('#source')){
   if(draft.editor.base===c.source.hash){
     $('#source').value=draft.editor.text;c.dirty=draft.editor.text!==c.source.text;c.pyEditor.refresh()
     if(c.dirty)$('#file').textContent='Восстановлен черновик · '+c.source.path
   }else if(draft.editor.text!==c.source.text){
     c.pending=draft;c.conflict={draft:{editor:c.source.text},file:true}
     draftStatus(c,'Файл изменился вне курса.',()=>compareDraft(c))
   }
 }
 const src=draft
 lastRead=c.hash
 if(!src)return
 for(const [id,value] of Object.entries(src.answers||{}))if(/^answer\d+$/.test(id)&&$('#'+id))$('#'+id).value=value
 if(v)c.positions=v.positions
 for(const [name,value] of (src.picks||[])){const el=all('#tasks input[type=radio]').find(el=>el.name===name&&el.value===value);if(el)el.checked=true}
 if(draft?.labSummary)restoreLabDraft(draft.labSummary,course.labForms[c.unit.id])
 if(draft?.bonus&&$('#bonus')&&c.unit.bonus){
   const b=draft.bonus,q=c.unit.bonus
   const showOutcome=()=>{
     if(typeof b.passed!=='boolean')return
     const target=$('#bonusResult')
     if(target){target.textContent=(b.passed?'Верно. ':'Пока не получилось. ')+(b.why||'');target.className=b.passed?'feedback':'feedback bad'}
     if($('#bonusDone'))$('#bonusDone').hidden=!b.passed
   }
   if(!q.live){
     if(q.count&&Array.isArray(b.values))all('#bonus input').forEach((el,i)=>{if(b.values[i]!=null)el.value=b.values[i]})
     if(q.options&&b.values?.length){
       const pick=all('#bonus input[name="variant"]').find(el=>el.value===String(b.values[0]))
       if(pick)pick.checked=true
     }
     showOutcome()
     c.bonusState=structuredClone(b)
   }else if(b.state&&JSON.stringify(b.state)===JSON.stringify(c.state)){
     showOutcome()
     c.bonusState=structuredClone(b)
   }
 }
 if(draft?.note!=null&&$('#note')&&draft.note!==c.attempt.note){
   $('#note').value=draft.note;c.attempt.note=draft.note
   if($('#labNoteCount'))$('#labNoteCount').textContent=`${draft.note.trim().length} / 50 знаков`
 }
 if(c.prep)prepFeedback(c)
 if(v?.job&&$('#codeStatus')){c.job=v.job;$('#codeStatus').textContent='Для проверки доступен предыдущий запуск.'}
 if(v&&restoreReading){
   goTab(v.tab)
   const sliders=all('.mathExplore input')
   if(v.illustrations?.length)sliders.forEach((s,i)=>{if(v.illustrations[i]!==undefined){s.value=v.illustrations[i];s.oninput()}})
   else if(sliders[0]&&v.illustration!==undefined){sliders[0].value=v.illustration;sliders[0].oninput()}
   all('.reading details').forEach((el,i)=>el.open=!!v.open[i])
   const target=v.focus&&document.getElementById(v.focus)
   if(target?.offsetHeight)target.focus({preventScroll:true})
   document.fonts.ready.then(()=>{
     if(c!==current)return
     const area=$('#source')
     if(area&&v.caret&&v.caret.slot===c.prep?.slot){
       const {start,end,direction,top,left}=v.caret
       area.setSelectionRange(start,end,direction)
       area.scrollTop=top;area.scrollLeft=left
       c.pyEditor?.refresh()
     }
     window.scrollTo(0,v.y)
   })
 }
}
