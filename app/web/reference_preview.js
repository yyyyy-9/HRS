/* Read-only hover/focus preview card for rendered object references and footnotes.
   Shared by editor preview/reading views and exported standalone HTML readers.
   Uses Popover API + CSS Anchor Positioning; silently degrades on older engines. */
(function(root){
'use strict';
const TRIGGER='a.object-xref[href^="#"],a.hrs-note-link:not(.hrs-note-back)[href^="#"]';
const STRIP='.hrs-note-back,.hrs-table-tools,.hrs-table-source,.chart-note,.figure-source-chip,.hrs-block-times,.figure-edit-button';
const OPEN_DELAY=220,CLOSE_DELAY=180,MAX_TABLE_ROWS=4,MAX_HEADING_CHARS=240;

function sanitizeClone(node){
 const clone=node.cloneNode(true);
 const clean=el=>{
  el.removeAttribute('id');el.removeAttribute('contenteditable');el.removeAttribute('tabindex');
  el.removeAttribute('data-map-index');el.removeAttribute('data-start');el.removeAttribute('data-end');
  el.removeAttribute('data-hrs-topic-hidden');el.hidden=false;
 };
 clean(clone);
 clone.querySelectorAll(STRIP).forEach(el=>el.remove());
 clone.querySelectorAll('*').forEach(clean);
 return clone;
}

function buildContent(doc,target,container){
 const frag=doc.createDocumentFragment(),head=doc.createElement('div');head.className='hrs-ref-popover-head';
 const body=doc.createElement('div');body.className='hrs-ref-popover-body';
 if(target.matches('li')&&target.closest('.hrs-footnotes')){
  head.textContent='脚注 '+(target.getAttribute('value')||'');
  const content=sanitizeClone(target);
  while(content.firstChild)body.append(content.firstChild);
 }else if(target.classList.contains('report-equation')){
  head.textContent='公式';
  body.append(sanitizeClone(target));
 }else if(target.classList.contains('report-figure-wrap')){
  head.textContent='图片';
  const clone=sanitizeClone(target);
  body.append(clone);
 }else if(target.classList.contains('report-table-wrap')){
  head.textContent='表格';
  const caption=target.querySelector('.report-table-caption,.hrs-table-heading-caption');
  if(caption){const cap=doc.createElement('div');cap.className='hrs-ref-popover-caption';cap.textContent=caption.textContent.trim();body.append(cap);}
  const table=target.querySelector('table');
  if(table){
   const clone=sanitizeClone(table);
   clone.querySelector('caption')?.remove();
   const tbody=clone.tBodies?.[0];
   const rows=tbody?[...tbody.rows]:[...clone.rows].slice(1);
   if(rows.length>MAX_TABLE_ROWS){
    rows.slice(MAX_TABLE_ROWS).forEach(r=>r.remove());
    const more=doc.createElement('div');more.className='hrs-ref-popover-more';
    more.textContent='… 共 '+rows.length+' 行';
    body.append(clone,more);
   }else body.append(clone);
  }
 }else if(/^H[1-6]$/.test(target.tagName)){
  head.textContent='章节';
  const title=doc.createElement('div');title.className='hrs-ref-popover-caption';title.textContent=target.textContent.trim();
  body.append(title);
  let excerpt='',cursor=target.closest('.doc-block')?.nextElementSibling||target.nextElementSibling;
  while(cursor&&container.contains(cursor)&&excerpt.length<MAX_HEADING_CHARS){
   if(cursor.matches('h1,h2,h3,h4,h5,h6')||cursor.querySelector('h1,h2,h3,h4,h5,h6'))break;
   const text=(cursor.textContent||'').replace(/\s+/g,' ').trim();
   if(text)excerpt+=(excerpt?' ':'')+text;
   cursor=cursor.nextElementSibling;
  }
  if(excerpt){
   const p=doc.createElement('p');p.className='hrs-ref-popover-excerpt';
   p.textContent=excerpt.length>MAX_HEADING_CHARS?excerpt.slice(0,MAX_HEADING_CHARS-1)+'…':excerpt;
   body.append(p);
  }
 }else return null;
 if(!body.childNodes.length)return null;
 frag.append(head,body);
 return frag;
}

function attach(container,{canOpen=()=>true,canEdit=()=>false,onEditReference=null}={}){
 const doc=container?.ownerDocument;
 if(!doc||!doc.body)return {hide(){},destroy(){}};
 const card=doc.createElement('div');
 card.className='hrs-ref-popover';
 card.setAttribute('popover','manual');
 card.setAttribute('role','tooltip');
 if(typeof card.showPopover!=='function')return {hide(){},destroy(){}};
 doc.body.append(card);

 let openTimer=0,closeTimer=0,activeAnchor=null,visible=false;
 const clearTimers=()=>{clearTimeout(openTimer);clearTimeout(closeTimer);openTimer=0;closeTimer=0;};
 const onScroll=()=>{if(visible)hide();};
 const onKeyDown=e=>{if(e.key==='Escape'&&visible)hide();};

 function hide(){
  clearTimers();
  if(activeAnchor){activeAnchor.style.removeProperty('anchor-name');activeAnchor=null;}
  if(!visible)return;
  visible=false;
  try{card.hidePopover();}catch{}
  card.replaceChildren();
  doc.removeEventListener('scroll',onScroll,true);
  doc.removeEventListener('keydown',onKeyDown,true);
 }

 function show(anchor){
  clearTimers();
  if(!anchor||!anchor.isConnected||!container.contains(anchor)||!canOpen()||anchor.closest('[contenteditable="true"]')){hide();return;}
  const href=anchor.getAttribute('href')||'',id=href.startsWith('#')?href.slice(1):'';
  const target=id&&doc.getElementById(id);
  const editableRef=canEdit()&&typeof onEditReference==='function'&&anchor.hasAttribute('data-xref-raw');
  let content=target&&container.contains(target)?buildContent(doc,target,container):null;
  if(!content){
   if(!editableRef){hide();return;}
   content=doc.createDocumentFragment();
   const head=doc.createElement('div');head.className='hrs-ref-popover-head';head.textContent='引用待修正';
   content.append(head);
  }
  if(editableRef){
   const head=content.querySelector('.hrs-ref-popover-head');
   if(head){
    const bar=doc.createElement('div');bar.className='hrs-ref-popover-bar';
    const action=doc.createElement('button');action.type='button';action.className='hrs-ref-popover-edit';action.textContent='更换目标';
    action.onclick=e=>{e.preventDefault();e.stopPropagation();const current=activeAnchor;hide();if(current?.isConnected&&canEdit())onEditReference(current);};
    head.replaceWith(bar);bar.append(head,action);
   }
  }
  if(activeAnchor&&activeAnchor!==anchor)activeAnchor.style.removeProperty('anchor-name');
  activeAnchor=anchor;
  anchor.style.anchorName='--hrs-ref-trigger';
  card.replaceChildren(content);
  try{if(!visible)card.showPopover();visible=true;}catch{hide();return;}
  doc.addEventListener('scroll',onScroll,true);
  doc.addEventListener('keydown',onKeyDown,true);
 }

 function scheduleOpen(anchor){
  clearTimers();
  if(activeAnchor===anchor&&visible)return;
  openTimer=setTimeout(()=>show(anchor),OPEN_DELAY);
 }

 function scheduleClose(){
  clearTimeout(openTimer);openTimer=0;
  if(!visible)return;
  clearTimeout(closeTimer);
  closeTimer=setTimeout(hide,CLOSE_DELAY);
 }

 const findTrigger=node=>node?.closest?.(TRIGGER);
 const onMouseOver=e=>{const a=findTrigger(e.target);if(a&&container.contains(a)&&a!==findTrigger(e.relatedTarget))scheduleOpen(a);};
 const onMouseOut=e=>{const a=findTrigger(e.target);if(a&&a!==findTrigger(e.relatedTarget)&&!card.contains(e.relatedTarget))scheduleClose();};
 const onFocusIn=e=>{const a=findTrigger(e.target);if(a&&container.contains(a)&&a.matches(':focus-visible'))scheduleOpen(a);};
 const onFocusOut=e=>{if(activeAnchor&&!card.contains(e.relatedTarget)&&findTrigger(e.relatedTarget)!==activeAnchor)scheduleClose();};
 const onClick=e=>{if(findTrigger(e.target))hide();};
 const onCardEnter=()=>{clearTimeout(closeTimer);closeTimer=0;};
 const onCardLeave=e=>{if(!activeAnchor||!activeAnchor.contains(e.relatedTarget))scheduleClose();};

 container.addEventListener('mouseover',onMouseOver);
 container.addEventListener('mouseout',onMouseOut);
 container.addEventListener('focusin',onFocusIn);
 container.addEventListener('focusout',onFocusOut);
 container.addEventListener('click',onClick,true);
 card.addEventListener('mouseenter',onCardEnter);
 card.addEventListener('mouseleave',onCardLeave);

 return {
  hide,
  destroy(){
   hide();
   container.removeEventListener('mouseover',onMouseOver);
   container.removeEventListener('mouseout',onMouseOut);
   container.removeEventListener('focusin',onFocusIn);
   container.removeEventListener('focusout',onFocusOut);
   container.removeEventListener('click',onClick,true);
   card.removeEventListener('mouseenter',onCardEnter);
   card.removeEventListener('mouseleave',onCardLeave);
   card.remove();
  }
 };
}

const api={attach};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportReferencePreview=api;
})(typeof window!=='undefined'?window:globalThis);
