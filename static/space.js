(()=>{
const body=document.body,side=document.querySelector('#sx-side')
if(!side)return
const key='slotix-layout-'+body.dataset.space
let prefs={}
try{prefs=JSON.parse(localStorage.getItem(key)||'{}')||{}}catch{}
const defaults=JSON.parse(document.getElementById('crm-control-layout')?.textContent||'{}')
const previous=prefs.controlDefaults||{}
for(const name of ['density','canvas','shape','dock']){
 if(previous[name]===defaults[name])continue
 if(defaults[name]){
  if(!previous[name]){prefs.localBeforeAI=prefs.localBeforeAI||{};prefs.localBeforeAI[name]=prefs[name]}
  prefs[name]=defaults[name]
 }else prefs[name]=prefs.localBeforeAI?.[name]
}
prefs.controlDefaults=defaults
try{localStorage.setItem(key,JSON.stringify(prefs))}catch{}
for(const name of ['density','canvas','shape','dock']){
 if(typeof prefs[name]==='string')body.dataset[name]=prefs[name]
 const el=document.querySelector('[data-pref="'+name+'"]')
 if(!el)continue
 if(prefs[name])el.value=prefs[name]
 el.onchange=()=>{
  body.dataset[name]=prefs[name]=el.value
  try{localStorage.setItem(key,JSON.stringify(prefs))}catch{document.querySelector('#sx-saved').textContent='Браузер не разрешил сохранение. Изменения действуют до перезагрузки.'}
 }
}
const search=document.querySelector('#sx-search'),shade=document.querySelector('.sx-shade'),mobile=matchMedia('(max-width:900px)'),nav=document.querySelector('#sx-links')
let prev
function menu(on){
 if(!mobile.matches)return
 if(on)prev=document.activeElement
 body.classList.toggle('menu-show',on);shade.hidden=!on
 for(const el of document.querySelectorAll('#content,#sx-mobile,#sx-dock'))el.inert=on
 document.querySelectorAll('[data-open]').forEach(el=>el.setAttribute('aria-expanded',String(on)))
 if(on)side.querySelector('[data-close]').focus()
 else{if(prev&&mobile.matches)prev.focus();search.value='';filter()}
}
const folded=new Set(Array.isArray(prefs.folded)?prefs.folded:[])
for(const button of nav.querySelectorAll('[data-group]')){
 button.onclick=()=>{
  const id=button.dataset.group
  if(folded.has(id))folded.delete(id);else folded.add(id)
  prefs.folded=[...folded]
  try{localStorage.setItem(key,JSON.stringify(prefs))}catch{}
  search.value='';filter()
 }
}
function filter(){
 const q=search.value.toLowerCase().trim()
 let count=0
 for(const group of nav.querySelectorAll('div')){
  const toggle=group.querySelector('[data-group]')
  const closed=!!toggle&&!q&&folded.has(toggle.dataset.group)
  if(toggle)toggle.setAttribute('aria-expanded',String(!closed))
  for(const a of group.querySelectorAll('a')){
    const title=a.dataset.sx==='modules'?' настройки конструктор функции оформление профиль подписка':''
    a.hidden=closed||!(a.textContent+title).toLowerCase().includes(q)
    if(!a.hidden)count++
  }
  group.hidden=!closed&&!group.querySelector('a:not([hidden])')
 }
 nav.querySelector('p').hidden=count!==0
}
filter();search.oninput=filter
search.onkeydown=e=>{if(e.key==='Enter')nav.querySelector('a:not([hidden])')?.click()}
document.querySelectorAll('[data-open]').forEach(el=>el.onclick=()=>menu(true))
shade.onclick=side.querySelector('[data-close]').onclick=()=>menu(false)
side.onclick=e=>{if(e.target.closest('a'))menu(false)}
mobile.addEventListener('change',()=>{
 body.classList.remove('menu-show');shade.hidden=true
 for(const el of document.querySelectorAll('#content,#sx-mobile,#sx-dock'))el.inert=false
 document.querySelectorAll('[data-open]').forEach(el=>el.setAttribute('aria-expanded','false'))
})
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){if(body.classList.contains('menu-show'))menu(false);else if(document.activeElement===search){search.value='';filter();search.blur()}}
 if(e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.target.matches('input,textarea,select,[contenteditable]')){e.preventDefault();menu(true);search.focus()}
})
function highlight(){
 for(const a of document.querySelectorAll('[data-sx]')){
 const url=new URL(a.href)
 const active=location.pathname===url.pathname&&(url.pathname!=='/'||url.hash===(location.hash||'#home'))
 if(a.dataset.sx==='modules'&&(['/appearance/','/constructor/'].includes(location.pathname)||location.pathname.startsWith('/constructor/')||(location.pathname==='/'&&location.hash==='#settings')))a.setAttribute('aria-current','page')
 else if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')
 }
}
addEventListener('hashchange',highlight);highlight()
const current=nav.querySelector('[aria-current]')
if(current&&current.offsetTop>nav.clientHeight)nav.scrollTop=current.offsetTop-100
})()
;(()=>{
 const tabs=[...document.querySelectorAll('[data-tab]')],panes=[...document.querySelectorAll('[data-pane]')]
 function select(id){
  if(!tabs.length)return
  if(!tabs.some(t=>t.dataset.tab===id))id='modules'
  tabs.forEach(t=>t.setAttribute('aria-pressed',String(t.dataset.tab===id)))
  panes.forEach(p=>p.hidden=p.dataset.pane!==id)
 }
 function activate(){
  const id=location.hash.slice(1)
  select(id)
  const target=document.getElementById(id)
  if(target?.matches('.crm-config details')){target.open=true;target.scrollIntoView({block:'center'})}
 }
 tabs.forEach(t=>t.onclick=()=>{select(t.dataset.tab);history.replaceState(null,'','#'+t.dataset.tab)})
 if(tabs.length){activate();addEventListener('hashchange',activate)}
 for(const [id,selector] of [['sx-config-filter','[data-pane="modules"] details']]){
  const input=document.getElementById(id)
  if(!input)continue
  input.oninput=()=>{
   const needle=input.value.toLowerCase().trim()
   let found=0
   for(const el of document.querySelectorAll(selector)){
    const source=el
    el.hidden=!source.textContent.toLowerCase().includes(needle)
    if(!el.hidden)found++
   }
   const status=document.getElementById('sx-config-empty');if(status)status.hidden=!!found||!needle
  }
 }
})()
