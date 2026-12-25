(()=>{
const pad=n=>String(n).padStart(2,'0'), iso=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`, parse=s=>new Date(s+'T12:00:00');
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
let active=null;
function open(field){
 if(active)active.close(); if(field.disabled||field.readOnly)return;
 const type=field.type, hasDate=type!=='time', hasTime=type!=='date', initial=field.value;
 let day=hasDate?(initial.slice(0,10)||today()):today(), time=hasTime?(type==='time'?initial:initial.slice(11))||'09:00':'', month=parse(day);month.setDate(1);
 const dialog=document.createElement('dialog');dialog.className='sx-date-dialog';dialog.setAttribute('aria-label',hasDate&&hasTime?'Дата и время':hasDate?'Выбор даты':'Выбор времени');
 const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;};
 const button=(text,fn,cls)=>{const b=el('button',text,cls);b.type='button';b.onclick=fn;return b;};
 const title=el('div',dialog.getAttribute('aria-label'),'sx-date-title');dialog.append(title);
 const error=el('div','','sx-date-error');error.setAttribute('role','alert');
 function commit(value){const probe=field.cloneNode();probe.value=value;if((value&&!probe.value)||!probe.checkValidity()){error.textContent='Выберите допустимую дату или время.';return;}field.value=value;dialog.close();field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));}
 if(hasDate){const nav=el('div','','sx-date-nav'), label=el('strong'), grid=el('div','','sx-date-grid');const prev=button('‹',()=>{month.setMonth(month.getMonth()-1);draw();}),next=button('›',()=>{month.setMonth(month.getMonth()+1);draw();});prev.setAttribute('aria-label','Предыдущий месяц');next.setAttribute('aria-label','Следующий месяц');nav.append(prev,label,next);dialog.append(nav,grid);
 const min=field.min.slice(0,10),max=field.max.slice(0,10);
 function draw(){label.textContent=month.toLocaleDateString('ru-RU',{month:'long',year:'numeric'});grid.replaceChildren();for(const w of ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'])grid.append(el('span',w));for(let i=0;i<(month.getDay()+6)%7;i++)grid.append(el('span'));for(let i=1;i<=new Date(month.getFullYear(),month.getMonth()+1,0).getDate();i++){const v=iso(new Date(month.getFullYear(),month.getMonth(),i));const b=button(String(i),()=>{day=v;error.textContent='';draw();if(!hasTime)commit(day);});b.disabled=!!((min&&v<min)||(max&&v>max));b.setAttribute('aria-label',parse(v).toLocaleDateString('ru-RU'));b.setAttribute('aria-pressed',String(v===day));grid.append(b);}prev.disabled=!!(min&&iso(new Date(month.getFullYear(),month.getMonth(),0))<min);next.disabled=!!(max&&iso(new Date(month.getFullYear(),month.getMonth()+1,1))>max);}
 draw();dialog.append(button('Сегодня',()=>{day=today();month=parse(day);month.setDate(1);draw();if(!hasTime)commit(day);},'sx-date-secondary'));}
 let hh,mm;if(hasTime){const row=el('div','','sx-time-row');function part(label,value,max){const wrap=el('label',label),input=el('input');input.type='number';input.inputMode='numeric';input.min='0';input.max=String(max);input.value=value;wrap.append(input);row.append(wrap);return input;}hh=part('Часы',time.slice(0,2),23);mm=part('Минуты',time.slice(3,5),59);dialog.append(row);const quick=el('div','','sx-time-quick');for(const t of ['09:00','12:00','15:00','18:00'])quick.append(button(t,()=>{hh.value=t.slice(0,2);mm.value=t.slice(3,5);}));dialog.append(quick);}
 dialog.append(error);const actions=el('div','','sx-date-actions');actions.append(button('Отмена',()=>dialog.close(),'sx-date-secondary'));if(!field.required)actions.append(button('Очистить',()=>commit(''),'sx-date-secondary'));actions.append(button('Готово',()=>{if(hasTime&&(!hh.value||!mm.value||!hh.checkValidity()||!mm.checkValidity())){error.textContent='Укажите часы и минуты.';return;}const t=hasTime?`${pad(+hh.value)}:${pad(+mm.value)}`:'';commit(hasDate?day+(hasTime?'T'+t:''):t);},'sx-date-primary'));dialog.append(actions);
 dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();}});dialog.addEventListener('close',()=>{active=null;dialog.remove();});document.body.append(dialog);active=dialog;dialog.showModal();
}
if(!window.HTMLDialogElement||!HTMLDialogElement.prototype.showModal)return;
document.addEventListener('click',e=>{const f=e.target.closest('input[type=date],input[type=time],input[type=datetime-local]');if(!f||f.disabled||f.readOnly)return;e.preventDefault();open(f);},true);
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('input[type=date],input[type=time],input[type=datetime-local]')){e.preventDefault();open(e.target);}});
})();
