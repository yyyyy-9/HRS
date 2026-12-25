/* Document load/save/recovery, project folders, direct Markdown mode, imports, and report workspace lifecycle. */
(function(root){
'use strict';

// One in-flight write per session. Explicit flushes and autosave share the
// same promise; a busy writer retains only the newest requested snapshot.
function draftScheduler({state,write,payload,accept,refresh,notify,composing}){
 const idleMs=1150,maxWaitMs=6000;
 let timer=null,firstChange=null,writer=null;
 const current=w=>w.session===state.session&&w.id===state.draftId;
 const needed=()=>state.dirty||state.draftSeq>0&&state.draftSnapshot?.markdown!==state.md;
 function cancel(){clearTimeout(timer);timer=null;firstChange=null;}
 function schedule(){
  if(!needed()||state.saving){cancel();return;}
  const now=performance.now();firstChange??=now;
  clearTimeout(timer);
  timer=setTimeout(tick,Math.min(idleMs,Math.max(0,firstChange+maxWaitMs-now)));
 }
 function tick(){
  if(composing()){timer=setTimeout(tick,200);return;}
  queue();
 }
 async function drain(w){
  try{
   while(w.pending&&current(w)){
    const args=w.pending;w.pending=null;
    try{
     const reply=await write(args);
     if(!current(w))return;
     if(!reply.accepted||reply.seq!==args.seq)throw Error('备份版本未确认');
     state.draftSnapshot={...args,block_timestamps:reply.block_timestamps,markdown_sha256:reply.markdown_sha256};
     state.draftError=false;accept(reply.block_timestamps,args.markdown);
    }catch(error){
     if(!current(w))return;
     state.draftError=true;notify('恢复草稿保存失败：'+error.message);
    }
   }
  }finally{
   if(writer===w)writer=null;
   if(current(w))refresh();
  }
 }
 function queue(){
  cancel();
  if(!needed()||state.saving)return state.draftQueue;
  const args=payload();
  if(writer&&current(writer)){writer.pending=args;return state.draftQueue;}
  const w={session:state.session,id:state.draftId,pending:args};
  writer=w;state.draftQueue=drain(w);refresh();
  return state.draftQueue;
 }
 async function flush(){
  await queue();
  if(state.draftError)throw Error('草稿备份失败；可以重试手动保存，但请勿在修复前直接关闭页面');
 }
 return {queue,schedule,cancel,flush,needed,writing:()=>!!writer&&current(writer)};
}

function create(ctx){
 const {$,state,history,editor,preview,operations,api,sourceProjection,sourceTimestamps,objectClipboard,urlColorTheme,freshID}=ctx;
 const reportOriginViews=new Map();
 let workspaceBusy=false,importingLocalFile=false;

 async function refreshRecent(){
  const host=$('recent-list');
  try{
   const data=await api('/api/recent');host.replaceChildren();
   for(const issue of data.recovery||[]){
    const message=document.createElement('p');
    message.textContent=(issue.kind==='projects'?'工程':'Markdown')+' · '+issue.message;
    host.append(message);
    if(!issue.available)continue;
    const restore=document.createElement('button');restore.className='recent-doc';restore.textContent='恢复上次有效位置记录';
    restore.onclick=async()=>{
     restore.disabled=true;
     try{
      await api('/api/locations/restore','POST',{kind:issue.kind},{'X-HRS-Project-Action':'user-action'});
      await refreshRecent();ctx.toast('已恢复位置记录，原文稿保持不变');
     }catch(error){restore.disabled=false;ctx.toast(error.message);}
    };
    host.append(restore);
   }
   if(!data.documents.length&&!host.children.length){host.textContent='暂无已保存的文档';host.className='recent-list muted';return;}
   host.className='recent-list';
   for(const item of data.documents.slice(0,9)){
    const b=document.createElement('button');b.type='button';b.className='recent-doc';
    if(item.id===state.documentId)b.classList.add('active');
    const title=document.createElement('strong');title.textContent=(item.report_workspace?'临时稿 · ':'')+item.title;
    const small=document.createElement('small'),dt=new Date(item.updated);
    small.textContent=isNaN(dt.valueOf())?'已保存':dt.toLocaleDateString('zh-CN')+' '+dt.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
    b.append(title,small);b.addEventListener('click',()=>openRecent(item.id));host.append(b);
   }
  }catch{host.textContent='最近打开加载失败';}
 }

 async function load(documentId='new',template='engineering',{recover=true,draftId=null,expectedRevision=null}={}){
  const release=operations.acquire({nodes:document.querySelectorAll('#app button,#app input,#app select'),editing:true});
  ctx.clearPreviewEdit();ctx.getScrollFollow()?.suspend();
  ctx.clearTimers();ctx.clearHistoryFeedback();
  ctx.status('','正在载入文档…');
  ctx.clearToast();ctx.closeDocumentCheck();const session=++state.session;
  ctx.resetSourceStatus();
  $('bottom-right').textContent='离线渲染 · 无 CDN';
  let activated=false;
  try{
   const data=await api('/api/doc?document_id='+encodeURIComponent(documentId)+'&template='+encodeURIComponent(template));
   if(session!==state.session)return;
   if(expectedRevision&&data.revision!==expectedRevision)throw Error('磁盘稿再次变化，请重新对照');
   const colorTheme=await root.ReportTheme.apply(document,urlColorTheme||data.color_theme);
   if(session!==state.session)return;
   ctx.clearDocumentRenderCaches();sourceProjection.set(null);
   ctx.clearDeferredTimestamps();ctx.resetHeadingAcceptance();
   state.md=data.markdown;state.savedMd=data.markdown;state.revision=data.revision;state.documentId=data.document_id;
   state.renderProfile=root.ReportProfile.normalize(data.render_profile);state.renderOptions=root.ReportProfile.normalizeOptions(data.render_options);
   $('render-profile').value=state.renderProfile;ctx.syncRenderControls();
   state.hasNumberPreference=data.document_id!=='new';state.reportWorkspace=data.report_workspace||null;syncReportWorkspace();
   state.colorTheme=colorTheme;$('color-theme').value=colorTheme;
   state.template=data.template;state.theme=data.theme;state.projectPath=data.project_path||null;state.externalProject=!!data.external_project;
   state.markdownFile=data.markdown_file||null;state.dirty=false;state.saving=false;state.draftError=false;
   const wordNotices=Array.isArray(data.word_notices)?data.word_notices:[];
   state.wordImportNotices=wordNotices.filter(notice=>notice.source==='word-import');
   state.wordExportNotices=wordNotices.filter(notice=>notice.source==='word-export');
   $('btn-markdown-project').hidden=!state.markdownFile;operations.setDisabled($('btn-project-migrate'),!!state.markdownFile);
   ctx.resetSourceStatus();
   state.selectedBlock=null;state.visualFocused=null;state.visualPending=false;
   state.draftId=freshID();state.draftSeq=0;state.draftQueue=Promise.resolve();state.draftSnapshot=null;state.exitReady=false;
   ctx.clearPreviewHighlight();
   editor.value=state.md;editor.resetObjects();editor.setSelectionRange(state.md.length);editor.scrollTop=0;$('project-label').textContent=data.project;
   sourceTimestamps.set(data.block_timestamps);sourceTimestamps.show(state.renderOptions.show_timestamps);
   document.body.dataset.reportTheme=data.theme;
   activated=true;ctx.resetRenderTracking();
   preview.replaceChildren();$('toc').replaceChildren();ctx.getDocumentSearch()?.invalidate();
   ctx.resetHistory();ctx.updateDirty();await ctx.render();await refreshRecent();
   if(recover&&documentId!=='new')await recoverDocumentDraft(documentId,{draftId,session});
   if(state.wordImportNotices.length||state.wordExportNotices.length){$('problems-panel').hidden=false;ctx.markCheckPending();ctx.refreshDocumentCheck(false);}
  }catch(e){
   ctx.status('error',activated?'文稿已载入 · 预览未完成':'文档未切换 · 载入失败');
   if(state.dirty)ctx.scheduleDraft();
   ctx.toast(e.message);throw e;
  }finally{release();}
 }

 async function discardDraft(){
  ctx.cancelDraftTimer();await state.draftQueue;
  await api('/api/draft-discard','POST',{draft_id:state.draftId});
  state.dirty=false;state.md=state.savedMd;state.draftError=false;state.draftSnapshot=null;
 }

 async function askLeave(){
  ctx.commitFocusedVisual();if(!state.dirty)return true;
  const decision=await ctx.modal({title:'有未保存的修改',kicker:'未保存 · 正式文件尚未更新',
   note:'“不保存”仅丢弃此文档未提交的编辑与暂存图片，不修改磁盘上的正式报告。',
   okText:'保存并继续',extraText:'不保存',cancelText:'取消',
   body:outer=>{const p=document.createElement('p');p.textContent='当前内容已实时预览，并可能已有后台恢复草稿，但尚未正式保存。你想怎么处理？';outer.append(p);},
   onOk:()=>'save'});
  if(decision==='save'){try{await save(true);return true;}catch(e){ctx.toast('无法切换：'+e.message);return false;}}
  if(decision==='discard'){try{await discardDraft();return true;}catch(e){ctx.toast('丢弃失败：'+e.message);return false;}}
  return false;
 }

 async function openRecent(id){
  if(id===state.documentId)return;
  try{if(!await askLeave())return;await load(id);}catch(e){ctx.toast('切换中止：'+e.message);}
 }

 async function newDocument(){
  let template='engineering';
  const chosen=await ctx.modal({title:'新建报告',kicker:'新建 · 从模板创建',note:'新文档不会覆盖旧报告；只在手动保存后进入“最近打开”。',body:outer=>{
   const holder=document.createElement('div');holder.className='template-grid';outer.append(holder);
   const items=[['engineering','工程技术报告','标准技术章节与蓝色排版'],['academic','论文与研究笔记','论文结构与纸质排版'],['brief','项目说明 / 会议纪要','简洁紧凑的工作记录'],['blank','空白文档','仅有标题，自由编写']];
   items.forEach(([id,name,detail],i)=>{
    const label=document.createElement('label');label.className='template-option';
    const radio=document.createElement('input');radio.type='radio';radio.name='new-template';radio.value=id;radio.checked=i===0;
    radio.addEventListener('change',()=>{template=id;});
    const info=document.createElement('span'),title=document.createElement('strong'),sub=document.createElement('small');
    title.textContent=name;sub.textContent=detail;info.append(title,sub);label.append(radio,info);holder.append(label);
   });
  },onOk:()=>template});
  if(!chosen)return;
  try{if(!await askLeave())return;await load('new',chosen);ctx.toast('新文档已准备好；编辑后按 Ctrl+S 才正式保存');}
  catch(e){ctx.toast('新建失败：'+e.message);}
 }

 function projectFolderSuggestion(){
  const head=state.md.match(/^#\s+(.+?)(?:\r?\n|$)/m);
  const value=(head?.[1]||'未命名工程').replace(/[<>:"/\\|?*\u0000-\u001f]/g,'_').trim().replace(/[. ]+$/,'').slice(0,60);
  return value||'未命名工程';
 }

 async function askProjectFolder(action='create',documentId=state.documentId,{suggestion=null}={}){
  let field;
  const chosen=await ctx.modal({title:action==='create'?'首次正式保存 · 建立文档工程':'迁移项目到独立目录',
   kicker:'工程目录 · 使用 Windows 文件夹选择器',
   note:'只复制或新建用户指定的项目目录；旧项目与 data/ 恢复文件不会自动删除。',
   okText:'选择项目的父目录',body:outer=>{
    const detail=document.createElement('p');detail.className='modal-help';
    detail.textContent='选择保存工程的父目录，软件会在其中新建下面命名的项目文件夹（包含 report.md、assets/、output/）。';outer.append(detail);
    const label=document.createElement('label');label.className='modal-help';label.textContent='项目文件夹名称（不要输入完整路径）';outer.append(label);
    field=document.createElement('input');field.className='table-caption-input';field.maxLength=70;field.value=suggestion||projectFolderSuggestion();field.setAttribute('aria-label','项目文件夹名称');outer.append(field);
   },onOk:async()=>{
    const name=field.value.trim();if(!name)throw Error('请输入工程文件夹名称');
    if(/[\\/:]/.test(name))throw Error('此处只能填写项目文件夹名称（例如：未命名技术报告），不能填写 D:\\GAME\\未命名技术报告；请在 Windows 文件夹选择器中选父目录 D:\\GAME。');
    const result=await api('/api/project/pick','POST',{document_id:documentId,action,project_name:name},{'X-HRS-Project-Action':'user-action'});
    if(!await root.ReportDialogs.confirm('工程将保存到：\n'+result.target_path+'\n\n不会覆盖任何已有目录。',{title:'确认工程位置',okText:'确认位置'}))return false;
    return result;
   }});
  return chosen&&typeof chosen==='object'?chosen:null;
 }

 async function migrateProject(){
  if(state.documentId==='new')return ctx.toast('请先正式保存新项目');
  const before=state.documentId,revision=state.revision;
  const target=await askProjectFolder('migrate');if(!target)return null;
  if(before!==state.documentId||revision!==state.revision)throw Error('文稿已切换，请重新迁移');
  const reply=await api('/api/project/migrate','POST',{document_id:before,revision,selection_token:target.selection_token});
  state.projectPath=reply.project_path;state.externalProject=true;
  ctx.toast('项目已迁移；旧项目保留为备份，输出目录在：'+reply.project_path+'/output');
  await refreshRecent();return reply;
 }

 async function runWorkspaceOperation(action){
  if(workspaceBusy)throw Error('工作页正在切换，请稍候');
  workspaceBusy=true;const release=operations.acquire({nodes:document.querySelectorAll('#app button,#app input,#app select'),editing:true});
  $('workspace-operation').hidden=false;$('workspace-operation-text').textContent='正在切换工作页，请稍候…';
  try{return await action();}
  finally{workspaceBusy=false;$('workspace-operation').hidden=true;$('workspace-operation-cancel').hidden=true;release();ctx.updateHistoryButtons();}
 }

 function syncReportWorkspace(){
  const info=state.reportWorkspace;$('report-workspace-bar').hidden=!info;
  $('report-workspace-origin').textContent=info?'来源：'+info.title+' · 默认只保存临时稿，可显式同步回源稿':'';
  operations.setDisabled($('btn-workspace-sync'),!info?.sync_available);
  $('btn-workspace-sync').title=info?.sync_available?'查看修改差异后同步；来源变化时拒绝覆盖':'此稿没有已保存来源范围；请先保存源稿，再重新准备临时稿';
 }

 async function syncReportOrigin(){
  await ctx.getPresentationWait();ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const info=state.reportWorkspace;if(!info?.sync_available)throw Error('此稿没有可同步的已保存来源范围');
  const markdown=state.md,session=state.session,model=ctx.documentModel(markdown);
  const request={...ctx.exportRequest(markdown),edits:root.ReportNotebook.syncEdits(markdown,model.map,info.sync)};
  const plan=await api('/api/report-workspace','POST',{...request,action:'sync-plan'},{'X-HRS-Project-Action':'user-action'});
  if(!plan.changed)return ctx.toast('本稿与来源范围没有内容差异');
  const accepted=await ctx.modal({title:'同步回源稿',kicker:'显式提交 · 原稿保留备份',wide:true,
   note:'只修改已确认的来源正文范围及共享定义。同步新增附件，保留其他专题；来源、临时稿或附件变化时拒绝提交。',okText:'确认同步源文件',
   body:outer=>{const diff=document.createElement('pre');diff.className='sync-diff';diff.textContent=plan.diff;outer.append(diff);},onOk:()=>true});
  if(!accepted)return;
  if(state.session!==session||state.md!==markdown)throw Error('查看差异期间临时稿已变化，请重新同步');
  await runWorkspaceOperation(async()=>{
   const reply=await api('/api/report-workspace','POST',{...request,action:'sync-apply',plan_id:plan.plan_id,plan_sha256:plan.plan_sha256},{'X-HRS-Project-Action':'user-action'});
   state.reportWorkspace=reply.report_workspace;reportOriginViews.delete(state.documentId);syncReportWorkspace();
   ctx.toast('已同步源文件；原稿已备份，临时稿仍保留');
  });
 }

 async function resumeReportWorkspace(id){
  await load(id);await ctx.render();await ctx.validateCurrent();
 }

 async function prepareReportWorkspace({force=false}={}){
  if(state.markdownFile&&!await ensureAttachmentProject())return;
  await ctx.getPresentationWait();if(state.saving)return ctx.toast('请等待当前保存完成');
  ctx.commitSource();ctx.commitFocusedVisual();
  if(state.reportWorkspace){
   await ctx.persistPresentation({render_profile:'engineering'},async()=>{state.renderProfile='engineering';$('render-profile').value='engineering';ctx.syncRenderControls();await ctx.render();});
   await ctx.validateCurrent();return ctx.toast('已显示工程效果，请检查后点击“导出 Word”');
  }
  const model=ctx.documentModel(state.md),snapshot=state.md,session=state.session,context=ctx.exportRequest(snapshot);
  if(!force&&model.map.blocks.filter(r=>r.type==='heading'&&r.token.depth===1).length<=1){
   await ctx.persistPresentation({render_profile:'engineering'},async()=>{state.renderProfile='engineering';$('render-profile').value='engineering';ctx.syncRenderControls();ctx.scheduleDocumentCheck();await ctx.switchView('split');await ctx.render();await ctx.queueDraft();});
   await ctx.validateCurrent();return ctx.toast('已切换工程模式，请核对预览和检查后再导出 Word；未创建临时稿');
  }
  const sourceSha256=await root.ReportExportArchive.hash(new TextEncoder().encode(snapshot));
  const listMore=(offset=0,all=false)=>api('/api/report-workspace','POST',{...context,action:'list',source_sha256:sourceSha256,offset,include_archived:all,include_trash:all},{'X-HRS-Project-Action':'user-action'});
  const listed=await listMore();
  const choice=await root.ReportWorkspace.choose({modal:ctx.modal,topics:model.notebook.topics,selected:ctx.currentTopic(model)?.key,
   reports:listed.reports,total:listed.total,nextOffset:listed.next_offset,listMore,
   manage:(report,action)=>api('/api/report-workspace','POST',{...context,action,target_document_id:report.document_id,target_revision:report.revision},{'X-HRS-Project-Action':'user-action'})});
  if(!choice)return;
  if(state.md!==snapshot||state.session!==session)throw Error('选择期间文稿已变化，请重新准备');
  await ctx.finishDraftWrites();
  if(choice.startsWith('resume:'))return runWorkspaceOperation(()=>resumeReportWorkspace(choice.slice(7)));
  return runWorkspaceOperation(async()=>{
   const key=choice.startsWith('topic:')?choice.slice(6):null;
   const extracted=key?model.notebook.extract(key,{forEditing:true}):{markdown:snapshot,topic:{title:projectFolderSuggestion()},sync:{start:0,end:snapshot.length,dependencies:[]}};
   const originView={topic:ctx.currentTopic(model)?.key,start:editor.selectionStart,end:editor.selectionEnd,sourceTop:editor.scrollTop,previewTop:preview.closest('.page-scroll').scrollTop,view:state.view};
   const created=await root.ReportWorkspace.createJob({full_markdown:snapshot,source_sha256:sourceSha256,markdown:extracted.markdown,title:extracted.topic.title,color_theme:state.colorTheme,sync:extracted.sync},context,{progress:$('workspace-operation-text'),cancelButton:$('workspace-operation-cancel')});
   if(state.md!==snapshot||state.session!==session){await refreshRecent();throw Error('提取期间原稿已变化；已生成的快照可从最近打开继续，当前编辑保留');}
   reportOriginViews.set(created.document_id,originView);if(reportOriginViews.size>30)reportOriginViews.delete(reportOriginViews.keys().next().value);
   await load(created.document_id);await ctx.switchView('split');
   preview.closest('.page-scroll').scrollTop=0;editor.scrollTop=0;
   await ctx.validateCurrent();ctx.toast('已进入临时工程页：先核对预览和检查，再导出 Word；原台账未改动');
  });
 }

 async function returnToReportOriginCurrent(){
  const info=state.reportWorkspace;if(!info)return;
  ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const view=reportOriginViews.get(state.documentId);
  await load(info.origin_document_id,info.origin_template,{draftId:info.origin_draft_id});
  if(view&&await root.ReportExportArchive.hash(new TextEncoder().encode(state.md))===info.source_sha256){
   const model=ctx.documentModel(state.md);ctx.focusTopic(model.notebook.topics.find(t=>t.key===view.topic)||null,model);
   await ctx.switchView(view.view);await ctx.render();editor.setSelectionRange(view.start,view.end);editor.scrollTop=view.sourceTop;preview.closest('.page-scroll').scrollTop=view.previewTop;
  }
  ctx.toast('已返回原台账；临时稿的修改已保留，可从 Word 准备窗口继续');
 }

 async function returnToReportOrigin(){return runWorkspaceOperation(returnToReportOriginCurrent);}

 async function saveReportIndependent(){
  await ctx.getPresentationWait();ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const session=state.session,snapshot=state.md,selection=await askProjectFolder('create','new');
  if(!selection)return;
  if(session!==state.session||snapshot!==state.md)throw Error('选择期间文稿已变化，请重新保存');
  await runWorkspaceOperation(async()=>{
   normalizeLocalImageObjects();await ctx.finishDraftWrites();const markdown=state.md;
   const reply=await api('/api/report-workspace','POST',{...ctx.exportRequest(markdown),action:'save-independent',selection_token:selection.selection_token,render_options:state.renderOptions,color_theme:state.colorTheme},{'X-HRS-Project-Action':'user-action'});
   await load(reply.document_id);ctx.toast('已保存为独立工程：'+reply.project_path+'；原台账和临时稿保留');
  });
 }

 async function manageCurrentReport(action){
  ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const target=state.documentId,revision=state.revision,info=state.reportWorkspace;
  if(!info)return;
  await runWorkspaceOperation(async()=>{
   await returnToReportOriginCurrent();
   await api('/api/report-workspace','POST',{...ctx.exportRequest(state.md),action,target_document_id:target,target_revision:revision},{'X-HRS-Project-Action':'user-action'});
   await refreshRecent();ctx.toast(action==='trash'?'临时稿已移入回收站；可在 Word 准备窗口恢复':'临时稿已归档；可在 Word 准备窗口查看');
  });
 }

 async function ensureProjectForExport(){
  await ctx.getPresentationWait();
  if(state.reportWorkspace)return true;
  if(state.documentId==='new'){
   if(!await root.ReportDialogs.confirm('首次导出需要先创建独立工程并正式保存报告。现在选择工程目录吗？',{title:'先建立工程',okText:'选择工程目录'}))return false;
   await save(true);
  }
  if(!state.externalProject&&!state.markdownFile){
   if(!await root.ReportDialogs.confirm('当前是升级前保存在 data/ 中的旧报告。\n需要先复制到独立工程目录，然后导出到该工程的 output/。',{title:'迁移旧报告',okText:'继续迁移'}))return false;
   const moved=await migrateProject();if(!moved)return false;
  }
  if(state.dirty){
   const decision=await ctx.modal({title:'当前文稿存在未保存修改',kicker:'导出 · 快照与正式保存分离',
    note:'工作快照不会覆盖正式 Markdown；归档文件会标记为 working-copy。',
    okText:'导出当前工作快照',extraText:'先正式保存',cancelText:'取消',
    body:outer=>{const tip=document.createElement('p');tip.textContent='导出未保存文稿，还是先正式保存再导出？两种选择都不会自动覆盖原图。';outer.append(tip);},
    onOk:()=>'working'});
   if(!decision)return false;
   if(decision==='discard')await save(true);
  }
  return true;
 }

 async function openProjectFolder(){
  try{
   if(!await askLeave())return;
   const reply=await api('/api/project/open','POST',{},{'X-HRS-Project-Action':'user-action'});
   await load(reply.document_id);ctx.toast('已打开项目目录：'+reply.project_path);
  }catch(e){ctx.toast('打开项目失败：'+e.message);}
 }

 function localImageObjectEdits(){
  return root.SourceBlocks.promoteImages(state.md,ctx.documentModel(state.md).map,{create:src=>ctx.figureDefault('image',src),serialize:ctx.figureSnippet});
 }

 function normalizeLocalImageObjects(images=localImageObjectEdits()){
  if(images.skipped.length)ctx.toast(images.skipped.length+' 张图片说明超过图对象长度限制，保留原Markdown写法；可缩短说明后再次保存');
  if(images.edits.length){
   const selection={start:editor.selectionStart,end:editor.selectionEnd};
   sourceProjection.set(null);editor.value=images.markdown;
   const moved=position=>{let shift=0;for(const edit of images.edits){if(position>=edit.end)shift+=edit.text.length-(edit.end-edit.start);else if(position>edit.start)return edit.start+shift+edit.text.length;else break;}return position+shift;};
   editor.setSelectionRange(moved(selection.start),moved(selection.end));ctx.changed(images.markdown,'normalize-images',true);
  }
 }

 function acceptSavedMarkdown(canonical){
  const before=root.SourceBlocks.normalized(state.md),after=root.SourceBlocks.normalized(canonical);
  if(after.text!==before.text&&after.text!==before.text+'\n')throw Error('正式保存返回的正文与当前文稿不一致');
  const remap=position=>{
   let lo=0,hi=before.text.length;
   while(lo<hi){const mid=(lo+hi)>>>1;if(before.sourceOffset(mid)<position)lo=mid+1;else hi=mid;}
   return after.sourceOffset(lo);
  };
  const {EditorSelection,external}=root.SourceEditor.extensionAPI;
  const remapSelection=selection=>selection&&EditorSelection.create(selection.ranges.map(r=>EditorSelection.range(remap(r.anchor),remap(r.head))),selection.mainIndex);
  const selection=remapSelection(editor.view.state.selection),top=editor.scrollTop,left=editor.scrollLeft;
  sourceProjection.set(null);editor.value=canonical;
  editor.view.dispatch({selection,annotations:external.of(true)});
  if(ctx.getTopicFocus())ctx.setPendingTopicPosition(selection.main.from);
  ctx.changed(canonical,'saved-newlines',true,{remapSelection});
  ctx.cancelRenderTimer();ctx.cancelDraftTimer();
  editor.scrollTop=top;editor.scrollLeft=left;
 }

 async function save(force=false){
  await ctx.getPresentationWait();
  ctx.commitSource();ctx.commitFocusedVisual();
  if(state.saving)throw Error('上一笔正式保存尚未完成');
  const snapshot=state.md,session=state.session,images=localImageObjectEdits();
  if(!state.dirty&&!force&&state.documentId!=='new'&&!images.edits.length){ctx.updateDirty();return;}
  if(!state.revision)throw Error('文档尚未加载');
  let selected=null;
  if(state.documentId==='new'){
   selected=await askProjectFolder('create');if(!selected)throw Error('未选择工程目录，正式保存已取消');
   if(session!==state.session||snapshot!==state.md)throw Error('选择期间文稿已变化，请重新保存');
  }else if(!state.externalProject&&!state.reportWorkspace&&!state.markdownFile){
   const moved=await migrateProject();if(!moved)throw Error('尚未迁移到独立工程目录，正式保存已取消');
  }
  if(!state.markdownFile)normalizeLocalImageObjects(snapshot===state.md?images:undefined);
  // Keep autosave active while the destination picker can still be cancelled.
  ctx.cancelDraftTimer();
  const pendingDraft=state.markdownFile&&state.dirty&&state.draftSnapshot?.markdown!==state.md?ctx.queueDraft():state.draftQueue;
  state.saving=true;const release=operations.acquire({nodes:document.querySelectorAll('[data-insert],[data-list-style],#btn-undo,#btn-redo'),editing:true});
  ctx.updateDirty();
  let acknowledged=false,conflict=false,notices=[];
  try{
   await pendingDraft;
   const md=state.md,docId=state.documentId,did=state.draftId;
   const res=await api('/api/save','POST',{
    markdown:md,revision:state.revision,document_id:docId,draft_id:did,template:state.template,
    render_profile:state.renderProfile,render_options:state.renderOptions,color_theme:state.colorTheme,
    ...sourceTimestamps.payload(),...(selected?{selection_token:selected.selection_token}:{})
   });
   const canonical=state.markdownFile&&typeof res.markdown==='string'?res.markdown:md;
   state.documentId=res.document_id;state.revision=res.revision;state.savedMd=canonical;state.draftError=false;
   ctx.acceptTimestamps(res.block_timestamps,canonical);
   acknowledged=true;notices=Array.isArray(res.warnings)?res.warnings.filter(item=>typeof item==='string'):[];
   if(canonical!==state.md)acceptSavedMarkdown(canonical);
   state.draftId=freshID();state.draftSeq=0;state.draftQueue=Promise.resolve();state.draftSnapshot=null;history.group=null;
   if(selected){state.projectPath=selected.target_path;state.externalProject=true;}
   $('project-label').textContent=state.markdownFile?'Markdown · '+state.markdownFile.split(/[\\/]/).pop():res.title;ctx.updateDirty();await refreshRecent();
   if(ctx.getPositionMap()?.source===state.md){
    const anchor=ctx.previewViewportAnchor();
    for(const node of preview.querySelectorAll('img[src],a[href]')){
     const attr=node.tagName==='IMG'?'src':'href',url=new URL(node.getAttribute(attr),location.href);
     if(url.origin===location.origin&&url.pathname.startsWith('/assets/')){
      if(node.tagName==='IMG'&&url.searchParams.get('document_id')===state.documentId&&node.complete&&node.naturalWidth>0)continue;
      url.searchParams.set('document_id',state.documentId);url.searchParams.set('draft_id',state.draftId);node.setAttribute(attr,url.href);
     }
    }
    const topic=ctx.currentTopic(ctx.documentModel(state.md)),optionsKey=ctx.contentOptionsKey();
    ctx.setRenderState({
     key:ctx.documentViewKey(topic,optionsKey),
     context:JSON.stringify([state.view,state.renderProfile,optionsKey,state.documentId,state.draftId,state.session,ctx.mathCacheGeneration(),topic?.key])
    });
    ctx.restorePreviewViewport(anchor);ctx.getPreviewImages()?.committed();
   }else await ctx.render();
  }catch(e){
   if(acknowledged)notices.push('保存后的界面刷新未完成：'+e.message);
   else{
    conflict=e.status===409;
    if(conflict)root.dispatchEvent(new Event('hrs-check-disk'));
    throw e;
   }
  }finally{
   state.saving=false;release();
   if(!acknowledged&&session===state.session){
    const failedSource=state.md;
    if(state.dirty&&state.draftSnapshot?.markdown!==failedSource)await ctx.queueDraft();
    if(session===state.session&&failedSource===state.md&&!state.saving){
     const backup=state.draftSnapshot?.markdown===state.md?' · 草稿已备份':state.dirty?' · 草稿尚未确认':'';
     ctx.status('error',(conflict?'正式稿冲突':'正式保存失败')+backup);
    }
   }else if(!state.draftError&&state.md===state.savedMd)ctx.updateDirty();
   if(acknowledged&&notices.length){ctx.status('draft','正文已保存 · 有附带事项待处理');ctx.toast(notices.join('；'));}
  }
 }

 async function restoreDraft(draft,markdownSha256){
  await load(draft.document_id,draft.template,{recover:false});
  const officialRevision=state.revision;
  state.renderProfile=root.ReportProfile.normalize(draft.render_profile);state.renderOptions=root.ReportProfile.normalizeOptions(draft.render_options);
  $('render-profile').value=state.renderProfile;ctx.syncRenderControls();
  state.hasNumberPreference=true;
  await ctx.setColorTheme(root.ReportTheme.normalize(draft.color_theme));
  state.draftId=draft.draft_id;state.draftSeq=draft.seq;state.revision=draft.base_revision;
  state.draftSnapshot={...draft,markdown_sha256:markdownSha256};
  ctx.changed(draft.markdown,'restore');
  ctx.acceptTimestamps(draft.block_timestamps,draft.markdown);
  if(draft.markdown===state.savedMd){state.dirty=false;ctx.updateDirty();}
  if(officialRevision!==draft.base_revision)ctx.toast('注意：正式文件在草稿产生后已变化；保存时会检查冲突，不会覆盖。');
  else ctx.toast('已恢复草稿；尚未正式保存。');
  await ctx.render();
 }

 async function promptRecovery(){
  try{
   const data=await api('/api/drafts');if(!data.drafts.length)return;
   let chosen=data.drafts[0].draft_id;
   const found=await ctx.modal({title:'发现未正式保存的恢复草稿',kicker:'草稿恢复 · 不会自动覆盖新文档',
    note:'选择“稍后”会保留草稿。草稿与正式文件是分开的。',okText:'恢复所选草稿',cancelText:'稍后再说',body:outer=>{
     const select=document.createElement('select');select.className='draft-picker';
     for(const d of data.drafts){const opt=document.createElement('option');opt.value=d.draft_id;
      opt.textContent=d.title+' · '+(d.document_id==='new'?'未命名新文档':'已有报告')+' · '+new Date(d.updated).toLocaleString('zh-CN');select.append(opt);}
     select.onchange=()=>{chosen=select.value;};outer.append(select);
     const note=document.createElement('p');note.className='modal-help';note.textContent='恢复后仍需点击“保存”才会改动正式报告。如果正式文件已被其他程序修改，提交时会提示冲突。';outer.append(note);
    },onOk:()=>chosen});
   if(!found)return;
   const reply=await api('/api/draft?draft_id='+encodeURIComponent(found));
   await restoreDraft(reply.draft,reply.markdown_sha256);
  }catch(e){ctx.toast('恢复草稿失败：'+e.message);}
 }

 async function recoverDocumentDraft(documentId,{draftId=null,session=state.session}={}){
  const pending=await api('/api/drafts?document_id='+encodeURIComponent(documentId));
  const entries=pending.drafts.filter(d=>d.document_id===documentId&&(!draftId||d.draft_id===draftId));
  if(!entries.length||session!==state.session)return;
  let chosen=entries[0].draft_id;
  if(entries.length>1||!state.reportWorkspace&&!draftId){
   const overlay=$('workspace-operation'),visible=!overlay.hidden;overlay.hidden=true;
   try{chosen=await ctx.modal({title:'发现此文档的恢复草稿',note:'正式文件不变；恢复后仍需正式保存。',okText:'恢复草稿',cancelText:'稍后',
    body:outer=>{const select=document.createElement('select');for(const d of entries){const option=document.createElement('option');option.value=d.draft_id;option.textContent=d.title+' · '+new Date(d.updated).toLocaleString('zh-CN');select.append(option);}select.onchange=()=>{chosen=select.value;};outer.append(select);},onOk:()=>chosen});}
   finally{if(visible&&workspaceBusy)overlay.hidden=false;}
  }
  if(!chosen||session!==state.session)return;
  const reply=await api('/api/draft?draft_id='+encodeURIComponent(chosen));
  if(session!==state.session)return;
  if(reply.draft.document_id!==documentId)throw Error('恢复草稿不属于当前文档');
  await restoreDraft(reply.draft,reply.markdown_sha256);
 }

 async function importWordFile(){
  if(operations.busy||state.saving||workspaceBusy)return ctx.toast('请等待当前操作完成后再导入 Word');
  ctx.commitSource();ctx.commitFocusedVisual();
  const release=operations.acquire({nodes:document.querySelectorAll('#app button,#app input,#app select'),editing:true});
  const overlay=$('workspace-operation'),progress=$('workspace-operation-text'),cancelButton=$('workspace-operation-cancel');
  let token=null;
  try{
   const before={session:state.session,markdown:state.md};
   const context={document_id:state.documentId,draft_id:state.draftId,template:state.template};
   if(!await root.ReportWordImport.configure({api,modal:ctx.modal,context}))return;
   overlay.hidden=false;progress.textContent='请在本机选择窗口中选择 Word 文档…';
   const result=await root.ReportWordImport.read({api,progress,cancelButton,onToken:value=>{token=value;}});
   overlay.hidden=true;if(!result)return;
   if(state.session!==before.session||state.md!==before.markdown)throw Error('当前文稿已变化，Word 导入已取消');
   if(!await root.ReportWordImport.review({modal:ctx.modal,result}))return;
   const snapshot={session:state.session,markdown:state.md};
   const suggestion=result.filename.replace(/\.docx$/i,'').replace(/[<>:"/\\|?*\u0000-\u001f]/g,'_').replace(/[. ]+$/,'').slice(0,55)+'_HRS';
   const target=await askProjectFolder('create','new',{suggestion});if(!target)return;
   if(state.session!==snapshot.session||state.md!==snapshot.markdown)throw Error('当前文稿已变化，Word 导入已取消');
   overlay.hidden=false;progress.textContent='正在保存并打开新的 HRS 工程…';
   const imported=await api('/api/import/word/finish','POST',{job_token:token,selection_token:target.selection_token},{'X-HRS-Project-Action':'user-action'});
   const cleanupNote=imported.cleanup_pending?' 临时文件暂时无法移除，已延后清理。':'';
   token=null;overlay.hidden=true;
   await refreshRecent();
   if(!await askLeave()){ctx.toast('Word 已导入并保存到 '+imported.project_path+'；当前文稿保持，可从最近打开。'+cleanupNote);return;}
   await load(imported.document_id,'engineering',{recover:false});
   ctx.toast((imported.receipt.status==='NEEDS_REVIEW'?`Word 已导入；${imported.receipt.recognition.unresolved} 项结构待确认，原文和诊断已保留。`:'Word 已导入并保存为新工程；原 Word 文件保持不变。')+cleanupNote);
  }catch(error){ctx.toast('Word 导入失败：'+error.message);}
  finally{
   if(token)try{await api('/api/import/word/cancel','POST',{job_token:token},{'X-HRS-Project-Action':'user-action'});}catch{}
   overlay.hidden=true;cancelButton.hidden=true;cancelButton.onclick=null;release();ctx.updateHistoryButtons();
  }
 }

 async function openMarkdownFile(){
  try{
   if(!await askLeave())return;
   const before={session:state.session,markdown:state.md};
   const reply=await api('/api/markdown-file/open','POST',{},{'X-HRS-Project-Action':'user-action'});
   if(reply.cancelled)return;
   if(before.session!==state.session||before.markdown!==state.md)throw Error('选择期间文稿已变化，请重新打开');
   await load(reply.document_id);ctx.toast('直接编辑 Markdown：Ctrl+S 保存回原文件；HTML / PDF 导出到同一目录');
  }catch(error){ctx.toast('打开 Markdown 失败：'+error.message);}
 }

 async function markdownToProject(){
  if(!state.markdownFile)return true;
  await ctx.getPresentationWait();ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const before={session:state.session,markdown:state.md,start:editor.selectionStart,end:editor.selectionEnd};
  const selection=await askProjectFolder('create','new');if(!selection)return false;
  if(before.session!==state.session||before.markdown!==state.md)throw Error('选择期间文稿已变化，请重新另存');
  const reply=await api('/api/markdown-file/to-project','POST',{...ctx.exportRequest(state.md),selection_token:selection.selection_token,color_theme:state.colorTheme,render_options:state.renderOptions},{'X-HRS-Project-Action':'user-action'});
  if(before.session!==state.session||before.markdown!==state.md)throw Error('已保存工程到 '+reply.project_path+'；当前编辑已变化，保留当前页，请从最近打开查看新工程');
  await load(reply.document_id,'blank',{recover:false});editor.setSelectionRange(before.start,before.end);
  ctx.toast('已另存为 HRS 工程；原 Markdown 文件保持不变');return true;
 }

 async function ensureAttachmentProject(){
  if(!state.markdownFile)return true;
  if(!await root.ReportDialogs.confirm('直接编辑模式不管理附件或 Word 工程状态。现在将当前内容另存为 HRS 工程后继续吗？原 Markdown 文件会保留。',{title:'另存为 HRS 工程',okText:'选择工程目录'}))return false;
  return markdownToProject();
 }

 async function importFile(file,{prepared=null}={}){
  try{
   let md,assets={},sourceTemplate='engineering',archiveVersion=null,replaced=0;
   if(prepared){
    md=prepared.markdown;assets=prepared.assets;
    file._hrsRenderProfile='free';file._hrsRenderOptions=root.ReportProfile.newOptions('free');file._hrsColorTheme=state.colorTheme;
   }else if(/\.html?$/i.test(file.name)){
    const source=await file.text(),inert=document.createElement('template');inert.innerHTML=source;
    const doc=inert.content,data=doc.getElementById('report-source');
    if(!data)throw Error('这不是由本工具导出的可重新编辑 HTML；普通 HTML 自由编辑仍属后续计划');
    const payload=JSON.parse(data.textContent);
    if(payload.format==='html-report-studio-v1'){md=payload.markdown;assets=payload.assets;}
    else if(payload.format==='html-report-studio-v2'){
     archiveVersion='v2';
     const restored=await root.ReportExportArchive.readArchive(payload,doc,names=>{
      replaced=names.length;
      return root.ReportDialogs.confirm(
       '这些图片与导出时的记录不符，可能被替换或损坏。原图无法从此文件恢复。请核对文件名，仅在确认换图符合预期时继续。\n\n'+
       names.join('\n')+'\n\n将使用归档中的 Markdown 和当前图片创建新草稿。原 HTML 不会被修改。',
       {title:replaced+' 张图片未通过归档校验',okText:'用当前图片导入新草稿',danger:true});
     });
     if(!restored)return;
     md=restored.markdown;assets=restored.assets;
    }
    else throw Error('HTML 源数据版本不兼容');
    sourceTemplate=['engineering','academic','brief','blank'].includes(payload.template)?payload.template:'engineering';
    file._hrsRenderProfile=root.ReportProfile.normalize(payload.renderProfile);file._hrsRenderOptions=root.ReportProfile.normalizeOptions(payload.renderOptions);file._hrsColorTheme=root.ReportTheme.normalize(payload.colorTheme);file._hrsBlockTimestamps=payload.blockTimestamps;
   }else{
    if(!await askLeave())return;
    md=await file.text();await load('new',sourceTemplate);
    state.renderProfile='free';state.renderOptions=root.ReportProfile.newOptions('free');$('render-profile').value='free';ctx.syncRenderControls();
    if(!await objectClipboard.importMarkdown(md))return;
    await ctx.render();ctx.toast('已导入 Markdown 及所选本地图片；尚未正式保存。');return;
   }
   if(!await askLeave())return;
   const did=freshID();
   const res=await api('/api/draft-import','POST',{draft_id:did,document_id:'new',template:sourceTemplate,markdown:md,assets,archive_version:archiveVersion,render_profile:file._hrsRenderProfile||'free',render_options:file._hrsRenderOptions,color_theme:file._hrsColorTheme,block_timestamps:file._hrsBlockTimestamps});
   await load('new',sourceTemplate);
   state.draftId=did;state.draftSeq=res.seq;state.renderProfile=file._hrsRenderProfile||'free';state.renderOptions=root.ReportProfile.normalizeOptions(file._hrsRenderOptions);$('render-profile').value=state.renderProfile;ctx.syncRenderControls();
   await ctx.setColorTheme(root.ReportTheme.normalize(file._hrsColorTheme));
   ctx.changed(md,'import');ctx.acceptTimestamps(res.block_timestamps,md);await ctx.render();
   ctx.toast(replaced?'已使用 '+replaced+' 张变更图片导入新草稿。请核对图片，按 Ctrl+S 保存工程后重新导出可回编 HTML。':'已导入为未保存草稿；按 Ctrl+S 才创建正式报告。');
  }catch(e){ctx.toast('导入失败：'+e.message);}
 }

 async function importLocalFile(){
  if(importingLocalFile)return;
  try{
   importingLocalFile=true;$('btn-import').disabled=true;
   const before={markdown:state.md,session:state.session};
   let result;
   try{result=await api('/api/import/local-file','POST',{},{'X-HRS-Project-Action':'user-action'});}
   catch(error){if(error.status===501){$('file-import').click();return;}throw error;}
   if(result.cancelled)return;
   if(before.markdown!==state.md||before.session!==state.session)throw Error('选择文件期间当前文稿已变化，导入已取消');
   if(result.kind==='markdown')await importFile({name:result.filename},{prepared:result});
   else await importFile(new File([result.source],result.filename,{type:'text/html'}));
  }catch(error){ctx.toast('导入失败：'+error.message);}
  finally{importingLocalFile=false;$('btn-import').disabled=false;}
 }

 return {
  isWorkspaceBusy:()=>workspaceBusy,
  load,refreshRecent,save,promptRecovery,
  newDocument,openProjectFolder,migrateProject,ensureProjectForExport,
  openMarkdownFile,markdownToProject,ensureAttachmentProject,
  importLocalFile,importFile,importWordFile,
  prepareReportWorkspace,syncReportOrigin,saveReportIndependent,manageCurrentReport,returnToReportOrigin
 };
}

const api={create,draftScheduler};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportProjectLifecycle=api;
})(typeof window!=='undefined'?window:globalThis);
