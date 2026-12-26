/* Preview inline prose/heading/list visual editor, caption editor, Markdown copy, and preview DOM events. */
(function(root){
'use strict';

function create(ctx){
 const {$,state,preview,editor,sourceActions,objectClipboard,escapeHTML,freshID}=ctx;
 const flow=root.ReportPreviewFlow.create({state,preview,editor,begin:beginVisual,finish:commitFocusedVisual,
  prepare:prepareBlock,bind:bindTarget,sync:syncPreviewSelection,serial:toMDInline,render:ctx.render,apply:ctx.applySourceChanges,
  rangeOf:ctx.currentBlockRange,notify:ctx.toast,cancelRender:ctx.cancelRenderTimer});
 const objects=root.ReportPreviewObjects.create({state,freshID,rangeOf:ctx.currentBlockRange,apply:ctx.applySourceChanges,
  mathRecords:ctx.getMathRecords,references:ctx.getReferenceRecords,documentModel:ctx.documentModel,
  resolve:(record)=>ctx.rebaseDisplayedRange(record.source??ctx.getPositionMap().source,record,record.raw),
  notify:ctx.toast,schedule:()=>{if(ctx.getPositionMap()?.source!==state.md)ctx.scheduleRender();},advanced:openFull,clearSelection:()=>sourceActions?.clear()});
 function run(action){
  try{Promise.resolve(action()).catch(err=>ctx.toast(err.message));}catch(err){ctx.toast(err.message);}
 }
 function toolbar(type,invoke){
  if(objects.active())return ctx.toast('请先完成当前对象的编辑');
  const target=state.visualTarget;
  if(!target||!['bold','italic','highlight','inline-math'].includes(type))return invoke();
  if(!syncPreviewSelection())return ctx.toast('请选择同一段文字');
  const snapshot=state.md;
  invoke();
  if(snapshot!==state.md)run(()=>flow.refresh(editor.selectionEnd));
 }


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
  if(e._sourceWrap)return e._sourceWrap.left+inner()+e._sourceWrap.right;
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
  if(tag==='BR')return e._caretStop?'':'  \n';
  if(tag==='MARK'){
   const color=e.style.backgroundColor||ctx.highlightColors[root.ReportSettings.highlights.default];
   return '<mark style="background-color:'+escapeHTML(color)+'">'+inner()+'</mark>';
  }
  if(tag==='A')return '['+inner()+']('+e.getAttribute('href')+')';
  if(tag==='DIV')return inner()+'\n';
  return inner();
 }

 function syncPreviewSelection(mode='inline'){
  if(state.view!=='split'||state.saving||objects.active())return false;
  const selection=window.getSelection();if(!selection?.rangeCount)return false;
  const parent=node=>node?.nodeType===1?node:node?.parentElement;
  const target=parent(selection.anchorNode)?.closest('[data-block-editor]'),block=target?.closest('.doc-block');
  if(!target||!preview.contains(target)||!target.contains(selection.focusNode))return false;
  const frame=target._visualFrame,body=[...target.childNodes].map(toMDInline).join('');
  if(!frame||body!==frame.body)return false;
  // Empty paragraphs exist only in the preview. Their separators belong to
  // the first insertion, so the actual source position has no prefix offset.
  if(block._emptyFrame){
   if(mode==='inline'||!selection.isCollapsed||target!==state.visualTarget||block!==state.visualFocused||
      block._composing||block._sourceDocument!==state.md||block._emptyFrame!==frame)return false;
   const at=+block.dataset.start;
   if(!Number.isInteger(at)||at<0||at>state.md.length||at!==+block.dataset.end)return false;
   return {start:at,end:at,blank:frame};
  }
  if(target._listFrame?.pending)return false;
  const offsets=root.SourceMap.inlineOffsets(target,selection.getRangeAt(0),toMDInline);if(!offsets)return false;
  const {start:a,end:b}=offsets;
  // A block never belongs inside a heading's hidden ID or Setext underline.
  if(mode==='block'&&block.dataset.type==='heading'){
   if(a!==b||a!==0&&a!==body.length)return false;
   let at;
   try{at=a===body.length?flow.contentEnd(block):ctx.currentBlockRange(block).start;}catch{return false;}
   return {start:at,end:at,blank:flow.blankFrame(at,frame.newline)};
  }
  const start=target._listFrame?.start??(+block.dataset.start+frame.prefix.length);
  const sourceOffset=value=>body.slice(0,value).replace(/\n/g,frame.newline).length;
  const old=block._sourceDocument,oldRange={start:start+sourceOffset(a),end:start+sourceOffset(b)};
  let next;try{next=ctx.rebaseDisplayedRange(old,oldRange,old.slice(oldRange.start,oldRange.end));}catch{return false;}
  // The selection is already bound to this block. Its final insertion point
  // may equal range.end even when the next token has a different type.
  if(old===state.md){
   if(next.start<+block.dataset.start||next.end>+block.dataset.end)return false;
  }else{
   // Consecutive toolbar actions can arrive before the new DOM. Only the
   // selected text and its owning record need to be unchanged in this case.
   const record=ctx.currentSourceMap().at(next.start===next.end&&b===body.length?Math.max(0,next.start-1):next.start);
   if(record?.type!==block.dataset.type||next.end>record.end)return false;
  }
  sourceActions?.clear();if(editor.selectionStart!==next.start||editor.selectionEnd!==next.end)editor.setSelectionRange(next.start,next.end);
  if(mode==='block'&&a===b&&block.dataset.type==='paragraph')return {...next,blank:flow.blankFrame(next.start,frame.newline)};
  return next;
 }

 // Keep the exact original delimiters and link destination when HTML alone
 // cannot distinguish equivalent Markdown spellings. Validate the whole frame
 // again after binding so an ambiguous match never enables a lossy edit.
 function bindOriginalSyntax(target,body){
  const tokens=root.SourceBlocks.lexer({},ctx.documentModel(state.md).tokens.links).inlineTokens(body);
  const formats=[];
  function walk(items){
   for(const t of items){
    if(t.type==='strong'||t.type==='em'||t.type==='link'){
     const at=t.type==='link'?(t.raw.startsWith('[')?1:-1):t.type==='strong'?2:1;
     if(at<0||t.raw.slice(at,at+t.text.length)!==t.text)return false;
     formats.push({tag:t.type==='link'?'A':t.type.toUpperCase(),left:t.raw.slice(0,at),right:t.raw.slice(at+t.text.length)});
    }
    if(t.tokens&&!walk(t.tokens))return false;
   }
   return true;
  }
  if(!walk(tokens))return false;
  const nodes=Array.from(target.querySelectorAll('strong,em,a:not([data-xref-raw],[data-hrs-footnote-ref])'));
  if(nodes.length!==formats.length||nodes.some((el,i)=>el.tagName!==formats[i].tag))return false;
  nodes.forEach((el,i)=>el._sourceWrap=formats[i]);
  return Array.from(target.childNodes).map(toMDInline).join('')===body;
 }

 function beginVisual(block,focus=true,target=null){
  if(state.view==='reading')return;
  if(state.saving)return ctx.toast('正式保存中，请稍后编辑');
  target=target||block.querySelector('[data-block-editor]');if(!target)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  if((objects.active()||state.visualFocused&&state.visualTarget!==target)&&!commitFocusedVisual())return;
  sourceActions?.clear();
  const selection=window.getSelection(),saved=focus&&selection?.rangeCount&&target.contains(selection.anchorNode)&&target.contains(selection.focusNode)?selection.getRangeAt(0).cloneRange():null;
  state.visualFocused=block;state.visualTarget=target;state.selectedBlock=block;target.contentEditable='true';
  if(focus){target.focus({preventScroll:true});if(saved){selection.removeAllRanges();selection.addRange(saved);}}
 }

 function commitVisual(block,{typing=false}={}){
  if(!block||state.view!=='split')return;
  const target=state.visualTarget&&block.contains(state.visualTarget)?state.visualTarget:block.querySelector('[data-block-editor]'),frame=target?._visualFrame;if(!target||!frame)return;
  if(state.saving){state.visualPending=false;return;}
  let range;try{range=ctx.currentBlockRange(block);}catch(e){state.visualPending=false;ctx.toast(e.message);ctx.scheduleRender();return;}
  if(!state.visualPending&&target.innerHTML===target._visualHTML){ctx.updateDirty();return;}
  ctx.clearRenderedKey();
  let inline=Array.from(target.childNodes).map(toMDInline).join('');
  if(target.childNodes.length===1&&target.firstChild.nodeName==='BR')inline='';
  if(!inline&&!target._listFrame)inline=' ';
  if(target.tagName==='P'||target._listFrame)inline=inline.replace(/^( {0,3})([#>]|[-+](?=\s)|\d+[.)](?=\s))/gm,(_,space,marker)=>space+(marker.length>1?marker.slice(0,-1)+'\\'+marker.slice(-1):'\\'+marker));
  const item=target._listFrame,leading=item?.pending||'';
  const text=leading+inline.replace(/\r?\n/g,frame.newline);
  let {prefix,suffix}=frame;
  if(block.dataset.type==='heading'){
   // Empty headings can omit the separators needed once title text is inserted.
   if(prefix.endsWith('#'))prefix+=' ';
   if(suffix.startsWith('{#'))suffix=' '+suffix;
  }
  const newRaw=item?block._sourceRaw.slice(0,item.start-range.start)+text+block._sourceRaw.slice(item.end-range.start):prefix+text+suffix;
  state.visualPending=false;
  if(newRaw!==block._sourceRaw){
   delete block._mathSignature;
   const edit=root.SourceMap.changedRange(block._sourceRaw,newRaw);
   ctx.applySourceChanges({from:range.start+edit.start,to:range.start+edit.oldEnd,insert:newRaw.slice(edit.start,edit.end)},undefined,typing?'visual-typing:'+block.id:'visual');
   if(item){
    const delta=text.length-(item.end-item.start);
    for(const node of block.querySelectorAll('[data-block-editor]')){
     const other=node._listFrame;
     if(other&&other!==item&&other.start>=item.end){other.start+=delta;other.end+=delta;}
    }
    item.end=item.start+text.length;item.start+=leading.length;
    item.body=inline;delete item.pending;
   }
   if(block._emptyFrame){
    // Once materialized, the paragraph owns its text, not the separators
    // inserted around it. Adjacent edits may arrive before the next render.
    delete block._emptyFrame;
    block.dataset.start=String(range.start+prefix.length);
    block._sourceRaw=text;prefix=suffix='';
   }else block._sourceRaw=newRaw;
   block.dataset.end=String(+block.dataset.start+block._sourceRaw.length);
   block._sourceDocument=state.md;target._visualFrame={...frame,prefix,body:inline,suffix};
  }
  target._visualHTML=target.innerHTML;ctx.updateDirty();
 }

 function commitFocusedVisual(){
  if(!objects.finish())return false;
  if(!state.visualFocused)return true;
  const b=state.visualFocused,target=state.visualTarget;
  if(b._composing){ctx.toast('请先确认输入法候选文字');return false;}
  state.visualFocused=null;state.visualPending=false;
  commitVisual(b);state.visualTarget=null;
  if(target)target.contentEditable='false';
  if(b._emptyFrame)b.remove();
  if(target?._listFrame?.pending){
   const li=target.closest('li'),list=li.parentElement;li.remove();
   if(!list.childElementCount)list.remove();
  }
  if(state.md!==ctx.getPositionMap()?.source)ctx.scheduleRender();
  return true;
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
    const frame=frames[index];
    target.dataset.blockEditor='1';target._listFrame=frame;block.dataset.editable='1';
   });
  }
  // Single-line Markdown tokens often omit the following line break.
  const newline=state.md.includes('\r\n')?'\r\n':'\n';
  for(const block of preview.querySelectorAll('.doc-block'))prepareBlock(block,newline);
 }
 function prepareBlock(block,newline){
   // Unchanged Markdown retains its validated frame and event handlers.
   if(block._preparedRaw===block._sourceRaw&&block._preparedRaw!==undefined)return;
   block._preparedRaw=block._sourceRaw;
   if(block.dataset.type==='blockquote'&&block.firstElementChild?.matches('blockquote:only-child')&&
      block.firstElementChild.firstElementChild?.matches('p:only-child')&&/^ {0,3}>[^\r\n]*(?:\r?\n)*$/.test(block._sourceRaw)){
    const quote=block.firstElementChild.firstElementChild;
    if(!quote.querySelector('img,input,script,style')){quote.dataset.blockEditor='1';block.dataset.editable='1';}
   }
   for(const target of block.querySelectorAll('[data-block-editor]')){
    const level=target.dataset.headingLevel||target.tagName.match(/^H([1-6])$/)?.[1];
    const mark=block.dataset.type==='blockquote'?block._sourceRaw.match(/^ {0,3}>[ \t]*/)?.[0]:'';
    const frame=block._emptyFrame||(target._listFrame?{prefix:'',body:target._listFrame.body,suffix:'',newline}:root.SourceMap.textFrame(block._sourceRaw.slice(mark.length),level?+level:null));
    if(frame&&!block._emptyFrame&&!block._sourceRaw.includes('\n'))frame.newline=newline;
    if(frame&&mark)frame.prefix=mark+frame.prefix;
    for(const atom of target.querySelectorAll('[data-xref-raw],sup:has([data-hrs-footnote-ref])'))atom.contentEditable='false';
    const serialized=Array.from(target.childNodes).map(toMDInline).join('');
    if(!frame||serialized!==frame.body&&!bindOriginalSyntax(target,frame.body)){target.removeAttribute('data-block-editor');block.dataset.editable='0';block.title='双击定位左侧源码；Shift + 双击弹出源码框';continue;}
    target._visualFrame=frame;target._visualHTML=target.innerHTML;
    if(!target.classList.contains('preview-text-editor'))target.classList.add('preview-text-editor');
    if(target.tabIndex!==0)target.tabIndex=0;
    if(target.contentEditable!=='false')target.contentEditable='false';
    if(target.title!=='双击编辑文字；修改写回同一份 Markdown')target.title='双击编辑文字；修改写回同一份 Markdown';
    bindTarget(block,target,level);
   }
 }
 function bindTarget(block,target,level){
    if(target._hrsVisualBound)return;target._hrsVisualBound=true;
    target.addEventListener('focus',()=>{if(target.isContentEditable&&!state.saving)beginVisual(block,false,target);});
    target.addEventListener('input',event=>{if(state.visualTarget!==target)return;state.visualPending=true;if(!event.isComposing&&!block._composing)commitVisual(block,{typing:true});});
    target.addEventListener('compositionstart',()=>{block._composing=true;});
    target.addEventListener('compositionend',()=>{block._composing=false;commitVisual(block,{typing:true});});
    target.addEventListener('blur',()=>{if(state.visualTarget===target&&!block._composing)commitFocusedVisual();});
    target.addEventListener('beforeinput',event=>{
     if(state.visualTarget!==target||event.isComposing||block._composing)return;
     if(['insertParagraph','insertLineBreak'].includes(event.inputType)){
      event.preventDefault();run(()=>flow.enter(target,event.inputType==='insertLineBreak'));
     }
    });
    target.addEventListener('paste',event=>{
     if(state.visualTarget!==target)return;
     event.preventDefault();const text=event.clipboardData?.getData('text/plain')||'';
     if((level||target._listFrame)&&/[\r\n]/.test(text)){ctx.toast('此处编辑一行内容；多行结构可在 Markdown 中粘贴');return;}
     document.execCommand('insertText',false,text);
    });
    target.addEventListener('keydown',event=>{
     if(state.visualTarget!==target||block._composing||event.isComposing)return;
     if((event.ctrlKey||event.metaKey)&&!event.altKey&&['b','i'].includes(event.key.toLowerCase())){
      event.preventDefault();event.stopPropagation();
      const type=event.key.toLowerCase()==='b'?'bold':'italic';
      ctx.insertCommand(type);return;
     }
     const direction=ctx.historyKey(event);if(!direction){run(()=>flow.key(event,target));return;}
     event.preventDefault();event.stopPropagation();ctx.stepHistory(direction);
    });
 }

 function setPreviewEditingEnabled(enabled){
  if(!enabled)for(const target of preview.querySelectorAll('[data-block-editor]'))target.contentEditable='false';
  for(const input of preview.querySelectorAll('.hrs-task-checkbox'))input.disabled=!enabled||state.view==='reading';
 }

 function focusBlockSource(block){
  if(!block||!commitFocusedVisual())return;
  const range=ctx.currentBlockRange(block);
  ctx.sourceProjection.reveal(range.start,range.end,{select:true});
  editor.focus();
  ctx.toast('该块含复杂 Markdown 结构，已在左侧源码定位');
 }

 function editReferenceInline(anchor){
  if(!anchor||state.view!=='split'||state.saving)return;
  run(()=>{if(commitFocusedVisual())return objects.open(anchor);});
 }

 function openFull(target){
  const block=target.closest('.doc-block');
  if(!block||!commitFocusedVisual())return;
  sourceActions?.clear();
  if(target.closest('[data-xref-raw]'))return ctx.editReference(target.closest('[data-xref-raw]'));
  const math=target.closest('.markdown-math');
  if(math){
   const cell=target.closest('td[data-cell-raw],th[data-cell-raw]');
   if(cell){
    const source=objects.resolveMath(block,math,cell);
    if(source)return ctx.editMath(math,source);
   }else if(!target.closest('figcaption,caption,.hrs-table-heading-caption,.hrs-table-kind,.image-group-subcaption')){
    return ctx.editMath(math);
   }
  }
  if(target.closest('.report-table-wrap'))return ctx.editStructuredTable(block);
  if(target.closest('.mermaid-card'))return ctx.editDiagram(block);
  if(target.closest('.report-image-group'))return ctx.editGroup(block);
  if(target.closest('.report-figure-wrap'))return ctx.editFigure(block);
  return ctx.editBlockSource(block);
 }

 function previewMarkdownSelection(){
  if(objects.active())return null;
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

 function matchesDisplayedSource(block,type,range,raw){
  if(!block||block.dataset.type!==type)return false;
  const end=+block.dataset.end;
  if(end===range.end)return block._sourceRaw===raw;
  // The first caption becomes a separate paragraph. Its following blank lines
  // can leave the displayed span, but no part of the table or caption can.
  return block.dataset.pipeTable==='1'&&end>range.start&&end<range.end&&
   block._sourceRaw===raw.slice(0,end-range.start)&&/^(?:\r?\n)+$/.test(raw.slice(end-range.start));
 }
 async function editClickedObject(block,selector,edit){
  if(state.view!=='split'||state.saving||!commitFocusedVisual())return;
  const stale='预览对象已变化，请刷新后重新选择';
  if(!block||!preview.contains(block))throw Error(stale);
  if(ctx.getPositionMap()?.source!==state.md){
   const source=state.md,session=state.session,type=block.dataset.type;
   const original=objects.pendingSource(block)??{source:block._sourceDocument,start:+block.dataset.start,end:+block.dataset.end,raw:block._sourceRaw};
   const range=ctx.rebaseDisplayedRange(original.source,original,original.raw,true);
   await ctx.render();
   if(session!==state.session||source!==state.md||state.view!=='split'||state.saving||ctx.getPositionMap()?.source!==source)throw Error(stale);
   // A pipe table may include a caption stored as a separate source record.
   // Match the complete displayed span, never the first occurrence of an ID.
   block=preview.querySelector('.doc-block[data-start="'+range.start+'"]');
   if(!matchesDisplayedSource(block,type,range,original.raw))throw Error(stale);
  }
  const target=block.querySelector(selector);
  if(!target)throw Error(stale);
  return edit(block,target);
 }

 function bindPreview(){
  let zoomPreviousFocus=null,zoomTimer=0,switchedFromVisual=null;
  bindPreviewMarkdownCopy();
  // A failed validation on blur leaves the editor open. Don't let the same
  // click save, change projects or invoke an unrelated toolbar operation.
  document.addEventListener('click',event=>{
   if(zoomTimer)cancelPendingZoom();
   if(objects.active()&&!event.target.closest('.hrs-inline-edit')&&!objects.finish()){
    event.preventDefault();event.stopImmediatePropagation();
   }
  },true);
  preview.addEventListener('mousedown',event=>{
   switchedFromVisual=null;
   if(state.view!=='split'||state.saving||objects.active()||!state.visualTarget||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
   if(event.target.closest('a,button,input,textarea,.markdown-math,[data-xref-raw],.hrs-heading-number,.hrs-block-times,.hrs-inline-edit'))return;
   const next=event.target.closest('[data-block-editor]');
   if(next&&next!==state.visualTarget)switchedFromVisual={target:next,x:event.clientX,y:event.clientY};
  },true);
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
  function cancelPendingZoom(){clearTimeout(zoomTimer);zoomTimer=0;}
  document.addEventListener('pointerdown',()=>{if(zoomTimer)cancelPendingZoom();},true);
  const clearZoom=()=>{
   cancelPendingZoom();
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
   if(e.key==='Escape'&&zoomTimer)cancelPendingZoom();
   const box=document.querySelector('.editor-image-lightbox');if(!box)return;
   if(e.key==='Escape'){e.preventDefault();e.stopPropagation();clearZoom();}
   else if(e.key==='Tab')root.ReportDialogs.trapFocus(box,e);
  });
  preview.addEventListener('mouseup',()=>{if(!objects.active())syncPreviewSelection();});
  preview.addEventListener('keyup',()=>{if(!objects.active())syncPreviewSelection();});
  document.addEventListener('selectionchange',()=>{if(!objects.active())syncPreviewSelection();});
  preview.addEventListener('contextmenu',event=>{
   if(event.target.closest('.hrs-block-times,.hrs-inline-edit'))return;
   if(state.view==='reading'||event.target.closest('input,textarea,[contenteditable="true"]'))return;
   const block=event.target.closest('.doc-block');if(!block||!block.querySelector('.report-figure-wrap,.report-table-wrap,.report-equation,.mermaid-card'))return;
   if(!window.getSelection()?.isCollapsed)return;
   if(ctx.selectPreviewObject(block))sourceActions.showMenu(event);
  });
  preview.addEventListener('dblclick',ev=>{
   if(ev.target.closest('.hrs-block-times,.hrs-inline-edit')||ev.target._taskRange)return;
   if(ev.target.closest('.hrs-heading-number')){ev.preventDefault();return;}
   const pdfImage=ev.target.closest('img[data-pdf-asset]');if(pdfImage){ev.preventDefault();clearZoom();const link=(pdfImage.closest('.image-group-cell')||pdfImage.closest('figure'))?.querySelector('a[data-figure-source]');if(link)window.open(link.href,'_blank','noopener,noreferrer');return;}
   if(state.view==='reading')return;
   const target=ev.target,block=target.closest('.doc-block');
   if(!block||target.closest('button,input,textarea,summary,img,[data-xref-raw]')||target.closest('.hrs-table-tools')&&!objects.hit(target))return;
   const text=target.closest('[data-block-editor]');
   ev.preventDefault();
   run(()=>{
    if(ev.shiftKey)return openFull(target);
    if(objects.hit(target)){
     if(commitFocusedVisual())return objects.open(target);
    }else if(text)beginVisual(block,true,text);
    else if(state.view==='split'&&block.dataset.type!=='hrsFootnoteDef'&&!target.closest('.report-table-wrap,.mermaid-card,.report-figure-wrap,.markdown-math,[data-xref-raw]'))return focusBlockSource(block);
    else return openFull(target);
   });
  });
  preview.addEventListener('click',async e=>{
   const pendingSwitch=switchedFromVisual;switchedFromVisual=null;
   if(e.target.closest('.hrs-block-times,.hrs-inline-edit'))return;
   const note=e.target.closest('.hrs-footnotes li[data-map-index]');
   if(note&&!e.target.closest('a,button')&&state.view!=='reading'){ctx.locateRange({start:+note.dataset.start,end:+note.dataset.end},{origin:'preview'}).catch(err=>ctx.toast(err.message));return;}
   if(e.target._taskRange)return;
   const tableAction=e.target.closest('[data-table-edit],[data-table-toggle],[data-table-copy],[data-table-fold],[data-table-convert]');
   if(tableAction&&preview.contains(tableAction)){
    e.preventDefault();e.stopPropagation();
    const wrap=tableAction.closest('.report-table-wrap'),table=wrap?.querySelector('table.structured-table');
    const source=wrap?.querySelector('.hrs-table-source');if(!table)return;
    const direction=tableAction.dataset.tableConvert;
    if(tableAction.dataset.tableEdit||direction){
     const menu=tableAction.closest('.hrs-table-menu');if(menu)menu.open=false;
     const edit=direction?block=>ctx.convertTableFormat(block,direction):ctx.editStructuredTable;
     run(()=>editClickedObject(wrap.closest('.doc-block'),'.report-table-wrap',edit));
     return;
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
   if(e.target.closest('[data-edit-width],[data-edit-figure]')){
    e.preventDefault();
    const width=e.target.closest('[data-edit-width]');
    run(()=>editClickedObject(b,'.report-figure-wrap',(block,fig)=>{
     if(width)return objects.open(fig);
     return fig.classList.contains('report-image-group')?ctx.editGroup(block):ctx.editFigure(block);
    }));
    return;
   }
   if(e.target.closest('[data-figure-source]'))return;
   const img=e.target.closest('img');
   if(img){
    if(!img.dataset.pdfAsset)return zoomImage(img);
    // Opening the lightbox on the first click would intercept the PDF double-click.
    if(e.detail<=1){
     const {session,view}=state;
     zoomTimer=setTimeout(()=>{
      zoomTimer=0;
      if(session===state.session&&view===state.view&&preview.contains(img))zoomImage(img);
     },320);
    }
    return;
   }
   const reference=e.target.closest('[data-xref-raw]');
   if(reference&&!e.ctrlKey&&!e.metaKey){
    e.preventDefault();const record=ctx.getPositionMap()?.object(reference.dataset.xrefTarget);
    if(record)ctx.locateRange(record,{origin:'reference'}).catch(error=>ctx.toast(error.message));
    else ctx.toast('找不到唯一的引用对象，请运行文档检查');return;
   }
   if(pendingSwitch&&e.detail===1&&state.view==='split'&&!state.saving&&!objects.active()&&pendingSwitch.target.isConnected&&pendingSwitch.target.contains(e.target)&&window.getSelection()?.isCollapsed){
    const targetBlock=pendingSwitch.target.closest('.doc-block');
    if(targetBlock){
     beginVisual(targetBlock,true,pendingSwitch.target);
     const caret=document.caretRangeFromPoint?.(e.clientX,e.clientY);
     if(caret&&pendingSwitch.target.contains(caret.startContainer)){const sel=window.getSelection();sel.removeAllRanges();sel.addRange(caret);}
     syncPreviewSelection();return;
    }
   }
   if(b&&state.view!=='reading'){
    if(!e.target.closest('img,button,a,input,textarea,[data-block-editor]')&&b.querySelector('.report-figure-wrap,.report-table-wrap,.report-equation,.mermaid-card')&&window.getSelection()?.isCollapsed)ctx.selectPreviewObject(b);
    else if(!objects.active()&&!e.target.closest('[data-block-editor]'))ctx.locatePreview(b);
   }
  });
 }

 return {
  toMDInline,syncPreviewSelection,prepareVisualBlocks,setPreviewEditingEnabled,
  beginVisual,commitVisual,commitFocusedVisual,editReferenceInline,isObjectEditing:objects.active,
  toolbar,bindPreview
 };
}

const api={create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportPreviewEditor=api;
})(typeof window!=='undefined'?window:globalThis);
