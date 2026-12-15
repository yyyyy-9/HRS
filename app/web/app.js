/* Offline editor orchestration; domain dialogs, exporters, and check panels live in companion modules. */
(() => {
'use strict';
const $=x=>document.getElementById(x);
const RENDER_CONTROLS=[['show-object-numbers','show_object_numbers'],['show-heading-numbers','show_heading_numbers'],['show-equation-numbers','show_equation_numbers'],['preserve-blank-lines','preserve_blank_lines'],['show-timestamps','show_timestamps']];
const EXPORT_STYLESHEETS={print:'/web/print.css',designTokens:'/web/design_tokens.css',surfaceComponents:'/web/surface_components.css',reader:'/web/report_reader.css',readerRuntime:'/web/report_reader.js'};

const REQUIRED_SCRIPTS=['marked','Flow','ReportClone','ReportTableContent','ReportTables','ReportPipeTables','ReportTableEditor','ReportDialogs','ReportLayout','ReportListStyles','ReportEquations','SourceEditor','ReportSourceProjection','SourceBlocks','SourceActions','ReportObjectClipboard','ReportRichClipboard','SourceMap','ScrollFollow','ReportNotes','ReportLinks','ReportWordExport','ReportWorkspace','ReportBridgeModel'];
REQUIRED_SCRIPTS.push('ReportDocumentSearch','ReportSettings','ReportProfile','ReportTheme','ReportNotebook','ReportPreviewImages','ReportPreflight','ReportOperations','ReportPreviewCommit','ReportWordImport');
REQUIRED_SCRIPTS.push('ReportFormulaEditor','ReportSections','ReportOutline','ReportSnippets','ReportViewControls','ReportTimestamps');
REQUIRED_SCRIPTS.push('ReportEditorChrome','ReportMathTypeset','ReportTableCards','ReportFigureDialogs','ReportPreviewEditor','ReportPreviewNav','ReportCheckUI','ReportHTMLExporter','ReportProjectLifecycle','ReportReferences');
REQUIRED_SCRIPTS.push('ReportDocumentHistory','ReportObjectNavigation');
const missingScripts=REQUIRED_SCRIPTS.filter(name=>typeof window[name]==='undefined');
if(missingScripts.length){
 const indicator=$('save-indicator');if(indicator){indicator.className='status error';indicator.textContent='本地静态依赖缺失';}
 const note=$('toast');if(note){note.textContent='程序文件不完整，缺少：'+missingScripts.join('、')+'。请重新解压完整便携包。';note.classList.add('show');}
 return;
}

const cloneReport=ReportClone.clone;
const escapeHTML=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function freshID(){const a=new Uint8Array(16);crypto.getRandomValues(a);return [...a].map(v=>v.toString(16).padStart(2,'0')).join('');}

const state={projectPath:null,externalProject:false,md:'',savedMd:'',revision:null,documentId:'new',template:'engineering',theme:'engineering',view:'split',sidebarCollapsed:false,saving:false,dirty:false,rendering:0,renderErrors:[],wordImportNotices:[],wordExportNotices:[],selectedBlock:null,visualFocused:null,visualPending:false,draftId:null,draftSeq:0,draftQueue:Promise.resolve(),draftError:false,draftSnapshot:null,exiting:false,exitReady:false,session:0};
state.renderProfile=ReportProfile.normalize();state.renderOptions=ReportProfile.normalizeOptions();
state.colorTheme=ReportTheme.normalize();state.hasNumberPreference=false;

let debounceDraft=null,debounceRender=null,mathRecords=new Map();
let positionMap=null,pipeTableIndex=[],referenceRecords=new WeakMap();
let documentSearch=null,objectNav=null,documentHistory=null,previewImages=null,activeLinks=null,presentationWait=Promise.resolve();
let renderedKey='',renderContext='',parsedDocument=null,topicFocus=null,pendingTopicPosition=null;
let deferredTimestamps=null,lastTOC=[],outlineView=null;
const displayChanges=[];
const history={items:[],index:0,group:null,lastAt:0,limit:120,previewStart:null,notice:false};
const highlightColors=Object.fromEntries(ReportSettings.highlights.choices.map(c=>[c.id,c.color]));
const portableWindow=window.PortableWindow?.attach();
const api=ReportOperations.request;
const urlColorTheme=ReportTheme.fromURL(location.search);

let editorChrome,mathTypeset,tableCards,figureDialogs,previewEditor,previewNav,checkUI,htmlExporter,projectLifecycle,referenceCommands;
const toast=(...a)=>editorChrome.toast(...a);

const editor=window.SourceEditor&&window.SourceBlocks?SourceEditor.attach($('markdown'),{onEdit:fence=>referenceCommands.editSourceObject(fence),onLocate:position=>previewNav.locateFromSource(position).catch(e=>toast(e.message))}):$('markdown');
const preview=$('preview-content'),indicator=$('save-indicator');
const sourceProjection=ReportSourceProjection.attach(editor,{onBoundary:msg=>toast(msg)});
const sourceTimestamps=ReportTimestamps.attach(editor);
const operations=ReportOperations.create({editor,onEditing:locked=>{$('app').inert=locked;$('app').toggleAttribute('data-operation-locked',locked);previewEditor?.setPreviewEditingEnabled(!locked);}});

ReportLayout.installMarked(marked);
ReportListStyles.installMarked(marked);
ReportEquations.installMarked(marked);
ReportNotes.installMarked(marked);
ReportNotes.bindNavigation(preview);
ReportLinks.attach(document.body,{
 open:url=>api('/api/external/open','POST',{url},{'X-HRS-External-Link':'user-action'}),
 openPath:href=>api('/api/local-link/open','POST',{href,document_id:state.documentId},{'X-HRS-Project-Action':'user-action'}),
 onError:msg=>toast(msg)
});

const objectClipboard=ReportObjectClipboard.attach(editor,{
 beforePaste:async bundle=>{
  if(!state.markdownFile)return true;
  const before={session:state.session,markdown:state.md,start:editor.selectionStart,end:editor.selectionEnd};
  const reply=await api('/api/markdown-file/check','POST',{markdown:bundle.markdown},{'X-HRS-Project-Action':'user-action'});
  if(before.session!==state.session||before.markdown!==state.md||before.start!==editor.selectionStart||before.end!==editor.selectionEnd)throw Error('文稿或选区已变化，请重新粘贴');
  return !reply.needs_project||await projectLifecycle.ensureAttachmentProject();
 },
 request:(path,data)=>api(path,'POST',data,{'X-Report-Studio-Clipboard':'user-action'}),
 context:()=>({session:state.session,markdown:state.md,document_id:state.documentId,draft_id:state.draftId,start:editor.selectionStart,end:editor.selectionEnd}),
 commit:(from,to,text,kind)=>{if(!state.saving)replaceSourceRange(from,to,text,kind);},
 prepareRich:(html,plain,nativeReply=null)=>ReportRichClipboard.prepare(html,plain,{
  convertMath:formulas=>api('/api/clipboard/math','POST',{formulas},{'X-Report-Studio-Clipboard':'user-action'}).then(r=>r.formulas),
  native:text=>api('/api/clipboard/document','POST',{text},{'X-Report-Studio-Clipboard':'user-action'}),
  figure:path=>{const object=figureDialogs.figureDefault('image',path);object.caption='';return object;},
  figureSnippet:ReportFigureDialogs.figureSnippet,
  table:rows=>({...tableCards.tableDefault(rows.length,rows[0].length),rows}),
  tableSnippet:ReportTableCards.tableSnippet,nativeReply
 }),
 chooseImage:async url=>{
  let field;const file=await editorChrome.modal({title:'选择图片来源',kicker:'本地 Markdown 图片',note:'无法确定 '+url+' 的来源。请选择这张图片；程序不会猜测其他目录。',body:outer=>{field=document.createElement('input');field.type='file';field.accept='.png,.jpg,.jpeg,.gif,.webp,.svg';outer.append(field);},onOk:()=>{if(!field.files[0])throw Error('请选择对应图片');return field.files[0];},okText:'导入所选图片'});
  return file?await ReportFigureDialogs.blobToB64(file):null;
 },
 onError:msg=>toast(msg)
});
const sourceActions=SourceActions.attach(editor,{copy:objectClipboard.copy,onError:msg=>toast(msg),replace:(from,to,text,kind)=>{if(!state.saving)replaceSourceRange(from,to,text,kind);}});

const moduleHub={
 $,escapeHTML,freshID,state,history,editor,preview,indicator,operations,api,
 sourceProjection,sourceTimestamps,sourceActions,objectClipboard,cloneReport,
 urlColorTheme,highlightColors,stylesheets:EXPORT_STYLESHEETS,
 getPositionMap:()=>positionMap,getActiveLinks:()=>activeLinks,
 getMathRecords:()=>mathRecords,getReferenceRecords:()=>referenceRecords,
 getScrollFollow:()=>previewNav.getScrollFollow(),getPreviewImages:()=>previewImages,
 getDocumentSearch:()=>documentSearch,getTopicFocus:()=>topicFocus,getOutlineView:()=>outlineView,
 setPendingTopicPosition:pos=>{pendingTopicPosition=pos;},
 getPresentationWait:()=>presentationWait,
 clearDeferredTimestamps:()=>{deferredTimestamps=null;},
 resetRenderTracking:()=>{state.rendering++;renderedKey=null;positionMap=null;lastTOC=[];},
 clearRenderedKey:()=>{renderedKey='';},getRenderedKey:()=>renderedKey,
 setRenderState:({key,context})=>{renderedKey=key;renderContext=context;},
 toast:(...a)=>editorChrome.toast(...a),exportToast:(...a)=>editorChrome.exportToast(...a),
 clearToast:()=>editorChrome.clearToast(),getToastOwner:()=>editorChrome.getToastOwner(),
 status:(...a)=>editorChrome.status(...a),resetSourceStatus:()=>editorChrome.resetSourceStatus(),
 modal:opts=>editorChrome.modal(opts),modalTextarea:(...a)=>editorChrome.modalTextarea(...a),
 updateHistoryButtons:()=>editorChrome.updateHistoryButtons(),
 clearHistoryFeedback:()=>editorChrome.clearHistoryFeedback(),
 resetHistory:()=>editorChrome.resetHistory(),
 commitSource:md=>editorChrome.commitSource(md),stepHistory:dir=>editorChrome.stepHistory(dir),
 historyKey:ev=>editorChrome.historyKey(ev),
 syncPreviewSelection:()=>previewEditor.syncPreviewSelection(),
 commitVisual:(...a)=>previewEditor.commitVisual(...a),
 commitFocusedVisual:()=>previewEditor.commitFocusedVisual(),
 maskInlineMath:(...a)=>mathTypeset.maskInlineMath(...a),
 replaceMathMarkers:(...a)=>mathTypeset.replaceMathMarkers(...a),
 editMath:(...a)=>mathTypeset.editMath(...a),
 mathCacheGeneration:()=>mathTypeset.getGeneration(),
 appendCaptionInline:(...a)=>tableCards.appendCaptionInline(...a),
 insertTableDialog:()=>tableCards.insertTableDialog(),
 editStructuredTable:(...a)=>tableCards.editStructuredTable(...a),
 convertTableFormat:(...a)=>tableCards.convertTableFormat(...a),
 figureDefault:(...a)=>figureDialogs.figureDefault(...a),
 figureSnippet:(...a)=>figureDialogs.figureSnippet(...a),
 insertFigureDialog:()=>figureDialogs.insertFigureDialog(),
 editFigure:(...a)=>figureDialogs.editFigure(...a),
 insertGroup:()=>figureDialogs.insertGroup(),
 editGroup:(...a)=>figureDialogs.editGroup(...a),
 editDiagram:(...a)=>figureDialogs.editDiagram(...a),
 preflightCurrent:(...a)=>checkUI.preflightCurrent(...a),
 closeDocumentCheck:()=>checkUI.closeDocumentCheck(),
 markCheckPending:()=>checkUI.markCheckPending(),
 scheduleDocumentCheck:()=>checkUI.scheduleDocumentCheck(),
 refreshDocumentCheck:(...a)=>checkUI.refreshDocumentCheck(...a),
 validateCurrent:()=>checkUI.validateCurrent(),
 exportRequest:(...a)=>htmlExporter.exportRequest(...a),
 resetHeadingAcceptance:()=>htmlExporter.resetHeadingAcceptance(),
 ensureAttachmentProject:()=>projectLifecycle.ensureAttachmentProject(),
 ensureProjectForExport:()=>projectLifecycle.ensureProjectForExport(),
 insertAtSelection:(...a)=>referenceCommands.insertAtSelection(...a),
 editReference:(...a)=>referenceCommands.editReference(...a),
 editBlockSource:(...a)=>referenceCommands.editBlockSource(...a),
 syncRenderControls,syncTimestamps,acceptTimestamps,setColorTheme,persistPresentation,
 updateDirty,clearTimers,scheduleRender,cancelRenderTimer:()=>clearTimeout(debounceRender),
 queueDraft,scheduleDraft,cancelDraftTimer:()=>clearTimeout(debounceDraft),finishDraftWrites,
 setEditedSource,refreshEditedSource,changed,applySourceChanges,replaceSourceRange,
 switchView,documentModel,focusTopic,currentTopic,syncTopics,contentOptionsKey,documentViewKey,
 previewViewportAnchor:()=>previewNav.previewViewportAnchor(),restorePreviewViewport:a=>previewNav.restorePreviewViewport(a),clearDocumentRenderCaches,
 clearPreviewHighlight:()=>previewNav.clearPreviewHighlight(),clearPreviewEdit:()=>previewNav.clearPreviewEdit(),queuePreviewEdit:()=>previewNav.queuePreviewEdit(),
 currentBlockRange,currentSourceMap,rebaseDisplayedRange,replaceInBlock,
 buildDocumentView,render,locateRange:(...a)=>previewNav.locateRange(...a),locatePreview:b=>previewNav.locatePreview(b),selectPreviewObject
};
const MODULE_CONTRACTS=Object.freeze({
 editorChrome:Object.freeze(['$','api','changed','clearPreviewEdit','commitFocusedVisual','documentModel','editor','escapeHTML','focusTopic','getTopicFocus','history','indicator','operations','queuePreviewEdit','refreshEditedSource','setEditedSource','setPendingTopicPosition','sourceActions','sourceProjection','sourceTimestamps','state','syncTimestamps','syncTopics']),
 mathTypeset:Object.freeze(['changed','currentBlockRange','editor','escapeHTML','freshID','getMathRecords','getPositionMap','modal','render','scheduleRender','state','toast']),
 tableCards:Object.freeze(['cancelRenderTimer','changed','commitFocusedVisual','commitSource','currentBlockRange','escapeHTML','freshID','getActiveLinks','insertAtSelection','maskInlineMath','modal','operations','preview','render','replaceMathMarkers','replaceSourceRange','scheduleRender','state','toast']),
 figureDialogs:Object.freeze(['$','api','appendCaptionInline','changed','cloneReport','commitFocusedVisual','commitSource','currentBlockRange','documentModel','editor','ensureAttachmentProject','freshID','insertAtSelection','modal','modalTextarea','objectClipboard','render','replaceInBlock','scheduleRender','state','toast']),
 previewEditor:Object.freeze(['$','applySourceChanges','cancelRenderTimer','changed','clearRenderedKey','convertTableFormat','currentBlockRange','currentSourceMap','editBlockSource','editDiagram','editFigure','editGroup','editMath','editReference','editStructuredTable','editor','escapeHTML','freshID','getPositionMap','getReferenceRecords','highlightColors','historyKey','insertAtSelection','locatePreview','locateRange','objectClipboard','preview','rebaseDisplayedRange','render','scheduleRender','selectPreviewObject','sourceActions','state','stepHistory','toast','updateDirty']),
 previewNav:Object.freeze(['$','commitFocusedVisual','currentBlockRange','currentSourceMap','currentTopic','documentModel','editor','focusTopic','getOutlineView','getPositionMap','getPreviewImages','getTopicFocus','history','operations','preview','render','scheduleRender','sourceProjection','state','switchView','toast']),
 checkUI:Object.freeze(['$','api','applySourceChanges','clearToast','commitFocusedVisual','commitSource','currentSourceMap','documentModel','getToastOwner','locateRange','operations','render','resetSourceStatus','state','toast']),
 htmlExporter:Object.freeze(['$','api','buildDocumentView','commitFocusedVisual','commitSource','documentModel','documentViewKey','ensureProjectForExport','escapeHTML','exportToast','finishDraftWrites','getPositionMap','getPresentationWait','getRenderedKey','getTopicFocus','modal','preflightCurrent','preview','render','scheduleDocumentCheck','sourceTimestamps','state','status','stylesheets','toast','updateDirty','validateCurrent']),
 projectLifecycle:Object.freeze(['$','acceptTimestamps','api','cancelDraftTimer','cancelRenderTimer','changed','clearDeferredTimestamps','clearDocumentRenderCaches','clearHistoryFeedback','clearPreviewEdit','clearPreviewHighlight','clearTimers','clearToast','closeDocumentCheck','commitFocusedVisual','commitSource','contentOptionsKey','currentTopic','documentModel','documentViewKey','editor','exportRequest','figureDefault','figureSnippet','finishDraftWrites','focusTopic','freshID','getDocumentSearch','getPositionMap','getPresentationWait','getPreviewImages','getScrollFollow','getTopicFocus','history','markCheckPending','mathCacheGeneration','modal','objectClipboard','operations','persistPresentation','preview','previewViewportAnchor','queueDraft','refreshDocumentCheck','render','resetHeadingAcceptance','resetHistory','resetRenderTracking','resetSourceStatus','restorePreviewViewport','scheduleDocumentCheck','scheduleDraft','setColorTheme','setPendingTopicPosition','setRenderState','sourceProjection','sourceTimestamps','state','status','switchView','syncRenderControls','toast','updateDirty','updateHistoryButtons','urlColorTheme','validateCurrent']),
 referenceCommands:Object.freeze(['$','api','appendCaptionInline','applySourceChanges','changed','commitFocusedVisual','commitSource','commitVisual','currentBlockRange','currentSourceMap','currentTopic','documentModel','editDiagram','editFigure','editGroup','editStructuredTable','editor','figureDefault','finishDraftWrites','freshID','getPositionMap','getReferenceRecords','getScrollFollow','highlightColors','insertFigureDialog','insertGroup','insertTableDialog','modal','modalTextarea','preview','render','replaceInBlock','replaceSourceRange','scheduleRender','state','switchView','syncPreviewSelection','toast'])
});
function bindContext(name){
 const keys=MODULE_CONTRACTS[name],slice=Object.create(null);
 for(const key of keys){
  if(!Object.prototype.hasOwnProperty.call(moduleHub,key))throw Error('Missing module dependency '+name+'.'+key);
  slice[key]=moduleHub[key];
 }
 return Object.freeze(slice);
}
window.ReportModuleContracts=MODULE_CONTRACTS;

editorChrome=ReportEditorChrome.create(bindContext('editorChrome'));
mathTypeset=ReportMathTypeset.create(bindContext('mathTypeset'));
tableCards=ReportTableCards.create(bindContext('tableCards'));
figureDialogs=ReportFigureDialogs.create(bindContext('figureDialogs'));
previewEditor=ReportPreviewEditor.create(bindContext('previewEditor'));
previewNav=ReportPreviewNav.create(bindContext('previewNav'));
checkUI=ReportCheckUI.create(bindContext('checkUI'));
htmlExporter=ReportHTMLExporter.create(bindContext('htmlExporter'));
projectLifecycle=ReportProjectLifecycle.create(bindContext('projectLifecycle'));
referenceCommands=ReportReferences.create(bindContext('referenceCommands'));

const numberObjects=(...a)=>referenceCommands.numberObjects(...a);
const insertSectionReference=()=>referenceCommands.insertSectionReference();
const insertObjectReference=()=>referenceCommands.insertObjectReference();
const insertCommand=type=>referenceCommands.insertCommand(type);
window.ReportObjectNumbering={apply:numberObjects};

function syncRenderControls(){
 document.body.dataset.renderProfile=state.renderProfile;const free=state.renderProfile==='free';$('number-display-options').hidden=false;
 for(const [control,option] of RENDER_CONTROLS){const field=$(control);field.checked=(!free&&['show_heading_numbers','show_object_numbers'].includes(option))||state.renderOptions[option];operations.setDisabled(field,!free&&['show_heading_numbers','show_object_numbers'].includes(option));}
}
function timestampEditing(){return !!state.visualFocused||previewEditor.isCaptionEditing()||editor.view.composing;}
function syncTimestamps({preserveScroll=false}={}){
 if(timestampEditing())return;
 if(deferredTimestamps){if(deferredTimestamps.source===state.md)sourceTimestamps.set(deferredTimestamps.value);deferredTimestamps=null;}
 const anchor=preserveScroll&&positionMap?.source===state.md?previewNav.previewViewportAnchor():null;
 sourceTimestamps.show(state.renderOptions.show_timestamps);if(state.view!=='source')ReportTimestamps.paint(preview,sourceTimestamps.snapshot,state.renderOptions.show_timestamps);
 if(anchor)previewNav.restorePreviewViewport(anchor);
}
function acceptTimestamps(value,source){
 if(!value)return;
 for(const item of history.items)if(item.md===source)item.timestamps=value;
 if(state.md===source){
  if(timestampEditing())deferredTimestamps={value,source};
  else{sourceTimestamps.set(value);syncTimestamps({preserveScroll:true});}
 }
}
async function setColorTheme(value){state.colorTheme=await ReportTheme.apply(document,value);$('color-theme').value=state.colorTheme;}
function persistPresentation(changes,onApplied=async()=>{}){
 const session=state.session;
 const release=operations.acquire({nodes:['render-profile','color-theme',...RENDER_CONTROLS.map(([control])=>control)].map($)});
 const task=(async()=>{try{
  await api('/api/render-profile','POST',{document_id:state.documentId,template:state.template,revision:state.revision,render_profile:state.renderProfile,render_options:state.renderOptions,...changes});
  if(session===state.session)await onApplied();
  return session===state.session;
 }finally{release();syncRenderControls();}})();
 presentationWait=task.catch(()=>{});return task;
}
function updateDirty(){
 state.dirty=state.md!==state.savedMd;
 documentHistory?.sync();
 if(state.draftError){editorChrome.status('error','草稿备份失败 · 请重试或手动保存');return;}
 if(state.exiting){editorChrome.status('','正在备份草稿并退出…');return;}
 if(state.saving){editorChrome.status('','正在保存正式文档…');return;}
 if(state.dirty){editorChrome.status('draft',state.draftSnapshot?.markdown===state.md?'未正式保存 · 草稿已备份':'未正式保存 · 草稿备份中…');return;}
 editorChrome.status('saved',state.documentId==='new'?'新文档 · 尚未创建正式文件':'已保存');
}
function clearTimers(){clearTimeout(debounceDraft);clearTimeout(debounceRender);}
function countLines(text){let count=1,pos=-1;while((pos=text.indexOf('\n',pos+1))>=0)count++;return count;}
function updateStats(){$('source-stats').textContent=state.md.length.toLocaleString()+' 字符 · '+countLines(state.md)+' 行';}
function scheduleRender(){clearTimeout(debounceRender);debounceRender=setTimeout(()=>{render().catch(e=>toast('预览失败：'+e.message));},200);}
function needsDraft(){return state.dirty||state.draftSeq>0&&state.draftSnapshot?.markdown!==state.md;}
function queueDraft(){
 if(!needsDraft()||state.saving)return state.draftQueue;
 const args={draft_id:state.draftId,document_id:state.documentId,template:state.template,base_revision:state.revision,seq:++state.draftSeq,markdown:state.md,render_profile:state.renderProfile,render_options:state.renderOptions,color_theme:state.colorTheme,...sourceTimestamps.payload()};
 const session=state.session;
 state.draftQueue=state.draftQueue.catch(()=>{}).then(()=>api('/api/draft','POST',args))
  .then(reply=>{if(session===state.session){
   if(reply.accepted&&reply.seq===args.seq&&args.draft_id===state.draftId){state.draftSnapshot={...args,block_timestamps:reply.block_timestamps,markdown_sha256:reply.markdown_sha256};acceptTimestamps(reply.block_timestamps,args.markdown);}
   state.draftError=false;updateDirty();if(args.markdown!==state.md)scheduleDraft();
  }})
  .catch(e=>{if(session===state.session){state.draftError=true;updateDirty();toast('恢复草稿保存失败：'+e.message);}});
 return state.draftQueue;
}
function scheduleDraft(){clearTimeout(debounceDraft);if(needsDraft())debounceDraft=setTimeout(()=>queueDraft(),1150);}
async function finishDraftWrites(){clearTimeout(debounceDraft);if(needsDraft())await queueDraft();await state.draftQueue;if(state.draftError)throw Error('草稿备份失败；可以重试手动保存，但请勿在修复前直接关闭页面');}
async function prepareWindowExit(){
 await presentationWait;
 if(state.saving||operations.busy){toast('请等待当前操作完成后再退出');return false;}
 editorChrome.commitSource();previewEditor.commitFocusedVisual();
 const snapshot=state.md,session=state.session,flush=finishDraftWrites();
 const release=operations.acquire({nodes:document.querySelectorAll('button'),editing:true});
 state.exiting=true;state.saving=true;updateDirty();
 try{
  await flush;
  if(session!==state.session||snapshot!==state.md||state.dirty&&state.draftSnapshot?.markdown!==snapshot)throw Error('尚未确认当前草稿快照，请重试或正式保存');
  state.exitReady=true;return true;
 }catch(error){toast('草稿未确认，窗口已保留：'+error.message);return false;}
 finally{if(!state.exitReady){state.exiting=false;state.saving=false;release();editorChrome.updateHistoryButtons();updateDirty();}}
}
async function saveDraftAndExit(){
 if(window.HRSHost){window.HRSHost.requestClose();return;}
 if(await prepareWindowExit())window.location.replace('about:blank');
}
function setEditedSource(md,fromEditor=false){
 displayChanges.push({before:state.md,after:md});if(displayChanges.length>120)displayChanges.shift();
 state.md=md;if(!fromEditor)editor.value=md;
 editorChrome.clearHistoryFeedback();checkUI.scheduleDocumentCheck();previewNav.clearPreviewHighlight();previewNav.clearPreviewEdit();previewNav.suspendScrollFollow();
 state.draftError=false;
}
function refreshEditedSource(){documentSearch?.refresh();updateDirty();updateStats();scheduleRender();scheduleDraft();}
function changed(md,kind='command',fromEditor=false,edit){
 if(md===state.md)return;
 setEditedSource(md,fromEditor);
 if(fromEditor&&editor.hasFocus()&&topicFocus)pendingTopicPosition=editor.selectionStart;
 editorChrome.recordHistory(kind,edit);refreshEditedSource();
}
function applySourceChanges(changes,selection,kind){
 const {external}=SourceEditor.extensionAPI,view=editor.view;
 const edit=view.state.update({changes,selection,annotations:external.of(true)});
 view.dispatch(edit);
 changed(editor.value,kind,true,{before:edit.startState.selection,after:edit.newSelection,changes:edit.changes.desc});
}
function replaceSourceRange(from,to,text,kind,selection={anchor:from+text.length}){applySourceChanges({from,to,insert:text},selection,kind);}

const renderer=new marked.Renderer();
renderer.html=source=>ReportProfile.html(source,state.renderProfile);
renderer.link=(href,title,text)=>{const safe=ReportLinks.safeLink(href);return `<a href="${escapeHTML(safe||'#')}"${title?' title="'+escapeHTML(title)+'"':''} rel="noopener noreferrer">${text}</a>`;};
renderer.image=(href,title,text)=>{
 const safe=ReportAssetPaths.normalize(href);
 if(!safe)return `<span class="warning-pill">外部图片未嵌入：${escapeHTML(text||href)}</span>`;
 return `<img src="${escapeHTML(safe)}" alt="${escapeHTML(text||'图片')}" ${title?'title="'+escapeHTML(title)+'"':''} loading="lazy">`;
};
function safeMarkdownFragment(html,options={}){
 return ReportSafeHTML.fragment(html,{...options,imageURL:href=>{
  const path=ReportSafeHTML.assetPath(href);
  return path?'/'+path+'?document_id='+encodeURIComponent(state.documentId)+'&draft_id='+encodeURIComponent(state.draftId):null;
 }});
}
marked.setOptions({renderer,gfm:true,breaks:false,headerIds:false,mangle:false,smartLists:true});

function markedBlock(token,offset,sourceRaw){
 const records=[],original=sourceRaw??token.raw??'';
 if(token.type==='reportImageGroup'){
  const holder=document.createElement('div');try{holder.append(figureDialogs.groupElement(ReportLayout.parseGroup(original)));}
  catch(error){state.renderErrors.push('组图：'+error.message);holder.className='diagram-error';holder.textContent='组图格式错误：'+error.message;}return holder;
 }
 if(token.type==='reportEquation'){
  const eq=ReportEquations.parse(original),item={id:'block'+offset,tex:eq.tex.trim(),raw:original,start:offset,end:offset+original.length,display:true,equationId:eq.id};
  const div=document.createElement('div');div.className='report-equation';if(eq.id)div.dataset.equationId=eq.id;
  div.append(mathTypeset.makeMathElement(item));mathRecords.set(item.id,item);const holder=document.createElement('div');holder.append(div);return holder;
 }
 const mathMatch=original.match(/^\s*\$\$\s*\n?([\s\S]*?)\n?\s*\$\$\s*$/);
 if(mathMatch){
  const item={id:'block'+offset,tex:mathMatch[1].trim(),raw:original.trim(),start:offset+original.indexOf('$$'),end:offset+original.lastIndexOf('$$')+2,display:true};
  const div=document.createElement('div');div.appendChild(mathTypeset.makeMathElement(item));mathRecords.set(item.id,item);return div;
 }
 if(token.type==='code'&&String(token.lang||'').trim().toLowerCase()===ReportTableCards.TABLE_LANG){
  try{const parsedTable=ReportTableCards.parseTableBlock(original.trim()),holder=document.createElement('div');holder.append(ReportTableCards.attachTableCard(tableCards.renderTableObject(parsedTable),original,'enhanced',{canDemote:!ReportPipeTables.requiresPromotion(parsedTable)}));return holder;}
  catch(e){state.renderErrors.push('表格：'+e.message);const el=document.createElement('div');el.className='diagram-error';el.textContent='表格数据错误：'+e.message;return el;}
 }
 if(token.type==='code'&&String(token.lang||'').trim().toLowerCase()===ReportFigureDialogs.FIGURE_LANG){
  try{const holder=document.createElement('div');holder.append(figureDialogs.figureElement(ReportFigureDialogs.parseFigureBlock(original.trim())));return holder;}
  catch(e){state.renderErrors.push('图形对象：'+e.message);const el=document.createElement('div');el.className='diagram-error';el.textContent='图形对象错误：'+e.message;return el;}
 }
 if(token.type==='code'&&String(token.lang||'').trim().toLowerCase()==='mermaid'){
  const card=document.createElement('div');card.className='mermaid-card report-figure-wrap';card.title='双击编辑流程图';card.dataset.mermaid='1';
  const graph=document.createElement('div');graph.className='hrs-mermaid-render';graph.dataset.hrsMermaid='1';graph._mermaidSource=token.text;
  const note=document.createElement('span');note.className='chart-note';note.textContent='Mermaid · 双击编辑';card.append(graph,note);
  const holder=document.createElement('div');holder.appendChild(card);return holder;
 }
 const section=token.type==='heading'?ReportLayout.heading(original,token.depth):null;
 const headingFrame=section?.id&&section.valid?SourceMap.textFrame(original,token.depth):null;
 const rendered=headingFrame?headingFrame.body:original;
 const masked=token.type==='code'?rendered:mathTypeset.maskInlineMath(rendered,records,offset+(headingFrame?.prefix.length||0));
 if(token.type==='code'&&window.ReportCodeHighlight){const holder=document.createElement('div');holder.append(ReportCodeHighlight.buildCodeCard(token.text||'',token.lang||'',{indented:token.codeBlockStyle==='indented'}));return holder;}
 const wrapper=document.createElement('div');
 try{
  const lexer=SourceBlocks.lexer({},activeLinks);
  // The anchor belongs to the source. Its removal must not reclassify an empty Setext heading as a rule.
  const tokens=headingFrame?[{...token,text:masked,tokens:lexer.inlineTokens(masked)}]:lexer.lex(masked);
  wrapper.append(safeMarkdownFragment(marked.parser(tokens,{...marked.defaults,hrsRenderProfile:state.renderProfile})));
 }
 catch(e){wrapper.textContent='渲染错误：'+e.message;state.renderErrors.push('Markdown：'+e.message);}
 mathTypeset.replaceMathMarkers(wrapper,records);records.forEach(r=>mathRecords.set(r.id,r));
 if(section?.id&&section.valid&&wrapper.firstElementChild)wrapper.firstElementChild.dataset.sectionId=section.id;
 return wrapper;
}

function clearDocumentRenderCaches(){mathTypeset.clearCache();ReportMermaid.clearCache();previewImages?.clear();parsedDocument=null;topicFocus=null;pendingTopicPosition=null;}
function documentModel(source){
 if(parsedDocument?.source===source)return parsedDocument;
 const tokens=marked.lexer(SourceBlocks.normalized(source).text);
 const sourceBlocks=source===editor.value?editor.view.state.field(SourceEditor.extensionAPI.sourceBlocks):undefined;
 const map=SourceMap.create(source,tokens,sourceBlocks);
 const catalog=ReportObjectCatalog.indexSource(map);
 for(const entry of catalog.items)if(entry.id&&entry.valid)map.setObjectId(entry.record,entry.id);
 const model={source,tokens,map,notebook:ReportNotebook.index(source,map,tokens,catalog),catalog,notes:ReportNotes.prepare(marked,tokens,{source,records:map.blocks,catalog,map})};
 if(source===state.md)parsedDocument=model;
 return model;
}
function focusTopic(topic,model=documentModel(state.md)){
 if(!topic){topicFocus=null;return;}
 const record=model.map.at(topic.headingStart??topic.start),raw=record?.raw.replace(/(?:\r?\n[ \t]*)+$/,'')||'';
 topicFocus={key:topic.key,source:state.md,start:record?.start??topic.start,end:(record?.start??topic.start)+raw.length,raw};
}
function currentTopic(model){
 if(!topicFocus||state.renderProfile!=='free')return null;
 if(pendingTopicPosition!==null){focusTopic(model.notebook.at(pendingTopicPosition),model);pendingTopicPosition=null;}
 if(topicFocus.source!==state.md){
  try{const next=SourceMap.rebaseUnchanged(state.md,topicFocus.source,topicFocus,topicFocus.raw);focusTopic(model.notebook.at(next.start),model);}
  catch{const record=model.map.at(topicFocus.start);focusTopic(record?.start===topicFocus.start&&record.type==='heading'&&record.token.depth===1?model.notebook.at(record.start):null,model);}
 }
 return model.notebook.topics.find(t=>t.key===topicFocus?.key)||null;
}
function contentOptionsKey(){return JSON.stringify(Object.fromEntries(Object.entries(state.renderOptions).filter(([key])=>ReportSettings.render_options[key]?.content_rendering!==false)));}
function documentViewKey(topic=currentTopic(documentModel(state.md)),optionsKey=contentOptionsKey()){
 return JSON.stringify([state.view,state.renderProfile,optionsKey,state.colorTheme,state.documentId,state.draftId,topic?.key]);
}
function syncSourceNotes(model,topic){
 const panel=$('source-notes'),list=$('source-notes-list');
 const used=topic&&state.view==='source'?new Set(ReportNotes.prepare(marked,[],{source:model.source,records:model.notebook.presentation(topic.key).records,catalog:model.catalog,map:model.map}).numbers.keys()):
  new Set(Array.from(preview.querySelectorAll('[data-hrs-note-key]'),n=>n.dataset.hrsNoteKey));
 const previous=new Map(Array.from(list.children,n=>[n.dataset.rowKey,n])),nodes=[];
 for(const [key,records] of model.notes.definitionRecords){
  if(topic&&!used.has(key))continue;
  records.forEach((record,index)=>{
   const rowKey=key+':'+index;let row=previous.get(rowKey);
   if(!row){
    row=document.createElement('div');row.className='source-note-row';
    const label=document.createElement('button');label.type='button';label.className='source-note-locate';label.onclick=()=>previewNav.locateRange(row._record,{origin:'source'}).catch(e=>toast(e.message));
    const edit=document.createElement('button');edit.type='button';edit.textContent='编辑';edit.className='source-fold-tool';edit.onclick=()=>referenceCommands.editBlockSource(row);
    row.append(label,edit);
   }
   Object.assign(row.dataset,{start:String(record.start),end:String(record.end),mapIndex:String(record.index),type:record.type,noteKey:key,rowKey});
   row._record=record;row._sourceDocument=state.md;row._sourceRaw=state.md.slice(record.start,record.end);
   const text='[^'+key+'] '+(records.length>1?'同名定义 '+(index+1)+' · ':'')+record.token.body.replace(/\s+/g,' ').slice(0,100);
   if(row.firstChild.textContent!==text)row.firstChild.textContent=text;nodes.push(row);
  });
 }
 let cursor=list.firstChild;for(const node of nodes){if(node===cursor)cursor=cursor.nextSibling;else list.insertBefore(node,cursor);}
 while(cursor){const next=cursor.nextSibling;cursor.remove();cursor=next;}
 panel.hidden=!nodes.length;$('source-notes-title').textContent=(topic?'本专题':'全文')+'注释与参考 · '+nodes.length+' 个定义';
}
function syncTopics(model){
 const area=$('topic-controls'),select=$('topic-select');area.hidden=state.renderProfile!=='free';$('blank-lines-option').hidden=state.renderProfile!=='free';
 const topic=currentTopic(model),signature=JSON.stringify(model.notebook.topics.map(t=>[t.key,t.title]));
 if(select._topicsSignature!==signature){
  const all=document.createElement('option');all.value='';all.textContent='全部专题';select.replaceChildren(all);
  model.notebook.topics.forEach((t,i)=>{const option=document.createElement('option');option.value=t.key;option.textContent=(i+1)+' · '+t.title;select.append(option);});select._topicsSignature=signature;
 }
 select.value=topic?.key||'';sourceProjection.set(topic,model);syncSourceNotes(model,topic);
}

async function buildDocumentView(source,{focus=null,isCurrent=()=>true,reuse=new Map(),reuseMath=false}={}){
 const previousErrors=state.renderErrors,previousMath=mathRecords,previousReferences=referenceRecords,previousLinks=activeLinks;
 state.renderErrors=[];mathRecords=new Map();referenceRecords=new WeakMap();
 let stagedResult,nextMapResult,modelResult,headingsResult,pipeResult,profileResult,notesMath,references,errors;
 try{
  const frag=document.createDocumentFragment(),model=documentModel(source),{tokens,map:nextMap,notebook,catalog}=model;
  activeLinks=tokens.links;
  const notes=model.notes,headings=[],editable=state.view!=='reading';
  const selected=focus?notebook.topics.find(t=>t.key===focus):null;
  if(focus&&!selected)throw Error('专题选择已过期，请重新选择');
  const gaps=new Map(notebook.gaps.map(g=>[g.after,g]));
  const presentation=selected?notebook.presentation(selected.key):null;
  const shown=presentation?.records||nextMap.blocks,displayCatalog=presentation?.catalog||catalog;
  const profilePlan=ReportProfile.plan(source,state.renderProfile,shown,state.renderOptions);
  const headingNumbers=new Map(profilePlan.headings.map(h=>[h.start,h.number])),abstractStarts=new Set(profilePlan.abstracts.map(a=>a.start));
  const nextPipeIndex=[];let pipeCaptionConsumed=-1;
  for(const record of shown){
   if(record.type==='hrsFootnoteDef'||record.index===pipeCaptionConsumed)continue;
   const {token,raw,start:pos,end,index:id}=record;
   const block=document.createElement('div');block.className='doc-block';block.id='docblock-'+id;block.dataset.mapIndex=String(id);
   block.dataset.start=String(pos);block.dataset.end=String(end);block.dataset.type=token.type;
   block._sourceRaw=raw;block._sourceDocument=source;
   let inner;
   if(token.type==='table'){
    let finish=end;const sibling=nextMap.blocks[id+1];
    if(sibling?.type==='paragraph'&&ReportPipeTables.parseCaption(sibling.raw.trim())){finish=sibling.end;pipeCaptionConsumed=sibling.index;}
    const tableSource=source.slice(pos,finish);
    try{
     const parsed=ReportPipeTables.parseRaw(tableSource);
     inner=document.createElement('div');const node=ReportTableCards.attachTableCard(tableCards.renderTableObject(parsed.model),tableSource,'gfm-pipe');node.dataset.pipeTable='1';
     if(!parsed.id)delete node.dataset.tableId;
     inner.append(node);block.dataset.pipeTable='1';block.dataset.end=String(finish);block._sourceRaw=tableSource;block._pipeModel=parsed;
     if(parsed.id)nextMap.setObjectId(record,parsed.id);
     nextPipeIndex.push({id:parsed.id,caption:parsed.caption,start:pos,end:finish});
    }catch(error){state.renderErrors.push('Markdown 表格：'+error.message);inner=document.createElement('div');inner.className='diagram-error';inner.textContent='Markdown 表格格式错误：'+error.message;}
   }else if(reuse.has(id)&&(reuse.get(id).dataset.outputRole==='abstract')===abstractStarts.has(pos)){
    const old=reuse.get(id);block._reuseExisting=old;block.dataset.editable=old.dataset.editable||'0';
    if(abstractStarts.has(pos))block.dataset.outputRole='abstract';
    frag.appendChild(block);
    const gap=gaps.get(id);
    if(gap&&state.renderProfile==='free'&&state.renderOptions.preserve_blank_lines){const spacer=document.createElement('div');spacer.className='hrs-blank-space';spacer.setAttribute('aria-hidden','true');spacer.style.setProperty('--hrs-blank-lines',gap.lines);frag.append(spacer);}
    continue;
   }else inner=markedBlock(token,pos,block._sourceRaw);
   while(inner.firstChild)block.appendChild(inner.firstChild);
   if(['list','blockquote','hrsStyledList'].includes(record.type)){
    const inputs=[...block.querySelectorAll('li > input[type="checkbox"],li > p > input[type="checkbox"]')];
    if(inputs.length){
     const tasks=SourceMap.taskRanges(source,record,marked);
     if(inputs.length===tasks.length&&inputs.every((input,i)=>input.checked===tasks[i].checked))inputs.forEach((input,i)=>{
      input._taskRange={...tasks[i],source};input.disabled=state.saving||!editable;
      input.classList.add('hrs-task-checkbox');input.setAttribute('aria-label','完成任务：'+input.closest('li').textContent.trim().slice(0,160));
     });
    }
   }
   const simple=token.type==='paragraph'||token.type==='heading';
   const visual=editable&&simple&&!ReportSafeHTML.hasHTML(token)&&!/^\s*\$\$/.test(raw)&&block.childElementCount===1&&['P','H1','H2','H3','H4','H5','H6'].includes(block.firstElementChild?.tagName);
   block.dataset.editable=visual?'1':'0';if(visual)block.firstElementChild.dataset.blockEditor='1';
   if(token.type==='heading'){
    const number=headingNumbers.get(pos),heading=block.firstElementChild;
    if(number&&heading){
     const prefix=document.createElement('span');prefix.className='hrs-heading-number';prefix.contentEditable='false';prefix.textContent=number+' ';
     if(visual){const text=document.createElement('span');text.className='hrs-heading-text';text.dataset.blockEditor='1';text.dataset.headingLevel=String(token.depth);text.append(...heading.childNodes);heading.removeAttribute('data-block-editor');heading.append(prefix,text);}
     else heading.prepend(prefix);
    }
   }
   if(abstractStarts.has(pos))block.dataset.outputRole='abstract';
   if(token.type==='heading')headings.push({level:token.depth||1,text:block.firstElementChild?.textContent||token.text||'',id:block.id,start:pos,end});
   frag.appendChild(block);
   const gap=gaps.get(pipeCaptionConsumed===id+1?pipeCaptionConsumed:id);
   if(gap&&state.renderProfile==='free'&&state.renderOptions.preserve_blank_lines){const spacer=document.createElement('div');spacer.className='hrs-blank-space';spacer.setAttribute('aria-hidden','true');spacer.style.setProperty('--hrs-blank-lines',gap.lines);frag.append(spacer);}
  }
  const staged=document.createElement('article');staged.className=preview.className;
  staged.dataset.hrsRenderProfile=state.renderProfile;staged.dataset.hrsShowObjectNumbers=preview.dataset.hrsShowObjectNumbers;
  staged.append(frag);
  const innerPrevRefs=referenceRecords;referenceRecords=new WeakMap();
  staged._sourceObjectCatalog=displayCatalog;
  numberObjects(staged,nextMap,{editable,referenceCatalog:catalog,referenceLabel:selected?(entry,label)=>{
   const owner=notebook.at(entry.record.start);if(owner.key===selected.key)return label;
   const local=notebook.presentation(owner.key).catalog.byRecord.get(entry.record.index);
   const show=entry.kind==='equation'?state.renderOptions.show_equation_numbers:state.renderOptions.show_object_numbers;
   return '“'+owner.title+'” · '+(show?local?.label||label:label);
  }:null});
  const nextReferences=referenceRecords;referenceRecords=innerPrevRefs;
  state.renderErrors.push(...ReportNotes.finalize(staged,notes,{render:body=>markedBlock({type:'paragraph',raw:body},0,body)}));
  const nextMath=mathRecords;mathRecords=previousMath;
  staged.querySelectorAll('.report-table-wrap').forEach(ReportObjectCatalog.tableHeading);
  ReportLinks.decorate(staged);
  if(!editable){
   staged.querySelectorAll('.chart-note,[data-table-convert]').forEach(node=>node.remove());
   staged.querySelectorAll('.report-figure-wrap,.report-table-wrap,.mermaid-card,.markdown-math').forEach(node=>node.removeAttribute('title'));
  }
  previewImages?.prepare(staged);
  stagedResult=staged;nextMapResult=nextMap;modelResult=model;headingsResult=headings;pipeResult=nextPipeIndex;profileResult=profilePlan;
  notesMath=nextMath;references=nextReferences;errors=state.renderErrors;
 }finally{state.renderErrors=previousErrors;mathRecords=previousMath;referenceRecords=previousReferences;activeLinks=previousLinks;}
 const cacheMath=!mathTypeset.hasDefinitions(source);
 ReportPreviewCommit.prepareMath(preview,stagedResult,reuseMath&&cacheMath);
 const diagramFailures=await ReportMermaid.renderAll(stagedResult,isCurrent);if(!isCurrent())return null;
 errors.push(...diagramFailures);errors.push(...await mathTypeset.typesetMath(stagedResult,isCurrent,{cache:cacheMath}));if(!isCurrent())return null;
 return {article:stagedResult,map:nextMapResult,model:modelResult,headings:headingsResult,pipe:pipeResult,profile:profileResult,math:notesMath,references,errors};
}

function updateOutline(model,profile){
 lastTOC=profile.headings.map(({index,number})=>{const {token,start,end}=model.map.blocks[index];return {level:token.depth,text:(number?number+' ':'')+ReportNotebook.title(token),start,end,id:'docblock-'+index};});
 buildTOC(lastTOC);
 objectNav?.update(model,currentTopic(model));
}
async function render(){
 if(state.visualFocused||previewEditor.isCaptionEditing())return;
 const began=performance.now();clearTimeout(debounceRender);
 const sourceSnapshot=state.md,model=documentModel(sourceSnapshot),topic=currentTopic(model),run=++state.rendering;
 if(state.view==='source'){
  const records=topic?model.notebook.presentation(topic.key).records:model.map.blocks;
  updateOutline(model,ReportProfile.plan(sourceSnapshot,state.renderProfile,records,state.renderOptions));
  syncTopics(model);updateStats();syncTimestamps();previewNav.refreshViewControls();documentSearch?.refresh();
  $('bottom-right').textContent='源码视图 · 预览按需更新';return;
 }
 const options=state.renderOptions,optionsKey=contentOptionsKey(),key=documentViewKey(topic,optionsKey);
 if(renderedKey===key&&positionMap?.source===sourceSnapshot){syncTopics(model);syncTimestamps();previewNav.showHistoryPreview();previewNav.followPreviewEdit();return;}
 documentSearch?.invalidate();previewNav.suspendScrollFollow();
 const context=JSON.stringify([state.view,state.renderProfile,optionsKey,state.documentId,state.draftId,state.session,mathTypeset.getGeneration(),topic?.key]);
 const reuse=ReportPreviewCommit.reusable(preview,model,positionMap,context===renderContext);
 const session=state.session,mode=state.view,profile=state.renderProfile;
 const isCurrent=()=>run===state.rendering&&session===state.session&&sourceSnapshot===state.md&&mode===state.view&&profile===state.renderProfile&&(options===state.renderOptions||optionsKey===contentOptionsKey())&&!state.visualFocused&&!previewEditor.isCaptionEditing();
 const view=await buildDocumentView(sourceSnapshot,{focus:topic?.key,isCurrent,reuse,reuseMath:context===renderContext});
 if(!view||!isCurrent())return;
 const anchor=previewNav.previewViewportAnchor(),staged=view.article;
 const reused=ReportPreviewCommit.commit(preview,staged,{resources:context===renderContext});renderContext=context;preview._sourceObjectCatalog=staged._sourceObjectCatalog;
 preview.dataset.hrsRenderProfile=staged.dataset.hrsRenderProfile;preview.dataset.hrsShowObjectNumbers=staged.dataset.hrsShowObjectNumbers;preview.dataset.hrsShowEquationNumbers=staged.dataset.hrsShowEquationNumbers;
 positionMap=view.map;pipeTableIndex=view.pipe;referenceRecords=view.references;mathRecords=view.math;state.renderErrors=view.errors;
 renderedKey=key;updateOutline(view.model,view.profile);syncTopics(view.model);updateStats();previewEditor.prepareVisualBlocks();syncTimestamps();previewNav.refreshViewControls();previewNav.restorePreviewViewport(anchor);
 previewNav.showHistoryPreview();previewNav.followPreviewEdit();previewImages?.committed();
 $('bottom-right').title=view.profile.diagnostics.map(d=>d.message).join('；');
 $('bottom-right').textContent=state.renderErrors.length?'⚠ '+state.renderErrors.length+' 处需要处理':view.profile.diagnostics.length?'⚠ '+view.profile.diagnostics.length+' 项工程输出提醒（文档检查可查看）':'离线渲染 · 无 CDN · '+preview.querySelectorAll('svg').length+' 个 SVG';
 $('preview-hint').textContent=state.view==='reading'?(topic?'只读 · 当前专题：'+topic.title:'只读阅读；图表可查看，引用可跳转'):topic?'当前专题：'+topic.title:'单击定位源码；双击正文或对象编辑';
 $('follow-scroll').closest('label').hidden=state.view!=='split';documentSearch?.refresh();
 preview._hrsRenderStats={...reused,milliseconds:performance.now()-began};
}
function buildTOC(headings){
 const toc=$('toc');
 if(!outlineView)outlineView=ReportOutline.attach(toc,{locate:heading=>previewNav.locateRange(heading,{origin:'toc'}),move:moveOutlineSection,editable:()=>state.view!=='reading',onError:error=>toast(error.message)});
 outlineView.render(headings,{source:state.md,sections:ReportSections.index(state.md,currentSourceMap()),documentKey:String(state.session)});
 if(!headings.length)toc.textContent='尚无 Markdown 标题';
}
async function moveOutlineSection(intent){
 if(state.view==='reading')return;
 if(state.saving)throw Error('正在保存，请稍后移动章节');
 previewEditor.commitFocusedVisual();if(state.md!==intent.source)throw Error('文稿已变化，请重新拖动');
 const model=documentModel(state.md),sections=ReportSections.index(state.md,model.map),topic=currentTopic(model);
 for(const start of [intent.from,intent.target]){
  const section=sections.find(item=>item.start===start);if(!section)throw Error('标题位置已变化');
  if(topic&&(section.start<topic.start||section.end>topic.end))throw Error('请返回全部专题后调整专题顺序');
 }
 const next=ReportSections.move(state.md,sections,intent.from,intent.target,intent.side);
 if(next===state.md)return;
 changed(next,'move-section');editor.focus();await render();toast('整节已移动，可撤销；编号按新顺序显示');
}

function currentSourceMap(){return positionMap?.source===state.md?positionMap:documentModel(state.md).map;}
function rebaseDisplayedRange(snapshot,range,raw){
 if(snapshot===state.md)return SourceMap.assertRange(state.md,range,raw,snapshot);
 let index=-1;for(let i=displayChanges.length-1;i>=0;i--)if(displayChanges[i].before===snapshot){index=i;break;}
 let next={...range},current=snapshot;
 if(index>=0)for(const change of displayChanges.slice(index)){
  if(change.before!==current)break;
  next=SourceMap.rebaseUnchanged(change.after,current,next,raw);current=change.after;
  if(current===state.md)return next;
 }
 return SourceMap.rebaseUnchanged(state.md,current,next,raw);
}
function currentBlockRange(block,map=null){
 if(!block?.isConnected)throw Error('原预览块已更新，请重新打开编辑');
 if(block._sourceDocument!==state.md){
  const oldStart=+block.dataset.start,next=rebaseDisplayedRange(block._sourceDocument,{start:oldStart,end:+block.dataset.end},block._sourceRaw);
  const record=(map||currentSourceMap()).at(next.start);
  if(!record||record.start!==next.start||record.type!==block.dataset.type)throw Error('该处的 Markdown 结构已变化，请等待预览刷新');
  block.dataset.start=String(next.start);block.dataset.end=String(next.end);block._sourceDocument=state.md;
  for(const target of block.querySelectorAll('[data-block-editor]'))if(target._listFrame){target._listFrame.start+=next.start-oldStart;target._listFrame.end+=next.start-oldStart;}
 }
 return SourceMap.assertRange(state.md,{start:+block.dataset.start,end:+block.dataset.end},block._sourceRaw,block._sourceDocument);
}
async function replaceInBlock(block,modifier){
 const {start,end}=currentBlockRange(block),old=state.md.slice(start,end);
 const next=modifier(old);if(typeof next!=='string')throw Error('修改结果不是文本');
 changed(state.md.slice(0,start)+next+state.md.slice(end));await render();
}

function toggleSidebar(force){
 state.sidebarCollapsed=typeof force==='boolean'?force:!state.sidebarCollapsed;
 document.querySelector('.shell')?.classList.toggle('sidebar-collapsed',state.sidebarCollapsed);
 const btn=$('btn-toggle-sidebar');
 if(btn){btn.setAttribute('aria-expanded',String(!state.sidebarCollapsed));btn.textContent=state.sidebarCollapsed?'展开侧栏':'侧栏';}
 previewNav.refreshViewControls();editor.requestMeasure();
}
function switchView(view){
 if(!['split','source','reading'].includes(view))return;
 previewNav.clearPreviewEdit();previewNav.suspendScrollFollow();
 if(state.visualFocused)previewEditor.commitFocusedVisual();
 editorChrome.clearHistoryFeedback();state.view=view;editorChrome.updateHistoryButtons();
 $('edit-layout').className='edit-layout '+view;
 document.querySelectorAll('.view-mode').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
 editor.requestMeasure();return render();
}
function selectPreviewObject(block){
 try{const range=currentBlockRange(block);return sourceActions?.selectRange({from:range.start,to:range.end},block);}
 catch{toast('预览正在更新，请稍候重新选择');scheduleRender();return null;}
}

function init(){
 window.HRSHost?.onClose(prepareWindowExit);
 window.HRSHost?.onCommand(command=>{if(command==='print')htmlExporter.printSnapshot();else if(command==='pdf')htmlExporter.exportPDF();});
 if(window.HRSHost){
  $('btn-pdf').querySelector('small').textContent='使用内置渲染内核，写入项目 output/';
  $('btn-print').querySelector('small').textContent='使用内置渲染内核打开系统打印对话框';
 }
 for(const [id,choices] of [['color-theme',ReportSettings.color_themes.choices],['render-profile',ReportSettings.render_profiles.choices]]){
  $(id).replaceChildren(...choices.map(item=>new Option(item.label,item.id)));
 }
 for(const label of document.querySelectorAll('[data-render-option-label]'))label.textContent=ReportSettings.render_options[label.dataset.renderOptionLabel].label;
 window.addEventListener('beforeunload',e=>{
  if(state.exitReady)return;
  editorChrome.commitSource();previewEditor.commitFocusedVisual();
  if(state.dirty||state.visualPending||state.saving){clearTimeout(debounceDraft);queueDraft();e.preventDefault();e.returnValue='';}
 });
 document.addEventListener('visibilitychange',()=>{if(document.hidden){editorChrome.commitSource();previewEditor.commitFocusedVisual();clearTimeout(debounceDraft);queueDraft();}});
 window.addEventListener('pagehide',()=>{
  if(state.exitReady){portableWindow?.leave(null);return;}
  editorChrome.commitSource();previewEditor.commitFocusedVisual();
  const payload=needsDraft()&&!state.saving&&state.draftId?{draft_id:state.draftId,document_id:state.documentId,template:state.template,base_revision:state.revision,seq:++state.draftSeq,markdown:state.md,render_profile:state.renderProfile,render_options:state.renderOptions,color_theme:state.colorTheme,...sourceTimestamps.payload()}:null;
  if(portableWindow?.leave(payload,state.draftSnapshot))return;
  if(!payload)return;
  try{navigator.sendBeacon('/api/draft',new Blob([JSON.stringify(payload)],{type:'application/json'}));}catch{}
 });
 const {EditorView,StateEffect}=SourceEditor.extensionAPI;
 editor.view.dispatch({effects:StateEffect.appendConfig.of(EditorView.updateListener.of(editorChrome.sourceHistoryInput))});
 editor.view.contentDOM.addEventListener('compositionstart',()=>{history.group=null;previewNav.clearPreviewEdit();queueMicrotask(editorChrome.updateHistoryButtons);});
 editor.addEventListener('compositionend',()=>{if(editor.view.compositionStarted)return;editorChrome.commitSource();editorChrome.updateHistoryButtons();});
 editor.view.contentDOM.addEventListener('beforeinput',event=>{const direction=event.inputType==='historyUndo'?-1:event.inputType==='historyRedo'?1:0;if(!direction)return;event.preventDefault();editorChrome.stepHistory(direction);});
 editor.addEventListener('keydown',e=>{if(e.key==='Tab'&&!e.isComposing&&!editor.view.compositionStarted){e.preventDefault();const top=editor.scrollTop,left=editor.scrollLeft;replaceSourceRange(editor.selectionStart,editor.selectionEnd,'    ','insert');editor.scrollTop=top;editor.scrollLeft=left;}});
 document.querySelectorAll('[data-view]').forEach(btn=>btn.addEventListener('click',()=>switchView(btn.dataset.view)));
 document.querySelectorAll('[data-insert]').forEach(btn=>{
  btn.addEventListener('mousedown',ev=>{previewEditor.syncPreviewSelection();ev.preventDefault();});
  btn.addEventListener('click',()=>{insertCommand(btn.dataset.insert);if(btn.closest('#heading-picker'))$('heading-picker').open=false;if(btn.closest('#list-picker'))$('list-picker').open=false;});
 });
 document.querySelectorAll('[data-list-style]').forEach(btn=>{btn.addEventListener('mousedown',e=>e.preventDefault());btn.addEventListener('click',()=>{referenceCommands.insertStyledList(btn.dataset.listStyle);$('list-picker').open=false;});});
 const highlighter=$('highlight-picker'),highMenu=highlighter.querySelector('.highlight-menu'),clear=highMenu.querySelector('[data-highlight-color="clear"]');
 for(const choice of ReportSettings.highlights.choices){
  const button=document.createElement('button'),swatch=document.createElement('i');button.className='tool';button.dataset.highlightColor=choice.id;button.setAttribute('role','menuitem');
  swatch.className='highlight-swatch';swatch.style.backgroundColor=choice.color;button.append(swatch,document.createTextNode(choice.label));highMenu.insertBefore(button,clear);
 }
 const placeHighlight=()=>{if(!highlighter.open)return;const rect=highlighter.querySelector('summary').getBoundingClientRect();highMenu.style.left=Math.max(8,Math.min(rect.left,innerWidth-highMenu.offsetWidth-8))+'px';highMenu.style.top=Math.max(8,Math.min(rect.bottom+5,innerHeight-highMenu.offsetHeight-8))+'px';};
 highlighter.addEventListener('toggle',placeHighlight);highlighter.querySelector('summary').addEventListener('mousedown',e=>e.preventDefault());
 window.addEventListener('resize',placeHighlight);document.addEventListener('scroll',placeHighlight,true);
 document.querySelectorAll('[data-highlight-color]').forEach(btn=>{btn.addEventListener('mousedown',e=>e.preventDefault());btn.addEventListener('click',()=>{referenceCommands.insertHighlight(btn.dataset.highlightColor);$('highlight-picker').open=false;});});
 document.addEventListener('click',e=>{if(!$('highlight-picker').contains(e.target))$('highlight-picker').open=false;});
 document.addEventListener('keydown',e=>{if(e.key==='Escape')$('highlight-picker').open=false;});
 const listPicker=$('list-picker'),listMenu=$('list-menu');
 listPicker.addEventListener('toggle',()=>{if(!listPicker.open)return;const rect=listPicker.querySelector('summary').getBoundingClientRect();listMenu.style.left=Math.max(8,Math.min(rect.left,innerWidth-230))+'px';listMenu.style.top=Math.max(8,Math.min(innerHeight-235,rect.bottom+5))+'px';});
 document.addEventListener('click',e=>{if(!listPicker.contains(e.target))listPicker.open=false;});
 document.addEventListener('keydown',e=>{if(e.key==='Escape')listPicker.open=false;});
 const headingPicker=$('heading-picker'),headingMenu=$('heading-menu');
 headingPicker.addEventListener('toggle',()=>{if(!headingPicker.open)return;const box=headingPicker.querySelector('summary').getBoundingClientRect();headingMenu.style.left=Math.max(8,Math.min(box.left,innerWidth-264))+'px';headingMenu.style.top=Math.max(8,Math.min(innerHeight-245,box.bottom+5))+'px';});
 document.addEventListener('click',event=>{if(!headingPicker.contains(event.target))headingPicker.open=false;});
 document.addEventListener('keydown',event=>{if(event.key==='Escape')headingPicker.open=false;});
 editorChrome.initTopMenus();editorChrome.initToolPickers();
 $('btn-snippets').onclick=()=>referenceCommands.insertTextSnippet().catch(error=>toast(error.message));
 document.addEventListener('keydown',event=>{if(event.ctrlKey&&event.altKey&&event.code==='KeyQ'&&$('modal-layer').hidden){event.preventDefault();referenceCommands.insertTextSnippet().catch(error=>toast(error.message));}});
 for(const [id,direction] of [['btn-undo',-1],['btn-redo',1]]){
  const button=$(id);button.addEventListener('mousedown',event=>{if(event.button===0&&editor.hasFocus())event.preventDefault();});button.addEventListener('click',()=>editorChrome.stepHistory(direction));
 }
 $('btn-save').addEventListener('click',()=>projectLifecycle.save(true).then(()=>toast('正式保存成功')).catch(e=>toast('保存失败：'+e.message)));
 $('btn-project-open').addEventListener('click',projectLifecycle.openProjectFolder);
 $('btn-markdown-open').addEventListener('click',projectLifecycle.openMarkdownFile);
 $('btn-markdown-project').addEventListener('click',()=>projectLifecycle.markdownToProject().catch(error=>toast('另存工程失败：'+error.message)));
 $('btn-project-migrate').addEventListener('click',()=>projectLifecycle.migrateProject().catch(e=>toast('项目迁移失败：'+e.message)));
 $('btn-new').addEventListener('click',projectLifecycle.newDocument);
 $('btn-recent').addEventListener('click',projectLifecycle.refreshRecent);
 $('btn-export').addEventListener('click',htmlExporter.exportFile);
 $('btn-export-word').addEventListener('click',async()=>{
  await presentationWait;
  if(state.markdownFile){try{if(!await projectLifecycle.ensureAttachmentProject())return;}catch(error){toast(error.message);return;}}
  if(state.renderProfile==='free'){try{await projectLifecycle.prepareReportWorkspace();}catch(e){toast('准备工程报告失败：'+e.message);}return;}
  if(state.saving)return toast('保存中，请稍后导出');
  editorChrome.commitSource();previewEditor.commitFocusedVisual();
  try{
   if(!await projectLifecycle.ensureProjectForExport())return;
   const exportSession=state.session;
   await ReportWordExport.open({api,modal:editorChrome.modal,toast,validate:checkUI.validateCurrent,getRequest:()=>{editorChrome.commitSource();previewEditor.commitFocusedVisual();return htmlExporter.exportRequest(state.md);},onExportNotices:notices=>{
    if(exportSession!==state.session)return;
    state.wordExportNotices=Array.isArray(notices)?notices:[];
    if(state.wordExportNotices.length){$('problems-panel').hidden=false;checkUI.markCheckPending();checkUI.refreshDocumentCheck(false);}
    else if(!$('problems-panel').hidden)checkUI.refreshDocumentCheck(false);
   }});
  }catch(error){toast('Word 导出失败：'+error.message);}
 });
 $('btn-workspace-check').onclick=checkUI.validateCurrent;
 $('btn-prepare-report').onclick=()=>projectLifecycle.prepareReportWorkspace({force:true}).catch(e=>toast('准备工程预览失败：'+e.message));
 $('btn-workspace-sync').onclick=()=>projectLifecycle.syncReportOrigin().catch(e=>toast('同步未完成：'+e.message));
 $('btn-workspace-save').onclick=()=>projectLifecycle.saveReportIndependent().catch(e=>toast(e.message));
 $('btn-workspace-archive').onclick=()=>projectLifecycle.manageCurrentReport('archive').catch(e=>toast(e.message));
 $('btn-workspace-trash').onclick=()=>projectLifecycle.manageCurrentReport('trash').catch(e=>toast(e.message));
 $('btn-workspace-export').onclick=()=>$('btn-export-word').click();
 $('btn-workspace-return').onclick=()=>projectLifecycle.returnToReportOrigin().catch(e=>toast('返回未完成：'+e.message));
 $('btn-pdf').addEventListener('click',htmlExporter.exportPDF);
 $('btn-print').addEventListener('click',htmlExporter.printSnapshot);
 $('btn-exit').addEventListener('click',saveDraftAndExit);
 $('btn-rebuild-toc').addEventListener('click',()=>render());
 $('btn-toggle-sidebar')?.addEventListener('click',()=>toggleSidebar());
 $('btn-validate').addEventListener('click',checkUI.validateCurrent);
 const toolsGroup=document.querySelector('.tools-group');
 if(toolsGroup){
  const updateToolsScroll=()=>{const max=toolsGroup.scrollWidth-toolsGroup.clientWidth;toolsGroup.classList.toggle('has-scroll-left',max>2&&toolsGroup.scrollLeft>2);toolsGroup.classList.toggle('has-scroll-right',max>2&&toolsGroup.scrollLeft<max-2);};
  toolsGroup.addEventListener('scroll',updateToolsScroll,{passive:true});
  if(typeof ResizeObserver==='function')new ResizeObserver(updateToolsScroll).observe(toolsGroup);
  updateToolsScroll();
 }
 $('btn-ack-word-notices').addEventListener('click',checkUI.acknowledgeWordNotices);
 $('btn-problems-close').addEventListener('click',checkUI.closeDocumentCheck);
 $('btn-import').addEventListener('click',projectLifecycle.importLocalFile);
 $('btn-import-word').addEventListener('click',projectLifecycle.importWordFile);
 $('file-import').addEventListener('change',async e=>{const f=e.target.files[0];if(f)await projectLifecycle.importFile(f);e.target.value='';});
 $('file-image').addEventListener('change',async e=>{
  const files=[...e.target.files];e.target.value='';if(!files.length)return;
  const svgs=files.filter(file=>file.name.toLowerCase().endsWith('.svg')),pdfs=files.filter(file=>file.name.toLowerCase().endsWith('.pdf'));
  if(svgs.length>1||pdfs.length>1||svgs.length&&pdfs.length)return toast('每次只能选一个 SVG 或 PDF 原件');
  const primary=svgs[0]||pdfs[0]||files[0];
  if(files.length>1&&!svgs.length&&!pdfs.length)return toast('一次导入一张图片，或将 SVG/PDF 和关联图片一起选中');
  if(pdfs.length&&files.length>1&&(files.length!==2||files.filter(f=>f!==primary)[0].name.toLowerCase().endsWith('.png')===false))
   return toast('PDF 可同时选择一张 PNG 备用预览；其他文件请分别导入');
  await figureDialogs.insertImage(primary,files.filter(file=>file!==primary));
 });
 $('btn-paste-graphic').addEventListener('mousedown',event=>event.preventDefault());
 $('btn-paste-graphic').addEventListener('click',()=>{if(!referenceCommands.sourceEditRequested())figureDialogs.pasteNativeGraphic({manual:true});});
 editor.addEventListener('paste',figureDialogs.handleGraphicsPaste);
 document.addEventListener('paste',event=>{
  if(state.view==='reading'||editor.hasFocus()||!$('modal-layer').hidden||document.activeElement?.isContentEditable)return;
  figureDialogs.handleGraphicsPaste(event);
 });
 document.addEventListener('keydown',e=>{
  if(!$('modal-layer').hidden||ReportDialogs.isOpen())return;
  if(state.exiting||projectLifecycle.isWorkspaceBusy()||operations.editing){e.preventDefault();return;}
  if((e.ctrlKey||e.metaKey)&&e.altKey&&e.key.toLowerCase()==='m'&&editor.hasFocus()){e.preventDefault();referenceCommands.insertInlineMath();return;}
  if((e.ctrlKey||e.metaKey)&&!e.altKey&&e.key==='\\'){e.preventDefault();toggleSidebar();return;}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();projectLifecycle.save(true).catch(err=>toast('保存失败：'+err.message));}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='e'){e.preventDefault();htmlExporter.exportFile();}
  const active=document.activeElement,ownsDocumentUndo=editor.hasFocus()||!(active?.isContentEditable||active?.closest('input,textarea,select'));
  const direction=editorChrome.historyKey(e);
  if(direction&&ownsDocumentUndo&&state.view!=='reading'&&!editor.view.compositionStarted){e.preventDefault();editorChrome.stepHistory(direction);}
  if((e.ctrlKey||e.metaKey)&&['b','i'].includes(e.key.toLowerCase())&&editor.hasFocus()){e.preventDefault();insertCommand(e.key.toLowerCase()==='b'?'bold':'italic');}
 });
 $('render-profile').addEventListener('change',async()=>{
  const previous=state.renderProfile,selected=$('render-profile').value,session=state.session;
  try{editorChrome.commitSource();previewEditor.commitFocusedVisual();const options=selected==='free'&&!state.hasNumberPreference?ReportProfile.newOptions('free'):state.renderOptions;await persistPresentation({render_profile:selected,render_options:options},async()=>{state.renderOptions=options;state.renderProfile=selected;syncRenderControls();checkUI.scheduleDocumentCheck();await render();await queueDraft();});}
  catch(error){if(session===state.session){$('render-profile').value=previous;toast(error.message);}}
 });
 $('color-theme').addEventListener('change',async()=>{
  const previous=state.colorTheme,session=state.session;
  try{const selected=ReportTheme.normalize($('color-theme').value);await persistPresentation({color_theme:selected},async()=>{await setColorTheme(selected);await queueDraft();});}
  catch(error){if(session===state.session){await setColorTheme(previous);try{await persistPresentation({color_theme:previous});}catch(rollback){toast(error.message+'；恢复配色设置失败：'+rollback.message);return;}toast(error.message);}}
 });
 for(const [control,option] of RENDER_CONTROLS)$(control).addEventListener('change',async()=>{
  editorChrome.commitSource();previewEditor.commitFocusedVisual();
  const previous=state.renderOptions,session=state.session;state.renderOptions={...state.renderOptions,[option]:$(control).checked};
  state.hasNumberPreference=true;
  try{await persistPresentation({},async()=>{if(option==='show_timestamps')syncTimestamps({preserveScroll:true});else await render();await queueDraft();});}
  catch(error){if(session===state.session){state.renderOptions=previous;syncRenderControls();toast(error.message);}}
 });
 previewImages=ReportPreviewImages.attach({preview,scroller:preview.closest('.page-scroll'),capture:previewNav.previewViewportAnchor,restore:previewNav.restorePreviewViewport});
 $('topic-select').onchange=async()=>{try{editorChrome.commitSource();previewEditor.commitFocusedVisual();const model=documentModel(state.md),topic=model.notebook.topics.find(t=>t.key===$('topic-select').value);focusTopic(topic,model);await render();if(topic)await previewNav.locateRange({start:topic.start,end:topic.start},{origin:'reference'});else preview.closest('.page-scroll').scrollTop=0;}catch(error){toast(error.message);}};
 previewNav.initScrollFollow();previewEditor.bindPreview();
 objectNav=ReportObjectNavigation.attach({$,state,locate:range=>previewNav.locateRange(range,{origin:'reference'}),toast});
 documentHistory=ReportDocumentHistory.attach({
  $,state,api,operations,toast,modal:opts=>editorChrome.modal(opts),finishDraftWrites,
  commit:()=>{editorChrome.commitSource();previewEditor.commitFocusedVisual();},
  reload:expectedRevision=>projectLifecycle.load(state.documentId,state.template,{recover:false,expectedRevision}),
  restore:async md=>{focusTopic(null);sourceProjection.set(null);changed(md,'restore-history');await render();}
 });
 documentSearch=ReportDocumentSearch.attach({
  panel:$('document-search'),editor,preview,
  getSource:()=>state.md,getView:()=>state.view,onError:msg=>toast(msg),
  getRange:scope=>scope==='topic'?(topicFocus&&currentTopic(documentModel(state.md))):{start:0,end:state.md.length},
  canReplace:()=>state.view!=='reading'&&!state.saving&&!operations.editing,
  replace:async({source,matches,text,all,range,scope})=>{
   previewEditor.commitFocusedVisual();if(state.md!==source||state.saving||state.view==='reading'||operations.editing)throw Error('文稿或编辑状态已变化，请重新查找');
   if(matches.some(m=>m.start<range.start||m.end>range.end))throw Error('替换超出选定范围');
   if(scope==='all'&&topicFocus)focusTopic(null);
   const changes=matches.map(m=>({from:m.start,to:m.end,insert:text}));
   applySourceChanges(changes,{anchor:matches[0].start+text.length},all?'replace-all':'replace');await render();
  },
  canOpen:()=>!state.exiting&&$('modal-layer').hidden&&!ReportDialogs.isOpen()&&$('reader-overlay').hidden,
  prepare:async scope=>{
   previewEditor.commitFocusedVisual();previewNav.suspendScrollFollow();
   if(scope==='source'&&state.view==='reading'||scope==='preview'&&state.view==='source')await switchView('split');
   if(scope==='preview'&&topicFocus){focusTopic(null);await render();}
   if(positionMap?.source!==state.md)await render();
  },
  revealSource:match=>previewNav.locateRange(match,{origin:'reference'})
 });
 const ready=Promise.all([api('/api/health').then(identity=>{const badge=$('release-badge');badge.textContent=identity.release;badge.title='HTML Report Studio '+identity.release+' · 独立 Word beta';}),projectLifecycle.load('new','engineering')]).then(()=>projectLifecycle.promptRecovery());
 if(new URLSearchParams(location.search).get('programmatic')==='1'){
  let busy=false;
  window.ReportStudioProgrammatic=Object.freeze({
   schema:'hrs-programmatic-v1',
   check:async({renderProfile=state.renderProfile,renderOptions=state.renderOptions,acceptNumberedHeadings=false,expectSourceSha256}={})=>{await ready;if(busy||projectLifecycle.isWorkspaceBusy()||operations.editing)throw Error('Programmatic operation in progress');busy=true;try{const source=state.md;if(expectSourceSha256&&expectSourceSha256!==await ReportExportArchive.hash(new TextEncoder().encode(source)))throw Error('STALE_SNAPSHOT');return await checkUI.preflightCurrent(source,renderProfile,{...renderOptions,acceptNumberedHeadings:Boolean(acceptNumberedHeadings||renderOptions?.acceptNumberedHeadings)});}finally{busy=false;}},
   topics:async()=>{await ready;if(busy||projectLifecycle.isWorkspaceBusy()||operations.editing)throw Error('工作页正在切换，请稍候');const source=state.md,model=documentModel(source),documentId=state.documentId,revision=state.revision;return {documentId,revision,sourceSha256:await ReportExportArchive.hash(new TextEncoder().encode(source)),topics:model.notebook.topics.map(t=>({...t}))};},
   exportModules:async(keys,preferences={quality:'original'})=>{await ready;if(busy||projectLifecycle.isWorkspaceBusy()||operations.editing)throw Error('Programmatic operation in progress');busy=true;try{if(preferences.expectSourceSha256!==await ReportExportArchive.hash(new TextEncoder().encode(state.md)))throw Error('专题源快照已变化，请重新取得专题列表');return await htmlExporter.exportModules(keys,preferences);}finally{busy=false;}},
   ready:()=>ready,
   open:async id=>{await ready;if(busy||projectLifecycle.isWorkspaceBusy()||operations.editing)throw Error('Programmatic operation in progress');busy=true;try{await projectLifecycle.load(id,'engineering',{recover:false});return {documentId:state.documentId,revision:state.revision};}finally{busy=false;}},
   exportHTML:async preferences=>{await ready;if(busy||projectLifecycle.isWorkspaceBusy()||operations.editing)throw Error('Programmatic operation in progress');busy=true;try{return await htmlExporter.buildExport(preferences);}finally{busy=false;}}
  });
 }
 portableWindow?.start();
}
init();
})();
