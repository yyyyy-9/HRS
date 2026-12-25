/* Object numbering, cross-reference insertion/editing, and toolbar/snippet authoring commands. */
(function(root){
'use strict';

function referenceLabels(choices,map){
 const counts=new Map();
 for(const choice of choices){
  const text=choice.parts.join(' · '),end=/[\uD800-\uDBFF]/.test(text.charAt(139))?139:140;
  choice.label=text.length>140?text.slice(0,end)+'…':text;
  counts.set(choice.label,(counts.get(choice.label)||0)+1);
 }
 for(const choice of choices)if(counts.get(choice.label)>1)choice.label+=' · 第 '+map.lineAt(choice.record.start)+' 行';
 return choices;
}

function referenceObjectName(entry){
 if(entry.caption?.trim())return entry.caption;
 if(entry.kind==='equation')return entry.record.token.equation.tex;
 if(entry.kind==='table')return root.ReportObjectCatalog.tableHeaderName(entry.rows[0].map(cell=>cell?.text||''));
 if(entry.images)return entry.images.find(image=>image.caption?.trim())?.caption||'';
 return entry.alt||'';
}

function create(ctx){
 const {$,state,editor,preview,api,highlightColors,freshID}=ctx;

 function writeReference(bookmark,token,kind,target=null){
  const {start,end}=bookmark;
  if(target){
   const overlaps=start<target.to&&(end>target.from||start===target.from);
   const sameLineEnd=start===target.to&&state.md.charAt(start-1)!=='\n';
   if(overlaps||sameLineEnd)throw Error('请把引用插入位置放在目标标题或对象之外');
  }
  const left=/[A-Za-z0-9_@-]/.test(state.md.charAt(start-1))?' ':'',right=/[A-Za-z0-9_@-]/.test(state.md.charAt(end))?' ':'';
  const insert=left+token+right,insertion={from:start,to:end,insert};
  const changes=target?[target,insertion].sort((a,b)=>a.from-b.from||a.to-b.to):insertion;
  const shift=target&&target.to<=start?target.insert.length-(target.to-target.from):0;
  ctx.applySourceChanges(changes,{anchor:start+shift+insert.length},kind);
 }

 async function insertSectionReference(){
  ctx.commitSource();ctx.commitFocusedVisual();if(state.saving)return ctx.toast('正在正式保存，请稍候');
  const snapshot=state.md,session=state.session,bookmark={start:editor.selectionStart,end:editor.selectionEnd};
  const model=ctx.documentModel(snapshot),{map}=model;
  const context=new Map(root.ReportSections.index(snapshot,map).map(section=>[section.start,section.path]));
  const sections=referenceLabels(map.blocks.filter(block=>block.section?.valid&&block.section.title&&(!block.section.id||map.object(block.section.id)===block)).map(record=>({record,parts:context.get(record.start)})),map);
  if(!sections.length)return ctx.toast('请先添加 # 至 ###### 的章节标题');
  let picker;
  const choice=await ctx.modal({title:'插入章节标题引用',kicker:'按章节选择',note:'改名或调序后，引用仍指向同一章节。',body:outer=>{
   picker=document.createElement('select');picker.className='draft-picker';picker.setAttribute('aria-label','引用章节');
   for(const item of sections)picker.append(new Option(item.label,String(item.record.index)));
   outer.append(picker);
  },onOk:()=>sections.find(item=>item.record.index===+picker.value)?.record||false,okText:'插入引用'});
  if(!choice)return;
  try{
   if(state.saving||state.session!==session)throw Error('文档已切换或正在保存');root.SourceMap.assertRange(state.md,choice,choice.raw,snapshot);
   let id=choice.section.id,target=null;
   if(!id){
    id='sec-'+freshID().slice(0,12);const frame=root.SourceMap.textFrame(choice.raw,choice.token.depth);
    const at=choice.raw.length-frame.suffix.length;
    target={from:choice.start,to:choice.end,insert:choice.raw.slice(0,at)+' {#'+id+'}'+frame.suffix};
   }
   writeReference(bookmark,'@sec:'+id,'section-reference',target);await ctx.render();
  }catch(error){ctx.toast(error.message);}
 }

 async function insertObjectReference(){
  ctx.commitSource();ctx.commitFocusedVisual();if(state.saving)return ctx.toast('正在正式保存，请稍候');
  const snapshot=state.md,session=state.session,model=ctx.documentModel(snapshot),{map,catalog,notebook}=model;
  const bookmark={start:editor.selectionStart,end:editor.selectionEnd};
  if(editor.view.state.field(root.SourceEditor.extensionAPI.sourceBlocks).some(b=>bookmark.start>b.from&&bookmark.start<b.to)||map.at(bookmark.start)?.type==='reportEquation')return ctx.toast('请把光标放在普通正文里');
  const topic=ctx.currentTopic(model),scoped=topic?notebook.presentation(topic.key).catalog:catalog;
  const kinds={table:'tbl',figure:'fig',equation:'eq'},choices=[];
  let heading=null,recordIndex=0;
  for(const entry of catalog.items){
   if(!entry.valid||entry.duplicate)continue;
   const record=entry.record,kind=kinds[entry.kind];if(!kind)continue;
   while(recordIndex<record.index){const before=map.blocks[recordIndex++];if(before.type==='heading')heading=root.ReportNotebook.title(before.token);}
   const owner=notebook.at(record.start),showNumber=entry.kind==='equation'?state.renderOptions.show_equation_numbers:state.renderProfile==='engineering'||state.renderOptions.show_object_numbers;
   const number=showNumber&&scoped.byRecord.get(record.index)?.label;
   let type=entry.kind==='table'?'表格':'公式';
   if(entry.kind==='figure')type=entry.images?'组图':entry.sourceKind==='mermaid'||entry.source?'流程图':'图片';
   const name=referenceObjectName(entry).replace(/\s+/g,' ').trim();
   const context=notebook.topics.length>1&&owner.title!==heading?[owner.title,heading].filter(Boolean).join(' / '):heading;
   choices.push({kind,parts:[number||type,name||(number?type:''),context].filter(Boolean),entry,record});
  }
  if(!choices.length)return ctx.toast('请先插入图表或块公式；已有普通对象可先打开编辑窗口确认身份');
  referenceLabels(choices,map);
  let picker,category=choices[0].kind;
  const selected=await ctx.modal({title:'选择引用对象',kicker:'按题注或内容选择',note:'引用会随图表、公式的编号和顺序更新。',body:outer=>{
   const tabs=document.createElement('div');tabs.className='reference-tabs';tabs.setAttribute('role','tablist');outer.append(tabs);
   picker=document.createElement('select');picker.className='draft-picker';picker.setAttribute('aria-label','选择引用对象');outer.append(picker);
   function paint(){picker.replaceChildren();for(const entry of choices.filter(x=>x.kind===category))picker.append(new Option(entry.label,String(entry.record.index)));
    tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.kind===category)));$('modal-ok').disabled=!picker.options.length;}
   for(const [kind,label] of [['fig','图'],['tbl','表'],['eq','公式']]){
    const tab=document.createElement('button');tab.type='button';tab.className='reference-tab';tab.setAttribute('role','tab');tab.dataset.kind=kind;tab.textContent=label+' · '+choices.filter(x=>x.kind===kind).length;tab.onclick=()=>{category=kind;paint();};tabs.append(tab);
   }paint();
  },onOk:()=>picker.value?choices.find(item=>item.record.index===+picker.value)||false:false,okText:'插入引用'});
  if(!selected)return;
  if(state.saving||state.session!==session||state.md!==snapshot)return ctx.toast('文稿已变化，请重新选择引用');
  const id=selected.entry.id||selected.kind+'-'+freshID().slice(0,12);
  let target=null;
  if(!selected.entry.id){
   const entry=selected.entry,record=entry.record;let end=record.end,next;
   if(selected.kind==='eq'){const newline=snapshot.includes('\r\n')?'\r\n':'\n';next=root.ReportEquations.identityLine(id)+newline+record.raw;}
   else if(selected.kind==='tbl'){
    const caption=entry.captionRecord;
    if(caption){end=caption.end;const raw=snapshot.slice(record.start,end),content=raw.trimEnd();next=content+' {#'+id+'}'+raw.slice(content.length);}
    else{const newline=record.raw.includes('\r\n')?'\r\n':'\n',tail=record.raw.match(/(?:\r?\n)+$/)?.[0]||'';next=record.raw.slice(0,record.raw.length-tail.length)+newline+': {#'+id+'}'+tail;}
   }else{const object=ctx.figureDefault('mermaid');object.id=id;object.caption='';object.source=record.token.text;next=root.SourceBlocks.replacement(record.raw,root.ReportFigureDialogs.figureSnippet(object));}
   target={from:record.start,to:end,insert:next};
  }
  writeReference(bookmark,'@'+selected.kind+':'+id,'object-reference',target);await ctx.render();
 }

 function numberObjects(container,map=ctx.getPositionMap(),context={}){
  const profile=context.profile??state.renderProfile,options=context.options??state.renderOptions;
  const error=context.error||(message=>state.renderErrors.push(message));
  const captionInline=context.captionInline||ctx.appendCaptionInline;
  const remember=context.remember||((link,reference)=>ctx.getReferenceRecords().set(link,reference));
  const objects=new Map(),catalog=root.ReportObjectCatalog.indexDOM(container);
  const showObjects=profile==='engineering'||options.show_object_numbers,showEquations=options.show_equation_numbers;
  const sections=new Map();for(const record of map?.blocks||[])if(record.section?.id&&record.section.valid)sections.set(record.section.id,(sections.get(record.section.id)||0)+1);
  for(const entry of context.referenceCatalog?.items||container._sourceObjectCatalog?.items||[]){
   if(!entry.id||!entry.valid||entry.duplicate)continue;
   const name=entry.caption||entry.rows?.[0]?.filter(Boolean).map(c=>c.text).join(' · ')||(entry.kind==='equation'?'该公式':entry.kind==='table'?'表':'图');
   const show=entry.kind==='equation'?showEquations:showObjects;
   objects.set(entry.id,{label:show?entry.label:name,sourceEntry:entry,kind:{table:'tbl',figure:'fig',equation:'eq'}[entry.kind]});
  }
  for(const record of map?.blocks||[])if(record.section?.id)objects.set(record.section.id,{label:'“'+root.ReportNotebook.title(record.token)+'”节',kind:'sec'});
  for(const entry of catalog.items){
   const node=entry.node,id=entry.id,kind=entry.kind;
   if(!entry.valid||entry.duplicate){error('对象 ID 重复或无效：'+id);continue;}
   if(kind==='table'||kind==='figure'){
    let caption=node.querySelector(kind==='table'?'caption':'figcaption');
    if(!caption){caption=document.createElement(kind==='table'?'caption':'figcaption');caption.className=kind==='table'?'report-table-caption':'report-figure-caption';caption.dataset.captionText='';if(kind==='table')node.querySelector('table')?.prepend(caption);else node.insertBefore(caption,node.querySelector('.chart-note'));}
    const text=caption.dataset.captionText||'',content=document.createElement('span');content.className='hrs-caption-content';
    captionInline(content,text,'caption-'+(id||node.closest('.doc-block')?.dataset.mapIndex||'object'));caption.replaceChildren(content);
    root.ReportObjectCatalog.captionDisplay(caption,showObjects?entry.label:null);
   }else if(kind==='equation'){
    node.querySelectorAll('.equation-number').forEach(n=>n.remove());
    const numberNode=document.createElement('span'),text=document.createElement('span');numberNode.className='equation-number';numberNode.hidden=!showEquations;
    numberNode.dataset.numberTex='('+entry.number+')';text.className='equation-number-text';text.textContent=numberNode.dataset.numberTex;numberNode.append(text);node.append(numberNode);
   }
   node.id=id?'object-'+id:'hrs-object-'+(node.closest('.doc-block')?.dataset.mapIndex||catalog.items.indexOf(entry));
   if(id)objects.set(id,{label:kind==='equation'?(showEquations?entry.label:'该公式'):showObjects?entry.label:(node.querySelector(kind==='table'?'caption':'figcaption')?.dataset.captionText||(kind==='figure'?'图':'表')),kind:{table:'tbl',figure:'fig',equation:'eq'}[kind]});
  }
  for(const heading of container.querySelectorAll('[data-section-id]')){
   const id=heading.dataset.sectionId;if(sections.get(id)>1){error('章节 ID 重复：'+id);continue;}
   heading.id='object-'+id;const label=heading.cloneNode(true);label.querySelectorAll('.hrs-heading-number').forEach(n=>n.remove());objects.set(id,{label:'“'+label.textContent+'”节',kind:'sec'});
  }
  const walker=document.createTreeWalker(container,NodeFilter.SHOW_TEXT),candidates=[];let node;
  while((node=walker.nextNode())){
   if(!node.textContent.includes('@'))continue;
   if(node.parentElement?.closest('pre,code,figure,.mermaid-card,.markdown-math,.hrs-table-tools,.hrs-table-source,caption,.report-table-wrap:not([data-pipe-table="1"])'))continue;
   candidates.push(node);
  }
  const usedReferences=new Set();
  for(const textNode of candidates){
   const content=textNode.textContent,regexp=root.SourceMap.referencePattern(),frag=document.createDocumentFragment();
   let off=0,m;
   while((m=regexp.exec(content))){
    frag.append(document.createTextNode(content.slice(off,m.index)));
    const id=m[2],block=textNode.parentElement.closest('.doc-block'),mapped=map?.blocks[+block?.dataset.mapIndex];
    const reference=mapped?.references.find(ref=>ref.raw===m[0]&&!usedReferences.has(ref));if(reference)usedReferences.add(reference);
    if(!reference){frag.append(document.createTextNode(m[0]));off=m.index+m[0].length;continue;}
    const entry=map?.object(id)?objects.get(id):null;
    const link=document.createElement(entry&&entry.kind===m[1]&&!textNode.parentElement.closest('a')?'a':'span');
    if(entry&&entry.kind===m[1]){link.className='object-xref';link.textContent=entry.sourceEntry?context.referenceLabel?.(entry.sourceEntry,entry.label)??entry.label:entry.label;link.href='#object-'+id;}
    else{error('无效图表引用：@'+m[1]+':'+id);link.className='object-xref-invalid';link.textContent='[无效引用 '+m[0]+']';}
    link.dataset.xrefRaw=m[0];link.dataset.xrefTarget=id;link.dataset.xrefKind=m[1];link.contentEditable='false';link.title=context.editable===false?'单击定位对象':'单击定位对象；双击修改引用 ID';
    if(reference)remember(link,{...reference,source:map.source});frag.append(link);off=m.index+m[0].length;
   }
   if(off){frag.append(document.createTextNode(content.slice(off)));textNode.replaceWith(frag);}
  }
  container.dataset.hrsRenderProfile=profile;
  root.ReportObjectCatalog.applyDisplay(container,showObjects,showEquations);
  root.ReportObjectCatalog.tableChrome(container,profile,context.editable===false?null:table=>table.dispatchEvent(new MouseEvent('dblclick',{bubbles:true})));
  return objects;
 }

 function sourceEditRequested(){
  if(state.view!=='reading')return false;
  ctx.switchView('split');ctx.toast('已切换到分屏；请先在 Markdown 中选择文字或指定插入位置，再执行编辑');return true;
 }

 function insertAtSelection(text,bookmark=null,selection=null){
  ctx.getScrollFollow()?.suspend();
  if(state.saving)return ctx.toast('正式保存过程中，请稍后插入');
  if(state.selectedBlock&&!state.selectedBlock.isConnected)state.selectedBlock=null;
  if(state.view==='reading'&&!bookmark&&sourceEditRequested())return;
  const a=bookmark?.start??editor.selectionStart,b=bookmark?.end??editor.selectionEnd;
  const scrollTop=editor.scrollTop,scrollLeft=editor.scrollLeft;
  const scroller=$('preview-pane').querySelector('.page-scroll'),previewScroll=scroller.scrollTop;
  const oldWindowY=window.scrollY,oldWindowX=window.scrollX;
  ctx.replaceSourceRange(a,b,text,'insert',selection??undefined);
  editor.focus({preventScroll:true});editor.scrollTop=scrollTop;editor.scrollLeft=scrollLeft;scroller.scrollTop=previewScroll;
  if(window.scrollY!==oldWindowY||window.scrollX!==oldWindowX)window.scrollTo(oldWindowX,oldWindowY);
  return true;
 }

 // Capture once, before a dialog or native file picker can take focus.
 function blockTarget(range=null){
  const {session,md,documentId:docId,draftId}=state;
  const current=()=>session===state.session&&md===state.md&&md===editor.value&&
   docId===state.documentId&&draftId===state.draftId;
  return {md,docId,draftId,current,blank:range?.blank,
   start:range?.start??editor.selectionStart,end:range?.end??editor.selectionEnd};
 }
 function insertBlock(body,target,selectText=''){
  if(!target.current()||state.view==='reading'){
   ctx.toast('文稿已变化，请重新定位后插入');return false;
  }
  const newline=target.blank?.newline??(target.md.includes('\r\n')?'\r\n':'\n');
  const {prefix,suffix}=target.blank||{prefix:newline,suffix:newline};
  const text=prefix+body.replace(/\r?\n/g,newline)+suffix;
  const offset=selectText?text.indexOf(selectText):-1;
  if(offset<0)return insertAtSelection(text,target);
  const anchor=target.start+offset;
  return insertAtSelection(text,target,{anchor,head:anchor+selectText.length});
 }

 function insertInlineMath(){
  if(sourceEditRequested())return;
  if(state.saving)return ctx.toast('正式保存中，稍后再插入公式');
  const start=editor.selectionStart,end=editor.selectionEnd;
  let result;try{result=root.ReportInlineMath.inlineSnippet(editor.value.slice(start,end));}catch(error){return ctx.toast(error.message);}
  insertAtSelection(result.markdown,null,{anchor:start+result.selectionStart,head:start+result.selectionEnd});
 }

 function insertHighlight(color=root.ReportSettings.highlights.default){
  if(sourceEditRequested())return;
  if(state.renderProfile!=='free')return ctx.toast('高亮属于自由笔记；工程报告保留文字，不使用彩色装饰');
  if(state.saving)return ctx.toast('保存中，请稍后高亮');
  const mapped=ctx.syncPreviewSelection();if(mapped)ctx.commitFocusedVisual();
  const selection=mapped?null:window.getSelection(),node=selection?.anchorNode;
  const block=(node?.nodeType===1?node:node?.parentElement)?.closest('.doc-block');
  if(block&&preview.contains(block)&&!selection.isCollapsed){
   if(!block.contains(selection.focusNode)||block.dataset.editable!=='1')return ctx.toast('请选中同一正文段落中的文字，或在 Markdown 中选择源码');
   const mark=document.createElement(color==='clear'?'span':'mark');if(color!=='clear')mark.style.backgroundColor=highlightColors[color];
   const range=selection.getRangeAt(0);mark.append(range.extractContents());range.insertNode(mark);
   ctx.commitVisual(block);state.visualFocused=null;state.visualPending=false;ctx.scheduleRender();return;
  }
  const a=editor.selectionStart,b=editor.selectionEnd,text=editor.value.slice(a,b)||'重点文字';
  if(color==='clear'){
   const result=root.ReportNotes.clearHighlight(editor.value,a,b,root.marked);
   if(!result)return ctx.toast('请选择高亮文字或将光标放在高亮文字内');
   insertAtSelection(result.text,{start:result.from,end:result.to});return;
  }
  const plain=text.replace(/^==([\s\S]*)==$/,'$1').replace(/^<mark\b[^>]*>([\s\S]*)<\/mark>$/i,'$1');
  const value=color===root.ReportSettings.highlights.default?'=='+plain+'==':'<mark style="background-color:'+highlightColors[color]+'">'+plain+'</mark>';
  insertAtSelection(value,{start:a,end:b});
 }

 async function insertFootnote(){
  if(sourceEditRequested()||state.saving)return;ctx.commitSource();ctx.commitFocusedVisual();
  const source=state.md,session=state.session,position=editor.selectionEnd;
  let field;
  const body=await ctx.modal({title:'插入脚注说明',kicker:'引用 · 脚注',note:'生成当前位置的脚注引用和文末定义。Word 导出为原生脚注；表题中也可使用同一引用。',body:outer=>{field=document.createElement('textarea');field.rows=4;field.placeholder='脚注说明';outer.append(field);},isDirty:()=>field.value.trim().length>0,onOk:()=>{const value=field.value.trim();if(!value)throw Error('请填写脚注说明');return value;},okText:'插入脚注'});
  if(!body)return;if(state.session!==session||source!==state.md)return ctx.toast('文稿已变化，请重新插入脚注');
  let number=1;while(new RegExp('\\[\\^fn'+number+'\\]').test(source))number++;
  const key='fn'+number,newline=source.includes('\r\n')?'\r\n':'\n';
  const reference='[^'+key+']',definition=newline+newline+'[^'+key+']: '+body.replace(/\r?\n/g,newline+'    ')+newline;
  ctx.applySourceChanges([{from:position,insert:reference},{from:source.length,insert:definition}],{anchor:position+reference.length},'insert-footnote');editor.focus();
 }

 async function insertTextSnippet(target){
  const snapshot=target.md,sections=root.ReportSections.index(snapshot,ctx.currentSourceMap());
  await root.ReportSnippets.open({modal:ctx.modal,sections,request:data=>api('/api/text-snippets','POST',data,{'X-Report-Studio-Clipboard':'user-action'}),insert:async result=>{
   const same=()=>{if(!target.current()||state.saving||state.view==='reading')throw Error('文稿已变化，请重新插入片段');};same();
   const marker='HRS_CURSOR_'+freshID(),now=new Date(),date=[now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
   const text=root.ReportSnippets.expand(result.text,result.values,date,marker);await ctx.finishDraftWrites();same();
   const reply=await api('/api/objects/paste','POST',{document_id:state.documentId,draft_id:state.draftId,target_markdown:snapshot,bundle:{format:'hrs-object-clipboard-v1',markdown:text,assets:{},operation:'copy'}},{'X-Report-Studio-Clipboard':'user-action'});same();
   const {start,end,blank}=target;
   const edit=result.section?root.ReportSections.edit(snapshot,result.section,reply.markdown,'append'):
    {start,end,replacement:(blank?.prefix||'')+reply.markdown+(blank?.suffix||'')};
   const newline=snapshot.includes('\r\n')?'\r\n':'\n';edit.replacement=edit.replacement.replace(/\r\n?|\n/g,newline);
   const cursor=edit.replacement.indexOf(marker);edit.replacement=edit.replacement.split(marker).join('');
   ctx.replaceSourceRange(edit.start,edit.end,edit.replacement,'snippet',{anchor:edit.start+(cursor<0?edit.replacement.length:cursor)});editor.focus();await ctx.render();
  }});
 }

 // Capture the same insertion target for immediate commands and dialogs.
 // Only a snippet can also be inserted inline or appended to a named section.
 const positionedCommands=new Map([
  ['snippet',insertTextSnippet],['paste-graphic',ctx.pasteGraphic],
  ['table',ctx.insertTableDialog],['figure',ctx.insertFigureDialog],['image',ctx.pickImage],['image-group',ctx.insertGroup],
  ['code',target=>insertBlock('```python\nprint("hello")\n```',target)],
  ['math',target=>{
   const tex='\\eta=\\frac{\\Delta L}{L_0}',id='eq-'+freshID().slice(0,12);
   if(insertBlock(root.ReportEquations.snippet(tex,id),target,tex))ctx.toast('已插入块公式；编号由文档的「公式编号」设置控制');
  }]
 ]);
 for(const [index,label] of Array.from('一二三四五六').entries()){
  const level=index+1;
  positionedCommands.set('h'+level,target=>insertBlock('#'.repeat(level)+' '+label+'级标题',target));
 }
 for(const style of root.ReportListStyles.STYLES){
  positionedCommands.set(style==='bullet'?'list':'list-'+style,target=>{
   const selected=target.md.slice(target.start,target.end);
   return insertBlock(root.ReportListStyles.listSnippet(style,selected),target);
  });
 }
 function insertCommand(type){
  if(sourceEditRequested())return;
  const insert=positionedCommands.get(type);
  const selection=window.getSelection(),previewIntent=selection?.anchorNode&&preview.contains(selection.anchorNode);
  const mode=type==='snippet'?'snippet':insert?'block':'inline';
  const range=ctx.syncPreviewSelection(mode);
  if(range){if(!ctx.commitFocusedVisual())return;}
  else if(previewIntent||state.visualFocused)return ctx.toast('请在同一正文段落或列表项内选择文字；复杂布局可在 Markdown 中定位后插入');
  if(insert){
   if(state.saving)return ctx.toast('正式保存过程中，请稍后插入');
   Promise.resolve(insert(blockTarget(range))).catch(error=>ctx.toast(error.message));
   return;
  }
  const sel=editor.value.slice(editor.selectionStart,editor.selectionEnd);
  const snippets={bold:sel?'**'+sel+'**':'**加粗文字**',italic:sel?'*'+sel+'*':'*斜体文字*'};
  if(type==='inline-math'){insertInlineMath();return;}
  if(type==='highlight'){insertHighlight();return;}
  if(type==='footnote'){$('ref-picker').open=false;insertFootnote().catch(e=>ctx.toast(e.message));return;}
  if(type==='section-ref'){insertSectionReference().catch(error=>ctx.toast(error.message));return;}
  if(type==='object-ref'){insertObjectReference().catch(error=>ctx.toast(error.message));return;}
  if(snippets[type])insertAtSelection(snippets[type]);
 }

 async function editBlockSource(block){
  if(state.saving)return;try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  const start=+block.dataset.start,end=+block.dataset.end,old=state.md.slice(start,end);let field;
  const note=block.dataset.type==='hrsFootnoteDef',tail=note?old.match(/(?:\r?\n[ \t]*)+$/)?.[0]||'':'',initialText=note?old.trimEnd():old;
  const value=await ctx.modal({title:note?'编辑脚注定义':'编辑 Markdown 块',kicker:'源码',body:outer=>{field=ctx.modalTextarea(outer,'这里只修改选中块，不影响其它段落',initialText,280);},isDirty:()=>field.value.replace(/\r\n?/g,'\n')!==initialText.replace(/\r\n?/g,'\n'),onOk:()=>field.value});
  if(typeof value==='string')try{await ctx.replaceInBlock(block,()=>root.SourceMap.replaceNormalizedText(old,note?value.trimEnd()+tail:value));}catch(e){ctx.toast(e.message);ctx.scheduleRender();}
 }

 async function editSourceObject(fence){
  try{
   const raw=state.md.slice(fence.from,fence.to);
   if(raw!==editor.value.slice(fence.from,fence.to))return ctx.toast('源码位置已变化，请重试');
   ctx.commitFocusedVisual();
   if(ctx.getPositionMap()?.source!==state.md)await ctx.render();
   const block=preview.querySelector(`.doc-block[data-start="${fence.from}"]`);
   if(!block||!block._sourceRaw.startsWith(raw.trimEnd()))return ctx.toast('对象位置已变化，请重新选择');
   const work=fence.language===root.ReportTableCards.TABLE_LANG?ctx.editStructuredTable(block):fence.language===root.ReportFigureDialogs.FIGURE_LANG?ctx.editFigure(block):fence.language==='report-image-group'?ctx.editGroup(block):fence.language==='mermaid'?ctx.editDiagram(block):editBlockSource(block);
   await work;
  }catch(e){ctx.toast('编辑未执行：'+e.message);}
 }

 async function editReference(element){
  if(state.saving)return;
  ctx.commitFocusedVisual();const reference=ctx.getReferenceRecords().get(element),block=element.closest('.doc-block');
  try{ctx.currentBlockRange(block);if(!reference)return editBlockSource(block);root.SourceMap.assertRange(state.md,reference,reference.raw,reference.source);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  const snapshot=state.md,session=state.session;let kind,id;
  const accepted=await ctx.modal({title:'修改交叉引用',kicker:'引用对象 ID',note:'显示编号由对象顺序计算；此处保存稳定对象 ID',body:outer=>{
   const label=document.createElement('label');label.className='xref-editor-kind';label.textContent='对象类型 ';
   kind=document.createElement('select');kind.setAttribute('aria-label','引用类型');for(const [value,text] of [['fig','图'],['tbl','表'],['sec','章节'],['eq','公式']]){const option=document.createElement('option');option.value=value;option.textContent=text;kind.append(option);}kind.value=reference.kind;label.append(kind);outer.append(label);
   id=document.createElement('input');id.className='xref-id-input';id.setAttribute('aria-label','引用对象 ID');id.value=reference.target;id.maxLength=64;outer.append(id);
   const help=document.createElement('p');help.className='modal-help';help.textContent='例如 fig-flow001、tbl-test001、eq-energy 或 sec-result；章节在标题末尾写 {#sec-result}。目标不存在时正式保存会拒绝。';outer.append(help);
  },isDirty:()=>'@'+kind.value+':'+id.value.trim()!==reference.raw,onOk:()=>{const value=id.value.trim();if(!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(value)||!value.startsWith(kind.value+'-')||value.length<=kind.value.length+1)throw Error('ID 须以所选类型 fig-、tbl-、eq- 或 sec- 开头');return '@'+kind.value+':'+value;}});
  if(typeof accepted!=='string'||accepted===reference.raw)return;
  try{if(state.session!==session)throw Error('文档已切换');root.SourceMap.assertRange(state.md,reference,reference.raw,snapshot);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  ctx.changed(state.md.slice(0,reference.start)+accepted+state.md.slice(reference.end),'reference');await ctx.render();
 }

 return {
  insertSectionReference,insertObjectReference,numberObjects,
  sourceEditRequested,insertAtSelection,blockTarget,insertBlock,insertInlineMath,insertHighlight,
  insertFootnote,insertCommand,editSourceObject,editBlockSource,editReference
 };
}

const api={referenceLabels,referenceObjectName,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportReferences=api;
})(typeof window!=='undefined'?window:globalThis);
