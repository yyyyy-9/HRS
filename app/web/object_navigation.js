/* Reuse the render catalog, including focused notebook numbering. */
(function(root){
'use strict';
const types={figure:'图片',table:'表格',equation:'行间公式'};
function attach({$,state,locate,toast}){
 const filter=$('nav-filter'),list=$('object-list'),tabs=$('nav-kinds');
 let kind='heading',model,topic,session,rows=[],painted='';
 function collect(){
  rows=[];
  if(!model||kind==='heading')return;
  const scope=topic?model.notebook.presentation(topic.key):null;
  const catalog=scope?.catalog||model.catalog;
  const numbered=kind==='equation'?state.renderOptions.show_equation_numbers:state.renderProfile==='engineering'||state.renderOptions.show_object_numbers;
  let heading='';
  for(const record of scope?.records||model.map.blocks){
   if(record.type==='heading')heading=root.ReportNotebook.title(record.token);
   const entry=catalog.byRecord.get(record.index);
   if(entry?.kind===kind){
    const type=entry.images?'组图':entry.sourceKind==='mermaid'||entry.source?'流程图':types[kind];
    const name=root.ReportReferences.referenceObjectName(entry)||(type==='流程图'?record.token.text:'');
    add(record,numbered&&entry.label||type,name||type);
   }else if(kind==='figure'&&!entry){
    walkImages(record.token,record);
   }
  }
  function walkImages(token,record){
   if(!token||typeof token!=='object')return;
   if(token.type==='image'){add(record,'图片',token.text||token.href);return;}
   if(token.type==='code'||token.type==='codespan'||token.type==='html')return;
   for(const child of token.tokens||[])walkImages(child,record);
   for(const item of token.items||[])walkImages(item,record);
  }
  function add(record,label,name){
   const line=model.map.lineAt(record.start),context=(heading?heading+' · ':'')+'第 '+line+' 行';
   name=String(name||label).replace(/\s+/g,' ').trim();
   rows.push({record,label,name,context,key:[label,name,context].join(' ').toLowerCase()});
  }
 }
 function paint(){
  const term=filter.value.trim().toLowerCase(),fragment=document.createDocumentFragment();
  const oldTop=list.scrollTop;
  let matches=0;
  for(const {label,name,record,key,context} of rows){
   if(term&&!key.includes(term))continue;
   matches++;
   const button=document.createElement('button'),title=document.createElement('b'),detail=document.createElement('small');
   button.type='button';button.title=label+' · '+name+'\n'+context;
   title.textContent=label+(name!==label?'  '+name.slice(0,140):'');
   detail.textContent=context;button.append(title,detail);
   button.dataset.record=String(record.index);
   fragment.append(button);
  }
  filter.placeholder='筛选'+types[kind]+' · '+rows.length;
  if(!matches){
   const empty=document.createElement('span');empty.className='muted';
   empty.textContent=term?'没有匹配结果':'当前范围没有'+types[kind];fragment.append(empty);
  }
  list.replaceChildren(fragment);list.scrollTop=oldTop;
 }
 list.onclick=event=>{
  const button=event.target.closest('button[data-record]');if(!button)return;
  if(model.source!==state.md||session!==state.session)return toast('文稿已变化，请等待目录更新');
  locate(model.map.blocks[Number(button.dataset.record)]).catch(error=>toast(error.message));
 };
 function show(){
  const headings=kind==='heading',levels=document.querySelector('.toc-level-control');
  $('toc').hidden=!headings;if(levels)levels.hidden=!headings;
  list.hidden=filter.hidden=headings;
  for(const tab of tabs.children)tab.setAttribute('aria-pressed',String(tab.dataset.kind===kind));
  collect();
  if(headings){painted='';list.replaceChildren();return;}
  const signature=JSON.stringify([kind,rows.map(row=>[row.record.index,row.label,row.name,row.context])]);
  if(painted!==signature){painted=signature;paint();}
 }
 filter.oninput=()=>{list.scrollTop=0;paint();};
 for(const tab of tabs.children)tab.onclick=()=>{
  if(kind===tab.dataset.kind)return;
  kind=tab.dataset.kind;filter.value='';list.scrollTop=0;show();
 };
 return {update(current,focus){
  if(session!==state.session){kind='heading';filter.value='';}
  session=state.session;model=current;topic=focus;show();
 }};
}
root.ReportObjectNavigation=Object.freeze({attach});
})(window);
