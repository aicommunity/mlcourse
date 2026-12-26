import {esc} from './plots.js'

// Build one projection for preview, printing and both downloads. Never forward
// the raw event stream or execution proof (which includes program output).
const pick=(item,names)=>Object.fromEntries(names.split(' ').filter(k=>Object.hasOwn(item,k)).map(k=>[k,item[k]]))
// Released databases hold {verdict, passed}. Also accept a bare list.
// Grade only the questions present at the time of the check.
export function caseAssessment(raw){
 const stored=Array.isArray(raw)?raw:raw?.verdict
 const verdict=Array.isArray(stored)?stored.map(v=>typeof v==='boolean'?v:null):[]
 const complete=verdict.length>0&&!verdict.includes(null)
 const passed=complete?verdict.every(Boolean):null
 return {verdict,passed:raw?.passed!==undefined&&raw.passed!==passed?null:passed}
}

// Historical records predate question snapshots. A current option must
// never be substituted for an old answer just because its index matches.
export function caseSnapshot(row){
 const questions=row?.params?.questions
 if(!Array.isArray(questions)||!questions.every(q=>typeof q?.id==='string'&&typeof q.prompt==='string'&&
     (q.type==='number'||q.type==='choice'&&Array.isArray(q.options)&&q.options.every(s=>typeof s==='string'))))return []
 return questions.map(q=>pick(q,q.type==='choice'?'id type prompt options':'id type prompt'))
}

export function caseAnswer(value,question,previous=false){
 if(question?.type==='choice'&&/^\d+$/.test(String(value))){
   const index=Number(value)
   if(!previous&&question.options?.[index]!=null)return question.options[index]
   return 'вариант №'+(index+1)+' (исходный порядок)'
 }
 return typeof value==='object'?JSON.stringify(value):String(value??'')
}

// Keep optional sections independent. A failed section can be excluded by
// the learner without publishing a partial report under the original options.
export function reportSection(section,build){
 try{return build()}
 catch(cause){throw Object.assign(new Error('Ошибка раздела отчёта',{cause}),{section})}
}

export function selectReport(raw,opt,include){
 const attempts=opt.attempts===false?[]:reportSection('attemptsOpt',()=>raw.attempts.filter(a=>a.archived?opt.extra:include(a.unit)).map(a=>{
   const row=pick(a,'unit id revision created phase hints seed title topic accepted_job accepted_hash test_version archived prepCounts')
   if(opt.notes)row.note=a.note
   if(opt.code&&a.code!=null)row.code=a.code
   if(a.exercises)row.exercises=a.exercises.map(q=>pick(q,'id title required variant revision accepted_job hash attempted archived'+(opt.code?' code':'')))
   const answers=Object.fromEntries(Object.entries(a.answers||{}).filter(([k])=>k==='summary'?opt.notes:opt.answers))
   if(Object.keys(answers).length)row.answers=answers
   return row
 }))
 const progress=Object.fromEntries(Object.entries(raw.progress).filter(([id])=>include(id)))
 const pins=opt.draw?reportSection('drawOpt',()=>raw.pins.filter(p=>p.archived?opt.extra:include(p.unit)).map(p=>
    pick(p,'id unit state metrics created topic engine archived'+(opt.notes?' label':'')))):[]
 const selected={progress,attempts,pins,date:new Date().toISOString()}
 if(opt.profile&&raw.profile)selected.profile=pick(raw.profile,'name email')
 if(opt.cases)selected.caseRuns=reportSection('casesOpt',()=>(raw.caseRuns??[]).map(r=>{
    const row=pick(r,'id created type name kind split metrics verdict'+(opt.answers?' answers':''))
    if(row.type==='check'){
      const questions=caseSnapshot(r)
      row.previousEdition=!questions.length
      row.params=opt.answers&&questions.length?{questions}:{}
      row.verdict=caseAssessment(row.verdict)
    }else{
      row.params=pick(r.params??{},'depth threshold cost')
    }
    return row
 }))
 if(opt.diagnostic&&raw.diagnostic)selected.diagnostic=reportSection('diagnosticOpt',()=>({...pick(raw.diagnostic,'id created score total recommended breakdown completed'+(opt.answers?' answers':'')),answered:Object.keys(raw.diagnostic.answers||{}).length}))
 return selected
}

export function shownAnswers(row,questions=[]){
 const items=Object.entries(row?.answers||{}).filter(([key])=>key!=='summary')
 if(!items.length)return ''
 return '<div class="reportAnswers"><strong>Ответы</strong><ul>'+items.map(([k,v])=>{
   const choice=/^c\d+$/.test(k)
   const question=questions.find(q=>q.id===k)
   if(row.type==='check'){
     const title=!row.previousEdition&&question?.prompt||(/^q\d+$/.test(k)?'Вопрос '+k.slice(1):k)
     return '<li>'+esc(title)+' — '+esc(caseAnswer(v,question,row.previousEdition))+'</li>'
   }
   const name=question?.prompt??(choice?'Вопрос '+(Number(k.slice(1))+1):/^\d+$/.test(k)?'Задание '+(Number(k)+1):k)
   const value=choice&&/^\d+$/.test(String(v))?'вариант '+(Number(v)+1):typeof v==='object'?JSON.stringify(v):String(v)
   return '<li>'+esc(name)+' — '+esc(value)+'</li>'
 }).join('')+'</ul></div>'
}

export function composition(data,opt){
 const parts=['прогресс']
 if(data.attempts.length)parts.push('номера попыток и вариантов, даты, редакции заданий, уровни подсказок и идентификаторы проверенных запусков')
 if(data.pins.length)parts.push('состояния моделей и показатели для '+data.pins.length+' снимков')
 if(data.caseRuns?.length)parts.push('разбиения, параметры и результаты инженерных задач')
 if(data.diagnostic)parts.push('результаты по разделам входной диагностики')
 if(opt.answers)parts.push('ответы выбранных разделов с исходными индексами от нуля')
 if(opt.notes&&data.attempts.length)parts.push('наблюдения и поля лабораторных')
 if(opt.notes&&data.pins.length)parts.push('названия сохранённых снимков')
 if(opt.code&&data.attempts.length)parts.push('тексты программ')
 if(data.profile)parts.push('имя и указанный адрес почты')
 return 'В JSON '+(parts.length===1?'войдёт ':'войдут ')+parts.join(', ')+'. Графики в JSON сохраняются как данные. Журнал действий и консольный вывод в отчёт не входят.'
}
