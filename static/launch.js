(()=>{
const form=document.getElementById('launch-form')
if(!form)return
const talk=form.querySelector('.talk')
if(talk)talk.scrollTop=talk.scrollHeight
const keys=[...form.querySelectorAll('[name=keys]')]
const nav=[...form.querySelectorAll('[name=nav]')]
function sync(){
 const active=new Set(keys.filter(x=>x.checked).map(x=>x.value))
 for(const select of nav){
   for(const o of select.options)o.hidden=!!o.value&&!active.has(o.value)
   if(!active.has(select.value))select.value=''
 }
 const pinned=new Set(nav.map(x=>x.value))
 form.querySelectorAll('[data-option]').forEach(label=>{
   label.hidden=!active.has(label.dataset.option)||pinned.has(label.dataset.option)
 })
}
form.addEventListener('change',e=>{
 if(e.target.name==='features'&&e.target.checked)e.target.closest('.choice').querySelector('[name=keys]').checked=true
 sync()
})
sync()
form.querySelector('#filter-modules')?.addEventListener('input',e=>{
 for(const row of form.querySelectorAll('.choice'))row.hidden=!row.textContent.toLowerCase().includes(e.target.value.trim().toLowerCase())
})
const msg=form.querySelector('textarea')
msg?.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter')form.requestSubmit(form.querySelector('#ask'))})
form.addEventListener('submit',e=>{
 if(!e.submitter||form.dataset.wait){e.preventDefault();return}
 if(e.submitter.value==='ask'){
   if(!msg.value.trim()){e.preventDefault();msg.focus();return}
   e.submitter.textContent='Подбираю разделы…'
 }
 form.dataset.wait='1'
 form.setAttribute('aria-busy','true')
})
window.addEventListener('pageshow',()=>{delete form.dataset.wait;form.removeAttribute('aria-busy')})
})()
