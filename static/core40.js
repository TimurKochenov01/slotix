(()=>{
 const board=document.querySelector('.c40-board')
 if(!board)return
 let card
 const clear=()=>{board.querySelectorAll('.target').forEach(x=>x.classList.remove('target'))}
 board.addEventListener('dragstart',e=>{
   card=e.target.closest('article[draggable]')
   if(card)e.dataTransfer.setData('text/plain',card.querySelector('[name=pk]').value)
 })
 board.addEventListener('dragover',e=>{
   const lane=e.target.closest('[data-stage]')
   if(!card||!lane)return
   e.preventDefault();clear();lane.classList.add('target')
 })
 board.addEventListener('dragend',()=>{card=null;clear()})
 board.addEventListener('drop',e=>{
   e.preventDefault();clear()
   const lane=e.target.closest('[data-stage]')
   if(!card||!lane||lane.contains(card))return
   const f=card.querySelector('form')
   f.elements.status.value=lane.dataset.stage
   if(f.elements.status.value)f.requestSubmit()
 })
})()
