/* Navigation, disclosure and explicit section grips have separate actions. */
(function(root){
'use strict';
function attach(container,{locate,move,editable=()=>true,onError,preview=null,scroller=null,sourceEditor=null,getView=()=>'split',followEnabled=()=>true}){
 const controls=document.createElement('label');controls.className='toc-level-control';controls.textContent='目录层级 ';
 const levels=document.createElement('select');levels.setAttribute('aria-label','目录显示层级');
 for(const [value,label] of [['all','全部'],...Array.from({length:6},(_,i)=>[String(i+1),'显示至 H'+(i+1)])]){
  const option=document.createElement('option');option.value=value;option.textContent=label;levels.append(option);
 }
 controls.append(levels);container.before(controls);container.classList.add('toc-tree');
 let records=[],sections=[],source='',documentKey='',signature='',drag=null,collapsed=new Set(),rows=new Map();
 let activeAnchor=null,activeStart=null,revealedStart=null,clickedStart=null,scrollQueued=false,activeDriver='preview';
 let headingStarts=[],cachedHeadings=null;
 const clearDrop=()=>container.querySelectorAll('.toc-drop-before,.toc-drop-after').forEach(node=>node.classList.remove('toc-drop-before','toc-drop-after'));
 function revealInScrollBox(anchor){
  if(!anchor||drag||!container.isConnected||container.hidden||container.clientHeight<=0)return false;
  const ar=anchor.getBoundingClientRect();
  if(!ar.height)return false;
  if(container.scrollHeight<=container.clientHeight+1)return true;
  const br=container.getBoundingClientRect();
  const pad=Math.max(0,Math.min(24,container.clientHeight*.12,(br.height-ar.height)/2));
  if(ar.top<br.top+pad)container.scrollTop+=ar.top-br.top-pad;
  else if(ar.bottom>br.bottom-pad)container.scrollTop+=Math.min(ar.bottom-br.bottom+pad,ar.top-br.top-pad);
  return true;
 }
 function setActive(start){
  if(start===null||start===undefined){
   if(activeAnchor){activeAnchor.classList.remove('toc-active');activeAnchor.removeAttribute('aria-current');activeAnchor=null;}
   activeStart=null;revealedStart=null;return;
  }
  let item=rows.get(start);
  while(item&&item.node.parentElement?.closest('.toc-children[hidden]')){
   const parent=item.node.parentElement.closest('.toc-node');
   item=parent?rows.get(+parent.dataset.headingStart):null;
  }
  const nextStart=item?item.section.start:null;
  if(!item){
   if(activeAnchor){activeAnchor.classList.remove('toc-active');activeAnchor.removeAttribute('aria-current');activeAnchor=null;}
   activeStart=null;revealedStart=null;return;
  }
  if(nextStart===activeStart&&activeAnchor===item.anchor){
   if(!item.anchor.classList.contains('toc-active'))item.anchor.classList.add('toc-active');
   if(item.anchor.getAttribute('aria-current')!=='location')item.anchor.setAttribute('aria-current','location');
   if(revealedStart!==nextStart&&revealInScrollBox(item.anchor))revealedStart=nextStart;
   return;
  }
  if(activeAnchor){activeAnchor.classList.remove('toc-active');activeAnchor.removeAttribute('aria-current');}
  activeStart=nextStart;
  item.anchor.classList.add('toc-active');item.anchor.setAttribute('aria-current','location');activeAnchor=item.anchor;
  revealedStart=revealInScrollBox(item.anchor)?nextStart:null;
 }
 function ensureActiveVisible(){
  if(!activeAnchor||activeStart===null||revealedStart===activeStart)return;
  if(revealInScrollBox(activeAnchor))revealedStart=activeStart;
 }
 function rebuildPreviewCache(){
  const list=[];
  if(preview)for(const node of preview.children){
   if(!node.classList?.contains('doc-block')||node.dataset.start===undefined)continue;
   const start=+node.dataset.start;
   if(rows.has(start))list.push({node,start});
  }
  cachedHeadings=list;return list;
 }
 function syncActive(){
  if(!rows.size)return;
  if(clickedStart!==null&&rows.has(clickedStart)){setActive(clickedStart);return;}
  const mode=getView();
  if(mode!=='split')activeDriver='preview';
  const useSource=!!sourceEditor&&(mode==='source'||(mode==='split'&&!followEnabled()&&activeDriver==='source'));
  let best=null;
  if(useSource){
   const view=sourceEditor.view,sDom=sourceEditor.scrollDOM;
   if(!view||!sDom||sDom.clientHeight<=0||!headingStarts.length)return;
   const lineY=Math.max(0,sDom.getBoundingClientRect().top+Math.min(96,sDom.clientHeight*0.22)-view.documentTop);
   const pos=view.lineBlockAtHeight(lineY).from;
   let lo=0,hi=headingStarts.length-1,hit=0;
   while(lo<=hi){const mid=(lo+hi)>>>1;if(headingStarts[mid]<=pos){hit=mid;lo=mid+1;}else hi=mid-1;}
   best=headingStarts[hit];
  }else{
   if(!preview||!scroller||scroller.clientHeight<=0)return;
   const limit=scroller.getBoundingClientRect().top+Math.min(96,scroller.clientHeight*0.22);
   let list=cachedHeadings||rebuildPreviewCache();
   if(list.length&&(!list[0].node.isConnected||!list[list.length-1].node.isConnected))list=rebuildPreviewCache();
   if(!list.length)return;
   let lo=0,hi=list.length-1,hit=0,stale=false;
   while(lo<=hi){
    const mid=(lo+hi)>>>1,entry=list[mid];
    if(!entry.node.isConnected){stale=true;break;}
    if(entry.node.getBoundingClientRect().top<=limit){hit=mid;lo=mid+1;}else hi=mid-1;
   }
   if(stale){
    list=rebuildPreviewCache();if(!list.length)return;
    lo=0;hi=list.length-1;hit=0;
    while(lo<=hi){const mid=(lo+hi)>>>1;if(list[mid].node.getBoundingClientRect().top<=limit){hit=mid;lo=mid+1;}else hi=mid-1;}
   }
   best=list[hit].start;
  }
  setActive(best);
 }
 const queueSync=()=>{
  if(scrollQueued)return;scrollQueued=true;
  requestAnimationFrame(()=>{scrollQueued=false;syncActive();});
 };
 const bindScroller=(el,driver)=>{
  if(!el)return;
  const activate=()=>{
   if(getView()==='split')activeDriver=driver;
   if(clickedStart!==null)clickedStart=null;
   queueSync();
  };
  el.addEventListener('scroll',queueSync,{passive:true});
  el.addEventListener('wheel',activate,{passive:true});
  el.addEventListener('touchstart',activate,{passive:true});
  el.addEventListener('touchmove',activate,{passive:true});
  el.addEventListener('pointerdown',event=>{if(event.isPrimary&&event.pointerType==='mouse')activate();},{passive:true});
  el.addEventListener('keydown',event=>{
   if(root.ReportNavigationKeys.navigationIntent(event,driver==='source'))activate();
  });
 };
 bindScroller(scroller,'preview');
 bindScroller(sourceEditor?.scrollDOM,'source');
 function disclose(item,open){
  if(open)collapsed.delete(item.section.key);else collapsed.add(item.section.key);
  item.children.hidden=!open;item.toggle.setAttribute('aria-expanded',String(open));item.toggle.textContent=open?'▾':'▸';
 }
 function show(sync=true){
  for(const row of rows.values())if(row.hasChildren)disclose(row,!collapsed.has(row.section.key));
  if(sync)syncActive();
 }
 levels.onchange=()=>{
  collapsed.clear();const depth=levels.value==='all'?6:+levels.value;
  for(const row of rows.values())if(row.section.level>=depth)collapsed.add(row.section.key);show();
 };
 function render(headings,context){
  if(documentKey!==context.documentKey){collapsed.clear();levels.value='all';documentKey=context.documentKey;signature='';clickedStart=null;activeStart=null;revealedStart=null;activeDriver='preview';}
  records=headings;sections=context.sections;source=context.source;cachedHeadings=null;
  const byStart=new Map(sections.map(item=>[item.start,item]));
  const entries=records.map(heading=>({heading,section:byStart.get(heading.start)})).filter(item=>item.section);
  const nextSignature=JSON.stringify(entries.map(item=>[item.section.key,item.section.level]));
  if(signature===nextSignature&&container.firstElementChild){
   const previous=[...rows.values()];rows=new Map();headingStarts=[];
   entries.forEach((entry,i)=>{const item=previous[i];item.heading=entry.heading;item.section=entry.section;update(item);rows.set(item.section.start,item);headingStarts.push(item.section.start);});
   if(clickedStart!==null&&!rows.has(clickedStart))clickedStart=null;
   if(context.syncActive!==false)syncActive();
   return;
  }
  signature=nextSignature;rows=new Map();headingStarts=[];activeAnchor=null;activeStart=null;revealedStart=null;
  if(clickedStart!==null&&!entries.some(e=>e.section.start===clickedStart))clickedStart=null;
  const list=document.createElement('ul');list.className='toc-children';const stack=[];
  for(const {heading,section} of entries){
   while(stack.length&&stack[stack.length-1].section.level>=section.level)stack.pop();
   const node=document.createElement('li');node.className='toc-node';node.dataset.headingStart=String(heading.start);
   const row=document.createElement('div');row.className='toc-row';
   const toggle=document.createElement('button');toggle.type='button';toggle.className='toc-toggle';toggle.setAttribute('aria-label','展开或收起：'+section.title);
   const anchor=document.createElement('a');
   const grip=document.createElement('button');grip.type='button';grip.className='toc-grip';grip.textContent='≡';grip.setAttribute('aria-label','拖动整节：'+section.title);grip.title='按住拖动整节；Alt+↑/↓ 同级移动';
   const children=document.createElement('ul');children.className='toc-children';
   const item={heading,section,node,row,toggle,anchor,grip,children,hasChildren:false};rows.set(section.start,item);headingStarts.push(section.start);update(item);
   anchor.onclick=event=>{event.preventDefault();clickedStart=null;locate(item.heading,source).catch(onError);};
   toggle.onclick=()=>{if(item.hasChildren){disclose(item,children.hidden);syncActive();}};
   const cancelDrag=()=>{drag=null;node.classList.remove('toc-dragging');clearDrop();};
   grip.onpointerdown=event=>{
    if(event.button!==0||!editable())return;event.preventDefault();grip.focus();grip.setPointerCapture(event.pointerId);
    drag={source,start:item.section.start,x:event.clientX,y:event.clientY,pointer:event.pointerId,active:false,target:null};
   };
   grip.onpointermove=event=>{
    if(!drag||drag.pointer!==event.pointerId)return;
    if(!drag.active&&Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<5)return;
    drag.active=true;node.classList.add('toc-dragging');clearDrop();drag.target=null;
    const over=document.elementFromPoint(event.clientX,event.clientY)?.closest('.toc-row');
    if(!over||!container.contains(over))return;
    const start=+over.parentElement.dataset.headingStart;if(start===drag.start)return;
    drag.target=start;drag.side=event.clientY<over.getBoundingClientRect().top+over.offsetHeight/2?'before':'after';over.classList.add('toc-drop-'+drag.side);
    const bounds=container.getBoundingClientRect();if(event.clientY<bounds.top+28)container.scrollTop-=18;else if(event.clientY>bounds.bottom-28)container.scrollTop+=18;
   };
   grip.onpointerup=event=>{
    if(!drag||drag.pointer!==event.pointerId)return;
    const intent=drag.active&&drag.target!==null?{source:drag.source,from:drag.start,target:drag.target,side:drag.side}:null;
    cancelDrag();grip.releasePointerCapture(event.pointerId);if(intent&&editable())Promise.resolve(move(intent)).catch(onError);
   };
   grip.onpointercancel=grip.onlostpointercapture=cancelDrag;
   grip.onkeydown=event=>{
    if(event.key==='Escape'){cancelDrag();return;}
    if(!editable()||!event.altKey||!['ArrowUp','ArrowDown'].includes(event.key))return;event.preventDefault();
    const peers=records.filter(h=>h.level===item.heading.level),at=peers.indexOf(item.heading),next=peers[at+(event.key==='ArrowUp'?-1:1)];
    if(next)Promise.resolve(move({source,from:item.section.start,target:next.start,side:event.key==='ArrowUp'?'before':'after'})).catch(onError);
   };
   row.append(toggle,anchor,grip);node.append(row,children);
   if(stack.length){const parent=stack[stack.length-1];parent.hasChildren=true;parent.children.append(node);}else list.append(node);
   stack.push(item);
  }
  for(const item of rows.values())if(!item.hasChildren){item.toggle.hidden=true;item.children.hidden=true;}
  container.replaceChildren(list);show(context.syncActive!==false);
 }
 function update(item){
  const {heading,section}=item;
  if(item.node.dataset.headingStart!==String(section.start))item.node.dataset.headingStart=String(section.start);
  const key=JSON.stringify([heading.id,heading.level,heading.text,section.title,editable()]);
  if(item.displayKey===key)return;
  item.displayKey=key;
  const isActive=item.anchor===activeAnchor||item.anchor.classList.contains('toc-active');
  item.anchor.href='#'+heading.id;item.anchor.className='level-'+heading.level+(isActive?' toc-active':'');
  const label=heading.text.replace(/\$[^$]*\$/g,'∑');if(item.anchor.textContent!==label)item.anchor.textContent=label;
  item.anchor.title=section.title;item.toggle.setAttribute('aria-label','展开或收起：'+section.title);item.grip.setAttribute('aria-label','拖动整节：'+section.title);
  item.grip.hidden=!editable();
 }
 function reveal(start){
  const item=rows.get(start);if(!item)return;
  let parent=item.node.parentElement?.closest('.toc-node');while(parent){const row=rows.get(+parent.dataset.headingStart);if(row)disclose(row,true);parent=parent.parentElement?.closest('.toc-node');}
 }
 function selectClicked(start){
  if(rows.has(start)){clickedStart=start;setActive(start);}
 }
 return {render,reveal,syncActive,ensureActiveVisible,selectClicked};
}
root.ReportOutline={attach};
})(window);
