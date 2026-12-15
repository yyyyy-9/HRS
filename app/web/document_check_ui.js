/* Live document check panel, Word import/export notice jump & ack, and quick-fix actions. */
(function(root){
'use strict';

function resolveWordNoticeTarget(md,notice){
 const text=md||'';
 const exact=notice.source_range;
 if(exact&&Number.isInteger(exact.start)&&Number.isInteger(exact.end)&&exact.start>=0&&exact.end<=text.length&&
    exact.start<exact.end&&text.slice(exact.start,exact.end)===exact.text){
  return {line:text.slice(0,exact.start).split('\n').length,range:{start:exact.start,end:exact.end}};
 }
 if(notice.footnote){
  const marker=`[^${notice.footnote}]:`,idx=text.indexOf(marker)>=0?text.indexOf(marker):text.indexOf(`[^${notice.footnote}]`);
  if(idx>=0)return {line:text.slice(0,idx).split('\n').length,range:{start:idx,end:idx+marker.length}};
 }
 if(typeof notice.line==='number'&&notice.line>=1){
  const lines=text.split('\n'),clamped=Math.min(notice.line,lines.length);
  let start=0;for(let i=0;i<clamped-1;i++)start+=lines[i].length+1;
  return {line:clamped,range:{start,end:start+(lines[clamped-1]?.length||0)}};
 }
 const candidates=[notice.query];
 if(notice.code==='WORD_MATH_RETAINED_IN_SOURCE')candidates.push('【公式待确认，见源 Word】');
 else if(notice.code==='WORD_IMAGE_RETAINED_IN_SOURCE')candidates.push('[图片待确认，见源 Word]');
 else if(notice.code==='WORD_INLINE_OBJECT_RETAINED_IN_SOURCE')candidates.push('对象待确认，见源 Word】');
 for(const raw of candidates){
  const q=String(raw||'').trim();if(!q)continue;
  const idx=text.indexOf(q);
  if(idx>=0&&text.indexOf(q,idx+1)<0)return {line:text.slice(0,idx).split('\n').length,range:{start:idx,end:idx+q.length}};
 }
 return {line:null,range:{start:0,end:0}};
}

function create(ctx){
 const {$,state,operations,api}=ctx;
 const documentCheckNotice=Symbol('document check');
 let checkTimer=null,activeCheck=null;

 async function preflightCurrent(source=state.md,profile=state.renderProfile,options=state.renderOptions){
  const current=state.md,session=state.session;
  const contract=await api('/api/validate','POST',{markdown:source,render_profile:profile});
  if(current!==state.md||session!==state.session)throw Error('STALE_SNAPSHOT：检查期间文稿已变化');
  return root.ReportPreflight.complete(contract,ctx.documentModel(source),profile,options);
 }

 function clearCheckTimer(){clearTimeout(checkTimer);checkTimer=null;}

 function closeDocumentCheck(){
  clearCheckTimer();activeCheck=null;
  const list=$('problem-list');
  if(list.querySelector('.selected'))ctx.resetSourceStatus();
  $('problems-panel').hidden=true;$('btn-ack-word-notices').hidden=true;list.replaceChildren();$('problems-summary').textContent='';
  list.removeAttribute('aria-busy');
  if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
 }

 function markCheckPending(){
  const list=$('problem-list');
  if(list.hasAttribute('aria-busy'))return;
  list.setAttribute('aria-busy','true');
  $('problems-summary').textContent='正在更新检查…';
  if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
  if(list.querySelector('.selected'))ctx.resetSourceStatus();
  list.querySelectorAll('button').forEach(button=>{button.disabled=true;button.classList.remove('selected');});
 }

 function scheduleDocumentCheck(){
  if($('problems-panel').hidden)return;
  markCheckPending();clearCheckTimer();
  checkTimer=setTimeout(()=>{checkTimer=null;if(!activeCheck)refreshDocumentCheck();},350);
 }

 function quickFixAction(problem,isCurrent){
  if(state.view==='reading'||state.saving||operations.editing)return null;
  if(problem.code==='UNESCAPED_CURRENCY'&&Number.isInteger(problem.start)&&Number.isInteger(problem.end)){
   return {label:'转义 \\$',title:'将此处金额符号 $ 转义为 \\$（可 Ctrl+Z 撤销）',run:async()=>{
    if(!isCurrent()||state.saving||state.view==='reading'||operations.editing)return;
    ctx.commitSource();ctx.commitFocusedVisual();
    if(!isCurrent()||state.md[problem.start]!=='$')return ctx.toast('源稿位置已变化，请等待检查刷新');
    const paired=problem.end>problem.start+1&&state.md[problem.end-1]==='$';
    const changes=paired?[{from:problem.start,to:problem.start+1,insert:'\\$'},{from:problem.end-1,to:problem.end,insert:'\\$'}]:
     [{from:problem.start,to:problem.start+1,insert:'\\$'}];
    ctx.applySourceChanges(changes,{anchor:problem.start+2},'quickfix-currency');
    await ctx.render();ctx.toast('已转义金额符号 \\$（可 Ctrl+Z 撤销）');
   }};
  }
  if(problem.code==='HEADING_LEVEL_GAP'&&Number.isInteger(problem.start)){
   const blocks=ctx.currentSourceMap()?.blocks||[];
   const target=blocks.find(b=>b.type==='heading'&&b.start===problem.start)||blocks.find(b=>b.type==='heading'&&problem.start>=b.start&&problem.start<b.end);
   if(!target)return null;
   let prevLevel=1;
   for(const b of blocks){
    if(b.start>=target.start)break;
    if(b.type==='heading')prevLevel=b.token.depth||1;
   }
   const nextLevel=Math.max(2,Math.min(6,prevLevel+1));
   if(nextLevel===(target.token.depth||1))return null;
   return {label:`改为 H${nextLevel}`,title:`将此标题调整为 H${nextLevel} 以消除跳级（可 Ctrl+Z 撤销）`,run:async()=>{
    if(!isCurrent()||state.saving||state.view==='reading'||operations.editing)return;
    ctx.commitSource();ctx.commitFocusedVisual();
    if(!isCurrent()||state.md.slice(target.start,target.end)!==target.raw)return ctx.toast('标题位置已变化，请等待检查刷新');
    const prefix=target.raw.match(/^( {0,3})(#{1,6})([ \t]+)/);
    if(!prefix)return ctx.toast('仅支持 ATX # 标题的一键调级');
    const hashes='#'.repeat(nextLevel);
    ctx.applySourceChanges([{from:target.start+prefix[1].length,to:target.start+prefix[1].length+prefix[2].length,insert:hashes}],
     {anchor:target.start+prefix[1].length+hashes.length+prefix[3].length},'quickfix-heading-level');
    await ctx.render();ctx.toast(`已调整为 H${nextLevel} 标题（可 Ctrl+Z 撤销）`);
   }};
  }
  return null;
 }

 async function acknowledgeWordNotices(){
  if(state.saving||operations.editing)return;
  const hasNotices=(state.wordExportNotices?.length||0)+(state.wordImportNotices?.length||0)>0;
  if(!hasNotices)return;
  const btn=$('btn-ack-word-notices');btn.disabled=true;
  try{
   if(state.documentId!=='new'&&!state.markdownFile&&state.projectPath){
    await api('/api/word/ack-notices','POST',{document_id:state.documentId,template:state.template},{'X-HRS-Project-Action':'user-action'});
   }
   state.wordImportNotices=[];state.wordExportNotices=[];
   await refreshDocumentCheck(false);
   ctx.toast('已标记 Word 告警为已核对');
  }catch(error){ctx.toast('标记 Word 告警失败：'+error.message);}
  finally{btn.disabled=false;}
 }

 function paintDocumentCheck(reply,isCurrent,sourceSha256){
  const list=$('problem-list'),items=document.createDocumentFragment();
  for(const problem of reply.diagnostics){
   const item=document.createElement('li'),button=document.createElement('button');button.type='button';button.className='problem-item';button.dataset.code=problem.code;button.dataset.severity=problem.severity;
   for(const [className,text] of [['problem-severity',problem.severity==='error'?'错误':'提醒'],['problem-line',`第 ${problem.line} 行`],['problem-message',problem.message]]){const span=document.createElement('span');span.className=className;span.textContent=text;button.append(span);}
   button.onclick=async()=>{if(!isCurrent())return;try{
    const range=ctx.currentSourceMap().problemRange(problem,reply.offset_unit);
    await ctx.locateRange(range);
    if(!button.isConnected||button.disabled||!isCurrent())return;
    list.querySelectorAll('.problem-item').forEach(el=>el.classList.toggle('selected',el===button));
    const footer=$('bottom-left');footer.title=footer.textContent=`第 ${problem.line} 行 · ${problem.code} · ${problem.message}`;
    if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
   }catch(error){if(button.isConnected&&isCurrent())ctx.toast(error.message);}};
   const fix=quickFixAction(problem,isCurrent);
   if(fix){
    item.className='problem-row';
    const fixBtn=document.createElement('button');fixBtn.type='button';fixBtn.className='source-fold-tool problem-quickfix';
    fixBtn.dataset.quickfix=problem.code;fixBtn.textContent=fix.label;fixBtn.title=fix.title;
    fixBtn.onclick=e=>{e.stopPropagation();fix.run().catch(err=>ctx.toast(err.message));};
    item.append(button,fixBtn);
   }else item.append(button);
   items.append(item);
  }
  const wordNotices=[...(state.wordExportNotices||[]),...(state.wordImportNotices||[])];
  $('btn-ack-word-notices').hidden=!(wordNotices.length&&state.documentId!=='new'&&!state.markdownFile&&state.projectPath);
  for(const notice of wordNotices){
   const fromEarlierSource=Boolean(notice.source_sha256&&notice.source_sha256!==sourceSha256);
   const queryResolved=fromEarlierSource&&notice.source==='word-import'?resolveWordNoticeTarget(state.md,{...notice,line:null,source_range:null}):null;
   const resolved=fromEarlierSource?(queryResolved?.line?queryResolved:null):resolveWordNoticeTarget(state.md,notice);
   const badgeText=notice.source==='word-export'?(fromEarlierSource?'上次 Word 导出':'Word导出'):(fromEarlierSource?'上次 Word 导入':'Word导入');
   const locText=fromEarlierSource?(notice.source==='word-export'?'导出快照':(resolved?.line?`导入快照 · 第 ${resolved.line} 行`:'导入快照')):resolved.line?`第 ${resolved.line} 行`:(notice.block||'全篇');
   const item=document.createElement('li'),button=document.createElement('button');button.type='button';button.className='problem-item';button.dataset.code=notice.code||'WORD_NOTICE';button.dataset.severity='warning';
   for(const [className,text] of [['problem-severity',badgeText],['problem-line',locText],['problem-message',notice.message]]){const span=document.createElement('span');span.className=className;span.textContent=text;button.append(span);}
   button.onclick=async()=>{if(!isCurrent())return;try{
    if(resolved&&resolved.line)await ctx.locateRange(resolved.range);
    if(!button.isConnected||button.disabled||!isCurrent())return;
    list.querySelectorAll('.problem-item').forEach(el=>el.classList.toggle('selected',el===button));
    const footer=$('bottom-left');footer.title=footer.textContent=`${locText} · ${notice.code||'WORD'} · ${notice.message}`;
    if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
   }catch(error){if(button.isConnected&&isCurrent())ctx.toast(error.message);}};
   item.append(button);items.append(item);
  }
  if(!reply.diagnostics.length&&!wordNotices.length){const empty=document.createElement('li');empty.className='problem-empty';empty.textContent='结构检查通过，没有发现问题。';items.append(empty);}
  const top=list.scrollTop;list.replaceChildren(items);list.scrollTop=top;
 }

 async function refreshDocumentCheck(manual=false){
  const {md:source,session,renderProfile:profile,renderOptions:options}=state,run={};
  activeCheck=run;
  const isCurrent=()=>session===state.session&&source===state.md&&profile===state.renderProfile;
  try{
   const needSourceSha=state.wordExportNotices.some(notice=>notice.source_sha256)||state.wordImportNotices.some(notice=>notice.source_sha256);
   const [reply,sourceSha256]=await Promise.all([
    preflightCurrent(source,profile,options),
    needSourceSha?root.ReportExportArchive.hash(new TextEncoder().encode(source)):null
   ]);
   if(activeCheck!==run||!isCurrent())return;
   clearCheckTimer();
   const errors=reply.diagnostics.filter(item=>item.severity==='error'),warnings=reply.diagnostics.length-errors.length;
   const wordCount=(state.wordExportNotices?.length||0)+(state.wordImportNotices?.length||0);
   paintDocumentCheck(reply,isCurrent,sourceSha256);
   $('problems-summary').textContent=`${errors.length} 个错误 · ${warnings} 个提醒`+(wordCount?` · ${wordCount} 项 Word 告警`:'');
   if(manual){
    const text=reply.valid?`结构检查通过：${reply.object_count} 个对象，${warnings} 条提醒`:
     '结构检查失败：'+errors.slice(0,2).map(item=>`第${item.line}行 ${item.message}`).join('；');
    ctx.toast(text,null,documentCheckNotice);
   }
   return reply;
  }catch(error){
   if(activeCheck!==run||!isCurrent())return;
   clearCheckTimer();
   $('problems-summary').textContent='检查未完成 · '+error.message;
   if(manual)ctx.toast('结构检查服务不可用：'+error.message,null,documentCheckNotice);
  }finally{
   if(activeCheck===run){
    activeCheck=null;
    if(checkTimer===null){
     if(isCurrent())$('problem-list').removeAttribute('aria-busy');
     else refreshDocumentCheck();
    }
   }
  }
 }

 function validateCurrent(){
  ctx.commitSource();ctx.commitFocusedVisual();clearCheckTimer();
  $('problems-panel').hidden=false;markCheckPending();
  return refreshDocumentCheck(true);
 }

 return {
  preflightCurrent,clearCheckTimer,closeDocumentCheck,markCheckPending,
  scheduleDocumentCheck,acknowledgeWordNotices,refreshDocumentCheck,validateCurrent
 };
}

const api={resolveWordNoticeTarget,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportCheckUI=api;
})(typeof window!=='undefined'?window:globalThis);
