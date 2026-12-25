/* Offline single-file HTML, multi-topic module ZIP, PDF export, print snapshot, and asset housekeeping UI. */
(function(root){
'use strict';

const formatBytes=size=>size<1024?size+' B':size<1024*1024?(size/1024).toFixed(1)+' KiB':(size/(1024*1024)).toFixed(2)+' MiB';
const EXTERNAL_CSS_TOKEN=/(?:@import\b|expression\s*\(|url\s*\()/i;

function printHeaderCSS(title){
 const clean=String(title||'').replace(/[\x00-\x1f\x7f]+/g,' ').replace(/\s+/g,' ').trim();
 if(!clean||EXTERNAL_CSS_TOKEN.test(clean)||/<\/?style/i.test(clean))return '';
 const clipped=clean.length>45?clean.slice(0,44)+'…':clean;
 const escaped=clipped.replace(/\\/g,'\\\\').replace(/"/g,'\\"');
 return '@media print{@page{@top-right{content:"'+escaped+'";font-family:"Segoe UI","Microsoft YaHei","PingFang SC",Arial,sans-serif;font-size:8.5pt;color:#66758b;vertical-align:bottom;padding-bottom:3mm}}}';
}

function isWidePrintTable(table){
 if(!table)return false;
 const rows=[...table.rows];if(!rows.length)return false;
 const colWidths=[];
 for(const row of rows){
  let col=0;
  for(const cell of row.cells){
   const span=Math.max(1,cell.colSpan||1);
   const text=(cell.textContent||'').replace(/\s+/g,' ').trim();
   let units=0;for(const ch of text)units+=ch.codePointAt(0)>0x7f?2:1;
   const perCol=Math.min(32,Math.ceil(units/span));
   for(let i=0;i<span;i++){colWidths[col+i]=Math.max(colWidths[col+i]||0,perCol);}
   col+=span;
  }
 }
 const cols=colWidths.length;
 if(cols>=8)return true;
 if(cols<6)return false;
 return colWidths.reduce((sum,w)=>sum+Math.max(6,w),0)>=72;
}

function imageAssetName(img){
 const src=img.getAttribute('src')||'';
 let path=null;
 try{if(src.startsWith('/assets/'))path=root.ReportAssetPaths.normalize(decodeURIComponent(src.slice(1).split('?')[0]));}catch{}
 return path?path.slice(7):null;
}

function displayedAssetNames(article){
 const found=[];
 for(const img of article.querySelectorAll('img')){
  const name=imageAssetName(img);if(name)found.push(name);
 }
 return [...new Set(found)].sort();
}

function figureWidthMm(img){
 const group=img.closest('.image-group-grid');
 const count=group?Number(group.style.getPropertyValue('--group-columns'))||2:1;
 return group?Math.max(32,(160-(count-1)*4)/count):160;
}

function downloadBlob(blob,filename){
 const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;
 document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),20000);
}

function create(ctx){
 const {$,state,preview,api,sourceTimestamps,escapeHTML,stylesheets}=ctx;
 let exportPreferences={quality:'standard',sourceMode:'recompilable',includePdfOriginals:false};
 let lastExportStats=null,lastExportRequest=null;
 let acceptedHeadingSnapshot=null,activeHeadingAcceptance=false;

 function exportRequest(md,mode='recompilable',includePdfOriginals=false,article=preview){
  return {
   markdown:md,document_id:state.documentId,draft_id:state.draftId,
   revision:state.revision,template:state.template,render_profile:state.renderProfile,render_options:state.renderOptions,
   ...sourceTimestamps.payload(),accept_numbered_headings:activeHeadingAcceptance,source_mode:mode,
   ...(mode==='reading'?{display_assets:[...new Set([...displayedAssetNames(article),...(includePdfOriginals?[...article.querySelectorAll('[data-pdf-asset]')].map(e=>e.dataset.pdfAsset):[])])]}:{})
  };
 }

 async function buildExportCurrent(preferences,exportSource=state.md){
  const archive=root.ReportExportArchive,rendition=root.ReportExportRendition;
  if(!archive||!rendition)throw Error('本地导出模块缺失');
  const options=archive.options(preferences);
  ctx.commitSource();ctx.commitFocusedVisual();
  const freeze={md:state.md,exportSource,docId:state.documentId,draftId:state.draftId,revision:state.revision,session:state.session,renderProfile:state.renderProfile,renderOptions:JSON.stringify(state.renderOptions),colorTheme:state.colorTheme};
  const exportView=await ctx.buildDocumentView(exportSource,{isCurrent:()=>state.md===freeze.md&&state.session===freeze.session});
  if(!exportView)throw Error('文稿已变化，请重新导出');
  if(exportView.errors.length)throw Error('存在渲染失败，暂不导出：'+exportView.errors.join('；').slice(0,170));
  const requireSame=()=>{
   if(state.md!==freeze.md||state.documentId!==freeze.docId||state.draftId!==freeze.draftId||state.session!==freeze.session||state.revision!==freeze.revision||state.renderProfile!==freeze.renderProfile||JSON.stringify(state.renderOptions)!==freeze.renderOptions||state.colorTheme!==freeze.colorTheme)
    throw Error('导出过程中工作文稿已变化，请重新导出');
  };
  requireSame();
  const fileLinks=new Set();
  for(const link of exportView.article.querySelectorAll('a[href]')){
   const href=link.getAttribute('href');
   if(root.ReportLinks.isExportFileLink(href))fileLinks.add(href);
  }
  const preflight=await api('/api/export-preflight','POST',{...exportRequest(freeze.exportSource,options.sourceMode,options.includePdfOriginals,exportView.article),file_links:[...fileLinks]});
  const expectedNames=Object.keys(preflight.files).sort();
  const assets={};let sourceBytes=0,displayBytes=0,generated=0,belowTarget=0;
  for(const name of expectedNames){
   const url='/assets/'+encodeURIComponent(name)+'?document_id='+encodeURIComponent(freeze.docId)+'&draft_id='+encodeURIComponent(freeze.draftId);
   const response=await fetch(url,{cache:'no-store'});
   if(!response.ok)throw Error('导出原始资源读取失败：assets/'+name);
   const bytes=new Uint8Array(await response.arrayBuffer());
   if(bytes.length!==preflight.files[name].bytes||await archive.hash(bytes)!==preflight.files[name].sha256)
    throw Error('资源在导出过程中变化或校验失败：assets/'+name);
   assets[name]={bytes,role:/\.(?:emf|pdf)$/i.test(name)?'source':'display'};
   sourceBytes+=bytes.length;
  }
  requireSame();
  const clone=exportView.article.cloneNode(true);
  if(state.renderProfile==='free'){
   const notebook=exportView.model.notebook;
   clone.dataset.hrsNotebookTopics=JSON.stringify(notebook.topics.map(({key,title})=>({key,title})));
   let key=notebook.topics[0]?.key||'';
   for(const block of clone.children){
    if(block.hasAttribute('data-start'))key=notebook.at(Number(block.dataset.start)).key;
    if(block.classList.contains('doc-block')||block.classList.contains('hrs-blank-space'))block.dataset.hrsTopicKey=key;
   }
  }
  root.ReportTimestamps.paint(clone,preflight.block_timestamps,state.renderOptions.show_timestamps);
  root.ReportMermaid.freezeTheme(clone,{liveTheme:true});
  clone.querySelectorAll('input[type="checkbox"]').forEach(input=>{input.disabled=true;});
  clone.dataset.hrsTaskSnapshot=preflight.markdown_sha256;
  const taskOutputs=clone.querySelectorAll('.hrs-task-checkbox');
  exportView.article.querySelectorAll('.hrs-task-checkbox').forEach((input,index)=>{const output=taskOutputs[index];if(output)output.dataset.hrsTaskKey=String(input._taskRange.start);});
  clone.dataset.hrsRenderProfile=state.renderProfile;
  clone.querySelectorAll('[data-table-edit],[data-table-convert]').forEach(button=>button.remove());
  root.ReportLinks.decorate(clone,new Set(preflight.text_only_file_links));
  for(const wrap of clone.querySelectorAll('.report-table-wrap')){
   const view=wrap.querySelector('.hrs-table-source'),table=wrap.querySelector('.hrs-table-rendered');
   if(view)view.hidden=true;if(table)table.hidden=false;
   const button=wrap.querySelector('[data-table-toggle]');if(button){button.textContent='查看 MD';button.setAttribute('aria-pressed','false');}
   wrap.classList.toggle('hrs-print-landscape',isWidePrintTable(wrap.querySelector('table')));
  }
  clone.removeAttribute('id');clone.querySelectorAll('[contenteditable]').forEach(e=>e.removeAttribute('contenteditable'));
  clone.querySelectorAll('.chart-note').forEach(e=>e.remove());
  clone.querySelectorAll('[data-block-editor]').forEach(e=>e.removeAttribute('data-block-editor'));
  const pdfOriginals={};
  clone.querySelectorAll('a[data-figure-source]').forEach(link=>{
   const name=link.dataset.pdfAsset;
   if(options.includePdfOriginals&&assets[name]){
    if(options.sourceMode==='reading')pdfOriginals[name]={base64:archive.bytesToBase64(assets[name].bytes),bytes:assets[name].bytes.length,sha256:preflight.files[name].sha256};
    link.removeAttribute('href');link.removeAttribute('target');link.setAttribute('role','button');link.tabIndex=0;link.textContent='PDF ↗';link.title='打开这张图的原始 PDF';link.classList.add('figure-source-chip');
   }else link.remove();
  });
  clone.querySelectorAll('[data-pdf-asset]').forEach(e=>{if(!options.includePdfOriginals||!assets[e.dataset.pdfAsset])e.removeAttribute('data-pdf-asset');});
  clone.querySelectorAll('.navigation-highlight,.preview-object-selected').forEach(e=>e.classList.remove('navigation-highlight','preview-object-selected'));
  clone.querySelectorAll('.hrs-code-copy').forEach(e=>e.remove());
  clone.querySelectorAll('[data-cell-row]').forEach(e=>{e.removeAttribute('data-cell-row');e.removeAttribute('data-cell-col');});
  clone.querySelectorAll('[data-map-index]').forEach(e=>e.removeAttribute('data-map-index'));
  clone.querySelectorAll('.preview-text-editor').forEach(e=>{e.classList.remove('preview-text-editor');e.removeAttribute('tabindex');e.removeAttribute('title');e.removeAttribute('data-block-editor');});
  clone.querySelectorAll('[data-xref-raw]').forEach(e=>{e.removeAttribute('data-xref-raw');e.removeAttribute('data-xref-kind');e.removeAttribute('data-xref-target');e.removeAttribute('title');});
  clone.querySelectorAll('.doc-block').forEach(e=>{e.removeAttribute('id');e.removeAttribute('title');e.removeAttribute('tabindex');e.removeAttribute('data-start');e.removeAttribute('data-end');e.removeAttribute('data-type');e.removeAttribute('data-editable');});
  let headingCount=0;
  clone.querySelectorAll('h1,h2,h3,h4,h5,h6').forEach(h=>{if(!h.id)h.id='hrs-section-'+(++headingCount);});
  clone.querySelectorAll('[data-math-id]').forEach(e=>{e.removeAttribute('data-math-id');e.removeAttribute('data-tex');e.removeAttribute('data-display');e.removeAttribute('data-raw');e.removeAttribute('title');});
  clone.querySelectorAll('[data-mermaid],[data-hrs-mermaid]').forEach(e=>{e.removeAttribute('data-mermaid');e.removeAttribute('data-hrs-mermaid');});
  const allImages=[...clone.querySelectorAll('img')],counts={};
  for(const img of allImages){
   const src=img.getAttribute('src'),name=imageAssetName(img);
   if(!name||!assets[name])throw Error('存在无法离线嵌入的图片：'+src);
   counts[name]=(counts[name]||0)+1;
  }
  const domRefs={},domCandidates=[],renditionCache=new Map();
  for(const img of allImages){
   const name=imageAssetName(img);
   const original=assets[name].bytes,physicalWidth=figureWidthMm(img),key=preflight.files[name].sha256+'|'+name.split('.').at(-1).toLowerCase()+'|'+physicalWidth+'|'+options.quality;
   let output=renditionCache.get(key);
   if(!output){
    const rendered=await rendition.rendition(original,name,physicalWidth,options);
    output={src:'data:'+rendered.mime+';base64,'+archive.bytesToBase64(rendered.bytes),size:rendered.bytes.length,modified:rendered.modified,belowTarget:rendered.belowTarget};
    renditionCache.set(key,output);
   }
   if(output.modified)generated++;
   if(output.belowTarget)belowTarget++;
   img.classList.remove('hrs-image-pending');img.setAttribute('src',output.src);
   if(options.sourceMode==='recompilable'&&counts[name]===1&&!output.modified)
    domCandidates.push({img,name,id:'sha256:'+preflight.files[name].sha256});
   displayBytes+=output.size;
  }
  const digestCounts={};
  for(const ref of domCandidates)digestCounts[ref.id]=(digestCounts[ref.id]||0)+1;
  for(const ref of domCandidates)if(digestCounts[ref.id]===1){ref.img.setAttribute('data-report-blob',ref.id);domRefs[ref.name]=ref.id;}
  if([...clone.querySelectorAll('.markdown-math')].some(node=>!node.querySelector(':scope > svg')))
   throw Error('部分公式没有生成 SVG');
  const loadCSS=async path=>{const response=await fetch(path,{cache:'no-store'});if(!response.ok)throw Error('无法读取共享离线样式：'+path);return response.text();};
  const css=await loadCSS(stylesheets.print);
  const palettes=await Promise.all(root.ReportSettings.color_themes.choices.map(async({id})=>[id,await loadCSS(root.ReportTheme.path(id))]));
  const colorCSS=root.ReportTheme.offlineStyles(Object.fromEntries(palettes));
  const designCSS=await loadCSS(stylesheets.designTokens);
  const surfaceCSS=await loadCSS(stylesheets.surfaceComponents);
  const readerStyle=await fetch(stylesheets.reader,{cache:'no-store'});
  if(!readerStyle.ok)throw Error('离线阅读样式缺失，无法导出');
  const readerCSS=await readerStyle.text();
  const readerScript=await fetch(stylesheets.readerRuntime,{cache:'no-store'});
  if(!readerScript.ok)throw Error('离线阅读模块缺失，无法导出');
  const readerJS=await readerScript.text();
  const title=(exportView.headings[0]?.text||'离线技术报告').replace(/<[^>]+>/g,'');
  const printHeader=printHeaderCSS(title);
  const payload=await archive.buildArchive({
   md:freeze.exportSource,assetRecords:assets,domRefs,opts:options,
   template:state.template,theme:state.theme,renderProfile:state.renderProfile,renderOptions:state.renderOptions,
   colorTheme:state.colorTheme,blockTimestamps:preflight.block_timestamps,savedMd:state.savedMd,projectRevision:state.revision
  });
  const source=archive.safeJson(payload),pdfData=Object.keys(pdfOriginals).length?'<script type="application/json" id="hrs-pdf-originals">'+archive.safeJson(pdfOriginals)+'</script>':'';
  const notebookAttribute=clone.dataset.hrsNotebookTopics?' data-hrs-notebook-topics="'+escapeHTML(clone.dataset.hrsNotebookTopics)+'"':'';
  const html='<!doctype html>\n<!-- HRS render-profile: '+state.renderProfile+' -->\n<html lang="zh-CN" data-hrs-offline-themes="1" data-hrs-render-profile="'+state.renderProfile+'" data-hrs-color-theme="'+state.colorTheme+'"><head><meta charset="utf-8"><meta name="hrs-render-profile" content="'+state.renderProfile+'"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escapeHTML(title)+'</title><style>'+colorCSS+'\n'+css+(printHeader?'\n'+printHeader:'')+'\n'+readerCSS+'\n'+designCSS+'\n'+surfaceCSS+'</style></head>\n<body class="theme-'+escapeHTML(state.theme)+' hrs-profile-'+state.renderProfile+'" data-render-profile="'+state.renderProfile+'"><main data-hrs-reader-root="1" data-hrs-render-profile="'+state.renderProfile+'" data-hrs-show-timestamps="'+(clone.dataset.hrsShowTimestamps||'0')+'" data-hrs-task-snapshot="'+preflight.markdown_sha256+'" data-hrs-show-object-numbers="'+(clone.dataset.hrsShowObjectNumbers||'1')+'" data-hrs-show-equation-numbers="'+(clone.dataset.hrsShowEquationNumbers||'0')+'"'+notebookAttribute+'>'+clone.innerHTML+'</main><footer class="report-footer"></footer><script type="application/json" id="report-source">'+source+'</script>'+pdfData+'<script id="hrs-reader-runtime">'+readerJS+'</script></body></html>';
  const totalBytes=new TextEncoder().encode(html).byteLength;
  if(totalBytes>archive.MAX_HTML)throw Error('导出 HTML 超过 36 MiB 兼容上限。请改用纯阅读或较低图像质量，完整工程可单独备份');
  requireSame();
  const assetHashes=Object.fromEntries(expectedNames.map(name=>[name,preflight.files[name].sha256]));
  await api('/api/export-verify','POST',{...exportRequest(freeze.exportSource,options.sourceMode,options.includePdfOriginals,exportView.article),asset_hashes:assetHashes,markdown_sha256:preflight.markdown_sha256});
  requireSame();
  lastExportStats={originalBytes:sourceBytes,displayBytes,totalBytes,generated,belowTarget,assets:expectedNames.length,quality:options.quality,sourceMode:options.sourceMode};
  lastExportRequest={...exportRequest(freeze.exportSource,options.sourceMode,options.includePdfOriginals,exportView.article),asset_hashes:assetHashes,markdown_sha256:preflight.markdown_sha256,quality:options.quality};
  return html;
 }

 async function buildExport(preferences={quality:'standard',sourceMode:'reading'}){
  await ctx.getPresentationWait();
  ctx.commitSource();ctx.commitFocusedVisual();await ctx.finishDraftWrites();
  const previous=state.renderProfile,previousOptions=state.renderOptions,active=root.ReportProfile.normalize(preferences.renderProfile??previous);
  state.renderProfile=active;state.renderOptions=root.ReportProfile.normalizeOptions(preferences.renderOptions??previousOptions);
  try{
   ctx.commitSource();ctx.commitFocusedVisual();
   const source=state.md,session=state.session;
   if(preferences.topicKey&&active!=='free')throw Error('专题分册只适用于自由笔记');
   if(preferences.topicKey&&preferences.expectSourceSha256!==await root.ReportExportArchive.hash(new TextEncoder().encode(source)))throw Error('专题源快照已变化，请重新取得专题列表');
   const exportSource=preferences.topicKey?ctx.documentModel(source).notebook.extract(preferences.topicKey).markdown:source;
   const reply=await ctx.preflightCurrent(exportSource,active,state.renderOptions);
   const errors=reply.diagnostics.filter(d=>d.severity==='error');
   if(errors.length){await ctx.validateCurrent();throw Error('工程输出已阻止：'+errors[0].message);}
   activeHeadingAcceptance=preferences.acceptNumberedHeadings===true;
   if(reply.diagnostics.some(d=>d.code==='HEADING_SOURCE_PREFIX')&&!activeHeadingAcceptance){
    if(new URLSearchParams(location.search).get('programmatic')==='1')throw Error('HEADING_SOURCE_PREFIX：程序化导出须显式接受本次手工章号提醒');
    if(acceptedHeadingSnapshot!==source){
     const ok=await root.ReportDialogs.confirm('标题中存在手工章号。输出会自动编号，请先核对，避免重复编号。是否接受本次源稿的提醒并继续？',{title:'核对手工章号',okText:'已核对，继续导出',cancelText:'返回检查'});
     if(!ok)throw Error('导出已取消');acceptedHeadingSnapshot=source;
    }
    activeHeadingAcceptance=true;
   }
   if(state.md!==source||state.session!==session)throw Error('文稿已变化，请重新导出');
   return await buildExportCurrent(preferences,exportSource);
  }finally{
   activeHeadingAcceptance=false;state.renderOptions=previousOptions;
   if(state.renderProfile===active){
    state.renderProfile=previous;
    if(previous!==active)ctx.scheduleDocumentCheck();
    if(previous!==active||preferences.renderOptions||state.view!=='source'&&(ctx.getPositionMap()?.source!==state.md||ctx.getRenderedKey()!==ctx.documentViewKey()))await ctx.render();
   }
  }
 }

 async function exportModules(keys,preferences){
  await ctx.getPresentationWait();
  ctx.commitSource();ctx.commitFocusedVisual();
  await ctx.finishDraftWrites();
  if(state.renderProfile!=='free')throw Error('专题分册只适用于自由笔记');
  const source=state.md,session=state.session,model=ctx.documentModel(source),selected=model.notebook.topics.filter(t=>keys.includes(t.key));
  if(!selected.length||selected.length!==new Set(keys).size)throw Error('请选择有效专题');
  const failures=[];
  for(const topic of selected)try{
   const part=model.notebook.extract(topic.key);
   await api('/api/export-preflight','POST',exportRequest(part.markdown));
  }catch(error){failures.push(topic.title+'：'+error.message);}
  if(failures.length)throw Error('未写入任何分册：\n'+failures.join('\n'));
  const sourceHash=await root.ReportExportArchive.hash(new TextEncoder().encode(source));
  const presentation=JSON.stringify([state.renderOptions,state.renderProfile,state.colorTheme,state.template,state.revision]);
  const context={document_id:state.documentId,draft_id:state.draftId,revision:state.revision,source_sha256:sourceHash,template:state.template};
  const requireSame=()=>{if(state.md!==source||state.session!==session||state.documentId!==context.document_id||state.draftId!==context.draft_id||presentation!==JSON.stringify([state.renderOptions,state.renderProfile,state.colorTheme,state.template,state.revision]))throw Error('文稿或显示设置已变化，分册导出已取消');};
  requireSame();
  const begin=await api('/api/export/modules/begin','POST',{...context,markdown:source,render_profile:'free',titles:selected.map(t=>t.title)});
  const binding={...context,token:begin.token};
  try{
   for(let index=0;index<selected.length;index++){
    requireSame();
    const html=await buildExport({...preferences,topicKey:selected[index].key,expectSourceSha256:sourceHash});requireSame();
    await api('/api/export/modules/stage','POST',{...lastExportRequest,...binding,index,html});
   }
   requireSame();return await api('/api/export/modules/finish','POST',binding);
  }catch(error){await api('/api/export/modules/cancel','POST',binding).catch(()=>{});throw error;}
 }

 async function exportFile(){
  if(state.saving)return ctx.toast('保存中，请稍后导出');
  try{ctx.commitSource();ctx.commitFocusedVisual();if(!await ctx.ensureProjectForExport())return;}catch(e){return ctx.toast('请先确定工程位置：'+e.message);}
  let quality=exportPreferences.quality,sourceMode=exportPreferences.sourceMode,includePdfOriginals=!!exportPreferences.includePdfOriginals,estimate,busy=false,assetBusy=false;
  const topicFocus=ctx.getTopicFocus(),notebookModel=ctx.documentModel(state.md),selectedTopics=new Set(topicFocus?[topicFocus.key]:[]);let exportScope='whole';
  return ctx.modal({title:'导出 HTML',kicker:'导出 · 离线单文件',
   note:'整篇或按一级标题勾选分册。分册均可独立回编；多个分册统一为 ZIP。结果写入项目 output/。',
   okText:'生成 HTML',body:outer=>{
   const host=document.createElement('div');host.className='export-options';outer.append(host);
   const addGroup=(legend,choices,current,onChange)=>{
    const field=document.createElement('fieldset'),label=document.createElement('legend');label.textContent=legend;field.append(label);
    choices.forEach(([value,text,description])=>{
     const option=document.createElement('label');option.className='export-choice';
     const radio=document.createElement('input');radio.type='radio';radio.name={'图像质量':'export-quality','源文件策略':'export-source','导出范围':'export-scope'}[legend];radio.value=value;radio.checked=current===value;
     radio.addEventListener('change',()=>{if(radio.checked)onChange(value);});
     const detail=document.createElement('span'),name=document.createElement('strong'),desc=document.createElement('small');
     name.textContent=text;desc.textContent=description;detail.append(name,desc);option.append(radio,detail);field.append(option);
    });host.append(field);
   };
   if(state.renderProfile==='free'){
    let list;
    addGroup('导出范围',[
     ['whole','整篇文档','与当前聚焦范围无关，导出完整源稿。'],
     ['modules','勾选专题分册','每个一级标题独立为一份 HTML；可选择仅阅读或可回编，跨专题引用会提前提示。']
    ],exportScope,value=>{
     exportScope=value;list.hidden=value!=='modules';
     $('modal-ok').textContent=value==='modules'?'生成分册':'生成 HTML';
    });
    list=document.createElement('fieldset');list.className='export-topic-list';list.hidden=true;
    const legend=document.createElement('legend');legend.textContent='选择专题';list.append(legend);
    const actions=document.createElement('div');actions.className='export-topic-actions';
    for(const [label,checked] of [['全选',true],['清空',false]]){const button=document.createElement('button');button.type='button';button.className='btn btn-quiet';button.textContent=label;button.onclick=()=>list.querySelectorAll('input[data-topic-key]').forEach(input=>{input.checked=checked;if(checked)selectedTopics.add(input.dataset.topicKey);else selectedTopics.delete(input.dataset.topicKey);});actions.append(button);}list.append(actions);
    notebookModel.notebook.topics.forEach((topic,i)=>{
     const label=document.createElement('label'),input=document.createElement('input');label.className='export-choice';input.type='checkbox';input.dataset.topicKey=topic.key;input.checked=selectedTopics.has(topic.key);input.onchange=()=>{if(input.checked)selectedTopics.add(topic.key);else selectedTopics.delete(topic.key);};label.append(input,document.createTextNode((i+1)+' · '+topic.title));list.append(label);
    });host.append(list);
   }
   addGroup('图像质量',[
    ['compact','轻量发布 · 150 DPI','缩小大尺寸栅格图；保留矢量图。'],
    ['standard','标准发布 · 200 DPI','默认，兼顾工程细线、文字和体积。'],
    ['print','高清发布 · 300 DPI','适合高清审阅，输出文件可能更大。'],
    ['original','原生质量 · 不重采样','保留原始显示资源分辨率；EMF 仍用其已有预览。']
   ],quality,v=>{quality=v;});
   addGroup('源文件策略',[
    ['recompilable','可回编归档','保存 Markdown 和所有被引用原始附件；支持重新导入。'],
    ['reading','纯阅读发布','不附带 Markdown 或 EMF 原件；可另勾选 PDF 原件打开入口。']
   ],sourceMode,v=>{sourceMode=v;});
   const pdfLabel=document.createElement('label');pdfLabel.className='export-choice';const pdfCheck=document.createElement('input');pdfCheck.type='checkbox';pdfCheck.checked=includePdfOriginals;pdfCheck.setAttribute('aria-label','提供 PDF 原件打开入口');pdfCheck.onchange=()=>{includePdfOriginals=pdfCheck.checked;};pdfLabel.append(pdfCheck,document.createTextNode('提供 PDF 原件打开入口（阅读版同时携带 PDF；可回编归档始终保留全部原件）'));host.append(pdfLabel);
   estimate=document.createElement('div');estimate.className='export-estimate';estimate.textContent='正在检查源图片体积和完整性…';host.append(estimate);
   const housekeeping=document.createElement('details');housekeeping.className='export-asset-housekeeping';
   const summary=document.createElement('summary');summary.textContent='工程素材整理（可选，不影响导出）';housekeeping.append(summary);
   const housekeepingBody=document.createElement('div');housekeepingBody.className='export-asset-body';housekeeping.append(housekeepingBody);
   const explanation=document.createElement('p');explanation.textContent='扫描已正式保存的 assets/。未使用的素材需手动勾选才能移入项目回收区；历史备份用过的素材将特别提示。默认不删除任何文件。';housekeepingBody.append(explanation);
   const scanButton=document.createElement('button');scanButton.type='button';scanButton.className='btn btn-quiet';scanButton.textContent='检查未使用的素材';
   const resultArea=document.createElement('div');resultArea.className='asset-housekeeping-results';resultArea.setAttribute('aria-live','polite');
   const actionRow=document.createElement('div');actionRow.className='asset-housekeeping-actions';
   const trashButton=document.createElement('button');trashButton.type='button';trashButton.className='btn btn-quiet';trashButton.textContent='把选中素材移入回收区';trashButton.hidden=true;
   const purgeButton=document.createElement('button');purgeButton.type='button';purgeButton.className='btn btn-quiet';purgeButton.textContent='清空回收区';purgeButton.hidden=true;
   const batchesArea=document.createElement('div');batchesArea.className='asset-housekeeping-batches';
   actionRow.append(scanButton,trashButton,purgeButton);housekeepingBody.append(actionRow,resultArea,batchesArea);host.append(housekeeping);
   housekeeping.hidden=!!state.markdownFile;
   let lastScan=null;
   const checked=new Set();
   function checkSafe(){
    if(state.saving||busy||assetBusy)throw Error('有操作正在进行，请稍后整理素材');
    if(state.dirty||state.md!==state.savedMd)throw Error('请先正式保存 Markdown，再扫描或整理未引用素材；工作快照不作为清理依据');
    if(state.markdownFile)throw Error('直接编辑的 Markdown 没有工程附件回收区');
    if(state.documentId==='new'||!state.externalProject)throw Error('请先正式保存到独立工程目录');
   }
   async function assetAction(endpoint,payload){
    return api('/api/project/assets/'+endpoint,'POST',{document_id:state.documentId,revision:state.revision,...payload},{'X-HRS-Asset-Action':'user-action'});
   }
   function assetButtons(b){
    assetBusy=b;scanButton.disabled=b;trashButton.disabled=b||!checked.size;purgeButton.disabled=b||!lastScan?.trash?.batch_count;
    batchesArea.querySelectorAll('button').forEach(button=>button.disabled=b);
    $('modal-ok').disabled=b;$('modal-cancel').disabled=b;$('modal-close').disabled=b;
   }
   function renderSummary(scan){
    resultArea.replaceChildren();batchesArea.replaceChildren();checked.clear();
    purgeButton.hidden=!scan.trash?.batch_count;
    if(scan.trash?.batch_count){const total=document.createElement('p');total.className='asset-housekeeping-summary';total.textContent='回收区共 '+scan.trash.batch_count+' 批 · '+scan.trash.file_count+' 个附件 · '+formatBytes(scan.trash.total_bytes);batchesArea.append(total);}
    const totals=document.createElement('p'),summaryStats=scan.summary;totals.className='asset-housekeeping-summary';
    totals.textContent=`当前使用 ${summaryStats.in_use.groups} 组 · 草稿保护 ${summaryStats.draft.groups} 组 · 历史引用 ${summaryStats.history.groups} 组 · 未引用 ${summaryStats.unused.groups} 组 (${formatBytes(summaryStats.unused.bytes)})`;
    resultArea.append(totals);
    if(scan.excluded){const note=document.createElement('p');note.className='modal-help';note.textContent=`另有 ${scan.excluded} 项非标准素材／子目录未纳入整理，不会被删除。`;resultArea.append(note);}
    const options=scan.groups.filter(item=>item.status==='unused'||item.status==='history');
    if(options.length){
     const list=document.createElement('div');list.className='asset-housekeeping-list';
     for(const group of options){
      const label=document.createElement('label');label.className='asset-housekeeping-item';
      const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.value=group.id;
      checkbox.setAttribute('aria-label','选择素材组 '+group.id);
      checkbox.onchange=()=>{checkbox.checked?checked.add(group.id):checked.delete(group.id);trashButton.disabled=assetBusy||!checked.size;};
      const description=document.createElement('span'),title=document.createElement('strong'),files=document.createElement('small');
      title.textContent=(group.status==='history'?'历史备份引用过 · ':'未被引用 · ')+group.id+' · '+formatBytes(group.total_bytes);
      files.textContent=group.files.map(f=>f.name).join(' + ');
      description.append(title,files);label.append(checkbox,description);list.append(label);
     }
     resultArea.append(list);trashButton.hidden=false;trashButton.disabled=true;
    }else{const empty=document.createElement('p');empty.textContent='目前没有适合整理的附件；工程原件均保持不变。';resultArea.append(empty);trashButton.hidden=true;}
    if(scan.batches?.length){
     const head=document.createElement('p');head.className='asset-housekeeping-summary';head.textContent='项目回收区（可恢复）';batchesArea.append(head);
     for(const batch of scan.batches){
      const row=document.createElement('div');row.className='asset-housekeeping-batch';
      const label=document.createElement('span');label.textContent=batch.file_count+' 个文件 · '+formatBytes(batch.total_bytes)+' · '+batch.created_at.slice(0,16).replace('T',' ');
      const restore=document.createElement('button');restore.type='button';restore.className='btn btn-quiet';restore.textContent='恢复';restore.setAttribute('aria-label','恢复回收批次 '+batch.batch_id);
      restore.onclick=async()=>{
       try{checkSafe();if(!await root.ReportDialogs.confirm('将这批素材恢复到当前项目 assets/。若有同名文件，恢复会被拒绝。',{title:'恢复素材',okText:'恢复'}))return;
        assetButtons(true);await assetAction('restore',{batch_id:batch.batch_id});ctx.toast('已恢复 '+batch.file_count+' 个附件到 assets/');
        assetButtons(false);await refreshAssetScan();
       }catch(err){ctx.toast('恢复失败：'+err.message);}finally{assetButtons(false);}
      };
      row.append(label,restore);batchesArea.append(row);
     }
    }
   }
   async function refreshAssetScan(){
    try{checkSafe();assetButtons(true);resultArea.textContent='正在检查已保存的报告、草稿及历史备份…';
     lastScan=await assetAction('scan',{});renderSummary(lastScan);
    }catch(err){resultArea.textContent='素材检查：'+err.message;}
    finally{assetButtons(false);}
   }
   scanButton.onclick=refreshAssetScan;
   purgeButton.onclick=async()=>{
    try{
     checkSafe();const scanned=lastScan;if(!scanned?.trash?.batch_count)throw Error('请先检查回收区');
     const accepted=await root.ReportDialogs.confirm('永久删除本项目回收区的 '+scanned.trash.file_count+' 个附件（'+formatBytes(scanned.trash.total_bytes)+'），并清理 '+scanned.trash.batch_count+' 个回收批次。\n清空后无法恢复；历史备份如仍引用这些附件，也将无法显示。\n当前 assets/、正式报告和草稿不会被删除。',{title:'清空回收区',okText:'永久清空',danger:true});
     if(!accepted)return;
     checkSafe();assetButtons(true);
     const res=await assetAction('purge',{confirmed:true,trash_revision:scanned.trash.revision});
     ctx.toast('已清空回收区：'+res.removed_files+' 个附件 · '+formatBytes(res.removed_bytes));
    }catch(err){ctx.toast('清空未完成：'+err.message);}finally{assetButtons(false);await refreshAssetScan();}
   };
   trashButton.onclick=async()=>{
    try{
     checkSafe();if(!lastScan||!checked.size)throw Error('请先扫描并勾选要整理的素材');
     const picked=lastScan.groups.filter(group=>checked.has(group.id));
     const bytes=picked.reduce((sum,group)=>sum+group.total_bytes,0),risky=picked.some(group=>group.status==='history');
     let detail='准备把 '+picked.length+' 组素材（'+formatBytes(bytes)+'）移入本项目 .asset-trash/ 回收区。\n不会直接永久删除，且不会更改 report.md。继续吗？';
     if(risky)detail+='\n\n注意：其中有历史版本引用过的图片。移走后，历史 Markdown 可能暂时无法显示这些图（可以从回收区恢复）。';
     if(!await root.ReportDialogs.confirm(detail,{title:'移入回收区',okText:'移入回收区',danger:risky}))return;
     if(risky&&!await root.ReportDialogs.confirm('已了解历史报告可能引用这些原始图形，仍然移入回收区？',{title:'再次确认',okText:'仍然移入',danger:true}))return;
     const selected=Object.fromEntries(picked.map(group=>[group.id,Object.fromEntries(group.files.map(file=>[file.name,file.sha256]))]));
     assetButtons(true);const response=await assetAction('trash',{selected,include_history:risky});
     ctx.toast('已移入回收区：'+response.moved_files+' 个附件，可在此窗口恢复');
     assetButtons(false);await refreshAssetScan();
    }catch(err){ctx.toast('整理失败：'+err.message);}finally{assetButtons(false);}
   };
   const snapshot=state.md;
   api('/api/export-preflight','POST',exportRequest(snapshot)).then(reply=>{
    if(snapshot!==state.md||!estimate.isConnected)return;
    estimate.textContent=`引用资源：${reply.asset_count} 个；原件合计 ${formatBytes(reply.source_bytes)}。\n可回编模式对适合的附件使用无损 Deflate；轻量预览若比原图更大则保留原图。\n导出将写入${state.markdownFile?' Markdown 所在目录':'项目 output/'}，不会修改正式稿。`;
   }).catch(err=>{if(estimate.isConnected)estimate.textContent='导出前检查：'+err.message;});
  },onOk:async()=>{
   if(busy||assetBusy)return false;
   busy=true;
   const ok=$('modal-ok'),cancel=$('modal-cancel'),close=$('modal-close');
   ok.disabled=true;cancel.disabled=true;close.disabled=true;
   try{
    const selected={quality,sourceMode,includePdfOriginals};
    if(exportScope==='modules'){
     if(notebookModel.source!==state.md)throw Error('文稿已变化，请重新打开导出窗口选择专题');
     const stored=await exportModules([...selectedTopics],selected);exportPreferences=selected;
     ctx.exportToast('已写入'+(state.markdownFile?' Markdown 所在目录':'项目 output/')+'：'+stored.filename+' · '+stored.modules.length+' 个分册',stored);return true;
    }
    const snapshot=state.md,html=await buildExport(selected);
    if(snapshot!==state.md)throw Error('文稿变化，已取消导出');
    if(lastExportStats.totalBytes>31*1024*1024&&!await root.ReportDialogs.confirm('导出文件约 '+formatBytes(lastExportStats.totalBytes)+'，接近 36 MiB 兼容上限。仍要导出吗？',{title:'文件较大',okText:'仍然导出'}))return false;
    const stored=await api('/api/export/store','POST',{...lastExportRequest,html});
    exportPreferences=selected;
    ctx.exportToast(`已写入${state.markdownFile?' Markdown 所在目录':'项目 output/'}：${stored.filename} · ${formatBytes(stored.bytes)}`,stored);
    return true;
   }finally{busy=false;ok.disabled=false;cancel.disabled=false;close.disabled=false;}
  }});
 }

 async function exportPDF(){
  try{ctx.commitSource();ctx.commitFocusedVisual();if(!await ctx.ensureProjectForExport())return;}catch(e){return ctx.toast('请先确认工程位置：'+e.message);}
  const btn=$('btn-pdf'),label=btn.innerHTML;btn.disabled=true;btn.textContent='正在生成 PDF…';ctx.status('','正在生成 PDF…');
  try{
   const snapshot=state.md,html=await buildExport({quality:'standard',sourceMode:'reading'});
   if(snapshot!==state.md)throw Error('编辑内容已改变，请重新导出');
   try{
    const stored=await api('/api/pdf/store','POST',{...lastExportRequest,html});
    ctx.exportToast('PDF 已保存到'+(state.markdownFile?' Markdown 所在目录':'项目 output/')+'：'+stored.filename+'；不会提交正式稿',stored);
   }catch(e){
    if(window.HRSHost)throw Error('内置 PDF 生成失败：'+e.message);
    const url=URL.createObjectURL(new Blob([html],{type:'text/html;charset=utf-8'}));
    const win=window.open(url,'_blank');setTimeout(()=>URL.revokeObjectURL(url),90000);
    if(!win)ctx.toast('自动 PDF 失败，且弹窗被阻止：请点击打印按钮重试');
    else ctx.toast('自动 PDF 失败：已打开打印版；按 Ctrl+P 另存 PDF');
   }
  }catch(e){ctx.toast('PDF 导出失败：'+e.message);}
  finally{btn.disabled=false;btn.innerHTML=label;ctx.updateDirty();}
 }

 async function printSnapshot(){
  try{
   const html=await buildExport({quality:'standard',sourceMode:'reading'});
   if(window.HRSHost){await window.HRSHost.print(html);return;}
   const url=URL.createObjectURL(new Blob([html],{type:'text/html;charset=utf-8'}));
   const win=window.open(url,'_blank');setTimeout(()=>URL.revokeObjectURL(url),90000);
   if(!win)ctx.toast('打印页弹窗被浏览器拦截');else ctx.toast('打印版已打开，Ctrl+P 后选择另存 PDF');
  }catch(e){ctx.toast('打印预览失败：'+e.message);}
 }

 return {
  exportRequest,buildExport,buildExportCurrent,exportModules,exportFile,exportPDF,printSnapshot,
  resetHeadingAcceptance:()=>{acceptedHeadingSnapshot=null;activeHeadingAcceptance=false;}
 };
}

const api={formatBytes,imageAssetName,displayedAssetNames,figureWidthMm,downloadBlob,printHeaderCSS,isWidePrintTable,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportHTMLExporter=api;
})(typeof window!=='undefined'?window:globalThis);
