/* One split-preview object draft at a time. Resolve the source from the
 * document model, never by scraping rendered text, numbering or SVG. */
(function(root){
'use strict';
const captionSelector='figcaption,caption,.hrs-table-heading-caption,.hrs-table-kind,.image-group-subcaption';
const cellSelector='td[data-cell-raw],th[data-cell-raw]';
const hits=['.markdown-math',captionSelector,cellSelector,'.hrs-code-pre'];
const nl=raw=>raw.includes('\r\n')?'\r\n':'\n';
function button(text,action,label=text){
 const b=document.createElement('button');b.type='button';b.textContent=text;b.title=label;b.setAttribute('aria-label',label);
 b.onmousedown=e=>e.preventDefault();b.onclick=action;return b;
}
function field(label,value){
 const el=document.createElement('textarea');el.rows=1;el.value=value;el.setAttribute('aria-label',label);el.spellcheck=false;return el;
}
function replacePart(raw,start,end,text){return raw.slice(0,start)+text+raw.slice(end);}
function formulaPart(text,part){
 return {value:part.tex,write:tex=>{
  const raw=text.slice(part.from,part.to);
  if(raw!==part.raw)throw Error('公式位置已经改变');
  const opening=part.display?/(\$\$|\\\[)/.exec(raw):/^(\$|\\\()/.exec(raw);
  const begin=opening?raw.indexOf(part.tex,opening.index+opening[0].length):-1;
  if(begin<0||!part.tex||!tex.trim())throw Error('请在完整编辑器中修改该公式');
  const next=replacePart(raw,begin,begin+part.tex.length,tex.replace(/\r?\n/g,nl(text)));
  if(part.display){
   const eq=root.ReportEquations.parse(next);
   if(!eq||eq.raw.trim()!==next.trim())throw Error('公式分隔符不完整');
  }else{
   const tokens=root.ReportTableContent.tokenize(next);
   if(tokens.length!==1||tokens[0].kind!=='math')throw Error('行内公式需要保持在同一行');
  }
  return replacePart(text,part.from,part.to,next);
 }};
}
function cellTarget(block,cell){
 const raw=block._sourceRaw,pipe=block.dataset.pipeTable==='1',tables=root.ReportTableCards;
 const parsed=pipe?(block._pipeModel||root.ReportPipeTables.parseRaw(raw)):null;
 const original=parsed?.model||tables.parseTableBlock(raw);
 const row=+cell.dataset.cellRow,col=+cell.dataset.cellCol;
 const item=original.rows[row]?.[col];
 if(!item||item.text!==cell.dataset.cellRaw)throw Error('单元格位置已改变，请重新选择');
 return {row,col,value:item.text,host:cell.querySelector('.table-cell-content'),write:text=>{
  if(parsed&&/[\r\n]/.test(text))throw Error('多行数据请在整表编辑器中转换为增强表格');
  const nextText=parsed?text.trim():text;
  // Tab through a table without cloning the grid. Never mutate a cached model.
  const rows=original.rows.slice();rows[row]=rows[row].slice();rows[row][col]={...item,text:nextText};
  const model={...original,rows};tables.tableValidate(model);
  if(!parsed)return jsonChange(raw,model);
  const next=root.ReportPipeTables.patchCells(raw,parsed,model,parsed.id);
  if(next===null)throw Error('请通过整表编辑器处理表格结构');
  return next;
 }};
}
// Keep indentation, line endings, fence and other fields for a single JSON
// string edit. Only use a candidate if the whole parsed object matches.
function jsonChange(raw,model){
 const f=root.SourceBlocks.scan(raw)[0],original=JSON.parse(f.body);
 const expected=JSON.stringify(model),strings=/"(?:[^"\\]|\\.)*"/g;
 if(original.displayWidth!==model.displayWidth){
  const value=model.displayWidth,body=f.body;
  let next;
  if(original.displayWidth===undefined){
   const close=body.lastIndexOf('}'),head=body.slice(0,close).trimEnd();
   const sep=head.match(/\r?\n[ \t]*(?=")/)?.[0]||' ';
   next=head+','+sep+'"displayWidth": '+value+body.slice(head.length);
  }else if(value!==undefined){
   next=body.replace(/("displayWidth"\s*:\s*)\d+/,(_,prefix)=>prefix+value);
  }else{
   next=body.replace(/,\s*"displayWidth"\s*:\s*\d+|"displayWidth"\s*:\s*\d+\s*,/,'');
  }
  if(JSON.stringify(JSON.parse(next))===expected)return replacePart(raw,f.bodyFrom,f.bodyTo,next);
 }
 const before=JSON.stringify(original).match(strings),after=expected.match(strings);
 if(before?.length===after?.length){
  const i=before.findIndex((v,j)=>v!==after[j]);
  if(i>=0){
   const token=Array.from(f.body.matchAll(strings))[i];
   if(token){
    const body=replacePart(f.body,token.index,token.index+token[0].length,after[i]);
    if(JSON.stringify(JSON.parse(body))===expected)return replacePart(raw,f.bodyFrom,f.bodyTo,body);
   }
  }
 }
 return replacePart(raw,f.bodyFrom,f.bodyTo,JSON.stringify(model,null,2).replace(/\n/g,nl(raw))+nl(raw));
}
function captionTarget(block,host,freshID){
 const raw=block._sourceRaw;
 if(block.dataset.pipeTable==='1'){
  const parsed=root.ReportPipeTables.parseRaw(raw);
  return {value:parsed.caption,write:text=>{
   root.ReportTableCards.tableValidate({...parsed.model,caption:text});
   return root.ReportPipeTables.replaceCaption(raw,text,parsed.id||(text.trim()?'tbl-'+freshID().slice(0,12):null));
  }};
 }
 const group=block.dataset.type==='reportImageGroup',table=!!block.querySelector('.report-table-wrap');
 const model=group?root.ReportLayout.parseGroup(raw):table?root.ReportTableCards.parseTableBlock(raw):root.ReportFigureDialogs.parseFigureBlock(raw);
 const item=host.matches('.image-group-subcaption')?model.images[Array.from(block.querySelectorAll('.image-group-cell')).indexOf(host.closest('.image-group-cell'))]:model;
 return {value:item.caption,write:text=>{
  if(group)return root.ReportLayout.patchGroup(raw,{caption:text,image:item===model?-1:model.images.indexOf(item)});
  item.caption=text;
  if(table)root.ReportTableCards.tableValidate(model);else root.ReportObjectCatalog.figureValidate(model);
  return jsonChange(raw,model);
 }};
}
function codeTarget(block){
 const raw=block._sourceRaw,f=root.SourceBlocks.scan(raw)[0];
 if(!f||raw.slice(0,f.from).trim()||raw.slice(f.to).trim())return null;
 if(['gfm-pipe','report-table','report-figure','report-image-group','mermaid'].includes(f.language))return null;
 return {value:raw.slice(f.bodyFrom,f.bodyTo).replace(/\r?\n$/,''),write:text=>{
  const body=text.replace(/\r?\n/g,nl(raw))+nl(raw),next=replacePart(raw,f.bodyFrom,f.bodyTo,body);
  const fence=root.SourceBlocks.scan(next)[0];
  if(!fence||fence.bodyTo!==f.bodyFrom+body.length)throw Error('内容与代码围栏冲突，请用源码编辑');
  return next;
 }};
}
function referenceChoices(model){
 const {map,catalog}=model,choices=[];
 for(const section of root.ReportSections.index(model.source??map.source,map)){
  const record=map.at(section.start),id=record?.section?.id;
  if(id&&record.section.valid&&map.object(id)===record)choices.push({parts:['章节',...section.path],record,id,kind:'sec'});
 }
 for(const entry of catalog.items){
  const {id,record}=entry,kind=({figure:'fig',table:'tbl',equation:'eq'})[entry.kind];
  if(!kind||!id||!entry.valid||entry.duplicate||map.object(id)!==record)continue;
  const name=root.ReportReferences.referenceObjectName(entry);
  choices.push({parts:[entry.label||({fig:'图',tbl:'表',eq:'公式'})[kind],name||id],record,id,kind});
 }
 return root.ReportReferences.referenceLabels(choices,map);
}
function create({state,freshID,rangeOf,apply,mathRecords,references,resolve,documentModel,notify,schedule,advanced,clearSelection}){
 let active=null;
 // Blur can commit just before a toolbar click on the same (still old) DOM.
 // Keep the verified replacement separate from the rendered block's source.
 const pending=new WeakMap();
 function finish(commit=true,explicit=false){
  const s=active;if(!s)return true;
  if(commit&&s.composing){notify('请先确认输入法候选文字');return false;}
  let next=s.raw,range,value;
  if(commit){
   try{
    if(s.session!==state.session||s.source!==state.md||s.block._sourceRaw!==s.raw||!s.block.isConnected){
     notify('原文已更新，已停止写入旧位置');return finish(false);
    }
    value=s.read();
    if(s.explicitCommit&&!explicit){
     if(s.value===value)return finish(false);
     if(s.kind==='width'){finish(false);notify('未点击「应用」，已恢复原图片宽度');return true;}
     notify('请点击「应用」保存或「取消」放弃修改');s.ui.classList.add('invalid');
     s.ui.querySelector('textarea,math-field,select,input')?.focus({preventScroll:true});return false;
    }
    if(s.value!==value){
     if(state.saving||state.view!=='split')throw Error('当前无法写入，请稍后再试');
     range=rangeOf(s.block);next=s.write(value);
     if(typeof next!=='string')throw Error('无法安全写回此对象');
     if(next!==s.raw){
      const diff=root.SourceMap.changedRange(s.raw,next);
      apply({from:range.start+diff.start,to:range.start+diff.oldEnd,insert:next.slice(diff.start,diff.end)},undefined,'visual-'+s.kind);
      if(s.kind!=='cell')pending.set(s.block,{source:state.md,start:range.start,end:range.start+next.length,raw:next});
     }
    }
   }catch(e){
    notify(e.message);s.ui.classList.add('invalid');
    s.ui.querySelector('textarea,math-field,select,input')?.focus({preventScroll:true});return false;
   }
  }
  active=null;s.cleanup?.();
  if(s.append)s.ui.remove();else s.host.replaceChildren(...s.children);
  if(next!==s.raw&&s.kind==='cell'){
   // Keep an edited grid usable across consecutive Tab/Enter presses.
   // Clear _pipeModel so the deferred render rebuilds inline formatting/math.
   let stored=value;
   if(s.block.dataset.pipeTable==='1'){
    const reparsed=root.ReportPipeTables.parseRaw(next);
    stored=reparsed.model.rows[s.row]?.[s.col]?.text??value.trim();
   }
   s.cell.dataset.cellRaw=stored;s.host.textContent=stored;
   s.block._pipeModel=null;delete s.block._mathSignature;s.block._sourceRaw=next;
   s.block._sourceDocument=state.md;s.block.dataset.end=String(range.start+next.length);
  }
  // A previous edit's render may have been deferred while we held focus.
  schedule();
  return true;
 }
 function start(block,host,kind,source,options={}){
  clearSelection?.();
  const ui=document.createElement('span');ui.className='hrs-inline-edit hrs-inline-'+kind;
  ui.contentEditable='false';ui.setAttribute('role','group');ui.setAttribute('aria-label',options.label||'就地编辑');
  const s={...source,block,host,kind,ui,session:state.session,source:state.md,raw:block._sourceRaw,
   append:!!options.append,explicitCommit:!!options.explicitCommit,cell:options.cell,children:Array.from(host.childNodes),
   read:()=>source.value,alive:()=>active===s&&ui.isConnected};
  s.expand=()=>{
   if(!s.alive())return;
   try{
    if(s.read()!==s.value){notify('请先确认当前修改，或按 Esc 取消后再展开');return;}
    finish(false);Promise.resolve(advanced(host)).catch(err=>notify(err.message));
   }catch(error){notify(error.message);}
  };
  active=s;
  if(s.append)host.append(ui);else host.replaceChildren(ui);
  for(const type of ['beforeinput','input','paste','compositionstart','compositionend']){
   ui.addEventListener(type,e=>e.stopPropagation());
  }
  ui.addEventListener('compositionstart',()=>{s.composing=true;});
  ui.addEventListener('compositionend',()=>{s.composing=false;});
  ui.addEventListener('input',()=>ui.classList.remove('invalid'));
  ui.addEventListener('focusout',e=>{
   if(ui.contains(e.relatedTarget)||s.composing)return;
   queueMicrotask(()=>{if(s.alive()&&!ui.contains(document.activeElement))finish();});
  });
  ui.addEventListener('keydown',e=>{
   if(e.isComposing||s.composing||e.keyCode===229)return;
   const multiline=kind==='code'||kind==='cell'&&e.shiftKey;
   if(e.key==='Escape'){e.preventDefault();e.stopPropagation();finish(false);return;}
   if(e.key==='Enter'&&e.target.tagName==='BUTTON')return;
   if(kind==='cell'&&(e.key==='Tab'||e.key==='Enter'&&!e.shiftKey)){
    e.preventDefault();e.stopPropagation();
    const cells=Array.from(block.querySelectorAll(cellSelector));
    const next=e.key==='Tab'?cells[cells.indexOf(s.cell)+(e.shiftKey?-1:1)]:
     cells.find(td=>+td.dataset.cellRow>s.row&&+td.dataset.cellCol<=s.col&&+td.dataset.cellCol+td.colSpan>s.col);
    try{if(finish()&&next?.isConnected)open(next);}catch(error){notify(error.message);}
    return;
   }
   if(e.key==='Enter'&&(!multiline||e.ctrlKey||e.metaKey)){
    e.preventDefault();e.stopPropagation();finish(true,true);return;
   }
   if((e.ctrlKey||e.metaKey)&&['s','e'].includes(e.key.toLowerCase())){
    if(!finish()){e.preventDefault();e.stopPropagation();}
   }
  },true);
  ui.addEventListener('keydown',e=>{
   if(!(e.ctrlKey||e.metaKey)||!['s','e'].includes(e.key.toLowerCase()))e.stopPropagation();
  });
  return s;
 }
 function textEditor(block,host,kind,source,label,options={}){
  const el=field(label,source.value),s=start(block,host,kind,source,{...options,label,explicitCommit:kind==='code'});
  el.className='inline-'+kind+'-field';
  if(kind==='caption')el.maxLength=300;
  const initial=el.value; // Textareas normalize CRLF even without an edit.
  s.read=()=>el.value===initial?source.value:kind==='caption'?el.value.replace(/\r?\n/g,' ').trim():el.value;
  s.ui.append(el);
  if(kind==='code'){
   const tools=document.createElement('span');tools.className='hrs-inline-actions';
   tools.append(button('应用',()=>finish(true,true)),button('取消',()=>finish(false)),button('完整编辑',s.expand));s.ui.append(tools);
  }
  el.focus({preventScroll:true});
  if(kind!=='code'){const end=el.value.length;el.setSelectionRange(end,end);}
  if(kind==='cell')el.scrollIntoView({block:'nearest',inline:'nearest'});
 }
 function mathTarget(block,span,cell){
  if(cell){
   const outer=cellTarget(block,cell);
   const index=Array.from(cell.querySelectorAll('.markdown-math')).indexOf(span);
   const parts=root.ReportTableContent.tokenize(outer.value).filter(t=>t.kind==='math');
   if(parts[index]?.raw!==span.dataset.raw)return null;
   const inner=formulaPart(outer.value,parts[index]);
   return {value:inner.value,write:tex=>outer.write(inner.write(tex))};
  }
  const anchor=mathRecords().get(span.dataset.mathId);
  if(!anchor||anchor.raw!==span.dataset.raw)return null;
  const offset=resolve(anchor).start-Number(block.dataset.start);
  if(offset<0||block._sourceRaw.slice(offset,offset+anchor.raw.length)!==anchor.raw)return null;
  return formulaPart(block._sourceRaw,{...anchor,from:offset,to:offset+anchor.raw.length});
 }
 function editReference(block,host){
  const ref=references().get(host);
  if(!ref)return advanced(host);
  const offset=resolve(ref).start-Number(block.dataset.start);
  const choices=referenceChoices(documentModel(state.md));
  const select=document.createElement('select');select.setAttribute('aria-label','更换引用目标');
  for(const entry of choices)select.append(new Option(entry.label,'@'+entry.kind+':'+entry.id));
  if(!choices.length)return advanced(host);
  if(!Array.from(select.options).some(o=>o.value===ref.raw))select.prepend(new Option('当前引用待修正',ref.raw));
  select.value=ref.raw;
  if(offset<0||block._sourceRaw.slice(offset,offset+ref.raw.length)!==ref.raw)return advanced(host);
  const s=start(block,host,'reference',{value:ref.raw,write:text=>replacePart(block._sourceRaw,offset,offset+ref.raw.length,text)});
  s.read=()=>select.value;s.ui.append(select,button('更多',s.expand));
  select.onchange=()=>finish();select.focus({preventScroll:true});
 }
 function widthEditor(block,host){
  const group=host.classList.contains('report-image-group'),raw=block._sourceRaw;
  const model=group?root.ReportLayout.parseGroup(raw):root.ReportFigureDialogs.parseFigureBlock(raw);
  const media=host.querySelector(group?'.image-group-grid':'.figure-media-stage');
  if(!media)return advanced(host);
  const old=media.style.width,original=model.displayWidth||0;
  const s=start(block,host,'width',{value:original,write:width=>{
   if(group)return root.ReportLayout.patchGroup(raw,{width});
   if(width)model.displayWidth=width;else delete model.displayWidth;
   root.ReportObjectCatalog.figureValidate(model);return jsonChange(raw,model);
  }},{append:true,explicitCommit:true,label:'图片宽度'});
  const slider=document.createElement('input'),label=document.createElement('output');
  slider.type='range';slider.min='10';slider.max='100';slider.step='1';slider.setAttribute('aria-label','图片宽度百分比');
  let width=original;
  function show(next){
   width=next;slider.value=String(width||100);label.textContent=width?width+'%':'自动';
   media.style.width=width?width+'%':'';media.classList.toggle('hrs-media-sized',!!width);
  }
  slider.oninput=()=>show(+slider.value);s.read=()=>width;
  s.cleanup=()=>{media.style.width=old;media.classList.toggle('hrs-media-sized',!!original);};
  s.ui.append(label,slider);
  for(const n of [50,75,100,0])s.ui.append(button(n?n+'%':'自动',()=>show(n)));
  s.ui.append(button('应用',()=>finish(true,true)),button('取消',()=>finish(false)),button('属性',s.expand));
  show(width);slider.focus({preventScroll:true});
 }
 function hit(target){return hits.some(selector=>target.closest(selector));}
 function open(target){
  const block=target.closest('.doc-block');
  if(!block||state.view!=='split'||state.saving||!finish())return;
  rangeOf(block);
  const host=target.closest(captionSelector),cell=target.closest(cellSelector),math=target.closest('.markdown-math');
  const ref=target.closest('[data-xref-raw]');
  if(ref&&!host)return editReference(block,ref);
  if(math&&!host){
   const source=mathTarget(block,math,cell);
   if(!source)return advanced(math);
   const s=start(block,math,'math',source,{label:'就地编辑公式'});
   const visual=document.createElement('span');visual.className='formula-visual';
   s.ui.tabIndex=-1;s.ui.focus({preventScroll:true});
   s.ui.append(visual,button('↗',s.expand,'展开完整编辑器'));
   root.ReportFormulaEditor.mount(visual,source.value,s).catch(error=>{if(s.alive()){notify(error.message);s.expand();}});
   return;
  }
  if(host)return textEditor(block,host,'caption',captionTarget(block,host,freshID),'编辑题注');
  if(cell){
   const source=cellTarget(block,cell);
   return textEditor(block,source.host,'cell',source,'编辑单元格',{cell});
  }
  const code=target.closest('.hrs-code-pre');
  if(code){
   const source=codeTarget(block);
   if(!source)return advanced(code);
   return textEditor(block,code,'code',source,'就地编辑源码');
  }
  const figure=target.closest('.report-figure-wrap');
  if(figure)return widthEditor(block,figure);
  return advanced(target);
 }
 return {open,hit,finish,resolveMath:mathTarget,active:()=>!!active,pendingSource:block=>pending.get(block)};
}
root.ReportPreviewObjects={create};
})(window);
