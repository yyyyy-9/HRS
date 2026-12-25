/* Keyboard operations in split view. Source positions are UTF-16 boundaries.
 * An insertion at the last character belongs to the active editor, not to
 * the next record returned by a half-open block lookup. */
(function(root){
'use strict';
const editorSelector='[data-block-editor]';
const atomic='.markdown-math,[data-xref-raw],sup:has([data-hrs-footnote-ref]),[contenteditable="false"]';
const lineEnd=/(\r?\n)+$/;
function create({state,preview,editor,begin,finish,prepare,bind,sync,serial,render,apply,rangeOf,notify,cancelRender}){
 const startOf=el=>el._listFrame?.start??(+el.closest('.doc-block').dataset.start+el._visualFrame.prefix.length);
 const endOf=el=>startOf(el)+el._visualFrame.body.replace(/\n/g,el._visualFrame.newline).length;
 const blockOf=el=>el.closest('.doc-block');
 const contentEnd=block=>rangeOf(block).end-(block._sourceRaw.match(lineEnd)?.[0].length||0);
 function adjacent(el,back){
  const block=blockOf(el);
  if(el._listFrame){
   const items=Array.from(block.querySelectorAll(editorSelector));
   const next=items[items.indexOf(el)+(back?-1:1)];
   if(next)return next;
  }
  const step=node=>back?node.previousElementSibling:node.nextElementSibling;
  let next=step(block);
  while(next?.classList.contains('hrs-blank-space'))next=step(next);
  const items=next?.querySelectorAll(editorSelector);
  return items?.[back?items.length-1:0];
 }
 function caretAt(el,position){
  const range=document.createRange();range.selectNodeContents(el);range.collapse(position<=startOf(el));
  let remaining=position-startOf(el);
  function descend(node){
   if(node.nodeType===3){
    let lo=0,hi=node.length;
    while(lo<hi){
     const mid=(lo+hi)>>1;
     if(serial(document.createTextNode(node.data.slice(0,mid))).replace(/\n/g,el._visualFrame.newline).length<remaining)lo=mid+1;else hi=mid;
    }
    range.setStart(node,lo);return;
   }
   if(node!==el&&node.matches(atomic)){if(remaining)range.setStartAfter(node);else range.setStartBefore(node);return;}
   const children=Array.from(node.childNodes);
   if(node!==el)remaining-=Math.max(0,serial(node).indexOf(children.map(serial).join('')));
   for(const child of children){
    const n=serial(child).replace(/\n/g,el._visualFrame.newline).length;
    if(remaining<=n){descend(child);return;}
    remaining-=n;
   }
   range.setStart(node,children.length);
  }
  if(position>startOf(el)&&position<endOf(el))descend(el);
  range.collapse(true);return range;
 }
 function place(el,position,x=null,back=false){
  if(!el?.isConnected||state.view!=='split')return;
  const block=blockOf(el);begin(block,true,el);
  if(state.visualTarget!==el)return;
  el.scrollIntoView({block:'nearest',inline:'nearest'});
  let range=caretAt(el,position);
  if(x!==null){
   const box=el.getBoundingClientRect(),pad=Math.min(9,box.height/2);
   const hit=document.caretRangeFromPoint?.(Math.max(box.left+1,Math.min(box.right-1,x)),back?box.bottom-pad:box.top+pad);
   if(hit&&el.contains(hit.startContainer))range=hit;
  }
  const selection=root.getSelection();selection.removeAllRanges();selection.addRange(range);sync();
 }
 function resume(position){
  for(const el of preview.querySelectorAll(editorSelector)){
   if(startOf(el)<=position&&position<=endOf(el)){place(el,position);return;}
  }
 }
 async function refresh(position){
  const session=state.session,source=state.md;
  cancelRender();await render();
  if(session===state.session&&source===state.md&&!state.visualFocused&&state.view==='split')resume(position);
 }
 async function change(from,to,insert,anchor,kind='visual-structure'){
  if(!finish())return;
  apply({from,to,insert},{anchor},kind);
  await refresh(anchor);
 }
 // A split may already have stored one or both separators. Look at most
 // two line breaks on either side, and leave every existing byte in place.
 function blankFrame(at,newline){
  const left=state.md.slice(Math.max(0,at-4),at),right=state.md.slice(at,at+4);
  const prefix=!left||/(?:\r?\n){2}$/.test(left)?'':left.endsWith('\n')?newline:newline+newline;
  const suffix=!right||/^(?:\r?\n){2}/.test(right)?'':/^\r?\n/.test(right)?newline:newline+newline;
  return {prefix,body:'',newline,suffix};
 }
 // A transient paragraph writes these separators only on its first input.
 function blank(el,at,before=false){
  const original=blockOf(el),nl=el._visualFrame.newline;
  if(!finish())return;
  mountBlank(at,before?original:original.nextSibling,nl);
 }
 function mountBlank(at,next,newline){
  const block=document.createElement('div'),p=document.createElement('p');
  block.className='doc-block';block.dataset.type='paragraph';block.dataset.editable='1';
  block.dataset.start=block.dataset.end=String(at);block._sourceRaw='';block._sourceDocument=state.md;
  block._emptyFrame=blankFrame(at,newline);
  p.dataset.blockEditor='1';block.append(p);preview.insertBefore(block,next);
  prepare(block);place(p,at);
 }
 function navigate(e,el){
  const back=e.key==='ArrowUp',sel=root.getSelection();
  if(!sel?.isCollapsed||!sel.rangeCount)return;
  const here=sel.getRangeAt(0),rect=here.getBoundingClientRect();
  const span=document.createRange();span.selectNodeContents(el);
  const boxes=span.getClientRects();
  if(rect.height&&boxes.length){
   const edge=boxes[back?0:boxes.length-1];
   if(back?rect.top>edge.bottom-2:rect.bottom<edge.top+2)return;
  }
  const target=adjacent(el,back);if(!target)return;
  e.preventDefault();rangeOf(blockOf(target));
  const pos=back?endOf(target):startOf(target);
  if(finish())place(target,pos,rect.height?rect.left:null,back);
 }
 // While the new item is empty, move only its temporary target. The final
 // indentation, marker and first character will be one source edit.
 function movePending(el,outdent,indent){
  const item=el._listFrame,li=el.closest('li'),list=li.parentElement;
  const owner=outdent?list.closest('li'):li.previousElementSibling;
  if(!owner||outdent&&li.nextElementSibling)return notify('请在源码中调整后续子项层级');
  if(!finish())return;
  if(outdent)owner.after(li);
  else{
   let nested=owner.querySelector(':scope > ul,:scope > ol');
   if(!nested){nested=document.createElement(list.localName);owner.append(nested);}
   nested.append(li);
  }
  item.marker=indent+item.marker.trimStart();
  item.pending=el._visualFrame.newline+item.marker;
  place(el,item.start);
 }
 function indent(el,outdent,pos){
  const item=el._listFrame,li=el.closest('li'),line=item.start-item.marker.length;
  const indent=item.marker.match(/^[ \t]*/)[0];
  if(!li||li.querySelector('ul,ol')||!/^([ \t]*)(?:[-*+]|\d+[.)])\s+/.test(item.marker))return notify('含下级或多段内容的列表请在源码中调整');
  const after=state.md.slice(item.end);
  if(after&&!/^\r?\n/.test(after)||/^\r?\n[ \t]+\S/.test(after)&&!li.nextElementSibling&&!outdent)return notify('多行列表请在源码中调整');
  let next;
  if(outdent){
   const parent=li.parentElement.closest('li')?.querySelector(':scope > [data-block-editor]');
   if(!parent?._listFrame)return;
   next=parent._listFrame.marker.match(/^[ \t]*/)[0];
  }else{
   const previous=li.previousElementSibling?.querySelector(':scope > [data-block-editor]');
   if(!previous?._listFrame)return notify('请在同级前一项之后缩进');
   next=' '.repeat(previous._listFrame.marker.replace(/\[[ xX]\]\s*$/,'').length);
  }
  if(item.pending)return movePending(el,outdent,next);
  return change(line,line+indent.length,next,pos+next.length-indent.length,'visual-indent');
 }
 function listEnter(el,a,b){
  const item=el._listFrame,nl=el._visualFrame.newline;
  if(!item.body.trim()){
   if(el.closest('li')?.querySelector('ul,ol'))return notify('含子项的列表请在源码中调整');
   if(el.closest('li').parentElement.closest('li'))return indent(el,true,a);
   const line=item.start-item.marker.length;
   const prefix=line>0?nl:'',suffix=state.md.slice(item.end).startsWith(nl+nl)?'':nl;
   if(!finish())return;
   apply({from:line,to:item.end,insert:prefix+suffix},{anchor:line+prefix.length},'visual-list-exit');
   return refreshEmpty(line+prefix.length);
  }
  const marker=item.marker.replace(/\[[ xX]\]/,'[ ]').replace(/(\d+)([.)])([ \t]+)$/,(_,n,end,space)=>(Number(n)+1)+end+space);
  if(a===b&&a===item.end){
   const block=blockOf(el),li=el.closest('li');
   if(li.querySelector('ul,ol')||li.querySelectorAll(':scope > p').length>1)return notify('含子项或多段的列表请在源码中调整');
   if(!finish())return;
   // Markdown lexers can drop whitespace or synthesize an end-of-file
   // newline in an empty list item. Insert marker + first input together.
   const next=document.createElement('li'),target=document.createElement('span');
   target.className='list-inline-editor preview-text-editor';target.dataset.blockEditor='1';
   target._listFrame={start:a,end:a,marker,body:'',pending:nl+marker};
   target._visualFrame={body:'',prefix:'',suffix:'',newline:nl};target._visualHTML='';
   next.append(target);li.after(next);bind(block,target);place(target,a);
   return;
  }
  return change(a,b,nl+marker,a+nl.length+marker.length,'visual-list');
 }
 async function refreshEmpty(at){
  const snapshot=state.md,session=state.session;
  cancelRender();await render();
  if(snapshot!==state.md||session!==state.session||state.view!=='split'||state.visualFocused)return;
  const before=Array.from(preview.children).find(node=>Number(node.dataset.start)>=at);
  mountBlank(at,before||null,snapshot.includes('\r\n')?'\r\n':'\n');
 }
 function enter(el,soft){
  const block=blockOf(el),frame=el._visualFrame,nl=frame.newline;
  if(block._emptyFrame)return;
  if(el._listFrame?.pending){
   const at=el._listFrame.start,li=el.closest('li'),parent=li.parentElement.closest('li');
   if(parent)return indent(el,true,at);
   if(!finish())return;
   mountBlank(at,block.nextSibling,nl);
   return;
  }
  if(!sync())return notify('请在同一段可编辑文字中换行');
  const a=editor.selectionStart,b=editor.selectionEnd;
  if(el._listFrame){
   if(soft)return notify('多行列表请在 Markdown 中编辑');
   return listEnter(el,a,b);
  }
  const heading=block.dataset.type==='heading';
  if(heading){
   if(a!==endOf(el)||soft)return notify('标题保持一行，在标题末尾按 Enter 续写正文');
   return blank(el,contentEnd(block));
  }
  if(block.dataset.type!=='paragraph')return notify('引用块的分段请在 Markdown 中调整');
  if(soft){
   if(a===endOf(el)){
    // Keep the BR in the active DOM so its trailing spaces survive parsing.
    const selection=root.getSelection(),r=selection.getRangeAt(0);
    r.deleteContents();const br=document.createElement('br');r.insertNode(br);
    const stop=document.createElement('br');stop._caretStop=true;br.after(stop);
    r.setStartAfter(br);r.collapse(true);selection.removeAllRanges();selection.addRange(r);
    el.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertLineBreak'}));return;
   }
   return change(a,b,'  '+nl,a+2+nl.length);
  }
  if(a===b&&a===endOf(el))return blank(el,contentEnd(block));
  if(a===b&&a===startOf(el))return blank(el,+block.dataset.start,true);
  const selection=root.getSelection(),r=selection.getRangeAt(0);
  const nested=node=>node!==el&&node.parentElement!==el;
  if(nested(r.startContainer)||nested(r.endContainer))return notify('请在行内格式或公式之外分段');
  return change(a,b,nl+nl,a+2*nl.length);
 }
 function key(e,el){
  if(e.isComposing||e.keyCode===229||blockOf(el)._composing||e.altKey||e.metaKey||e.ctrlKey)return;
  if(e.key==='Enter'){e.preventDefault();return enter(el,e.shiftKey);}
  if(e.key==='Backspace'&&el._listFrame?.pending){e.preventDefault();return enter(el,false);}
  if(e.key==='Tab'&&el._listFrame){e.preventDefault();if(el._listFrame.pending||sync())return indent(el,e.shiftKey,editor.selectionStart);return;}
  if(e.shiftKey)return;
  if(e.key==='Escape'){e.preventDefault();if(finish())el.blur();return;}
  if(e.key==='ArrowUp'||e.key==='ArrowDown')return navigate(e,el);
  if(e.key==='Backspace'&&blockOf(el)._emptyFrame){
   e.preventDefault();
   const prev=adjacent(el,true),next=prev||adjacent(el,false);
   if(finish()&&next)place(next,prev?endOf(next):startOf(next));
   return;
  }
  if(e.key!=='Backspace'||!root.getSelection()?.isCollapsed||!sync()||editor.selectionStart!==startOf(el))return;
  const block=blockOf(el);
  if(block.dataset.type!=='paragraph')return;
  const prev=block.previousElementSibling,target=prev?.querySelector('p[data-block-editor]');
  if(!target||prev.dataset.type!=='paragraph')return;
  rangeOf(prev);
  const from=endOf(target),to=startOf(el);
  if(!/^(?:\r?\n){2,}$/.test(state.md.slice(from,to)))return;
  e.preventDefault();return change(from,to,'',from,'visual-join');
 }
 return {key,enter,refresh,blankFrame,contentEnd};
}
root.ReportPreviewFlow={create};
})(window);
