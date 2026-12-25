/* Figures, multi-image groups, Mermaid/Pele diagram modal, and image/clipboard upload flows. */
(function(root){
'use strict';

const FIGURE_LANG='report-figure';

function figureValidate(obj){return root.ReportObjectCatalog.figureValidate(obj);}
function figureSnippet(obj){figureValidate(obj);return '```'+FIGURE_LANG+'\n'+JSON.stringify(obj,null,2)+'\n```';}
function parseFigureBlock(raw){return figureValidate(root.SourceBlocks.readObject(raw,FIGURE_LANG));}
function fileToB64(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(file);});}
function blobToB64(blob){return fileToB64(blob);}

function create(ctx){
 const {$,state,editor,api,cloneReport,freshID,objectClipboard}=ctx;

 function figureDefault(kind='mermaid',src=''){
  const obj={schema:'report-figure-v1',id:'fig-'+freshID().slice(0,12),caption:'',kind};
  if(kind==='image'){obj.src=src;obj.alt='';}
  else obj.source='flowchart LR\n    A[开始] --> B[结束]';
  return obj;
 }

 function applyWidth(media,obj){
  if(!obj.displayWidth)return;
  media.style.width=obj.displayWidth+'%';media.classList.add('hrs-media-sized');
 }
 function figureElement(obj){
  const figure=document.createElement('figure');figure.className='report-figure-wrap';figure.dataset.figureId=obj.id;figure.title=obj.kind==='mermaid'?'双击编辑流程图节点与源码':'单击图片放大；双击题注修改；点下方按钮调宽或编辑属性';
  if(obj.kind==='image'){
   const img=document.createElement('img');img.alt=obj.alt||obj.caption;const name=obj.src.substring(7);
   img.src='/assets/'+encodeURIComponent(name)+'?document_id='+encodeURIComponent(state.documentId)+'&draft_id='+encodeURIComponent(state.draftId);
   root.ReportPreviewImages.dimensions(img,obj.rendition);
   const media=document.createElement('div');media.className='figure-media-stage';applyWidth(media,obj);media.append(img);figure.append(media);
   if(obj.sourceAsset?.toLowerCase().endsWith('.pdf')){
    const pdf=document.createElement('a');pdf.className='figure-source-link';
    pdf.href='/assets/'+encodeURIComponent(obj.sourceAsset.slice(7))+'?document_id='+encodeURIComponent(state.documentId)+'&draft_id='+encodeURIComponent(state.draftId);
    pdf.target='_blank';pdf.rel='noopener noreferrer';pdf.dataset.figureSource='pdf';pdf.dataset.pdfAsset=obj.sourceAsset.slice(7);img.dataset.pdfAsset=obj.sourceAsset.slice(7);img.title='单击放大预览，双击打开 PDF 原件';
    pdf.textContent='PDF ↗';pdf.title='打开原始 PDF（新窗口；图片本身可放大）';pdf.setAttribute('aria-label','打开这张图的原始 PDF');pdf.classList.add('figure-source-chip');media.append(pdf);
   }
  }else{
   const graph=document.createElement('div');graph.className='report-figure-graph';
   graph.dataset.hrsMermaid='1';graph._mermaidSource=obj.source;
   figure.append(graph);
  }
  if(obj.caption.trim()){const caption=document.createElement('figcaption');caption.className='report-figure-caption';caption.dataset.captionText=obj.caption;figure.append(caption);}
  if(obj.kind==='mermaid'){const note=document.createElement('div');note.className='chart-note';note.textContent='流程图 · 双击编辑节点与源码';figure.append(note);}
  if(obj.kind==='image'){
   const bar=document.createElement('div');bar.className='chart-note figure-edit-bar';
   const widthBtn=document.createElement('button');widthBtn.type='button';widthBtn.className='figure-edit-button';widthBtn.textContent='调整宽度';widthBtn.dataset.editWidth='1';
   const edit=document.createElement('button');edit.type='button';edit.className='figure-edit-button';edit.textContent='编辑图题 / 属性';edit.dataset.editFigure='1';
   bar.append(widthBtn,edit);figure.append(bar);
  }
  return figure;
 }

 async function insertFigureDialog(target){
  let caption;
  const obj=await ctx.modal({title:'插入带图题的流程图',kicker:'图 · 可自动编号',body:outer=>{
   const p=document.createElement('p');p.className='modal-help';p.textContent='可先生成一个可编辑流程图，也可以通过“图片”按钮插入带题注的图片。图号将由最终位置自动计算。';outer.append(p);
   caption=document.createElement('input');caption.className='table-caption-input';caption.placeholder='图题（不需要输入图号）';caption.value='数据处理流程';outer.append(caption);
  },onOk:()=>{const item=figureDefault('mermaid');item.caption=caption.value;return item;},okText:'插入图形'});
  if(obj)ctx.insertBlock(figureSnippet(obj),target);
 }

 async function diagramDialog(originalSource,options={}){
  let graph;try{graph=root.Flow.parse(originalSource);}catch{graph=null;}
  const info={selected:graph?.nodes[0]?.id||null};let source,canvas,nameField,shapeField,statusP,titleField,edgePicker,buttons=[],disposeDrag=()=>{},sourceRaw=originalSource;
  const newline=originalSource.match(/\r\n|\r|\n/)?.[0]||'\n',normalized=value=>value.replace(/\r\n?|\n/g,'\n');
  const readSource=()=>source.value===normalized(sourceRaw)?sourceRaw:source.value.replace(/\n/g,newline);
  const writeSource=value=>{sourceRaw=value;source.value=value;};
  try{return await ctx.modal({title:options.caption===undefined?'流程图可视化编辑':'编辑图形及图题',kicker:'Mermaid · Pele 离线渲染',wide:true,
   note:'基本流程图可拖动节点、改字及连线；位置会随文稿保存和导出',
   body:outer=>{
    if(options.caption!==undefined){titleField=document.createElement('input');titleField.className='table-caption-input';titleField.placeholder='图题（不手填编号）';titleField.setAttribute('aria-label','图题');titleField.maxLength=300;titleField.value=options.caption;outer.append(titleField);}
    const grid=document.createElement('div');grid.className='diagram-modal-grid';outer.append(grid);
    const left=document.createElement('div'),right=document.createElement('div');grid.append(left,right);
    const label=document.createElement('label');label.textContent='选中节点';left.append(label);
    nameField=document.createElement('textarea');nameField.placeholder='节点文字（可换行）';nameField.rows=3;nameField.setAttribute('aria-label','节点文字');left.append(nameField);
    shapeField=document.createElement('select');shapeField.innerHTML='<option value="box">矩形</option><option value="round">圆角</option><option value="decision">判断菱形</option>';shapeField.style.cssText='margin:10px 0;padding:8px;width:100%;border:1px solid #d9e1ec;border-radius:8px';left.append(shapeField);
    const controls=document.createElement('div');controls.className='diagram-forms';left.append(controls);
    const addBtn=(text,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=()=>{if(!graph)return;try{fn();}catch(e){ctx.toast(e.message);}};controls.append(b);buttons.push(b);};
    addBtn('＋ 节点',()=>{if(graph.nodes.length>=90)throw Error('当前最多支持 90 个节点');let i=1;while(graph.nodes.some(n=>n.id==='N'+i))i++;const node={id:'N'+i,label:'新节点',shape:'box'};graph.nodes.push(node);info.selected=node.id;sync();});
    addBtn('－ 删除',()=>{if(!info.selected)return;graph.nodes=graph.nodes.filter(n=>n.id!==info.selected);graph.edges=graph.edges.filter(e=>e.from!==info.selected&&e.to!==info.selected);info.selected=graph.nodes[0]?.id||null;sync();});
    const group=document.createElement('div');group.className='diagram-forms';left.append(group);
    const from=document.createElement('input'),to=document.createElement('input');from.placeholder='起点 ID，如 A';to.placeholder='终点 ID，如 B';group.append(from,to);
    addBtn('→ 添加连线',()=>{const a=from.value.trim(),b=to.value.trim();if(!graph.nodes.some(n=>n.id===a)||!graph.nodes.some(n=>n.id===b))return ctx.toast('请填写已有节点 ID');if(graph.edges.length>=100)throw Error('当前最多支持 100 条连线');graph.edges.push({from:a,to:b,label:'',dashed:false});sync();});
    edgePicker=document.createElement('select');edgePicker.className='diagram-edge-picker';edgePicker.setAttribute('aria-label','选择连线');left.append(edgePicker);
    addBtn('删除选中连线',()=>{const index=Number(edgePicker.value);if(!Number.isInteger(index)||!graph.edges[index])return;graph.edges.splice(index,1);sync();});
    addBtn('自动布局',()=>{writeSource(root.Flow.writePositions(readSource(),{}));graph=root.Flow.parse(sourceRaw);paint();statusP.textContent='已恢复自动布局；应用后生效。';});
    const hint=document.createElement('p');hint.className='diagram-help';hint.textContent='拖动右侧节点调整位置，单击后改字；Enter 为文字换行。位置随文稿保存，自动布局可重新排列。子图、时序图等仍完整预览，可直接编辑源码。';left.append(hint);
    source=ctx.modalTextarea(left,'Mermaid 源码（可交给 AI 修改）',originalSource,165);source.className='diagram-source-input';
    statusP=document.createElement('p');statusP.className='diagram-help';left.append(statusP);
    const rt=document.createElement('label');rt.textContent='Pele 预览 · 基本流程图可拖动';right.append(rt);
    canvas=document.createElement('div');canvas.className='modal-diagram-svg';right.append(canvas);
    function select(id){info.selected=id;const n=graph?.nodes.find(x=>x.id===id);nameField.value=n?.label||'';shapeField.value=n?.shape||'box';
     canvas.querySelectorAll('[data-node]').forEach(x=>x.classList.toggle('selected',x.dataset.node===id));}
    function paint(){
     nameField.disabled=!graph;shapeField.disabled=!graph;buttons.forEach(b=>b.disabled=!graph);edgePicker.disabled=!graph;edgePicker.replaceChildren();
     if(graph)graph.edges.forEach((edge,index)=>{const option=document.createElement('option');option.value=index;option.textContent=edge.from+' → '+edge.to+(edge.label?'（'+edge.label+'）':'');edgePicker.append(option);});
     select(info.selected);
     root.ReportMermaid.into(canvas,source.value).then(()=>{
      if(!graph)return;
      canvas.querySelectorAll('.pele-node[data-id]').forEach(node=>{const id=node.dataset.id;if(graph.nodes.some(n=>n.id===id)){node.dataset.node=id;node.style.cursor='grab';node.style.touchAction='none';}});select(info.selected);
     }).catch(error=>{statusP.textContent=error.message;});
    }
    function sync(){writeSource(root.Flow.serialize(graph).replace(/\n/g,newline));paint();statusP.textContent='';}
    nameField.oninput=()=>{const node=graph?.nodes.find(n=>n.id===info.selected);if(node){const old=node.label;node.label=nameField.value;try{sync();}catch(e){node.label=old;ctx.toast(e.message);}nameField.focus();nameField.setSelectionRange(nameField.value.length,nameField.value.length);}};
    shapeField.onchange=()=>{const node=graph?.nodes.find(n=>n.id===info.selected);if(node){const old=node.shape;node.shape=shapeField.value;try{sync();}catch(e){node.shape=old;paint();ctx.toast(e.message);}}};
    source.oninput=()=>{sourceRaw=readSource();try{graph=root.Flow.parse(sourceRaw);info.selected=graph.nodes[0]?.id||null;statusP.textContent='';}catch{graph=null;statusP.textContent='请在源码中编辑此图；完整预览不受节点编辑范围限制。';}paint();};
    canvas.addEventListener('click',ev=>{const node=ev.target.closest('[data-node]');if(node&&graph)select(node.dataset.node);});
    disposeDrag=root.ReportDiagramLayout.bindDrag(canvas,{getGraph:()=>graph,onSelect:select,
     onCommit:positions=>{writeSource(root.Flow.writePositions(readSource(),positions));graph=root.Flow.parse(sourceRaw);paint();statusP.textContent='位置已调整；应用后保存到文稿。';},
     onError:error=>{statusP.textContent=error.message;}});
    paint();
   },
   isDirty:()=>readSource().replace(/\r\n?/g,'\n')!==originalSource.replace(/\r\n?/g,'\n')||(options.caption!==undefined&&titleField.value!==options.caption),
   onOk:()=>{const accepted=readSource();if(!accepted.trim()||accepted.length>50000)throw Error('Mermaid 源码必须非空，且不超过 50000 字符');return {source:accepted,caption:titleField?.value};}
  });}finally{disposeDrag();}
 }

 async function editFigure(block){
  if(!block||state.saving)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  const start=+block.dataset.start,end=+block.dataset.end,original=state.md.slice(start,end);
  let obj;try{obj=parseFigureBlock(original.trim());}catch(e){ctx.toast('图形解析失败：'+e.message);return;}
  if(obj.kind==='mermaid'){
   const snapshot=state.md,session=state.session;
   const result=await diagramDialog(obj.source,{caption:obj.caption});
   if(!result)return;
   try{if(state.md!==snapshot||state.session!==session)throw Error('文稿已变化，请重新打开图形');root.SourceMap.assertRange(state.md,{start,end},original,snapshot);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
   const working=cloneReport(obj);working.caption=result.caption;working.source=result.source;
   if(working.caption===obj.caption&&working.source===obj.source)return;
   ctx.changed(state.md.slice(0,start)+root.SourceBlocks.replacement(original,figureSnippet(working))+state.md.slice(end),'figure');await ctx.render();return;
  }
  const working=cloneReport(obj),initialAlt=obj.alt==='图片说明'?'':obj.alt||'';let titleField,field;
  const accepted=await ctx.modal({title:'编辑图形及图题',kicker:'图 · 保留源 ID',note:'调整位置后会自动重新编号；图题无需手填编号',wide:true,body:outer=>{
   titleField=document.createElement('input');titleField.className='table-caption-input';titleField.placeholder='图题';titleField.value=working.caption;outer.append(titleField);
   const extras=document.createElement('details');extras.className='figure-alt-advanced';
   const trigger=document.createElement('summary');trigger.textContent='高级设置 · 图片替代文字（无障碍阅读）';extras.append(trigger);
   const note=document.createElement('p');note.className='modal-help';note.textContent='此项供读屏软件或图片加载失败时使用，不是图题。不填写就使用上方图题作为替代说明，不改变图片资源位置。';extras.append(note);
   field=document.createElement('textarea');field.setAttribute('aria-label','图片替代文字');field.placeholder='可留空，默认使用图题';field.value=initialAlt;field.rows=2;extras.append(field);outer.append(extras);
  },isDirty:()=>titleField.value!==obj.caption||field.value!==initialAlt,
  onOk:()=>{working.caption=titleField.value;if(field.value||obj.alt!==undefined)working.alt=field.value;return figureValidate(working);},okText:'应用图形修改'});
  if(!accepted||accepted.caption===obj.caption&&accepted.alt===obj.alt)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  ctx.changed(state.md.slice(0,start)+root.SourceBlocks.replacement(original,figureSnippet(accepted))+state.md.slice(end),'figure');await ctx.render();
 }

 async function editDiagram(block){
  if(!block||state.saving)return;
  const start=+block.dataset.start,end=+block.dataset.end,raw=state.md.slice(start,end);
  if(!block.isConnected||raw!==block._sourceRaw)return ctx.toast('流程图定位已过期，请等待预览刷新后重试');
  const fence=root.SourceBlocks.scan(raw).find(b=>b.language==='mermaid');
  if(!fence)return ctx.toast('无法定位 Mermaid 源码');
  const original=raw.slice(fence.bodyFrom,fence.bodyTo).replace(/\r?\n$/,'');
  const snapshot=state.md,session=state.session;
  const accepted=await diagramDialog(original,{caption:''});
  if(!accepted||accepted.source===original&&!accepted.caption)return;
  try{if(state.md!==snapshot||state.session!==session)throw Error('文稿已变化，请重新打开图形');root.SourceMap.assertRange(state.md,{start,end},raw,snapshot);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  let next;
  if(accepted.caption){const obj=figureDefault('mermaid');obj.source=accepted.source;obj.caption=accepted.caption;next=root.SourceBlocks.replacement(raw,figureSnippet(figureValidate(obj)));}
  else next=raw.slice(0,fence.bodyFrom)+accepted.source+(raw.includes('\r\n')?'\r\n':'\n')+raw.slice(fence.bodyTo);
  ctx.changed(state.md.slice(0,start)+next+state.md.slice(end),'diagram');await ctx.render();
  ctx.toast('流程图已经更新，保存后自动进入 HTML 交付。');
 }

 function groupElement(obj){
  const figure=document.createElement('figure');figure.className='report-figure-wrap report-image-group';figure.dataset.figureId=obj.id;figure.title='单击图片放大；双击题注修改；点下方按钮调宽或编辑组图';
  const grid=document.createElement('div');grid.className='image-group-grid';applyWidth(grid,obj);grid.style.setProperty('--group-columns',obj.columns);
  obj.images.forEach((item,index)=>{
   const cell=document.createElement('div');cell.className='image-group-cell';
   const img=document.createElement('img');img.alt=item.caption;img.src='/assets/'+encodeURIComponent(item.src.slice(7))+'?document_id='+encodeURIComponent(state.documentId)+'&draft_id='+encodeURIComponent(state.draftId);
   root.ReportPreviewImages.dimensions(img,item.rendition);cell.append(img);
   if(item.sourceAsset?.toLowerCase().endsWith('.pdf')){const pdf=document.createElement('a');pdf.href='/assets/'+encodeURIComponent(item.sourceAsset.slice(7))+'?document_id='+encodeURIComponent(state.documentId)+'&draft_id='+encodeURIComponent(state.draftId);pdf.target='_blank';pdf.rel='noopener noreferrer';pdf.className='figure-source-link';pdf.dataset.figureSource='pdf';pdf.dataset.pdfAsset=item.sourceAsset.slice(7);img.dataset.pdfAsset=item.sourceAsset.slice(7);pdf.textContent='PDF ↗';pdf.title='打开子图的原始 PDF（新窗口）';pdf.setAttribute('aria-label','打开子图原始 PDF');pdf.classList.add('figure-source-chip');cell.append(pdf);}
   if(obj.showSubfigureLabels!==false||item.caption){
    const sub=document.createElement('div');sub.className='image-group-subcaption';
    sub.textContent=obj.showSubfigureLabels===false?'':'('+String.fromCharCode(97+index)+')'+(item.caption?' ':'');
    if(item.caption)ctx.appendCaptionInline(sub,item.caption,'caption-'+obj.id+'-sub-'+index);cell.append(sub);
   }
   grid.append(cell);
  });
  if(obj.rows!==undefined){
   const vacant=obj.rows*obj.columns-obj.images.length;
   for(let i=0;i<vacant;i++){const blank=document.createElement('div');blank.className='image-group-empty';blank.setAttribute('aria-hidden','true');grid.append(blank);}
  }
  figure.append(grid);
  if(obj.caption.trim()){const caption=document.createElement('figcaption');caption.className='report-figure-caption';caption.dataset.captionText=obj.caption;figure.append(caption);}
  const bar=document.createElement('div');bar.className='chart-note figure-edit-bar';
  const widthBtn=document.createElement('button');widthBtn.type='button';widthBtn.className='figure-edit-button';widthBtn.dataset.editWidth='1';widthBtn.textContent='调整宽度';
  const edit=document.createElement('button');edit.type='button';edit.className='figure-edit-button';edit.dataset.editFigure='1';edit.textContent='编辑组图 / 图题';
  bar.append(widthBtn,edit);figure.append(bar);
  return figure;
 }

 async function groupDialog(original=null){
  const working=original?cloneReport(original):{schema:'report-image-group-v1',id:'fig-'+freshID().slice(0,12),columns:3,caption:'组图说明',images:[]};
  const initialImages=JSON.stringify(working.images),initialRows=String(working.rows||'auto'),initialLabels=working.showSubfigureLabels!==false;
  const snapshot=state.md,session=state.session,docId=state.documentId,draftId=state.draftId;
  let pending=0,columns,rowsSelect,labels,caption,entries,addButton,fileInput,status;
  return ctx.modal({title:original?'编辑组图':'插入组图',kicker:'组图 · 最多 12 张，支持 MATLAB/Origin 粘贴',
   note:'先选行列，再选择文件或粘贴图形；Ctrl+V 图片会进入组图，文字粘贴不受影响。',wide:true,
   isDirty:()=>JSON.stringify(working.images)!==initialImages||caption.value!==working.caption||+columns.value!==working.columns||rowsSelect.value!==initialRows||labels.checked!==initialLabels,
   okText:original?'应用组图修改':'插入组图',body:outer=>{
   const pane=document.createElement('div');pane.className='group-editor-pane';outer.append(pane);
   const id=document.createElement('p');id.className='modal-help';id.textContent='整组 ID：'+working.id;pane.append(id);
   const options=document.createElement('div');options.className='group-layout-options';
   const colLabel=document.createElement('label');colLabel.textContent='列数';
   columns=document.createElement('select');columns.setAttribute('aria-label','组图每行列数');
   for(const count of [1,2,3,4]){const option=document.createElement('option');option.value=count;option.textContent=count+' 列';columns.append(option);}columns.value=working.columns;colLabel.append(columns);
   const rowLabel=document.createElement('label');rowLabel.textContent='行数';
   rowsSelect=document.createElement('select');rowsSelect.setAttribute('aria-label','组图行数');
   for(const [value,title] of [['auto','自动'],['1','1 行'],['2','2 行'],['3','3 行']]){const option=document.createElement('option');option.value=value;option.textContent=title;rowsSelect.append(option);}rowsSelect.value=String(working.rows||'auto');rowLabel.append(rowsSelect);
   const lab=document.createElement('label');lab.className='group-subfig-toggle';
   labels=document.createElement('input');labels.type='checkbox';labels.checked=working.showSubfigureLabels!==false;labels.setAttribute('aria-label','显示子图序号');lab.append(labels,document.createTextNode('显示子图序号 (a)(b)…'));
   options.append(colLabel,rowLabel,lab);pane.append(options);
   caption=document.createElement('input');caption.className='table-caption-input';caption.setAttribute('aria-label','组图题');caption.placeholder='整组图题（无需图号）';caption.maxLength=300;caption.value=working.caption;pane.append(caption);
   entries=document.createElement('div');entries.className='group-editor-rows';pane.append(entries);
   const actions=document.createElement('div');actions.className='group-upload-actions';
   const picker=document.createElement('label');picker.className='group-files-label';picker.textContent='添加图片文件（可多选）';
   fileInput=document.createElement('input');fileInput.type='file';fileInput.multiple=true;fileInput.accept='image/png,image/jpeg,image/gif,image/webp,image/svg+xml,.emf,.pdf,application/pdf';fileInput.setAttribute('aria-label','添加组图图片');picker.append(fileInput);
   addButton=document.createElement('button');addButton.type='button';addButton.className='btn btn-quiet';addButton.textContent='⎘ 粘贴一张图（原生 EMF）';addButton.setAttribute('aria-label','组图粘贴图形');
   status=document.createElement('span');status.className='group-upload-status';status.setAttribute('role','status');
   actions.append(picker,addButton,status);pane.append(actions);
   function consistent(){return !state.saving&&state.session===session&&state.md===snapshot&&state.documentId===docId&&state.draftId===draftId&&!$('modal-layer').hidden&&entries.isConnected;}
   function busy(on){pending+=on?1:-1;const uploading=pending>0;fileInput.disabled=uploading;addButton.disabled=uploading;$('modal-ok').disabled=uploading;status.textContent=uploading?'图片读取中，请稍候…':'';}
   function paint(){
    entries.replaceChildren();
    working.images.forEach((item,index)=>{
     const row=document.createElement('div');row.className='group-editor-row';
     const img=document.createElement('img');img.alt=item.caption;img.src='/assets/'+encodeURIComponent(item.src.slice(7))+'?document_id='+encodeURIComponent(docId)+'&draft_id='+encodeURIComponent(draftId);row.append(img);
     const info=document.createElement('div'),name=document.createElement('small');name.textContent='('+String.fromCharCode(97+index)+') '+item.src.slice(7)+(item.sourceAsset?' · 原件：'+item.sourceAsset.slice(7):'');
     const text=document.createElement('input');text.value=item.caption;text.maxLength=300;text.setAttribute('aria-label','子图 '+(index+1)+' 说明');text.placeholder='子图说明（可空）';text.oninput=()=>{item.caption=text.value;};info.append(name,text);row.append(info);
     for(const [title,delta] of [['上移',-1],['下移',1],['移除',0]]){
      const button=document.createElement('button');button.type='button';button.textContent=title;button.className='btn btn-quiet';button.disabled=delta!==0&&(index+delta<0||index+delta>=working.images.length);
      button.onclick=()=>{if(pending)return;if(delta)[working.images[index],working.images[index+delta]]=[working.images[index+delta],working.images[index]];else working.images.splice(index,1);paint();};row.append(button);
     }
     entries.append(row);
    });
    status.textContent=working.images.length+'/12 张；当前 '+columns.value+' 列、'+(rowsSelect.value==='auto'?'自动行数':rowsSelect.value+' 行');
   }
   columns.onchange=paint;rowsSelect.onchange=paint;labels.onchange=()=>{};
   function assetFromReply(reply){
    if(!reply?.path||!/^assets\/[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.(?:png|jpe?g|gif|webp|svg)$/i.test(reply.path))throw Error('组图上传结果不是合法图片路径');
    return {src:reply.path,caption:'',...(reply.source_asset||reply.vector_source?{sourceAsset:reply.source_asset||reply.vector_source}:{}),
     ...(reply.raster_fallback?{rasterFallback:reply.raster_fallback}:{}),...(reply.rendition?{rendition:reply.rendition}:{})};
   }
   async function uploadBrowserFile(file,linked=[]){
    const req={name:file.name,base64:await fileToB64(file),document_id:docId,draft_id:draftId};
    if(file.name.toLowerCase().endsWith('.pdf')&&linked.length===1&&/\.png$/i.test(linked[0].name))req.preview_base64=await fileToB64(linked[0]);
    if(file.name.toLowerCase().endsWith('.svg')&&linked.length){req.linked_assets={};for(const other of linked)req.linked_assets[other.name]=await fileToB64(other);}
    return assetFromReply(await api('/api/upload','POST',req));
   }
   async function runTransfer(operation){
    if(pending)return;
    if(working.images.length>=12)return ctx.toast('组图最多 12 张图片');
    if(!consistent())return ctx.toast('文稿或组图窗口已变化，请重新打开组图');
    busy(true);
    try{
     const uploaded=await operation();
     if(!consistent())throw Error('文稿或组图窗口已变化，本次结果不会插入原文');
     if(working.images.length+uploaded.length>12)throw Error('组图最多 12 张图片');
     working.images.push(...uploaded);paint();
    }catch(error){if(!$('modal-layer').hidden)ctx.toast('组图图片导入失败：'+error.message);}
    finally{busy(false);if(!consistent())status.textContent='';}
   }
   async function nativeClipboard(fallbackFile=null){
    return runTransfer(async()=>{
     try{
      const res=await fetch('/api/clipboard/paste',{method:'POST',headers:{'Content-Type':'application/json','X-Report-Studio-Clipboard':'user-action'},body:JSON.stringify({document_id:docId,draft_id:draftId})});
      const reply=await res.json();if(!res.ok||!reply.ok)throw Error(reply.error||`HTTP ${res.status}`);
      return [assetFromReply(reply)];
     }catch(error){if(fallbackFile)return [await uploadBrowserFile(fallbackFile)];throw error;}
    });
   }
   fileInput.onchange=()=>{
    const files=[...fileInput.files];fileInput.value='';
    const svgs=files.filter(f=>/\.svg$/i.test(f.name)),pdfs=files.filter(f=>/\.pdf$/i.test(f.name));
    if(svgs.length+pdfs.length>1)return ctx.toast('每次只选择一份 SVG/PDF 与它的关联图片；其他图片可一次多选');
    const primary=svgs[0]||pdfs[0],addedCount=primary?1:files.length;
    if(!addedCount)return;
    if(working.images.length+addedCount>12)return ctx.toast('组图最多 12 张图片');
    runTransfer(async()=>{
     if(primary){
      const rest=files.filter(f=>f!==primary);
      if(/\.pdf$/i.test(primary.name)&&rest.length&&!(rest.length===1&&/\.png$/i.test(rest[0].name)))throw Error('PDF 仅可搭配一张 PNG 预览');
      return [await uploadBrowserFile(primary,rest)];
     }
     const added=[];for(const file of files)added.push(await uploadBrowserFile(file));return added;
    });
   };
   addButton.onclick=()=>nativeClipboard();
   pane.addEventListener('paste',event=>{
    if(event.defaultPrevented||pending)return;
    const data=event.clipboardData,file=[...(data?.files||[])].find(f=>f.type?.startsWith('image/')||/\.(?:emf|svg)$/i.test(f.name));
    const plain=data?.getData('text/plain')||'',rich=data?.getData('text/html')||'';
    if(file||(!plain&&(!rich||/<(?:img|svg)\b/i.test(rich)))){event.preventDefault();event.stopPropagation();nativeClipboard(file);}
   });
   paint();
  },onOk:()=>{
   if(pending)throw Error('图形仍在读取，请稍候');
   if(state.saving||state.session!==session||state.md!==snapshot||state.draftId!==draftId||state.documentId!==docId)throw Error('文稿已变化，请重新打开组图');
   working.caption=caption.value;working.columns=+columns.value;
   if(rowsSelect.value==='auto')delete working.rows;else working.rows=+rowsSelect.value;
   if(!labels.checked)working.showSubfigureLabels=false;else delete working.showSubfigureLabels;
   return root.ReportLayout.validateGroup(working);
  }});
 }

 async function attachmentTarget(target){
  if(!target.current())throw Error('文稿已变化，请重新定位后插入');
  if(!state.markdownFile)return target;
  if(!await ctx.ensureAttachmentProject())return null;
  // The user-approved conversion changes session and storage, not the text.
  if(state.md!==target.md)throw Error('另存为工程后文稿已变化，请重新定位后插入');
  return ctx.blockTarget(target);
 }
 async function insertGroup(target){
  target=await attachmentTarget(target);if(!target)return;
  const obj=await groupDialog();if(!obj)return;
  if(ctx.insertBlock(root.ReportLayout.groupSnippet(obj),target))ctx.toast('组图已暂存；按“保存”写入正式文档');
 }

 async function editGroup(block){
  if(!block||state.saving)return;
  try{
   ctx.currentBlockRange(block);const original=block._sourceRaw,obj=root.ReportLayout.parseGroup(original),accepted=await groupDialog(obj);
   if(!accepted||JSON.stringify(obj)===JSON.stringify(accepted))return;
   ctx.currentBlockRange(block);await ctx.replaceInBlock(block,()=>root.SourceBlocks.replacement(original,root.ReportLayout.groupSnippet(accepted)));
  }catch(error){ctx.toast(error.message);ctx.scheduleRender();}
 }

 function addUploadedFigure(reply,target){
  const fig=figureDefault('image',reply.path);fig.caption='';
  if(reply.vector_source)fig.vectorSource=reply.vector_source;
  if(reply.source_asset)fig.sourceAsset=reply.source_asset;
  if(reply.raster_fallback)fig.rasterFallback=reply.raster_fallback;
  if(reply.rendition)fig.rendition=reply.rendition;
  if(!ctx.insertBlock(figureSnippet(fig),target))return;
  if(reply.warnings?.length)ctx.toast(reply.warnings.join('；').slice(0,260));
  else ctx.toast(reply.vector_source?'EMF 原件已保留；预览格式：'+(reply.path.endsWith('.svg')?'SVG 矢量':'PNG 备用'):'图片已暂存；按「保存正式稿」后写入正式文档');
 }

 async function insertImage(file,linkedFiles=[],context=ctx.blockTarget()){
  if(state.saving)return ctx.toast('正式保存中，请稍后添加图片');
  try{
   context=await attachmentTarget(context);if(!context)return;
   const args={name:file.name,base64:await fileToB64(file),document_id:context.docId,draft_id:context.draftId};
   if(file.name.toLowerCase().endsWith('.pdf')&&linkedFiles.length){
    if(linkedFiles.length!==1||!linkedFiles[0].name.toLowerCase().endsWith('.png'))throw Error('PDF 的备用预览只接受一张 PNG 文件');
    args.preview_base64=await fileToB64(linkedFiles[0]);
   }
   if(file.name.toLowerCase().endsWith('.svg')&&linkedFiles.length){
    args.linked_assets={};
    for(const linked of linkedFiles){
     if(linked.name in args.linked_assets)throw Error('附属图片有重名文件');
     args.linked_assets[linked.name]=await fileToB64(linked);
    }
   }
   const reply=await api('/api/upload','POST',args);
   addUploadedFigure(reply,context);
  }catch(e){ctx.toast('图片插入失败：'+e.message);}
 }

 async function pasteNativeGraphic({fallbackFile=null,target=null,mixed=false}={}){
  if(state.saving)return ctx.toast('正式保存过程中，请稍后粘贴图片');
  let context;
  try{
   context=await attachmentTarget(target||ctx.blockTarget());if(!context)return;
   if(mixed){
    const docClip=await api('/api/clipboard/document','POST',{text:null},{'X-Report-Studio-Clipboard':'user-action'});
    const block=ctx.documentModel(context.md).map.at(context.start);
    const literal=block?.type==='code'&&block.start<context.start&&block.end>context.start&&!/^report-(?:figure|table|image-group)$/.test(block.token.lang||'');
    if(literal&&!docClip.available)throw Error('普通代码块内只能粘贴文字，请先复制所需文本');
    if(docClip.available){
     if(!context.current()||editor.selectionStart!==context.start||editor.selectionEnd!==context.end)throw Error('文稿或选区在粘贴期间变化，请重新操作');
     if(literal){ctx.insertAtSelection(docClip.text,context);return;}
     await objectClipboard.pasteRich(docClip);return;
    }
    mixed=false;
   }
   const response=await fetch('/api/clipboard/paste',{
    method:'POST',headers:{'Content-Type':'application/json','X-Report-Studio-Clipboard':'user-action'},
    body:JSON.stringify({document_id:context.docId,draft_id:context.draftId})});
   const reply=await response.json();
   if(!response.ok||!reply.ok)throw Error(reply.error||`HTTP ${response.status}`);
   addUploadedFigure(reply,context);
  }catch(error){
   if(context&&fallbackFile&&!mixed)await insertImage(fallbackFile,[],context);
   else if(target||!/没有可读取的|仅在 Windows/.test(error.message))ctx.toast('原生图形粘贴失败：'+error.message);
  }
 }

 function handleGraphicsPaste(event){
  if(event.defaultPrevented||state.saving)return;
  const data=event.clipboardData;
  const file=[...(data?.files||[])].find(f=>f.type.startsWith('image/')||/\.(?:emf|svg)$/i.test(f.name));
  const plain=data?.getData('text/plain')||'';
  const rich=data?.getData('text/html')||'';
  if(file||(!plain&&(!rich||/<(?:img|svg)\b/i.test(rich)))){
   event.preventDefault();pasteNativeGraphic({fallbackFile:file,mixed:!plain&&!rich});
  }
 }

 return {
  FIGURE_LANG,figureDefault,figureValidate,figureSnippet,parseFigureBlock,
  figureElement,insertFigureDialog,editFigure,
  groupElement,groupDialog,insertGroup,editGroup,
  diagramDialog,editDiagram,
  fileToB64,blobToB64,insertImage,pasteNativeGraphic,handleGraphicsPaste
 };
}

const api={FIGURE_LANG,figureValidate,figureSnippet,parseFigureBlock,fileToB64,blobToB64,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportFigureDialogs=api;
})(typeof window!=='undefined'?window:globalThis);
