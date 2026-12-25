(()=>{
 const root=document.querySelector('#sxai')
 if(!root)return
 const get=s=>root.querySelector(s)
 const log=get('#sxai-history'),form=get('.sxai-compose'),input=form.elements.message
 const send=form.querySelector('button'),wait=get('.sxai-wait'),quick=get('.sxai-quick')
 const down=get('#chat-down'),error=get('#chat-error'),confirm=get('#chat-confirm')
 const key='slotix:chat:'+root.dataset.owner+':'+root.dataset.space
 const motion=matchMedia('(prefers-reduced-motion: reduce)')
 let busy=false
 const panel=get('#control-panel'),query=panel.querySelector('input')
 get('#control-open').onclick=()=>{if(typeof panel.showModal==='function'){panel.showModal();query.focus()}else panel.setAttribute('open','')}
 panel.querySelector('[data-close-panel]').onclick=()=>panel.close()
 panel.addEventListener('click',e=>{
   if(e.target===panel||e.target.closest('[data-prompt]'))panel.close()
 })
 const norm=s=>s.toLowerCase().replaceAll('ё','е')
 query.oninput=()=>{
   const q=norm(query.value.trim())
   let any=false
   for(const row of panel.querySelectorAll('[data-search]')){
     row.hidden=!norm(row.dataset.search).includes(q)
     if(!row.hidden)any=true
   }
   panel.querySelector('p').hidden=any
 }
 const near=()=>log.scrollHeight-log.scrollTop-log.clientHeight<80
 function scroll(smooth=false){
   log.scrollTo({top:log.scrollHeight,behavior:smooth&&!motion.matches?'smooth':'instant'})
 }
 log.onscroll=()=>{down.hidden=near()}
 down.onclick=()=>scroll(true)
 function resize(){
   input.style.height='44px'
   input.style.height=Math.min(140,input.scrollHeight)+'px'
   send.disabled=busy||!input.value.trim()
 }
 function draft(){
   resize()
   try{
     if(input.value)sessionStorage.setItem(key,input.value)
     else sessionStorage.removeItem(key)
     get('#chat-draft').textContent=input.value?'Черновик в этой вкладке · ':''
   }catch{}
 }
 try{input.value=sessionStorage.getItem(key)||''}catch{}
 input.oninput=draft
 input.onkeydown=e=>{
   if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!matchMedia('(pointer: coarse)').matches){
     e.preventDefault()
     if(!busy&&!e.repeat&&input.value.trim())form.requestSubmit()
   }
 }
 function dates(){
   let prev=''
   log.querySelectorAll('.chat-date').forEach(el=>el.remove())
   const now=new Date(),yesterday=new Date()
   yesterday.setDate(now.getDate()-1)
   for(const item of log.querySelectorAll('article[data-at]')){
     const date=new Date(item.dataset.at)
     if(isNaN(date))continue
     const clock=item.querySelector('time')
     if(clock)clock.textContent=date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})
     const day=date.toDateString()
     if(day===prev)continue
     prev=day
     const sep=document.createElement('div')
     sep.className='chat-date'
     sep.textContent=day===now.toDateString()?'Сегодня':day===yesterday.toDateString()?'Вчера':date.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'})
     item.before(sep)
   }
 }
 root.addEventListener('click',async e=>{
   const b=e.target.closest('button')
   if(!b)return
   if(b.dataset.prompt){if(busy)return;if(input.value.trim()&&input.value!==b.dataset.prompt&&!window.confirm('Заменить текущий черновик подсказкой?'))return;input.value=b.dataset.prompt;draft();input.focus()}
   if(b.matches('.sxai-copy')){
     try{
       await navigator.clipboard.writeText(b.closest('article').querySelector('.sxai-text').textContent)
       b.textContent='Скопировано ✓'
     }catch{b.textContent='Не удалось скопировать'}
     setTimeout(()=>b.textContent='Копировать',1800)
   }
   if(b.matches('.sxai-more')){
     const rows=b.closest('section').querySelectorAll('[data-extra]')
     const expand=rows[0].hidden
     rows.forEach(r=>r.hidden=!expand)
     b.textContent=expand?'Свернуть':'Показать остальные'
   }
 })
 root.addEventListener('submit',async e=>{
   e.preventDefault()
   if(busy)return
   const f=e.target,data=new FormData(f)
   if(e.submitter?.name)data.set(e.submitter.name,e.submitter.value)
   data.set('space',root.dataset.space)
   const message=data.get('message')??(f===quick?'Создать запись на '+data.get('slot'):'Принять оплату')
   if(!message.trim())return
   busy=true
   const outgoing=document.createElement('article')
   outgoing.className='sxai-message sxai-user chat-in'
   outgoing.dataset.at=new Date().toISOString()
   const body=document.createElement('div'),meta=document.createElement('div')
   body.className='sxai-text';body.textContent=message
   meta.className='chat-meta';meta.textContent=new Date().toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})+' · Отправляется…'
   outgoing.append(body,meta)
   get('.sxai-welcome')?.remove()
   quick.before(outgoing)
   if(f===form){input.value='';resize();get('#chat-draft').textContent=''}
   quick.hidden=true;confirm.hidden=true;wait.hidden=false
   root.setAttribute('data-busy','true')
   dates();resize();scroll(true)
   const controller=new AbortController()
   const timer=setTimeout(()=>controller.abort(),120000)
   try{
     const response=await fetch(form.action,{method:'POST',body:data,headers:{'X-Slotix-Chat':'1'},signal:controller.signal,redirect:'error'})
     if(!response.ok)throw Error()
     const html=new DOMParser().parseFromString(await response.text(),'text/html')
     const pair=html.querySelectorAll('#chat-pair > article'),panel=html.querySelector('#chat-confirm')
     if(pair.length!==2||!panel)throw Error()
     const follow=near()||outgoing.getBoundingClientRect().top<log.getBoundingClientRect().bottom
     outgoing.replaceWith(...pair)
     pair[1].classList.add('chat-in')
     confirm.replaceChildren(...panel.childNodes)
     confirm.hidden=false;wait.hidden=true
     const items=log.querySelectorAll('article.sxai-message')
     for(let i=0;i<items.length-20;i++)items[i].remove()
     dates()
     if(f.matches('.sxai-payment'))f.closest('details').open=false
     if(f===quick)quick.querySelector('.sxai-quick-cancel').click()
     if(follow)requestAnimationFrame(()=>{
       if(pair[1].offsetHeight>log.clientHeight*.8)pair[1].scrollIntoView({block:'start',behavior:motion.matches?'instant':'smooth'})
       else scroll(true)
     })
     else down.hidden=false
     draft()
     if(html.querySelector('#chat-pair[data-refresh]')){
       location.reload()
       return
     }
     busy=false
   }catch{
     meta.textContent='Доставка не подтверждена'
     outgoing.classList.add('chat-failed')
     if(f===form&&!input.value){input.value=message;draft()}
     error.hidden=false;down.hidden=true
     // Keep submissions locked until history is reconciled after a network failure.
   }finally{
     clearTimeout(timer);wait.hidden=true;resize()
     root.toggleAttribute('data-busy',busy)
   }
 })
 dates();draft();scroll()
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();else scroll()})
})()
;(()=>{const root=document.querySelector('#sxai'),f=root?.querySelector('.sxai-quick');if(!f)return;const name=f.elements.client_name,results=f.querySelector('.sxai-client-results');let seq=0;root.addEventListener('click',e=>{const b=e.target.closest('[data-slot]');if(!b||root.hasAttribute('data-busy'))return;root.querySelectorAll('[data-slot]').forEach(x=>x.classList.toggle('selected',x===b));for(const [k,v] of Object.entries({day:b.dataset.day,slot:b.dataset.slot,staff_id:b.dataset.staff,service_id:b.dataset.service,client_id:''}))f.elements[k].value=v;name.value='';results.replaceChildren();seq++;f.querySelector('.sxai-quick-label').textContent=[b.dataset.day,b.dataset.slot,b.dataset.label,b.dataset.price].filter(Boolean).join(' · ');f.hidden=false;f.scrollIntoView({block:'nearest'});name.focus()});f.querySelector('.sxai-quick-cancel').onclick=()=>{f.hidden=true;seq++;root.querySelectorAll('[data-slot]').forEach(x=>x.classList.remove('selected'))};name.addEventListener('input',async()=>{f.elements.client_id.value='';const n=++seq;results.replaceChildren();if(!name.value.trim())return;try{const u=new URL(location.href);u.searchParams.set('client_search',name.value);const r=await fetch(u,{credentials:'same-origin'});if(!r.ok)return;const data=await r.json();if(n!==seq)return;for(const c of data.clients){const b=document.createElement('button');b.type='button';b.textContent=c.name;b.onclick=()=>{name.value=c.name;f.elements.client_id.value=c.id;results.replaceChildren();seq++};results.append(b)}}catch(e){}})})();
