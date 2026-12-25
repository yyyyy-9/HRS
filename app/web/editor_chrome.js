/* Editor chrome: toast notifications, modal dialog, dropdown menus, and undo/redo history. */
(function(root){
'use strict';

function historyExcerpt(text,start,end){
 if(start===end)return '∅';
 const chars=Array.from(text.slice(start,Math.min(end,start+66)));
 return chars.slice(0,32).join('').replace(/\r\n?|\n/g,'↵').replace(/\t/g,'⇥').replace(/ /g,'·')+(chars.length>32?'…':'');
}

function historyKey(event){
 if(event.isComposing||event.altKey||!(event.ctrlKey||event.metaKey))return 0;
 const key=event.key.toLowerCase();
 return key==='z'?(event.shiftKey?1:-1):key==='y'?1:0;
}

// Keep native inputs and nested editors in charge of their own undo stacks.
function documentHistoryKey(event,editor){
 if(event.defaultPrevented||editor.view.compositionStarted)return 0;
 const active=document.activeElement;
 if(!editor.hasFocus()&&(active?.isContentEditable||active?.closest('input,textarea,select')))return 0;
 return historyKey(event);
}

function initWorkspace(){
 const group=document.querySelector('.tools-group'),more=document.getElementById('tool-overflow');
 const actions=more.querySelector('.overflow-actions');
 // Move the original controls, retaining their listeners, state and tab order.
 const secondary=['[data-insert="code"]','#btn-paste-graphic','[data-insert="figure"]'].map(selector=>{
  const button=group.querySelector(selector),slot=document.createComment('toolbar');
  button.before(slot);return {button,slot};
 });
 function layout(){
  const width=group.clientWidth,compact=width<1050;
  group.classList.toggle('is-tight',width<900);
  if(more.hidden===compact){
   more.open=false;more.hidden=!compact;
   for(const {button,slot} of secondary)if(compact)actions.append(button);else slot.after(button);
  }
  const max=group.scrollWidth-group.clientWidth;
  group.classList.toggle('has-scroll-left',max>2&&group.scrollLeft>2);
  group.classList.toggle('has-scroll-right',max>2&&group.scrollLeft<max-2);
  if(more.open){
   const r=more.getBoundingClientRect();
   actions.style.left=Math.max(4,r.right-actions.offsetWidth)+'px';actions.style.top=r.bottom+3+'px';
  }
 }
 more.addEventListener('toggle',layout);
 more.addEventListener('keydown',e=>{if(e.key==='Escape'){more.open=false;more.querySelector('summary').focus();}});
 document.addEventListener('click',e=>{if(!more.contains(e.target)||actions.contains(e.target))more.open=false;});
 group.addEventListener('scroll',layout,{passive:true});
 new ResizeObserver(layout).observe(group);layout();
 const grip=document.getElementById('problems-resize'),panel=grip.parentElement;
 let origin=0;
 function resize(px){
  const height=Math.max(60,Math.min(px,panel.parentElement.clientHeight*.45));
  panel.style.setProperty('--check-height',height+'px');
  panel.style.height=height+'px';
 }
 grip.onpointerdown=e=>{
  if(e.button!==0)return;
  origin=e.clientY+panel.offsetHeight;grip.setPointerCapture(e.pointerId);
 };
 grip.onpointermove=e=>{if(grip.hasPointerCapture(e.pointerId))resize(origin-e.clientY);};
 grip.onkeydown=e=>{
  if(!['ArrowUp','ArrowDown'].includes(e.key))return;
  e.preventDefault();resize(panel.offsetHeight+(e.key==='ArrowUp'?20:-20));
 };
 grip.ondblclick=()=>{panel.style.removeProperty('--check-height');panel.style.removeProperty('height');};
}

function modalTextarea(container,label,text,height=230){
 const tip=document.createElement('p');tip.className='modal-help';tip.textContent=label;container.appendChild(tip);
 const ta=document.createElement('textarea');ta.value=text;ta.style.height=height+'px';container.appendChild(ta);return ta;
}

function initTopMenus(){
 const menus=[...document.querySelectorAll('details.top-menu')];
 for(const menu of menus){
  menu.addEventListener('toggle',()=>{
   if(!menu.open)return;
   menu.querySelector('.menu-item:not([disabled])')?.focus({preventScroll:true});
  });
  menu.querySelectorAll('.menu-item').forEach(item=>item.addEventListener('click',()=>{menu.open=false;}));
  menu.addEventListener('keydown',event=>{
   if(event.key==='Escape'&&menu.open){event.preventDefault();menu.open=false;menu.querySelector('summary').focus();return;}
   if(event.key!=='ArrowDown'&&event.key!=='ArrowUp')return;
   const items=[...menu.querySelectorAll('.menu-item:not([disabled])')];if(!items.length)return;
   event.preventDefault();
   if(!menu.open){menu.open=true;return;}
   const at=items.indexOf(document.activeElement);
   items[(at+(event.key==='ArrowDown'?1:-1)+items.length)%items.length].focus();
  });
 }
 document.addEventListener('click',event=>{menus.forEach(menu=>{if(menu.open&&!menu.contains(event.target))menu.open=false;});});
}

function initToolPickers(){
 const pickers=[...document.querySelectorAll('details[name="hrs-tool-picker"]')];
 for(const picker of pickers){
  const summary=picker.querySelector('summary');
  summary?.addEventListener('mousedown',event=>event.preventDefault());
  picker.addEventListener('click',event=>{
   if(event.target.closest('button')&&picker.contains(event.target))picker.open=false;
  });
 }
 document.addEventListener('click',event=>{pickers.forEach(picker=>{if(picker.open&&!picker.contains(event.target))picker.open=false;});});
 document.addEventListener('keydown',event=>{
  if(event.key!=='Escape')return;
  for(const picker of pickers)if(picker.open){event.preventDefault();picker.open=false;picker.querySelector('summary')?.focus();}
 });
}

function create(ctx){
 const {$,escapeHTML,state,history,editor,indicator,operations,api,sourceProjection,sourceTimestamps,sourceActions}=ctx;
 let toastTimer=null,toastOwner=null,sourceComposition=null;

 function clearToast(){
  clearTimeout(toastTimer);toastTimer=null;toastOwner=null;history.notice=false;
  const el=$('toast');el.classList.remove('show','has-action');el.textContent='';
 }

 function toast(msg,action=null,owner=null){
  history.notice=false;toastOwner=owner;
  const el=$('toast');clearTimeout(toastTimer);el.textContent=msg;el.classList.toggle('has-action',!!action);
  const arm=()=>{clearTimeout(toastTimer);toastTimer=setTimeout(clearToast,action?8000:4200);};
  if(action){
   const button=document.createElement('button');button.type='button';button.className='toast-action';button.textContent=action.label;
   button.onclick=async()=>{clearTimeout(toastTimer);button.disabled=true;try{await action.run();}catch(error){toast('无法打开文件夹：'+error.message);}finally{if(button.isConnected){button.disabled=false;arm();}}};
   el.append(document.createTextNode(' · '),button);
  }
  el.onmouseenter=el.onfocusin=()=>clearTimeout(toastTimer);
  el.onmouseleave=()=>{if(!el.contains(document.activeElement))arm();};
  el.onfocusout=()=>{if(!el.matches(':hover'))arm();};
  el.classList.add('show');arm();
 }

 function exportToast(message,result){
  toast(message,{label:'打开所在文件夹',run:()=>api('/api/export/open-folder','POST',{result_token:result.result_token},{'X-HRS-Project-Action':'user-action'})});
 }

 function status(type,msg){indicator.className='status '+type;indicator.innerHTML='<i></i> '+escapeHTML(msg);}

 function resetSourceStatus(){
  const footer=$('bottom-left');
  footer.textContent=state.markdownFile?'直接编辑 Markdown · Ctrl+S 保存原文件 · HTML/PDF 导出同目录':'实时预览 · 草稿自动恢复 · Ctrl+S 正式保存';
  footer.title=state.markdownFile||'';
 }

 function modal({title,kicker='编辑',note='',wide=false,body,headerActions,onOk,okText='应用修改',cancelText='取消',extraText=null,isDirty=null}){
  return new Promise(resolve=>{
   const layer=$('modal-layer'),windowEl=layer.querySelector('.modal-window'),previous=document.activeElement;
   layer.hidden=false;windowEl.classList.toggle('wide',!!wide);$('modal-title').textContent=title;$('modal-kicker').textContent=kicker;$('modal-note').textContent=note;
   const actions=$('modal-actions');actions.replaceChildren();actions.hidden=!headerActions;headerActions?.(actions);
   $('modal-body').replaceChildren();body($('modal-body'));
   const ok=$('modal-ok'),cancel=$('modal-cancel'),close=$('modal-close'),extra=$('modal-extra');
   ok.textContent=okText;cancel.textContent=cancelText;extra.hidden=!extraText;if(extraText)extra.textContent=extraText;
   ok.disabled=false;
   const finish=val=>{
    layer.hidden=true;ok.disabled=false;ok.onclick=null;cancel.onclick=null;close.onclick=null;extra.onclick=null;extra.hidden=true;document.removeEventListener('keydown',keys);
    $('modal-body').replaceChildren();actions.replaceChildren();actions.hidden=true;
    if(previous&&previous.isConnected&&typeof previous.focus==='function'&&!previous.closest?.('#modal-layer'))previous.focus({preventScroll:true});
    resolve(val);
   };
   let confirmingClose=false;
   async function requestClose(){
    if(ok.disabled||confirmingClose||root.ReportDialogs.isOpen())return;
    let dirty=false;try{dirty=typeof isDirty==='function'&&!!isDirty();}catch{}
    if(dirty){
     confirmingClose=true;
     try{
      const discard=await root.ReportDialogs.confirm('当前窗口有未应用的修改，确定要放弃吗？',{title:'放弃未应用的修改',okText:'放弃修改',cancelText:'继续编辑',danger:true});
      if(!discard)return;
     }finally{confirmingClose=false;}
    }
    finish(null);
   }
   async function submit(){try{const v=await onOk();if(v!==false)finish(v??true);}catch(e){toast(e.message);}}
   function keys(e){
    if(root.ReportDialogs.isOpen())return;
    if(e.key==='Escape'&&!ok.disabled){e.preventDefault();requestClose();}
    else if(e.key==='Tab')root.ReportDialogs.trapFocus(windowEl,e);
   }
   ok.onclick=submit;cancel.onclick=()=>finish(null);close.onclick=()=>requestClose();extra.onclick=()=>finish('discard');document.addEventListener('keydown',keys);
   requestAnimationFrame(()=>{
    if(layer.hidden||windowEl.contains(document.activeElement))return;
    const field=$('modal-body').querySelector('input:not([type="hidden"]):not([disabled]),textarea:not([disabled]),select:not([disabled])');
    (field||ok).focus({preventScroll:true});
   });
  });
 }

 function updateHistoryButtons(){
  const locked=state.view==='reading'||editor.view.compositionStarted;
  operations.setDisabled($('btn-undo'),locked||history.index<=0);
  operations.setDisabled($('btn-redo'),locked||history.index>=history.items.length-1);
 }

 function clearHistoryFeedback(){
  history.previewStart=null;
  if(history.notice)clearToast();
 }

 function resetHistory(){
  clearHistoryFeedback();sourceComposition=null;
  ctx.clearPreviewEdit();
  editor.clearHighlight();
  history.items=[{md:state.md,timestamps:sourceTimestamps.snapshot}];history.index=0;history.group=null;updateHistoryButtons();
 }

 function recordHistory(kind,{before,after,changes,group=null,remapSelection}={}){
  const value={md:state.md,timestamps:sourceTimestamps.snapshot,before,after,changes},now=performance.now();
  const previous=history.items[history.index];
  if(kind==='saved-newlines'){
   value.before=previous.before;value.after=remapSelection(previous.after);
   history.items[history.index]=value;
   const next=history.items[history.index+1];
   if(next){next.changes=null;next.before=remapSelection(next.before);}
   history.group=null;return;
  }
  if(kind.startsWith('visual-typing:'))group=kind;
  if(history.index<history.items.length-1)history.items.splice(history.index+1);
  if(group&&history.group===group&&now-history.lastAt<550&&history.index>0&&(!before||group.startsWith('visual-typing:')||previous.after?.eq(before))){
   value.before=previous.before;value.changes=previous.changes&&changes?previous.changes.composeDesc(changes):null;
   history.items[history.index]=value;
  }
  else{history.items.push(value);history.index++;if(history.items.length>history.limit){history.items.shift();history.index--;}}
  history.group=group;history.lastAt=now;updateHistoryButtons();
 }

 function commitSource(md=editor.value){
  if(state.saving)return;
  const edit=sourceComposition;sourceComposition=null;
  if(edit)history.group=null;
  ctx.changed(md,'source-input',true,edit??undefined);
  if(edit)ctx.queuePreviewEdit();
 }

 function sourceHistoryInput(update){
  const before=update.startState.selection,after=update.state.selection;
  if(!update.docChanged){
   if(editor.hasFocus()&&update.selectionSet&&!before.eq(after))history.group=null;
   return;
  }
  const {external}=root.SourceEditor.extensionAPI;
  if(update.transactions.every(tr=>tr.annotation(external)))return;
  const changes=update.changes.desc;
  if(update.view.composing||update.transactions.some(tr=>tr.isUserEvent('input.type.compose'))){
   sourceComposition={before:sourceComposition?.before??before,after,changes:sourceComposition?sourceComposition.changes.composeDesc(changes):changes};
   updateHistoryButtons();return;
  }
  if(sourceComposition)commitSource(update.startState.doc.toString());
  const transaction=update.transactions.length===1?update.transactions[0]:null;
  const input=['input.type','delete.backward','delete.forward'].find(name=>transaction?.isUserEvent(name));
  let group=null;
  if(input&&before.main.empty&&after.main.empty){
   let count=0;
   changes.iterChangedRanges((a,b,c,d)=>{
    count++;
    if(count===1&&!/[\r\n]/.test(update.startState.doc.sliceString(a,b)+update.state.doc.sliceString(c,d)))group=input;
    else group=null;
   });
  }
  ctx.changed(update.state.doc.toString(),'source-input',true,{before,after,changes,group});
  if(transaction?.isUserEvent('input.type')||transaction?.isUserEvent('delete'))ctx.queuePreviewEdit();
 }

 function stepHistory(direction){
  if(state.saving||state.exiting||operations.editing||state.view==='reading'||editor.view.compositionStarted||state.visualFocused?._composing)return;
  commitSource();ctx.commitFocusedVisual();
  const from=history.items[history.index],target=history.items[history.index+direction];
  if(!target)return;
  const undoing=direction<0,action=undoing?'撤销':'重做';
  let change,count=0;
  const changes=undoing?from.changes?.invertedDesc:target.changes;
  const selection=undoing?from.before:target.after;
  changes?.iterChangedRanges((oldStart,oldEnd,start,end)=>{
   count++;
   if(!change||selection&&start<=selection.main.to&&end>=selection.main.from)change={oldStart,oldEnd,start,end};
  });
  if(!change)change=root.SourceMap.changedRange(from.md,target.md);
  const {start,end}=change;
  history.index+=direction;history.group=null;
  ctx.setEditedSource(target.md,false,changes);
  sourceActions?.clear();
  sourceTimestamps.set(target.timestamps);
  ctx.setPendingTopicPosition(null);
  if(ctx.getTopicFocus()){
   const model=ctx.documentModel(state.md),record=model.map.at(start);
   ctx.focusTopic(record?.type==='hrsFootnoteDef'?null:model.notebook.at(start),model);
   ctx.syncTopics(model);
  }
  ctx.syncTimestamps();
  const limit=sourceProjection.range;
  const {EditorSelection,external}=root.SourceEditor.extensionAPI;
  const visible=selection?.ranges.every(r=>r.from>=(limit?.from??0)&&r.to<=(limit?.to??state.md.length));
  const caret=Math.max(limit?.from??0,Math.min(undoing?start:end,limit?.to??state.md.length));
  editor.view.dispatch({selection:visible?selection:EditorSelection.single(caret),annotations:external.of(true)});
  editor.focus();
  if(state.view==='split')history.previewStart=start;
  sourceProjection.reveal(start,end,{select:false,nearest:true});
  const doc=editor.view.state.doc,line=doc.lineAt(start).number,last=doc.lineAt(Math.max(start,end-1)).number;
  const prior=historyExcerpt(from.md,change.oldStart??start,change.oldEnd),next=historyExcerpt(target.md,start,end);
  toast('已'+action+' · 第'+line+(last>line?'–'+last:'')+'行 · '+prior+' → '+next+(count>1?' · 共 '+count+' 处':''));
  history.notice=true;updateHistoryButtons();ctx.refreshEditedSource();
 }

 return {
  toast,exportToast,clearToast,getToastOwner:()=>toastOwner,status,resetSourceStatus,
  modal,modalTextarea,initTopMenus,initToolPickers,initWorkspace,documentHistoryKey,
  updateHistoryButtons,clearHistoryFeedback,resetHistory,recordHistory,
  commitSource,sourceHistoryInput,stepHistory,historyKey
 };
}

const api={create,modalTextarea,historyKey,initTopMenus,initToolPickers};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportEditorChrome=api;
})(typeof window!=='undefined'?window:globalThis);
