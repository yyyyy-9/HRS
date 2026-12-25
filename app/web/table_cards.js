/* Structured and GFM pipe table cards, syntax highlighting, TSV clipboard, and table edit/convert dialogs. */
(function(root){
'use strict';

const TABLE_LANG='report-table';
const codeHighlight=()=>root.ReportCodeHighlight||(typeof module!=='undefined'&&module.exports?require('./code_highlight.js'):null);

function tableValidate(obj){return root.ReportObjectCatalog.tableValidate(obj);}
function tableSnippet(obj){tableValidate(obj);return '```'+TABLE_LANG+'\n'+JSON.stringify(obj,null,2)+'\n```';}
function parseTableBlock(raw){return tableValidate(root.SourceBlocks.readObject(raw,TABLE_LANG));}

/** TSV is deliberately text/plain so Excel/WPS can place one value in each cell.
 * Merged spans become a rectangular grid with covered positions empty. */
function tableToTSV(table){
 const grid=[];let width=0;
 for(const [r,tr] of [...table.rows].entries()){
  grid[r]??=[];let col=0;
  for(const cell of [...tr.cells]){
   while(grid[r][col]!==undefined)col++;
   const rowspan=Math.max(1,cell.rowSpan||1),colspan=Math.max(1,cell.colSpan||1);
   const value=cell.dataset.cellRaw??cell.innerText??cell.textContent??'';
   for(let y=r;y<r+rowspan;y++){
    grid[y]??=[];
    for(let x=col;x<col+colspan;x++)grid[y][x]=(y===r&&x===col)?value:'';
   }
   col+=colspan;width=Math.max(width,col);
  }
 }
 const quote=value=>/[\t\r\n"]/.test(value)?'"'+String(value).replace(/"/g,'""')+'"':String(value);
 return grid.map(row=>Array.from({length:width},(_,i)=>quote(row?.[i]??'')).join('\t')).join('\n');
}

/** PF13: escaped, presentation-only syntax colors for original pipe Markdown.
 * The concatenated textContent of the code node remains the EXACT source. */
function highlightPipeSource(raw){
 const esc=codeHighlight().escapeHTML;
 const span=(kind,text)=>'<span class="hrs-table-syntax-'+kind+'">'+esc(text)+'</span>';
 const rows=String(raw).split(/(\r?\n)/);let lineNumber=0;
 return rows.map(line=>{
  if(/^\r?\n$/.test(line))return esc(line);
  const isDelimiter=/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const isCaption=/^\s*:[ \t]+/.test(line);
  if(isCaption)return span('caption',line);
  if(isDelimiter)return span('delimiter',line);
  const match=/(\\\||`+[^`\r\n]+`+|\|)/g;
  let at=0,out='';
  for(const token of line.matchAll(match)){
   out+=esc(line.slice(at,token.index));
   const text=token[0];out+=text==='|'?span('pipe',text):text.startsWith('`')?span('inline',text):esc(text);
   at=token.index+text.length;
  }
  out+=esc(line.slice(at));
  if(lineNumber++===0)return '<span class="hrs-table-syntax-header">'+out+'</span>';
  return out;
 }).join('');
}

function highlightTableSource(raw,kind){
 if(kind==='gfm-pipe')return highlightPipeSource(raw);
 const hl=codeHighlight(),lines=String(raw).split(/(\r?\n)/),esc=hl.escapeHTML;
 return lines.map(line=>/^ {0,3}`{3,}report-table\s*$|^ {0,3}`{3,}\s*$/.test(line)?
  '<span class="hrs-table-syntax-delimiter">'+esc(line)+'</span>':
  hl.highlightHTML(line,'json')).join('');
}

function attachTableCard(outer,source,kind,{canDemote=false}={}){
 const doc=outer.ownerDocument,table=outer.querySelector('table');
 const tools=doc.createElement('div');tools.className='hrs-table-tools';
 const title=doc.createElement('span');title.className='hrs-table-kind';title.textContent='表格';
 const actions=doc.createElement('div');actions.className='hrs-table-actions';
 const edit=doc.createElement('button');edit.type='button';edit.className='hrs-table-copy hrs-table-edit';
 edit.dataset.tableEdit='1';edit.textContent='编辑表格';edit.title='打开整表编辑器（增删行列、合并单元格或粘贴区域）';
 const toggle=doc.createElement('button');toggle.type='button';toggle.className='hrs-table-toggle';
 toggle.dataset.tableToggle='1';toggle.textContent='查看 MD';toggle.setAttribute('aria-pressed','false');
 const copy=doc.createElement('button');copy.type='button';copy.className='hrs-table-copy';
 copy.dataset.tableCopy='1';copy.textContent='复制表格';copy.title='复制为 Excel / WPS 可分单元格粘贴的 TSV';
 actions.append(edit,toggle,copy);
 if(kind==='gfm-pipe'||canDemote){
  const convert=doc.createElement('button');convert.type='button';convert.className='hrs-table-copy hrs-table-convert';
  convert.dataset.tableConvert=kind==='gfm-pipe'?'to-structured':'to-pipe';
  convert.textContent=kind==='gfm-pipe'?'转为增强表':'转为管道表';
  convert.title=kind==='gfm-pipe'?'无损转换为支持合并单元格与列宽的增强表格（可 Ctrl+Z 撤销）':'无损转换为原生 Markdown 管道表格（可 Ctrl+Z 撤销）';
  actions.append(convert);
 }
 tools.append(title,actions);outer.prepend(tools);
 const sourcePanel=doc.createElement('div');sourcePanel.className='hrs-table-source';sourcePanel.hidden=true;
 const sourceBar=doc.createElement('div');sourceBar.className='hrs-table-source-bar';
 const language=doc.createElement('span');language.className='hrs-table-source-language';
 language.textContent=kind==='gfm-pipe'?'Markdown · 原生管道表':'Markdown · report-table JSON';
 const fold=doc.createElement('button');fold.type='button';fold.className='hrs-table-fold';
 fold.dataset.tableFold='1';fold.textContent='折叠源码';fold.setAttribute('aria-expanded','true');
 fold.title='折叠或展开表格的原始 Markdown 代码块';
 sourceBar.append(language,fold);
 const pre=doc.createElement('pre');pre.className='hrs-table-source-pre';
 const code=doc.createElement('code');code.className='hrs-table-source-code';
 code.innerHTML=highlightTableSource(source,kind);pre.append(code);
 sourcePanel.append(sourceBar,pre);outer.append(sourcePanel);
 table.classList.add('hrs-table-rendered');
 return outer;
}

async function copyPlainToClipboard(text){
 if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(text);return true;}catch{}}
 const selection=window.getSelection(),ranges=selection?[...Array(selection.rangeCount)].map((_,i)=>selection.getRangeAt(i).cloneRange()):[],active=document.activeElement;
 const input=document.createElement('textarea');input.value=text;input.readOnly=true;
 input.style.cssText='position:fixed;left:-9999px;top:0;width:1px;height:1px';document.body.append(input);
 input.focus();input.select();let ok=false;try{ok=!!document.execCommand('copy');}finally{
  input.remove();if(active?.isConnected)active.focus({preventScroll:true});
  if(selection){selection.removeAllRanges();for(const range of ranges)if(range.startContainer.isConnected&&range.endContainer.isConnected)selection.addRange(range);}
 }return ok;
}

function create(ctx){
 const {state,preview,operations,escapeHTML,freshID}=ctx;

 function tableDefault(rows,cols){
  return {schema:'report-table-v1',id:'tbl-'+freshID().slice(0,12),caption:'',rows:Array.from({length:rows},()=>Array.from({length:cols},()=>({text:'',rowspan:1,colspan:1})))};
 }

 function appendSafeTableInline(target,raw){
  const inlineRenderer=new root.marked.Renderer();
  inlineRenderer.html=source=>root.ReportProfile.html(source,state.renderProfile);
  inlineRenderer.image=(href,title,text)=>escapeHTML('!['+(text||'')+']('+(href||'')+')');
  const options={...root.marked.defaults,renderer:inlineRenderer,gfm:true,mangle:false,hrsRenderProfile:state.renderProfile};
  const lexer=root.SourceBlocks.lexer(options,ctx.getActiveLinks());
  const html=root.marked.Parser.parseInline(lexer.inlineTokens(String(raw)),options);
  target.append(root.ReportSafeHTML.fragment(html,{inlineOnly:true,images:false}));
 }

 function appendCaptionInline(target,raw,identity){
  const records=[],prefix='TABLEMATH'+String(identity).replace(/[^A-Za-z0-9]/g,'')+'P';
  appendSafeTableInline(target,ctx.maskInlineMath(raw,records,0,{includeDisplay:true,prefix}));
  ctx.replaceMathMarkers(target,records);
 }

 function renderTableObject(obj){
  tableValidate(obj);
  const outer=document.createElement('div');outer.className='report-table-wrap';outer.dataset.table='1';outer.dataset.tableId=obj.id;outer.title='双击单元格或表题修改；点「编辑表格」或 Shift + 双击编辑整表';
  const table=document.createElement('table');table.className='structured-table';
  if(obj.caption.trim()){const caption=document.createElement('caption');caption.className='report-table-caption';caption.dataset.captionText=obj.caption;table.append(caption);}
  const colgroup=document.createElement('colgroup');root.ReportTables.getColumnWidths(obj).forEach(width=>{const col=document.createElement('col');col.style.width=width+'%';colgroup.append(col);});table.append(colgroup);
  obj.rows.forEach((row,r)=>{
   const tr=document.createElement('tr');
   row.forEach((cell,c)=>{
    if(cell===null)return;
    const td=document.createElement(r===0?'th':'td');
    const content=document.createElement('div');content.className='table-cell-content';
    appendCaptionInline(content,root.ReportTables.compactDisplayText(cell.text),'cell-'+obj.id+'-'+r+'-'+c);
    td.append(content);td.dataset.cellRaw=cell.text;td.dataset.cellRow=r;td.dataset.cellCol=c;td.rowSpan=cell.rowspan;td.colSpan=cell.colspan;
    if(obj.align?.[c])td.style.textAlign=obj.align[c];
    if(obj.verticalAlign)td.style.verticalAlign=obj.verticalAlign;
    tr.append(td);
   });
   table.append(tr);
  });
  outer.append(table);
  const hint=document.createElement('div');hint.className='chart-note';hint.textContent='双击单元格或表题修改 · 点「编辑表格」或 Shift + 双击编辑整表';outer.append(hint);
  return outer;
 }

 async function insertTableDialog(target){
  let rInput,cInput;
  const obj=await ctx.modal({title:'插入表格',kicker:'表格 · 支持 Excel 矩形粘贴',body:outer=>{
   const row=document.createElement('div');row.className='table-setup';outer.append(row);
   for(const [label,value,onSet] of [['行数',4,x=>rInput=x],['列数',3,x=>cInput=x]]){
    const wrap=document.createElement('label');wrap.textContent=label+' ';
    const field=document.createElement('input');field.type='number';field.min=1;field.max=label==='行数'?100:30;field.value=value;
    wrap.append(field);row.append(wrap);onSet(field);
   }
   const p=document.createElement('p');p.className='modal-help';p.textContent='生成后双击表格，可粘贴 Excel 多格区域或合并首行。';outer.append(p);
  },onOk:()=>{
   const r=Number(rInput.value),c=Number(cInput.value);
   if(!Number.isInteger(r)||!Number.isInteger(c)||r<1||r>100||c<1||c>30)throw Error('行数须为 1–100，列数须为 1–30');
   return tableDefault(r,c);
  },okText:'插入表格'});
  if(obj)ctx.insertBlock(tableSnippet(obj),target);
 }

 async function editStructuredTable(block){
  if(!block||state.saving)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  const start=+block.dataset.start,end=+block.dataset.end,original=state.md.slice(start,end),session=state.session,sourceSnapshot=state.md;
  if(!block.isConnected||original!==block._sourceRaw){ctx.toast('表格位置已变化，请等待预览刷新后重试');ctx.scheduleRender();return;}
  const scroller=preview.closest('.page-scroll'),viewportTop=block.getBoundingClientRect().top-scroller.getBoundingClientRect().top;
  const isPipe=block.dataset.pipeTable==='1';
  let parsed=null,model;
  try{
   if(isPipe){parsed=root.ReportPipeTables.parseRaw(original);model=parsed.model;}
   else model=parseTableBlock(original);
  }catch(e){ctx.toast('表格解析失败：'+e.message);return;}
  const accepted=await root.ReportTableEditor.open(model,{modal:ctx.modal,toast:ctx.toast});
  if(!accepted)return;
  if(state.session!==session||state.md!==sourceSnapshot||state.md.slice(start,end)!==original){ctx.toast('表格位置已变化，请重新打开');return;}
  try{tableValidate(accepted);}catch(e){ctx.toast(e.message);return;}
  if(JSON.stringify(accepted)===JSON.stringify(model))return;
  let updated;
  try{
   let replacement;
   if(isPipe){
    const id=parsed.id||(accepted.caption.trim()?'tbl-'+freshID().slice(0,12):null);
    const promote=root.ReportPipeTables.requiresPromotion(accepted);
    replacement=promote?null:root.ReportPipeTables.patchCells(original,parsed,accepted,id);
    if(replacement===null){
     if(parsed.overflow.length){
      const okay=await root.ReportDialogs.confirm('原表格含有超出表头列数的数据。改变表格结构会移除这些额外内容。确认继续吗？',{title:'确认 Markdown 表格数据范围',okText:'已了解，继续保存',cancelText:'取消'});
      if(!okay)return;
     }
     let snippet;
     if(promote){
      const ok=await root.ReportDialogs.confirm('合并单元格、多行内容、精确列宽或垂直对齐不能保存为原生 Markdown 表格。转换成增强表格（仍可编辑）吗？取消不会修改正文。',{title:'转换为增强表格',okText:'确认转换',cancelText:'取消'});
      if(!ok)return;
      snippet=tableSnippet(root.ReportPipeTables.promoted(accepted,id||'tbl-'+freshID().slice(0,12)));
     }else snippet=root.ReportPipeTables.stringify(accepted,{newline:parsed.newline,id});
     replacement=root.SourceBlocks.replacement(original,snippet);
    }
   }else replacement=root.SourceBlocks.replacement(original,tableSnippet(accepted));
   if(original.startsWith('\uFEFF')&&!replacement.startsWith('\uFEFF'))replacement='\uFEFF'+replacement;
   if(state.session!==session||state.md!==sourceSnapshot)return ctx.toast('表格位置已变化，请重新打开');
   updated=state.md.slice(0,start)+replacement+state.md.slice(end);
  }catch(error){ctx.toast('表格未修改：'+error.message);return;}
  ctx.changed(updated,'table');
  ctx.cancelRenderTimer();
  const pending=ctx.render(),run=state.rendering;await pending;
  if(state.session!==session||state.md!==updated||state.rendering!==run)return;
  const current=preview.querySelector(`.doc-block[data-start="${start}"]`);
  if(current)scroller.scrollTop+=current.getBoundingClientRect().top-scroller.getBoundingClientRect().top-viewportTop;
 }

 async function convertTableFormat(block,direction){
  if(!block||state.saving||state.view==='reading'||operations.editing)return;
  ctx.commitSource();ctx.commitFocusedVisual();
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  const start=+block.dataset.start,end=+block.dataset.end,original=state.md.slice(start,end),session=state.session,snapshot=state.md;
  if(!block.isConnected||original!==block._sourceRaw){ctx.toast('表格位置已变化，请等待预览刷新后重试');ctx.scheduleRender();return;}
  const scroller=preview.closest('.page-scroll'),viewportTop=block.getBoundingClientRect().top-scroller.getBoundingClientRect().top;
  let result;
  if(direction==='to-structured'){
   let parsed;try{parsed=root.ReportPipeTables.parseRaw(original);}catch(e){ctx.toast('表格解析失败：'+e.message);return;}
   if(parsed.overflow?.length){
    const okay=await root.ReportDialogs.confirm('原表格含有超出表头列数的数据。标准 GFM 显示时会忽略这些列；转换为增强表将不再保留被忽略的文字。确认继续吗？',{title:'确认 Markdown 表格数据范围',okText:'已了解，继续转换',cancelText:'取消'});
    if(!okay||state.session!==session||state.md!==snapshot)return;
   }
   const id=parsed.id||('tbl-'+freshID().slice(0,12));
   result=tableSnippet(root.ReportPipeTables.promoted(parsed.model,id));
  }else{
   let obj;try{obj=parseTableBlock(original.trim());}catch(e){ctx.toast('表格解析失败：'+e.message);return;}
   if(root.ReportPipeTables.requiresPromotion(obj)){ctx.toast('合并单元格、多行内容、精确列宽或垂直对齐不能无损转换为原生管道表');return;}
   const newline=original.includes('\r\n')||state.md.includes('\r\n')?'\r\n':'\n';
   const keepId=obj.id&&/^tbl-[A-Za-z0-9_-]{1,60}$/.test(obj.id)?obj.id:null;
   result=root.ReportPipeTables.stringify(obj,{newline,id:keepId,withCaption:!!obj.caption.trim()});
  }
  ctx.replaceSourceRange(start,end,root.SourceBlocks.replacement(original,result),'table-convert',{anchor:start});
  ctx.cancelRenderTimer();
  const pending=ctx.render(),run=state.rendering;await pending;
  if(state.session!==session||state.rendering!==run)return;
  const current=preview.querySelector(`.doc-block[data-start="${start}"]`);
  if(current)scroller.scrollTop+=current.getBoundingClientRect().top-scroller.getBoundingClientRect().top-viewportTop;
  ctx.toast(direction==='to-structured'?'已转为增强表格（可 Ctrl+Z 撤销）':'已转为管道表格（可 Ctrl+Z 撤销）');
 }

 return {
  TABLE_LANG,tableDefault,tableValidate,tableSnippet,parseTableBlock,
  tableToTSV,highlightPipeSource,highlightTableSource,attachTableCard,copyPlainToClipboard,
  appendSafeTableInline,appendCaptionInline,renderTableObject,
  insertTableDialog,editStructuredTable,convertTableFormat
 };
}

const api={
 TABLE_LANG,tableValidate,tableSnippet,parseTableBlock,
 tableToTSV,highlightPipeSource,highlightTableSource,attachTableCard,copyPlainToClipboard,create
};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportTableCards=api;
})(typeof window!=='undefined'?window:globalThis);
