(()=>{
let serial=0;
const norm=s=>String(s||'').trim().toLocaleLowerCase('ru');
function enhance(input, provider, choose, typed, sync, openAll=false){
 const wrap=document.createElement('div');wrap.className='smart-wrap';input.before(wrap);wrap.append(input);
 const list=document.createElement('div');list.className='smart-list';list.hidden=true;list.id='smart-list-'+(++serial);list.setAttribute('role','listbox');wrap.append(list);
 input.setAttribute('role','combobox');input.setAttribute('aria-autocomplete','list');input.setAttribute('aria-controls',list.id);input.setAttribute('aria-expanded','false');input.autocomplete='off';
 let rows=[],index=-1,revision=0,timer;
 function close(){++revision;clearTimeout(timer);list.hidden=true;input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');index=-1;}
 function select(i){if(!rows[i])return;choose(rows[i]);close();}
 function mark(i){index=i;[...list.querySelectorAll('button')].forEach((b,j)=>b.setAttribute('aria-selected',String(j===i)));const b=list.children[i];if(b){input.setAttribute('aria-activedescendant',b.id);b.scrollIntoView({block:'nearest'});}}
 function refresh(showAll=false){clearTimeout(timer);const r=++revision;timer=setTimeout(async()=>{try{const result=await provider(showAll?'':input.value);if(r!==revision||document.activeElement!==input)return;rows=result.slice(0,50);index=-1;list.replaceChildren();rows.forEach((item,i)=>{const b=document.createElement('button');b.type='button';b.id=list.id+'-'+i;b.setAttribute('role','option');b.setAttribute('aria-selected','false');b.tabIndex=-1;b.textContent=item.label;b.addEventListener('pointerdown',e=>e.preventDefault());b.addEventListener('click',()=>select(i));list.append(b);});list.hidden=!rows.length;input.setAttribute('aria-expanded',String(!!rows.length));}catch{close();}},120);}
 input.addEventListener('input',()=>{typed();refresh();});input.addEventListener('focus',()=>refresh(openAll));input.addEventListener('blur',()=>{close();if(sync)sync();});
 input.addEventListener('keydown',e=>{if(e.key==='Escape'){close();return;}if(list.hidden)return;if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();mark(index<0?(e.key==='ArrowDown'?0:rows.length-1):(index+(e.key==='ArrowDown'?1:-1)+rows.length)%rows.length);}else if(e.key==='Enter'&&index>=0){e.preventDefault();select(index);}});
 return close;
}
function remote(kind){return async q=>{if(!q.trim())return [];const r=await fetch('/api/suggestions/?'+new URLSearchParams({kind,q}),{cache:'no-store',credentials:'same-origin'});return r.ok?(await r.json()).items:[];};}
const booking=document.querySelector('.bf #id_new_client_name');
const order=document.querySelector('.order-form #id_new_client');
for(const input of [booking,order].filter(Boolean)){
 const original=input.form.querySelector('#id_client');if(!original)continue;
 if(booking===input&&original.value&&!input.value)input.value=original.selectedOptions[0]?.text||'';
 enhance(input,remote('clients'),item=>{input.value=item.value;original.value=String(item.id);if(original.tagName==='SELECT'&&!original.value){original.add(new Option(item.value,String(item.id)));original.value=String(item.id);}original.dispatchEvent(new Event('change',{bubbles:true}));},()=>{original.value='';});
}
// Keep ordinary controls native: status, payment method, filters and short lists.
// Enhance only long lists of actual choices. Native mobile pickers stay available.
for(const select of document.querySelectorAll('form:not(#launch-form) select:not([multiple])')){
 if((select.id==='id_client'&&booking)||select.hidden||select.closest('[hidden]')||['id_slot','id_day'].includes(select.id)||select.options.length<=9)continue;
 const input=document.createElement('input');
 input.type='text';input.placeholder='Найти и выбрать…';input.id='smart-select-'+(++serial);
 const labels=[...(select.labels||[])],label=labels[0]?.textContent.trim()||select.name||'Выбор значения';
 input.setAttribute('aria-label',label);select.before(input);
 for(const l of labels)if(l.htmlFor===select.id)l.htmlFor=input.id;
 const required=select.required;
 // The visible input owns browser validation. The server still validates the original ID.
 select.required=false;input.required=required;select.setAttribute('aria-hidden','true');
 function sync(){input.disabled=select.disabled;input.value=select.value?select.selectedOptions[0]?.text||'':'';input.setCustomValidity('');}
 enhance(input,q=>Array.from(select.options).filter(o=>!o.disabled&&!o.hidden&&(o.value||!required)&&norm(o.text).includes(norm(q))).map(o=>({id:o.value,label:o.text,value:o.text})),
 item=>{select.value=item.id;select.dispatchEvent(new Event('change',{bubbles:true}));sync();},
 ()=>{
  const found=Array.from(select.options).filter(o=>!o.disabled&&!o.hidden&&norm(o.text)===norm(input.value));
  if(!input.value.trim()&&!required){select.value='';input.setCustomValidity('');}
  else if(found.length===1){select.value=found[0].value;select.dispatchEvent(new Event('change',{bubbles:true}));input.setCustomValidity('');}
  else{select.value='';input.setCustomValidity('Выберите один вариант из подсказок');}
 },()=>{if(!input.validationMessage)sync();},true);
 select.classList.add('smart-native');select.tabIndex=-1;select.addEventListener('change',sync);
 new MutationObserver(sync).observe(select,{childList:true,subtree:true,attributes:true,attributeFilter:['disabled','hidden']});sync();
}
const path=location.pathname;
const kind=path.startsWith('/orders/')?'orders':path.startsWith('/expenses/')?'expenses':path.startsWith('/stock/')?'stock':path.startsWith('/services/')?'services':path.startsWith('/clients/')?'clients':path.includes('/staff')?'staff':null;
if(kind){for(const input of document.querySelectorAll('form[method="post"] input[name="title"],form[method="post"] input[name="name"]')){enhance(input,remote(kind),item=>{input.value=item.value;},()=>{});}}
})();
