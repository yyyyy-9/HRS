/* Preview inline prose/heading/list visual editor, caption editor, Markdown copy, and preview DOM events. */
(function(root){
'use strict';

function create(ctx){
 const {$,state,preview,editor,sourceActions,objectClipboard,escapeHTML,freshID}=ctx;
 let captionEditor=null;

 function toMDInline(node){
  if(node.nodeType===Node.TEXT_NODE)return (node.nodeValue||'').replace(/([\\*_`[\]])/g,'\\$1');
  if(node.nodeType!==Node.ELEMENT_NODE)return '';
  const e=node,tag=e.tagName;
  if(e.classList.contains('hrs-heading-number')||e.classList.contains('hrs-block-times'))return '';
  if(tag==='INPUT'&&e.type==='checkbox')return '';
  if(tag==='SUP'&&e.querySelector('[data-hrs-footnote-ref]'))return '[^'+e.querySelector('[data-hrs-footnote-ref]').dataset.hrsFootnoteRef+']';
  const reference=ctx.getReferenceRecords().get(e);if(reference)return reference.raw;
  if(e.classList.contains('markdown-math'))return e.dataset.raw||(e.dataset.display==='1'?'$$'+e.dataset.tex+'$$':'$'+e.dataset.tex+'$');
  const inner=()=>Array.from(e.childNodes).map(toMDInline).join('');
  if(e.dataset.hrsHighlight==='markdown')return '=='+inner()+'==';
  if(tag==='STRONG'||tag==='B')return '**'+inner()+'**';
  if(tag==='EM'||tag==='I')return '*'+inner()+'*';
  if(tag==='DEL'||tag==='S')return '~~'+inner()+'~~';
  if(tag==='CODE'){
   const raw=e.textContent||'';
   let maxRun=0;for(const m of raw.matchAll(/`+/g))if(m[0].length>maxRun)maxRun=m[0].length;
   const fence='`'.repeat(maxRun+1);
   const pad=/^`|`$/.test(raw)||(raw.length&&raw.trim()&&raw.startsWith(' ')&&raw.endsWith(' '))?' ':'';
   return fence+pad+raw+pad+fence;
  }
  if(tag==='BR')return '  \n';
  if(tag==='MARK'){
   const color=e.style.backgroundColor||ctx.highlightColors[root.ReportSettings.highlights.default];
   return '<mark style="background-color:'+escapeHTML(color)+'">'+inner()+'</mark>';
  }
  if(tag==='A')return '['+inner()+']('+e.getAttribute('href')+')';
  if(tag==='DIV')return inner()+'\n';
  return inner();
 }

 function syncPreviewSelection(){
  if(state.view!=='split'||state.saving)return false;
  const selection=window.getSelection();if(!selection?.rangeCount)return false;
  const parent=node=>node?.nodeType===1?node:node?.parentElement;
  const target=parent(selection.anchorNode)?.closest('[data-block-editor]'),block=target?.closest('.doc-block');
  if(!target||!preview.contains(target)||!target.contains(selection.focusNode))return false;
  const frame=target._visualFrame,body=[...target.childNodes].map(toMDInline).join('');
  if(!frame||body!==frame.body)return false;
  const offsets=root.SourceMap.inlineOffsets(target,selection.getRangeAt(0),toMDInline);if(!offsets)return false;
  const {start:a,end:b}=offsets;
  const start=target._listFrame?.start??(+block.dataset.start+frame.prefix.length);
  const sourceOffset=value=>body.slice(0,value).replace(/\n/g,frame.newline).length;
  const old=block._sourceDocument,oldRange={start:start+sourceOffset(a),end:start+sourceOffset(b)};
  let next;try{next=ctx.rebaseDisplayedRange(old,oldRange,old.slice(oldRange.start,oldRange.end));}catch{return false;}
  if(ctx.currentSourceMap().at(next.start)?.type!==block.dataset.type)return false;
  sourceActions?.clear();if(editor.selectionStart!==next.start||editor.selectionEnd!==next.end)editor.setSelectionRange(next.start,next.end);
  return true;
 }

 async function insertListItem(target){
  if(!syncPreviewSelection())return ctx.toast('列表位置正在更新，请稍后再换行');
  const marker=target._listFrame.marker.replace(/\[[ xX]\]/,'[ ]').replace(/(\d+)([.)])([ \t]+)$/,(_,n,ending,space)=>(Number(n)+1)+ending+space);
  const newline=target._visualFrame.newline,session=state.session;
  commitFocusedVisual();ctx.insertAtSelection(newline+marker);
  const position=editor.selectionEnd,snapshot=state.md;ctx.cancelRenderTimer();await ctx.render();
  if(state.md!==snapshot||state.session!==session)return;
  const next=[...preview.querySelectorAll('[data-block-editor]')].find(node=>node._listFrame&&node._listFrame.start<=position&&position<=node._listFrame.end);
  if(next){beginVisual(next.closest('.doc-block'),true,next);const range=document.createRange();range.selectNodeContents(next);range.collapse(true);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);}
 }

 function beginVisual(block,focus=true,target=null){
  if(state.view==='reading')return;
  if(state.saving)return ctx.toast('正式保存中，请稍后编辑');
  target=target||block.querySelector('[data-block-editor]');if(!target)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  if(state.visualFocused&&(state.visualFocused!==block||state.visualTarget!==target))commitFocusedVisual();
  const selection=window.getSelection(),saved=focus&&selection?.rangeCount&&target.contains(selection.anchorNode)&&target.contains(selection.focusNode)?selection.getRangeAt(0).cloneRange():null;
  state.visualFocused=block;state.visualTarget=target;state.selectedBlock=block;target.contentEditable='true';
  if(focus){target.focus({preventScroll:true});if(saved){selection.removeAllRanges();selection.addRange(saved);}}
 }

 function commitVisual(block,{typing=false}={}){
  if(!block||state.view!=='split')return;
  const target=state.visualTarget&&block.contains(state.visualTarget)?state.visualTarget:block.querySelector('[data-block-editor]'),frame=target?._visualFrame;if(!target||!frame)return;
  if(state.saving){state.visualPending=false;return;}
  let range;try{range=ctx.currentBlockRange(block);}catch(e){state.visualPending=false;ctx.toast(e.message);ctx.scheduleRender();return;}
  if(target.innerHTML===target._visualHTML){state.visualPending=false;ctx.updateDirty();return;}
  ctx.clearRenderedKey();
  let inline=Array.from(target.childNodes).map(toMDInline).join('');
  if(!inline)inline=' ';
  if(target.tagName==='P'||target._listFrame)inline=inline.replace(/^( {0,3})([#>]|[-+](?=\s)|\d+[.)](?=\s))/gm,(_,space,marker)=>space+(marker.length>1?marker.slice(0,-1)+'\\'+marker.slice(-1):'\\'+marker));
  const text=inline.replace(/\r?\n/g,frame.newline),item=target._listFrame;
  let {prefix,suffix}=frame;
  if(block.dataset.type==='heading'){
   // Empty headings can omit the separators needed once title text is inserted.
   if(prefix.endsWith('#'))prefix+=' ';
   if(suffix.startsWith('{#'))suffix=' '+suffix;
  }
  const newRaw=item?block._sourceRaw.slice(0,item.start-range.start)+text+block._sourceRaw.slice(item.end-range.start):prefix+text+suffix;
  state.visualPending=false;
  if(newRaw!==block._sourceRaw){
   const edit=root.SourceMap.changedRange(block._sourceRaw,newRaw);
   ctx.applySourceChanges({from:range.start+edit.start,to:range.start+edit.oldEnd,insert:newRaw.slice(edit.start,edit.end)},undefined,typing?'visual-typing:'+block.id:'visual');
   if(item){const delta=text.length-(item.end-item.start);for(const node of block.querySelectorAll('[data-block-editor]')){const f=node._listFrame;if(f&&f!==item&&f.start>=item.end){f.start+=delta;f.end+=delta;}}item.end=item.start+text.length;item.body=text;}
   block.dataset.end=String(range.start+newRaw.length);block._sourceRaw=newRaw;block._sourceDocument=state.md;target._visualFrame={...frame,prefix,body:inline,suffix};
  }
  target._visualHTML=target.innerHTML;ctx.updateDirty();
 }

 function commitFocusedVisual(){
  captionEditor?.commit();
  if(!state.visualFocused)return;
  const b=state.visualFocused;state.visualFocused=null;state.visualPending=false;
  commitVisual(b);if(state.visualTarget)state.visualTarget.contentEditable='false';state.visualTarget=null;
 }

 function prepareVisualBlocks(){
  if(state.view==='reading')return;
  const positionMap=ctx.getPositionMap();
  for(const block of preview.querySelectorAll('.doc-block[data-type="code"]')){
   if(positionMap?.blocks[+block.dataset.mapIndex]?.token.codeBlockStyle!=='indented')continue;
   const head=block.querySelector('.hrs-code-head');if(!head||head.querySelector('.hrs-code-to-prose'))continue;
   const button=document.createElement('button');button.type='button';button.className='hrs-code-copy hrs-code-to-prose';button.textContent='转为正文';
   button.title='移除当前块各行的行首空格和 Tab，按普通 Markdown 显示；可撤销';head.append(button);
  }
  for(const block of preview.querySelectorAll('.doc-block[data-type="list"]')){
   const record=positionMap?.blocks[+block.dataset.mapIndex];if(!record)continue;
   const frames=root.SourceMap.listFrames(state.md,record,root.marked),items=[...block.querySelectorAll('li')];
   if(frames.length!==items.length)continue;
   items.forEach((item,index)=>{
    let target=item.querySelector(':scope > p,:scope > .list-inline-editor');
    if(!target){
     target=document.createElement('span');target.className='list-inline-editor';
     const nodes=[];for(const node of [...item.childNodes]){if(['UL','OL'].includes(node.nodeName))break;if(node.nodeName!=='INPUT')nodes.push(node);}
     target.append(...nodes);item.insertBefore(target,item.querySelector(':scope > ul,:scope > ol'));
     if(item.querySelector(':scope > input')&&target.firstChild?.nodeType===Node.TEXT_NODE&&target.firstChild.nodeValue.startsWith(' '))target.firstChild.nodeValue=target.firstChild.nodeValue.slice(1);
    }
    const frame=frames[index];if(Array.from(target.childNodes).map(toMDInline).join('')!==frame.body)return;
    target.dataset.blockEditor='1';target._listFrame=frame;block.dataset.editable='1';
   });
  }
  for(const block of preview.querySelectorAll('.doc-block')){
   for(const target of block.querySelectorAll('[data-block-editor]')){
    const level=target.dataset.headingLevel||target.tagName.match(/^H([1-6])$/)?.[1],frame=target._listFrame?{prefix:'',body:target._listFrame.body,suffix:'',newline:state.md.includes('\r\n')?'\r\n':'\n'}:root.SourceMap.textFrame(block._sourceRaw,level?+level:null);
    const serialized=Array.from(target.childNodes).map(toMDInline).join('');
    if(!frame||serialized!==frame.body){target.removeAttribute('data-block-editor');block.dataset.editable='0';block.title='双击编辑原始 Markdown 块';continue;}
    target._visualFrame=frame;target._visualHTML=target.innerHTML;
    if(!target.classList.contains('preview-text-editor'))target.classList.add('preview-text-editor');
    if(target.tabIndex!==0)target.tabIndex=0;
    if(target.contentEditable!=='false')target.contentEditable='false';
    if(target.title!=='双击编辑文字；修改写回同一份 Markdown')target.title='双击编辑文字；修改写回同一份 Markdown';
    if(target._hrsVisualBound)continue;target._hrsVisualBound=true;
    target.addEventListener('focus',()=>{if(target.isContentEditable&&!state.saving)beginVisual(block,false,target);});
    target.addEventListener('input',event=>{state.visualPending=true;if(!event.isComposing&&!block._composing)commitVisual(block,{typing:true});});
    target.addEventListener('compositionstart',()=>{block._composing=true;});
    target.addEventListener('compositionend',()=>{block._composing=false;commitVisual(block,{typing:true});});
    target.addEventListener('blur',()=>{if(state.visualTarget===target){commitVisual(block);state.visualFocused=null;state.visualTarget=null;target.contentEditable='false';ctx.scheduleRender();}});
    target.addEventListener('beforeinput',event=>{if(event.inputType==='insertParagraph'){
     event.preventDefault();if(level)ctx.toast('标题保持一行；长标题会自动换行显示');
     else if(target._listFrame)insertListItem(target).catch(error=>ctx.toast(error.message));
     else document.execCommand('insertLineBreak');
    }});
    target.addEventListener('paste',event=>{
     event.preventDefault();const text=event.clipboardData?.getData('text/plain')||'';
     if((level||target._listFrame)&&/[\r\n]/.test(text)){ctx.toast('此处编辑一行内容；多行结构可在 Markdown 中粘贴');return;}
     document.execCommand('insertText',false,text);
    });
    target.addEventListener('keydown',event=>{
     const direction=ctx.historyKey(event);if(!direction||block._composing)return;
     event.preventDefault();event.stopPropagation();ctx.stepHistory(direction);
    });
   }
  }
 }

 function setPreviewEditingEnabled(enabled){
  if(!enabled)for(const target of preview.querySelectorAll('[data-block-editor]'))target.contentEditable='false';
  for(const input of preview.querySelectorAll('.hrs-task-checkbox'))input.disabled=!enabled||state.view==='reading';
 }

 function editCaption(block,target){
  if(!block||state.saving||captionEditor)return;
  commitFocusedVisual();let range;try{range=ctx.currentBlockRange(block);}catch(error){ctx.toast(error.message);ctx.scheduleRender();return;}
  let model,parsed,language;
  try{
   if(block.dataset.pipeTable==='1'){parsed=root.ReportPipeTables.parseRaw(block._sourceRaw);model=parsed.model;}
   else{language=root.SourceBlocks.scan(block._sourceRaw)[0]?.language;if(!['report-figure','report-table','report-image-group'].includes(language))return;model=language==='report-image-group'?root.ReportLayout.parseGroup(block._sourceRaw):root.SourceBlocks.readObject(block._sourceRaw,language);}
  }catch(error){ctx.toast(error.message);return;}
  sourceActions?.clear();const snapshot=state.md,session=state.session,children=[...target.childNodes];
  const field=document.createElement('input');field.className='inline-caption-field';field.setAttribute('aria-label','编辑题注');field.maxLength=300;field.value=model.caption||'';field.placeholder='输入题注；支持 $公式$、加粗和脚注';
  target.replaceChildren(field);let finished=false;
  const finish=commit=>{
   if(finished)return;finished=true;captionEditor=null;target.replaceChildren(...children);
   if(!commit||field.value===(model.caption||'')){ctx.scheduleRender();return;}
   if(state.md!==snapshot||state.session!==session){ctx.toast('文稿已变化，请重新修改题注');ctx.scheduleRender();return;}
   try{
    model.caption=field.value;let text;
    if(parsed||language==='report-table')root.ReportObjectCatalog.tableValidate(model);
    else if(language==='report-figure')root.ReportObjectCatalog.figureValidate(model);
    else root.ReportLayout.validateGroup(model);
    if(parsed)text=root.ReportPipeTables.replaceCaption(block._sourceRaw,model.caption,parsed.id||(field.value.trim()?'tbl-'+freshID().slice(0,12):null));
    else if(language==='report-image-group')text=root.ReportLayout.groupSnippet(model);
    else text='```'+language+'\n'+JSON.stringify(model,null,2)+'\n```';
    const replacement=parsed?text:root.SourceBlocks.replacement(block._sourceRaw,text);
    ctx.changed(snapshot.slice(0,range.start)+replacement+snapshot.slice(range.end),'caption');
   }catch(error){ctx.toast('题注未修改：'+error.message);ctx.scheduleRender();}
  };
  captionEditor={commit:()=>finish(true)};
  field.onblur=()=>finish(true);field.onkeydown=event=>{if(event.isComposing)return;if(event.key==='Enter'||event.key==='Escape'){event.preventDefault();event.stopPropagation();finish(event.key==='Enter');}};
  field.onclick=event=>event.stopPropagation();field.ondblclick=event=>event.stopPropagation();field.focus({preventScroll:true});field.select();
 }

 function previewMarkdownSelection(){
  const selected=window.getSelection();if(!selected?.rangeCount||selected.isCollapsed||state.visualPending)return null;
  const range=selected.getRangeAt(0);
  if(!preview.contains(range.startContainer)||!preview.contains(range.endContainer))return null;
  function endpoint(container,offset,end){
   const element=container.nodeType===1?container:container.parentElement;
   const block=element?.closest('.doc-block')||(container===preview?preview.childNodes[Math.max(0,offset-(end?1:0))]:null);
   if(!block?.classList?.contains('doc-block'))return null;
   let current;try{current=ctx.currentBlockRange(block);}catch{return null;}
   const record=ctx.currentSourceMap().at(current.start),target=block.querySelector('[data-block-editor]')||block.firstElementChild;
   const inline=element?.closest('strong,em,del,s,code,a,mark,u,sub,sup');
   if(!(inline&&target?.contains(inline))&&record&&['paragraph','heading'].includes(record.type)&&target&&['P','H1','H2','H3','H4','H5','H6','SPAN'].includes(target.tagName)){
    const frame=root.SourceMap.textFrame(record.raw,record.type==='heading'?record.token.depth:null);
    const body=[...target.childNodes].map(toMDInline).join('');
    if(frame&&frame.body===body){
     const local=range.cloneRange();
     if(!target.contains(local.startContainer))local.setStart(target,0);
     if(!target.contains(local.endContainer))local.setEnd(target,target.childNodes.length);
     const offsets=root.SourceMap.inlineOffsets(target,local,toMDInline);
     if(offsets)return {position:current.start+frame.prefix.length+body.slice(0,end?offsets.end:offsets.start).replace(/\n/g,frame.newline).length,range:current,whole:false};
    }
   }
   return {position:end?current.end:current.start,range:current,whole:true};
  }
  const start=endpoint(range.startContainer,range.startOffset,false),end=endpoint(range.endContainer,range.endOffset,true);
  if(!start||!end||end.position<=start.position)return null;
  const whole=start.whole||end.whole;
  return {source:state.md,session:state.session,text:state.md.slice(whole?start.range.start:start.position,whole?end.range.end:end.position),whole};
 }

 function bindPreviewMarkdownCopy(){
  const button=document.createElement('button');button.id='btn-preview-copy-markdown';button.type='button';button.className='hrs-code-copy preview-copy-markdown';button.hidden=true;
  $('preview-hint').after(button);let frame=0,snapshot=null,busy=false;
  function refresh(){
   // A new range must not expose the preceding selection during the next frame.
   snapshot=null;button.hidden=true;
   cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{
    snapshot=previewMarkdownSelection();button.hidden=!snapshot;
    button.textContent=snapshot?.whole?'复制整块 Markdown':'复制 Markdown';
    button.title=snapshot?.whole?'选区含复杂结构，复制所涉及的完整源码块；普通 Ctrl+C 保持原行为':'复制选区对应的 Markdown 源文；普通 Ctrl+C 保持原行为';
   });
  }
  button.onmousedown=event=>event.preventDefault();
  button.onclick=async()=>{
   if(busy||!snapshot||snapshot.source!==state.md||snapshot.session!==state.session)return;
   const current=previewMarkdownSelection();
   if(!current||current.whole!==snapshot.whole||current.text!==snapshot.text){refresh();return;}
   busy=true;button.disabled=true;
   try{
    let bundled=false;
    if(root.ReportObjectClipboard.eligible(current.text)&&navigator.clipboard?.write&&window.ClipboardItem){
     try{bundled=await objectClipboard.copy(current.text,null);}catch{}
    }
    if(current.source!==state.md||current.session!==state.session)return;
    if(!bundled&&!await root.ReportTableCards.copyPlainToClipboard(current.text))throw Error('当前浏览器未允许复制，请在源码区复制所选内容');
    if(current.session===state.session)ctx.toast('已复制 Markdown'+(!bundled&&root.ReportObjectClipboard.eligible(current.text)?' 源码；附件请随工程转移':''));
   }catch(error){ctx.toast(error.message);}finally{busy=false;button.disabled=false;refresh();}
  };
  document.addEventListener('selectionchange',refresh);
  window.addEventListener('blur',()=>{cancelAnimationFrame(frame);snapshot=null;button.hidden=true;});
 }

 function bindPreview(){
  let zoomTimer=null,referenceTimer=null,zoomPreviousFocus=null;
  bindPreviewMarkdownCopy();
  preview.addEventListener('click',event=>{
   const button=event.target.closest('.hrs-code-to-prose');if(!button)return;
   event.preventDefault();event.stopImmediatePropagation();if(state.saving||state.view==='reading')return;
   const block=button.closest('.doc-block');
   try{const range=ctx.currentBlockRange(block),record=ctx.currentSourceMap().at(range.start);ctx.insertAtSelection(root.SourceMap.deindentCode(record),range);}
   catch(error){ctx.toast(error.message);ctx.scheduleRender();}
  });
  preview.addEventListener('change',event=>{
   const input=event.target,range=input._taskRange;if(!range)return;
   if(state.view==='reading'){input.checked=range.checked;return;}
   try{
    if(state.saving)throw Error('正在保存，请稍后勾选');
    const next=ctx.rebaseDisplayedRange(range.source,range,range.source.slice(range.start,range.end));
    const record=ctx.currentSourceMap().at(next.start);
    if(!record||!root.SourceMap.taskRanges(state.md,record,root.marked).some(task=>task.start===next.start))throw Error('任务结构已变化，请等待预览刷新');
    ctx.insertAtSelection(input.checked?'x':' ',next);
   }catch(error){input.checked=range.checked;ctx.toast(error.message);ctx.scheduleRender();}
  });
  const clearZoom=()=>{
   clearTimeout(zoomTimer);
   const existing=document.querySelector('.editor-image-lightbox');
   if(existing){
    existing.remove();
    if(zoomPreviousFocus&&zoomPreviousFocus.isConnected&&typeof zoomPreviousFocus.focus==='function')zoomPreviousFocus.focus({preventScroll:true});
    zoomPreviousFocus=null;
   }
  };
  function zoomImage(img){
   clearZoom();if(!img.hasAttribute('tabindex'))img.tabIndex=-1;zoomPreviousFocus=img;
   const box=document.createElement('div');box.className='editor-image-lightbox';box.setAttribute('role','dialog');box.setAttribute('aria-modal','true');box.setAttribute('aria-label','查看图片');
   const image=document.createElement('img');image.src=img.src;image.alt=img.alt;const close=document.createElement('button');close.type='button';close.textContent='关闭';close.onclick=clearZoom;
   box.append(close,image);box.onclick=e=>{if(e.target===box)clearZoom();};document.body.append(box);close.focus({preventScroll:true});
  }
  document.addEventListener('keydown',e=>{
   const box=document.querySelector('.editor-image-lightbox');if(!box)return;
   if(e.key==='Escape'){e.preventDefault();e.stopPropagation();clearZoom();}
   else if(e.key==='Tab')root.ReportDialogs.trapFocus(box,e);
  });
  preview.addEventListener('mouseup',()=>{if(!captionEditor)syncPreviewSelection();});
  preview.addEventListener('keyup',()=>{if(!captionEditor)syncPreviewSelection();});
  document.addEventListener('selectionchange',()=>{if(!captionEditor)syncPreviewSelection();});
  preview.addEventListener('contextmenu',event=>{
   if(event.target.closest('.hrs-block-times'))return;
   if(state.view==='reading'||event.target.closest('input,textarea,[contenteditable="true"]'))return;
   const block=event.target.closest('.doc-block');if(!block||!block.querySelector('.report-figure-wrap,.report-table-wrap,.report-equation,.mermaid-card'))return;
   if(!window.getSelection()?.isCollapsed)return;
   if(ctx.selectPreviewObject(block))sourceActions.showMenu(event);
  });
  preview.addEventListener('dblclick',ev=>{
   if(ev.target.closest('.hrs-block-times')||ev.target._taskRange)return;
   if(ev.target.closest('.hrs-heading-number')){ev.preventDefault();return;}
   clearTimeout(referenceTimer);
   const pdfImage=ev.target.closest('img[data-pdf-asset]');if(pdfImage){ev.preventDefault();clearZoom();const link=(pdfImage.closest('.image-group-cell')||pdfImage.closest('figure'))?.querySelector('a[data-figure-source]');if(link)window.open(link.href,'_blank','noopener,noreferrer');return;}
   clearTimeout(zoomTimer);
   if(state.view==='reading')return;
   const reference=ev.target.closest('[data-xref-raw]');if(reference){ev.preventDefault();ctx.editReference(reference).catch(error=>ctx.toast(error.message));return;}
   if(ev.target.closest('figcaption,caption,.hrs-table-heading-caption,.hrs-table-kind')){ev.preventDefault();editCaption(ev.target.closest('.doc-block'),ev.target.closest('figcaption,caption,.hrs-table-heading-caption,.hrs-table-kind'));return;}
   if(ev.target.closest('.hrs-table-tools'))return;
   const table=ev.target.closest('.report-table-wrap');if(table){ev.preventDefault();ctx.editStructuredTable(table.closest('.doc-block'));return;}
   const chart=ev.target.closest('.mermaid-card');if(chart){ev.preventDefault();ctx.editDiagram(chart.closest('.doc-block'));return;}
   const figure=ev.target.closest('.report-figure-wrap');if(figure){ev.preventDefault();if(figure.classList.contains('report-image-group'))ctx.editGroup(figure.closest('.doc-block'));else ctx.editFigure(figure.closest('.doc-block'));return;}
   const formula=ev.target.closest('.markdown-math');if(formula){ev.preventDefault();ctx.editMath(formula);return;}
   const block=ev.target.closest('.doc-block');if(block){ev.preventDefault();const target=ev.target.closest('[data-block-editor]');if(target)beginVisual(block,true,target);else ctx.editBlockSource(block);}
  });
  preview.addEventListener('click',async e=>{
   if(e.target.closest('.hrs-block-times'))return;
   const note=e.target.closest('.hrs-footnotes li[data-map-index]');
   if(note&&!e.target.closest('a,button')&&state.view!=='reading'){ctx.locateRange({start:+note.dataset.start,end:+note.dataset.end},{origin:'preview'}).catch(err=>ctx.toast(err.message));return;}
   if(e.target._taskRange)return;
   const tableAction=e.target.closest('[data-table-toggle],[data-table-copy],[data-table-fold],[data-table-convert]');
   if(tableAction&&preview.contains(tableAction)){
    e.preventDefault();e.stopPropagation();
    const wrap=tableAction.closest('.report-table-wrap'),table=wrap?.querySelector('table.structured-table');
    const source=wrap?.querySelector('.hrs-table-source');if(!table)return;
    if(tableAction.dataset.tableConvert){
     const menu=tableAction.closest('.hrs-table-menu');if(menu)menu.open=false;
     await ctx.convertTableFormat(wrap.closest('.doc-block'),tableAction.dataset.tableConvert);return;
    }
    if(tableAction.dataset.tableFold){
     const code=source?.querySelector('.hrs-table-source-pre');if(!code)return;
     code.hidden=!code.hidden;tableAction.setAttribute('aria-expanded',String(!code.hidden));
     tableAction.textContent=code.hidden?'展开源码':'折叠源码';return;
    }
    if(tableAction.dataset.tableToggle){
     if(!source)return;
     const showing=source.hidden;source.hidden=!showing;table.hidden=showing;
     tableAction.textContent=showing?'查看表格':'查看 MD';tableAction.setAttribute('aria-pressed',String(showing));
    }else{
     const saved=tableAction.textContent;
     try{tableAction.textContent=await root.ReportTableCards.copyPlainToClipboard(root.ReportTableCards.tableToTSV(table))?'已复制 TSV':'复制失败';}
     catch{tableAction.textContent='复制失败';}
     setTimeout(()=>{if(tableAction.isConnected)tableAction.textContent=saved;},1300);
    }
    return;
   }
   const b=e.target.closest('.doc-block');if(b)state.selectedBlock=b;
   if(e.target.closest('[data-edit-figure]')){e.preventDefault();if(state.view==='reading')return;if(b?.querySelector('.report-image-group'))ctx.editGroup(b);else ctx.editFigure(b);return;}
   if(e.target.closest('[data-figure-source]'))return;
   const img=e.target.closest('img');if(img){clearTimeout(zoomTimer);if(e.detail<2)zoomTimer=setTimeout(()=>zoomImage(img),320);}
   const reference=e.target.closest('[data-xref-raw]');
   if(reference&&!e.ctrlKey&&!e.metaKey){
    e.preventDefault();const record=ctx.getPositionMap()?.object(reference.dataset.xrefTarget);
    if(record){clearTimeout(referenceTimer);const snapshot=state.md;if(e.detail===1){if(state.view==='reading')ctx.locateRange(record,{origin:'reference'}).catch(error=>ctx.toast(error.message));else referenceTimer=setTimeout(()=>{if(state.md===snapshot)ctx.locateRange(record,{origin:'reference'}).catch(error=>ctx.toast(error.message));},140);}}
    else ctx.toast('找不到唯一的引用对象，请运行文档检查');return;
   }
   if(b&&state.view!=='reading'){
    if(!e.target.closest('img,button,a,input,textarea,[data-block-editor]')&&b.querySelector('.report-figure-wrap,.report-table-wrap,.report-equation,.mermaid-card')&&window.getSelection()?.isCollapsed)ctx.selectPreviewObject(b);
    else if(!captionEditor&&!e.target.closest('[data-block-editor]'))ctx.locatePreview(b);
   }
  });
 }

 return {
  toMDInline,syncPreviewSelection,prepareVisualBlocks,setPreviewEditingEnabled,
  beginVisual,commitVisual,commitFocusedVisual,isCaptionEditing:()=>!!captionEditor,
  editCaption,bindPreview
 };
}

const api={create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportPreviewEditor=api;
})(typeof window!=='undefined'?window:globalThis);
