/* Preview viewport anchoring, source/preview range location, and synchronized scroll-follow. */
(() => {
'use strict';

function create(ctx){
 let navigationTimer=null,pendingPreviewEdit=null,previewEditBlock=null,previewEditTimer=null;
 let scrollFollow=null,viewControls=null;

 function previewViewportAnchor(){
  const scroller=ctx.preview.closest('.page-scroll'),top=scroller.getBoundingClientRect().top,limit=top+2,blocks=[];
  for(const child of ctx.preview.children)if(child.classList.contains('doc-block'))blocks.push(child);
  let lo=0,hi=blocks.length;
  while(lo<hi){const mid=(lo+hi)>>>1;if(blocks[mid].getBoundingClientRect().bottom<=limit)lo=mid+1;else hi=mid;}
  const node=blocks[lo];
  return {scroller,top:scroller.scrollTop,node,start:node?+node.dataset.start:0,offset:node?node.getBoundingClientRect().top-top:0,source:ctx.getPositionMap()?.source};
 }

 function restorePreviewViewport(anchor){
  if(!anchor?.node){if(anchor)anchor.scroller.scrollTop=anchor.top;return;}
  let node=null;
  if(anchor.node.isConnected&&ctx.preview.contains(anchor.node)&&anchor.source===ctx.getPositionMap()?.source){
   node=anchor.node;
  }else{
   let position=anchor.start;
   if(anchor.source!==ctx.state.md&&typeof anchor.source==='string'){
    const a=anchor.source,b=ctx.state.md;let prefix=0,x=a.length,y=b.length;
    while(prefix<x&&prefix<y&&a[prefix]===b[prefix])prefix++;
    while(x>prefix&&y>prefix&&a[x-1]===b[y-1]){x--;y--;}
    position=position>=x?position+y-x:position>prefix?prefix:position;
   }
   const record=ctx.getPositionMap()?.at(Math.min(position,ctx.state.md.length));
   node=record&&ctx.preview.querySelector(`[data-map-index="${record.index}"]`);
  }
  if(node)anchor.scroller.scrollTop+=node.getBoundingClientRect().top-anchor.scroller.getBoundingClientRect().top-anchor.offset;
  else anchor.scroller.scrollTop=anchor.top;
 }

 function revealSourceNote(record){
  scrollFollow?.suspend();
  const row=Array.from(ctx.$('source-notes-list').children).find(n=>Number(n.dataset.start)===record.start);
  if(row){ctx.$('source-notes').open=true;row.scrollIntoView({block:'nearest'});row.classList.add('navigation-highlight');setTimeout(()=>row.classList.remove('navigation-highlight'),3000);}
 }

 function clearPreviewHighlight(){clearTimeout(navigationTimer);ctx.preview.querySelectorAll('.navigation-highlight').forEach(el=>el.classList.remove('navigation-highlight'));}
 function clearPreviewEdit(){pendingPreviewEdit=null;clearTimeout(previewEditTimer);previewEditBlock?.classList.remove('source-edit-highlight');previewEditBlock=null;}

 function queuePreviewEdit(){
  if(!scrollFollow||ctx.state.view!=='split'||!ctx.$('follow-scroll').checked||!ctx.editor.hasFocus()||ctx.editor.view.compositionStarted)return;
  pendingPreviewEdit={doc:ctx.editor.view.state.doc,session:ctx.state.session,position:ctx.editor.view.state.selection.main.head,intent:scrollFollow.scrollIntent};
 }

 function previewBlock(record){
  if(record?.type==='hrsFootnoteDef')return Array.from(ctx.preview.querySelectorAll('[data-hrs-note-key]')).find(node=>node.dataset.hrsNoteKey===record.token.key);
  return record?ctx.preview.querySelector(`[data-map-index="${record.index}"]`):null;
 }

 function followPreviewEdit(){
  const pending=pendingPreviewEdit;pendingPreviewEdit=null;
  if(!pending||pending.session!==ctx.state.session||pending.doc!==ctx.editor.view.state.doc||!ctx.editor.hasFocus()||ctx.editor.view.compositionStarted||ctx.editor.view.state.selection.main.head!==pending.position)return;
  scrollFollow.followEdit(pending.intent,()=>{
   const block=previewBlock(ctx.getPositionMap()?.at(pending.position));if(!block)return;
   const scroller=ctx.preview.closest('.page-scroll'),bounds=scroller.getBoundingClientRect(),target=block.getBoundingClientRect();
   if(!target.height)return;
   previewEditBlock=block;block.classList.add('source-edit-highlight');previewEditTimer=setTimeout(clearPreviewEdit,850);
   if(target.bottom<=bounds.top||target.top>=bounds.bottom){
    const margin=12,height=Math.max(0,Math.min(target.height,scroller.clientHeight-2*margin));
    scroller.scrollTop+=target.bottom<=bounds.top?target.bottom-bounds.top-height-margin:target.top-bounds.bottom+height+margin;
   }
  });
 }

 function showPreviewLocation(record,{scroll=true,nearest=false}={}){
  clearPreviewHighlight();clearPreviewEdit();
  const block=previewBlock(record);if(!block)return;
  block.classList.add('navigation-highlight');navigationTimer=setTimeout(clearPreviewHighlight,3000);
  if(!scroll)return;
  const scroller=ctx.preview.closest('.page-scroll'),target=block.getBoundingClientRect(),viewport=scroller.getBoundingClientRect();
  if(nearest&&target.bottom>viewport.top&&target.top<viewport.bottom)return;
  const center=(scroller.clientHeight-target.height)/2;
  scroller.scrollTo({top:scroller.scrollTop+target.top-viewport.top-(nearest?Math.max(0,center):center),behavior:'instant'});
 }

 function showHistoryPreview(){
  const start=ctx.history.previewStart;if(start===null)return;
  ctx.history.previewStart=null;ctx.getOutlineView()?.reveal(start);
  showPreviewLocation(ctx.getPositionMap()?.at(start),{nearest:true});
 }

 async function locateRange(range,{origin='problem'}={}){
  clearPreviewEdit();ctx.history.previewStart=null;ctx.getOutlineView()?.reveal(range.start);scrollFollow?.suspend();
  const snapshot=ctx.state.md;
  if((['problem','source'].includes(origin)||origin==='toc'&&ctx.state.view!=='reading')&&ctx.state.view!=='split')await ctx.switchView('split');
  if(ctx.state.view==='source'&&['reference','history'].includes(origin)){
   SourceMap.assertRange(ctx.state.md,range,null,snapshot);const record=ctx.currentSourceMap().at(range.start);
   if(record?.type==='hrsFootnoteDef'&&ctx.sourceProjection.range)revealSourceNote(record);
   else ctx.sourceProjection.reveal(range.start,range.end,{select:origin==='history'});return;
  }
  if(ctx.getPositionMap()?.source!==ctx.state.md){if(ctx.state.visualFocused)ctx.commitFocusedVisual();await ctx.render();}
  SourceMap.assertRange(ctx.state.md,range,null,snapshot);
  const positionMap=ctx.getPositionMap();
  if(positionMap?.source!==ctx.state.md)throw Error('预览正在更新，请稍候定位');
  const sourceRecord=positionMap.at(range.start),isNote=sourceRecord?.type==='hrsFootnoteDef',visibleNote=isNote&&Array.from(ctx.preview.querySelectorAll('[data-hrs-note-key]')).some(n=>n.dataset.hrsNoteKey===sourceRecord.token.key);
  const topicFocus=ctx.getTopicFocus();
  if(topicFocus&&!visibleNote){
   const model=ctx.documentModel(ctx.state.md),target=model.notebook.at(range.start);
   if(isNote){ctx.focusTopic(null,model);await ctx.render();}
   else if(target&&target.key!==topicFocus.key){ctx.focusTopic(target,model);await ctx.render();}
  }
  const record=ctx.getPositionMap().at(range.start);
  if(ctx.state.view!=='reading'){
   if(isNote&&ctx.sourceProjection.range)revealSourceNote(sourceRecord);
   else ctx.sourceProjection.reveal(range.start,range.end,{select:!['preview','reference'].includes(origin)});
  }
  showPreviewLocation(record,{scroll:origin!=='preview'});
 }

 async function locateFromSource(position){
  if(ctx.state.visualFocused)ctx.commitFocusedVisual();if(ctx.getPositionMap()?.source!==ctx.state.md)await ctx.render();
  const record=ctx.getPositionMap()?.at(position);if(record)await locateRange(record,{origin:'source'});
 }

 function locatePreview(block){
  const positionMap=ctx.getPositionMap();
  if(positionMap?.source!==ctx.state.md||!block.isConnected||block._sourceDocument!==ctx.state.md){if(block!==ctx.state.visualFocused){ctx.toast('预览正在更新，请稍候重新定位');ctx.scheduleRender();}return;}
  const record=positionMap.blocks[+block.dataset.mapIndex];if(record)locateRange(record,{origin:'preview'}).catch(error=>ctx.toast(error.message));
 }

 function initScrollFollow(){
  viewControls=ReportViewControls.attach({editor:ctx.editor,preview:ctx.preview,capture:previewViewportAnchor,restore:restorePreviewViewport,getSourceMap:ctx.currentSourceMap,setDisabled:ctx.operations.setDisabled,getSourceRange:()=>ctx.sourceProjection.range,suspend:()=>scrollFollow?.suspend(),committed:()=>ctx.getPreviewImages()?.committed()});
  const scroller=ctx.preview.closest('.page-scroll');scroller.tabIndex=0;scroller.setAttribute('aria-label','文档预览滚动区');
  scrollFollow=ScrollFollow.attach({
   sourceScroller:ctx.editor.scrollDOM,previewScroller:scroller,
   ready:()=>ctx.state.view==='split'&&!ctx.state.saving&&!ctx.state.visualPending&&!ctx.state.visualFocused?._composing&&ctx.$('modal-layer').hidden&&(ctx.getPositionMap()?.source===ctx.state.md||!!ctx.state.visualFocused),
   sourceAnchor:()=>ctx.editor.viewportAnchor(ctx.currentSourceMap()),
   previewAnchor:()=>{
    const rect=scroller.getBoundingClientRect(),center=rect.top+scroller.clientHeight/2;
    const nodes=[...ctx.preview.querySelectorAll(':scope > .doc-block,.hrs-footnotes li[data-map-index]')].filter(n=>n.getBoundingClientRect().height>0);if(!nodes.length)return null;
    const node=nodes.find(n=>n.getBoundingClientRect().bottom>=center)||nodes.at(-1),bounds=node.getBoundingClientRect();
    let block;try{block=ctx.currentBlockRange(node,ctx.currentSourceMap());}catch{return null;}
    const max=scroller.scrollHeight-scroller.clientHeight,edge=max>1?(scroller.scrollTop<=1?'start':scroller.scrollTop>=max-1?'end':null):null;
    return {block,progress:Math.max(0,Math.min(1,(center-bounds.top)/Math.max(1,bounds.height))),edge};
   },
   scrollSource:anchor=>{
    const topic=ctx.currentTopic(ctx.documentModel(ctx.state.md));
    if(topic&&anchor.edge){const limit=ctx.sourceProjection.range,position=anchor.edge==='start'?limit.from:limit.to;ctx.editor.scrollToBlock({block:{start:position,end:Math.min(ctx.state.md.length,position+1)},progress:anchor.edge==='start'?0:1,edge:null});}
    else if(topic&&anchor.block.type==='hrsFootnoteDef')revealSourceNote(anchor.block);
    else ctx.editor.scrollToBlock(topic?{...anchor,edge:null}:anchor);
   },
   scrollPreview:({block,progress,edge})=>{
    const topic=ctx.currentTopic(ctx.documentModel(ctx.state.md));if(topic&&(block.start<topic.start||block.start>=topic.end))return;
    if(edge){scroller.scrollTo({top:edge==='start'?0:scroller.scrollHeight,behavior:'instant'});return;}
    const map=ctx.currentSourceMap();let node,range;
    for(const candidate of ctx.preview.querySelectorAll(':scope > .doc-block,.hrs-footnotes li[data-map-index]')){
     try{const current=ctx.currentBlockRange(candidate,map);if(current.start<=block.start&&block.start<current.end){node=candidate;range=current;break;}}catch{}
    }
    if(!node)return;
    const bounds=node.getBoundingClientRect(),rect=scroller.getBoundingClientRect();
    const offset=(block.start-range.start+(block.end-block.start)*progress)/Math.max(1,range.end-range.start);
    scroller.scrollTo({top:scroller.scrollTop+bounds.top+bounds.height*Math.max(0,Math.min(1,offset))-rect.top-scroller.clientHeight/2,behavior:'instant'});
   }
  });
  ctx.$('follow-scroll').onchange=()=>{clearPreviewEdit();scrollFollow.setEnabled(ctx.$('follow-scroll').checked);};
  ctx.preview.addEventListener('load',()=>scrollFollow.suspend(),true);
 }

 return {
  previewViewportAnchor,restorePreviewViewport,revealSourceNote,
  clearPreviewHighlight,clearPreviewEdit,queuePreviewEdit,followPreviewEdit,
  showHistoryPreview,showPreviewLocation,locateRange,locateFromSource,locatePreview,
  initScrollFollow,
  getScrollFollow:()=>scrollFollow,
  suspendScrollFollow:()=>scrollFollow?.suspend(),
  layoutChange:(action,options)=>{if(viewControls)viewControls.layoutChange(action,options);else action();},
  refreshViewControls:()=>viewControls?.refresh()
 };
}

const api=Object.freeze({create});
if(typeof window!=='undefined')window.ReportPreviewNav=api;
if(typeof module!=='undefined'&&module.exports)module.exports=api;
})();
