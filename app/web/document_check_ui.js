/* Live document check panel, Word import/export notice jump & ack, and quick-fix actions. */
(function(root){
'use strict';

// The same wording is used in the import preview and in saved project notices.
function diagnosticMessage(item){
 if(Array.isArray(item.evidence)){
  const reason=item.evidence.includes('short_standalone_text_without_sufficient_heading_evidence')
   ?'短句缺少标题依据，已按正文保留':'请核对原文结构';
  return [reason,item.text].filter(Boolean).join(' · ');
 }
 if(item.code==='MISSING_CAPTION'){
  const kind=/\btbl-/.test(item.message)?'表格':/\bfig-/.test(item.message)?'图片':'图表';
  return kind+'缺少题注，请核对名称';
 }
 return item.display_text||item.message||'请核对导入内容';
}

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
  const list=$('problem-list'),batch=$('problems-batch-actions');
  if(list.querySelector('.selected'))ctx.resetSourceStatus();
  $('problems-panel').hidden=true;$('btn-ack-word-notices').hidden=true;list.replaceChildren();$('problems-summary').textContent='';
  if(batch){batch.replaceChildren();batch.hidden=true;}
  list.removeAttribute('aria-busy');
  if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
 }

 function markCheckPending(){
  const list=$('problem-list'),batch=$('problems-batch-actions');
  if(list.hasAttribute('aria-busy'))return;
  list.setAttribute('aria-busy','true');
  $('problems-summary').textContent='正在更新检查…';
  if(ctx.getToastOwner()===documentCheckNotice)ctx.clearToast();
  if(list.querySelector('.selected'))ctx.resetSourceStatus();
  list.querySelectorAll('button').forEach(button=>{button.disabled=true;button.classList.remove('selected');});
  batch?.querySelectorAll('button').forEach(button=>{button.disabled=true;});
 }

 function scheduleDocumentCheck(){
  if($('problems-panel').hidden)return;
  markCheckPending();clearCheckTimer();
  checkTimer=setTimeout(()=>{checkTimer=null;if(!activeCheck)refreshDocumentCheck();},350);
 }

 function currencyChanges(problem,md){
  if(!Number.isInteger(problem.start)||!Number.isInteger(problem.end)||md[problem.start]!=='$')return null;
  const paired=problem.end>problem.start+1&&md[problem.end-1]==='$';
  return paired?[{from:problem.start,to:problem.start+1,insert:'\\$'},{from:problem.end-1,to:problem.end,insert:'\\$'}]:
   [{from:problem.start,to:problem.start+1,insert:'\\$'}];
 }

 function headingTarget(problem){
  if(!Number.isInteger(problem.start))return null;
  const blocks=ctx.currentSourceMap()?.blocks||[];
  return blocks.find(b=>b.type==='heading'&&b.start===problem.start)||blocks.find(b=>b.type==='heading'&&problem.start>=b.start&&problem.start<b.end)||null;
 }

 function headingPrefixChange(problem,md){
  // Only the validator decides which labels are removable. Verify the literal
  // source again so an older response or different Markdown wrapper fails closed.
  const {start,end,heading_prefix:prefix}=problem;
  if(typeof prefix!=='string'||!prefix||!Number.isInteger(start)||!Number.isInteger(end)||start<0||end>md.length)return null;
  const atx=md.slice(start,end).match(/^\uFEFF? {0,3}#{2,6}[ \t]+(?:\*\*)?/);
  if(!atx)return null;
  const from=start+atx[0].length,to=from+prefix.length;
  return to<end&&md.slice(from,to)===prefix?{from,to,insert:''}:null;
 }

 function quickFixAction(problem,isCurrent){
  if(state.view==='reading'||state.saving||operations.editing)return null;
  if(problem.code==='UNESCAPED_CURRENCY'&&currencyChanges(problem,state.md)){
   return {label:'转义 \\$',title:'将此处金额符号 $ 转义为 \\$（可 Ctrl+Z 撤销）',run:async()=>{
    if(!isCurrent()||state.saving||state.view==='reading'||operations.editing)return;
    ctx.commitSource();ctx.commitFocusedVisual();
    const changes=isCurrent()?currencyChanges(problem,state.md):null;
    if(!changes)return ctx.toast('源稿位置已变化，请等待检查刷新');
    ctx.applySourceChanges(changes,{anchor:problem.start+2},'quickfix-currency');
    await ctx.render();ctx.toast('已转义金额符号 \\$（可 Ctrl+Z 撤销）');
   }};
  }
  if(problem.code==='HEADING_SOURCE_PREFIX'){
   if(!headingPrefixChange(problem,state.md))return null;
   return {label:'去除章号',title:'去除标题开头的手工数字编号（输出会自动编号，可 Ctrl+Z 撤销）',run:async()=>{
    if(!isCurrent()||state.saving||state.view==='reading'||operations.editing)return;
    ctx.commitSource();ctx.commitFocusedVisual();
    const next=isCurrent()?headingPrefixChange(problem,state.md):null;
    if(!next)return ctx.toast('标题位置已变化，请等待检查刷新');
    ctx.applySourceChanges([next],{anchor:next.from},'quickfix-heading-prefix');
    await ctx.render();ctx.toast('已去除手工章号（可 Ctrl+Z 撤销）');
   }};
  }
  if(problem.code==='HEADING_LEVEL_GAP'){
   const target=headingTarget(problem);
   if(!target)return null;
   const blocks=ctx.currentSourceMap()?.blocks||[];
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

 function batchFixButtons(reply,isCurrent){
  const batch=$('problems-batch-actions');
  if(!batch)return;
  batch.replaceChildren();
  if(state.view==='reading'||state.saving||operations.editing){batch.hidden=true;return;}
  const specs=[
   {
    code:'HEADING_SOURCE_PREFIX',label:'全部去除章号',kind:'quickfix-heading-prefix-all',
    collect:md=>{
     const byFrom=new Map();
     for(const problem of reply.diagnostics){
      if(problem.code!=='HEADING_SOURCE_PREFIX')continue;
      const change=headingPrefixChange(problem,md);
      if(change)byFrom.set(change.from,change);
     }
     return {count:byFrom.size,changes:[...byFrom.values()]};
    },
    done:n=>`已批量去除 ${n} 处手工章号（可一次 Ctrl+Z 撤销）`
   },
   {
    code:'UNESCAPED_CURRENCY',label:'全部转义 \\$',kind:'quickfix-currency-all',
    collect:md=>{
     const byFrom=new Map();let count=0;
     for(const problem of reply.diagnostics){
      if(problem.code!=='UNESCAPED_CURRENCY')continue;
      const list=currencyChanges(problem,md);
      if(!list)continue;
      count++;
      for(const change of list)if(!byFrom.has(change.from))byFrom.set(change.from,change);
     }
     return {count,changes:[...byFrom.values()]};
    },
    done:n=>`已批量转义 ${n} 处金额提醒（可一次 Ctrl+Z 撤销）`
   }
  ];
  const nonOverlapping=list=>{
   const sorted=[...list].sort((a,b)=>a.from-b.from||a.to-b.to),safe=[];
   for(const c of sorted)if(!safe.length||c.from>=safe[safe.length-1].to)safe.push(c);
   return safe;
  };
  for(const spec of specs){
   const preview=spec.collect(state.md);
   if(preview.count<2||nonOverlapping(preview.changes).length<2)continue;
   const btn=document.createElement('button');btn.type='button';btn.className='source-fold-tool problem-quickfix';
   btn.dataset.batchQuickfix=spec.code;
   btn.textContent=`${spec.label} (${preview.count})`;
   btn.title=`一次修复全部 ${preview.count} 处同类提醒，支持单次 Ctrl+Z 整体撤销`;
   btn.onclick=async()=>{
    if(!isCurrent()||state.saving||state.view==='reading'||operations.editing)return;
    ctx.commitSource();ctx.commitFocusedVisual();
    if(!isCurrent())return ctx.toast('源稿已变化，请等待检查刷新');
    const plan=spec.collect(state.md),safe=nonOverlapping(plan.changes);
    if(!safe.length)return ctx.toast('没有可修复的同类项');
    ctx.applySourceChanges(safe,{anchor:safe[0].from+safe[0].insert.length},spec.kind);
    await ctx.render();ctx.toast(spec.done(plan.count));
   };
   batch.append(btn);
  }
  batch.hidden=!batch.childElementCount;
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
  batchFixButtons(reply,isCurrent);
  for(const problem of reply.diagnostics){
   const item=document.createElement('li'),button=document.createElement('button');button.type='button';button.className='problem-item';button.dataset.code=problem.code;button.dataset.severity=problem.severity;
   button.title=problem.code+' · '+problem.message;
   for(const [className,text] of [['problem-severity',problem.severity==='error'?'错误':'提醒'],['problem-line',`第 ${problem.line} 行`],['problem-message',diagnosticMessage(problem)]]){const span=document.createElement('span');span.className=className;span.textContent=text;button.append(span);}
   button.onclick=async()=>{if(!isCurrent())return;try{
    const range=ctx.currentSourceMap().problemRange(problem,reply.offset_unit);
    await ctx.locateRange(range);
    if(!button.isConnected||button.disabled||!isCurrent())return;
    list.querySelectorAll('.problem-item').forEach(el=>el.classList.toggle('selected',el===button));
    const footer=$('bottom-left');footer.textContent=`第 ${problem.line} 行 · ${diagnosticMessage(problem)}`;footer.title=button.title;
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
   const locText=fromEarlierSource?(notice.source==='word-export'?'导出快照':(resolved?.line?`导入快照 · 第 ${resolved.line} 行`:'导入快照')):resolved.line?`第 ${resolved.line} 行`:'全篇';
   const item=document.createElement('li'),button=document.createElement('button');button.type='button';button.className='problem-item';button.dataset.code=notice.code||'WORD_NOTICE';button.dataset.severity='warning';
   button.title=notice.message;
   for(const [className,text] of [['problem-severity',badgeText],['problem-line',locText],['problem-message',diagnosticMessage(notice)]]){const span=document.createElement('span');span.className=className;span.textContent=text;button.append(span);}
   button.onclick=async()=>{if(!isCurrent())return;try{
    if(resolved&&resolved.line)await ctx.locateRange(resolved.range);
    if(!button.isConnected||button.disabled||!isCurrent())return;
    list.querySelectorAll('.problem-item').forEach(el=>el.classList.toggle('selected',el===button));
    const footer=$('bottom-left');footer.textContent=`${locText} · ${diagnosticMessage(notice)}`;footer.title=button.title;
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
    const text=reply.valid?`结构检查通过，${warnings} 条提醒（${reply.object_count} 个具名对象）`:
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

const api={resolveWordNoticeTarget,diagnosticMessage,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportCheckUI=api;
})(typeof window!=='undefined'?window:globalThis);
