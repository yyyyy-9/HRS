/* Reconcile unchanged prose without moving live object/editor DOM prematurely. */
(function(root){
'use strict';
function reusable(preview,model,previous,compatible){
 const result=new Map();
 if(!compatible||!previous)return result;
 const byIndex=new Map(),pool=new Map(),claimed=new Set();
 for(const node of preview.children){
  const type=node.dataset?.type,raw=node._sourceRaw;
  // Pipe tables with links, references, math or notes must rebuild their bindings.
  // For plain tables require the same record slot and the same derived number.
  if(type==='table'&&node._pipeModel&&!/[\[$\\@<]/.test(raw)&&
     !node.querySelector('a,img,svg,math,input,[contenteditable="true"],.diagram-error')){
   result.set(Number(node.dataset.mapIndex),node);continue;
  }
  if(!['paragraph','blockquote'].includes(type)||typeof raw!=='string'||/[\[$\\@<]/.test(raw))continue;
  if(node.querySelector('a,img,svg,math,input,pre,[contenteditable="true"],.report-table-wrap'))continue;
  byIndex.set(Number(node.dataset.mapIndex),node);
  const key=type+'\u0000'+raw;
  let list=pool.get(key);if(!list){list=[];pool.set(key,list);}
  list.push(node);
 }
 for(const list of pool.values())list.reverse();
 for(const record of model.map.blocks){
  if(record.type!=='table')result.delete(record.index);
  if(!['paragraph','blockquote'].includes(record.type)||/[\[$\\@<]/.test(record.raw))continue;
  const direct=byIndex.get(record.index);
  if(direct&&!claimed.has(direct)&&direct.dataset.type===record.type&&direct._sourceRaw===record.raw){
   claimed.add(direct);result.set(record.index,direct);continue;
  }
  const list=pool.get(record.type+'\u0000'+record.raw);
  while(list?.length){
   const candidate=list.pop();
   if(!claimed.has(candidate)){claimed.add(candidate);result.set(record.index,candidate);break;}
  }
 }
 return result;
}
/* Save the fresh, pre-SVG display structure. Source offsets live in math IDs
 * and xref WeakMaps; both are rebound at commit, never by moving displayed
 * nodes into an asynchronous staging tree. Interactive media keep leaf reuse. */
const REUSE_TYPES=new Set(['paragraph','blockquote','list','heading','reportEquation','table']);
function blockSignature(block){
 const spans=block.querySelectorAll('.markdown-math');
 if(!spans.length)return block.innerHTML;
 const ids=Array.from(spans,span=>span.getAttribute('data-math-id'));
 spans.forEach(span=>span.removeAttribute('data-math-id'));
 const html=block.innerHTML;
 spans.forEach((span,i)=>{if(ids[i]!==null)span.setAttribute('data-math-id',ids[i]);});
 return html;
}
function signatureKey(node,sig){
 return node.dataset.type+'\u0000'+(node.dataset.outputRole||'')+'\u0000'+node._sourceRaw+'\u0000'+sig;
}
function prepareMath(preview,staged,compatible){
 const previous=compatible?new Map():null,mathPool=compatible?new Map():null,claimed=new Set();
 if(compatible){
  for(const node of preview.children){
   if(!node.isConnected||!node._mathSignature||node.querySelector('.math-error,[contenteditable="true"],.hrs-inline-edit'))continue;
   if(node.dataset.type==='table'&&(node.dataset.pipeTable!=='1'||!node._pipeModel))continue;
   previous.set(node.dataset.mapIndex,node);
   const key=signatureKey(node,node._mathSignature);
   let list=mathPool.get(key);if(!list){list=[];mathPool.set(key,list);}
   list.push(node);
  }
  for(const list of mathPool.values())list.reverse();
 }
 let needsLeafMath=false;
 for(const block of staged.children){
  const type=block.dataset.type;
  if(block._reuseExisting||!REUSE_TYPES.has(type))continue;
  if(type==='table'){
   if(block.dataset.pipeTable!=='1'||block.querySelector('input,img,.diagram-error,.hrs-inline-edit'))continue;
  }else if(block.querySelector('input,pre,img,table,math,.diagram-error,.hrs-inline-edit'))continue;
  const sig=blockSignature(block);
  block._mathSignature=sig;
  if(!compatible)continue;
  let old=previous.get(block.dataset.mapIndex);
  if(!(old&&!claimed.has(old)&&old.dataset.type===type&&(old.dataset.outputRole||'')===(block.dataset.outputRole||'')&&old._sourceRaw===block._sourceRaw&&old._mathSignature===sig)){
   old=null;
   const list=mathPool.get(signatureKey(block,sig));
   while(list?.length){
    const candidate=list.pop();
    if(!claimed.has(candidate)){old=candidate;break;}
   }
  }
  if(old){claimed.add(old);block._reuseMath=old;}
  else if(block.querySelector('.markdown-math'))needsLeafMath=true;
 }
 if(!compatible)return;
 // Live output is already part of the document's working set, even when a
 // large SVG does not fit the bounded template cache. Reserve it without
 // detaching it until the accepted synchronous commit.
 const pendingSpans=[];
 for(const block of staged.children){
  if(block._reuseMath||block._reuseExisting)continue;
  for(const span of block.querySelectorAll('.markdown-math'))pendingSpans.push(span);
 }
 if(!needsLeafMath&&!pendingSpans.length)return;
 const retained=new Set(Array.from(staged.children,node=>node._reuseMath||node._reuseExisting).filter(Boolean)),pool=new Map();
 const key=span=>span.dataset.display+'\u0000'+span.dataset.tex;
 for(const block of preview.children){
  if(retained.has(block))continue;
  for(const svg of block.querySelectorAll('.markdown-math > svg')){
   const id=key(svg.parentElement),items=pool.get(id)||[];items.push(svg);pool.set(id,items);
  }
 }
 // Pop in original order without shifting a potentially long repeated series.
 for(const items of pool.values())items.reverse();
 for(const span of pendingSpans){
  const items=pool.get(key(span));if(items?.length)span._reuseSVG=items.pop();
 }
}
function reuseTable(candidate,entry,raw){
 // The same context already includes profile, view, topic and numbering options.
 if(!candidate||!entry?.valid||entry.duplicate||candidate._sourceRaw!==raw)return null;
 return candidate._tableLabel===entry.label?candidate:null;
}
function updateSource(old,node){
 if(old.id!==node.id)old.id=node.id;
 if(old.className!==node.className)old.className=node.className;
 if(node._reuseExisting||node._reuseMath){
  for(const key of ['mapIndex','start','end'])if(old.dataset[key]!==node.dataset[key])old.dataset[key]=node.dataset[key];
  old._sourceDocument=node._sourceDocument;
  return;
 }
 for(const key of Object.keys(old.dataset))if(!(key in node.dataset))delete old.dataset[key];
 for(const [key,value] of Object.entries(node.dataset))if(old.dataset[key]!==value)old.dataset[key]=value;
 old._sourceRaw=node._sourceRaw;old._sourceDocument=node._sourceDocument;
}
function normalizeImageSrc(src){
 if(!src)return '';
 return String(src).replace(/([?&])draft_id=[a-f0-9]+(&?)/i,(_,prefix,suffix)=>suffix?prefix:'');
}
function sameImageNode(previous,node){
 if(previous.isEqualNode(node))return true;
 if(normalizeImageSrc(previous.getAttribute('src'))!==normalizeImageSrc(node.getAttribute('src')))return false;
 return (previous.getAttribute('alt')||'')===(node.getAttribute('alt')||'')&&
  (previous.getAttribute('title')||'')===(node.getAttribute('title')||'')&&
  (previous.dataset.pdfAsset||'')===(node.dataset.pdfAsset||'');
}
/* Only move identical display leaves at commit, after async work is accepted.
 * New wrappers keep current source ranges, captions, references and listeners. */
function reuseResources(preview,staged,retained){
 const counts={images:0,formulas:0};
 const restored=new Set(),stagedLeaves=[];
 const eligible=node=>node.tagName!=='IMG'||/^(?:\/assets\/|data:)/.test(node.getAttribute('src')||'');
 for(const block of staged.children){
  if(block._reuseMath&&retained.has(block._reuseMath)||block._reuseExisting&&retained.has(block._reuseExisting))continue;
  for(const span of block.querySelectorAll('.markdown-math'))if(span._reuseSVG){
   restored.add(span._reuseSVG);span.replaceChildren(span._reuseSVG);counts.formulas++;
  }
  for(const node of block.querySelectorAll('img,.markdown-math > svg')){
   if(!restored.has(node)&&eligible(node))stagedLeaves.push(node);
  }
 }
 if(!stagedLeaves.length)return counts;
 const pools=new Map();
 const key=node=>node.tagName==='IMG'?'image\u0000'+normalizeImageSrc(node.getAttribute('src')):'math\u0000'+node.parentElement.dataset.display+'\u0000'+node.parentElement.dataset.tex;
 for(const block of preview.children){
  if(retained.has(block))continue;
  for(const node of block.querySelectorAll('img,.markdown-math > svg')){
   if(!eligible(node))continue;
   const id=key(node),items=pools.get(id)||[];items.push(node);pools.set(id,items);
  }
 }
 for(const node of stagedLeaves){
  const items=pools.get(key(node));if(!items?.length)continue;
  const index=items.findIndex(previous=>node.tagName==='IMG'?sameImageNode(previous,node):previous.isEqualNode(node));if(index<0)continue;
  const previous=items.splice(index,1)[0];node.replaceWith(previous);counts[node.tagName==='IMG'?'images':'formulas']++;
 }
 return counts;
}
function commit(preview,staged,{resources=false,references=null}={}){
 const retained=new Set();let math=0,prose=0,tables=0;
 const nodes=Array.from(staged.childNodes,n=>{
  const old=n._reuseMath;if(!old||!old.isConnected||old._sourceRaw!==n._sourceRaw)return n;
  const before=old.querySelectorAll('.markdown-math'),after=n.querySelectorAll('.markdown-math');
  if(before.length!==after.length)return n;
  const beforeRefs=references?old.querySelectorAll('[data-xref-raw]'):null;
  const afterRefs=references?n.querySelectorAll('[data-xref-raw]'):null;
  if(beforeRefs&&beforeRefs.length!==afterRefs.length)return n;
  before.forEach((span,i)=>{if(span.dataset.mathId!==after[i].dataset.mathId)span.dataset.mathId=after[i].dataset.mathId;});
  if(beforeRefs)beforeRefs.forEach((el,i)=>{const rec=references.get(afterRefs[i]);if(rec)references.set(el,rec);});
  updateSource(old,n);retained.add(old);math+=before.length;
  if(old.dataset.pipeTable==='1')tables++;else if(!before.length)prose++;
  return old;
 });
 const wantedNodes=nodes.map(n=>{
  const old=n._reuseExisting;
  if(!old||(n.childNodes.length>0&&n.innerHTML!==old.innerHTML))return n;
  if(old.dataset.pipeTable)tables++;else prose++;
  updateSource(old,n);retained.add(old);
  return old;
 });
 const counts=resources?reuseResources(preview,staged,retained):{images:0,formulas:0};
 const wanted=new Set(wantedNodes);let cursor=preview.firstChild;
 for(const node of wantedNodes){
  // Discard obsolete gaps/wrappers before advancing through retained nodes.
  // replaceChild(node,cursor) may move cursor.nextSibling itself: caching
  // that sibling as the next cursor would later delete the retained node.
  while(cursor&&!wanted.has(cursor)){const next=cursor.nextSibling;cursor.remove();cursor=next;}
  if(node===cursor)cursor=cursor.nextSibling;
  else preview.insertBefore(node,cursor);
 }
 while(cursor){const next=cursor.nextSibling;cursor.remove();cursor=next;}
 return {...counts,formulas:counts.formulas+math,prose,tables,mathBlocks:retained.size};
}
root.ReportPreviewCommit={reusable,reuseTable,prepareMath,commit};
if(typeof module!=='undefined'&&module.exports)module.exports=root.ReportPreviewCommit;
})(typeof window==='undefined'?globalThis:window);
