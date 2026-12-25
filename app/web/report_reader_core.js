/* HF8 PF3 — shared OFFLINE read-only HTML report / help reader.
 * Only DOM presentation: headings, navigation, code copy/fold, find, image
 * zoom, back to top. NEVER changes Markdown, source JSON, assets or IR.
 * This exact first-party script is SHA-256 authenticated by the Python exporter
 * before an HTML document is saved or imported. It uses no external services.
 */
(function(root){
'use strict';
const VERSION='hrs-report-reader-v1';
const MAX_NAV=500;
const MAX_BODY_HITS=2000;
const catalog=root.ReportObjectCatalog;
function findBodyMatches(doc,article,query,limit=MAX_BODY_HITS){
 if(!query)return {matches:[],truncated:false};
 const escaped=query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),pattern=new RegExp(escaped,'giu');
 const vis=new WeakMap(),groups=[];
 const walker=doc.createTreeWalker(article,root.NodeFilter.SHOW_ELEMENT|root.NodeFilter.SHOW_TEXT);
 let group=null,lineBreak=false,node;
 function searchable(el){
  if(!el||el===article)return true;
  if(vis.has(el))return vis.get(el);
  let ok=!el.hidden&&!el.hasAttribute('data-hrs-topic-hidden')
   &&!el.matches('script,style,textarea,input,button,select,option,.hrs-code-head,.hrs-table-source,.hrs-note-back,.hrs-block-times,.hrs-ref-popover');
  if(ok&&el.parentElement?.classList.contains('hrs-table-tools')&&!el.matches('.hrs-table-kind,.hrs-table-heading-caption'))ok=false;
  if(ok&&el.matches('.hrs-table-kind')&&!el.parentElement?.classList.contains('hrs-table-mini'))ok=false;
  if(ok&&root.getComputedStyle?.(el)?.display==='none')ok=false;
  if(ok)ok=searchable(el.parentElement);
  vis.set(el,ok);return ok;
 }
 while((node=walker.nextNode())){
  if(node.nodeType===1){
   if(node.tagName==='BR')lineBreak=true;
   if(node.matches('.markdown-math,img,svg,math'))group=null;
   continue;
  }
  if(!node.data||!searchable(node.parentElement))continue;
  const unit=node.parentElement.closest('p,h1,h2,h3,h4,h5,h6,td,th,li,pre,figcaption,caption,summary,dt,dd,div')||article;
  if(!group||group.unit!==unit){group={unit,text:'',nodes:[]};groups.push(group);}
  else if(lineBreak)group.text+='\n';
  lineBreak=false;group.nodes.push({node,start:group.text.length,end:group.text.length+node.data.length});group.text+=node.data;
 }
 const matches=[];let truncated=false;
 outer:for(const item of groups){
  pattern.lastIndex=0;let found;
  while((found=pattern.exec(item.text))){
   if(!found[0].length){pattern.lastIndex++;continue;}
   if(matches.length>=limit){truncated=true;break outer;}
   const start=found.index,end=start+found[0].length;
   const a=item.nodes.find(n=>n.start<=start&&start<n.end),b=item.nodes.find(n=>n.start<end&&end<=n.end);
   if(!a||!b)continue;
   const range=doc.createRange();range.setStart(a.node,start-a.start);range.setEnd(b.node,end-b.start);
   matches.push({range});
  }
 }
 return {matches,truncated};
}
/* Topic ownership is exported from the existing source notebook index. The
 * reader filters its DOM only; it never parses or rewrites source Markdown. */
function notebookReader(doc,article,tools,outline,{show,showEquations,onChange}){
 outline=headingOutline(article,Infinity);
 let topics;
 try{topics=JSON.parse(article.dataset.hrsNotebookTopics||'null');}catch{return null;}
 if(!Array.isArray(topics)||!topics.length||topics.length>20000||topics.some(t=>!t||typeof t.key!=='string'||!/^(?:all|preamble|topic-\d+)$/.test(t.key)||typeof t.title!=='string'))return null;
 const names=new Map(topics.map(t=>[t.key,t.title]));if(names.size!==topics.length)return null;
 const control=(label,cls,choices)=>{
  const row=docElement(doc,'label','hrs-reader-scope-control');row.append(label);
  const select=docElement(doc,'select',cls);select.setAttribute('aria-label',label);
  for(const [value,text] of choices){const option=doc.createElement('option');option.value=value;option.textContent=text;select.append(option);}
  row.append(select);tools.append(row);return select;
 };
 const scope=control('查看范围','hrs-reader-topic-select',[['','全部专题'],...topics.map((t,i)=>[t.key,(i+1)+' · '+t.title])]);
 const depth=control('目录层级','hrs-reader-depth-select',[['all','全部'],...Array.from({length:6},(_,i)=>[String(i+1),'显示至 H'+(i+1)])]);
 const owner=node=>node?.closest('[data-hrs-topic-key]')?.dataset.hrsTopicKey||'';
 const full=catalog.indexDOM(article),local=new Map(),numbers=new Map();
 for(const t of topics){
  const entries=full.items.filter(e=>owner(e.node)===t.key);
  for(const entry of catalog.numbering(entries.map(e=>({...e,valid:e.valid&&!e.duplicate}))).items)local.set(entry.node,entry);
 }
 for(const entry of full.items)if(entry.kind==='equation'){
  const number=entry.node.querySelector('.equation-number');
   if(number){number.dataset.hrsReaderNumber=String(entry.number);if(!numbers.has(entry.number))numbers.set(entry.number,Array.from(number.childNodes,n=>n.cloneNode(true)));}
 }
 const originals=new Map(outline.map(h=>[h.node,h.node.querySelector(':scope > .hrs-heading-number')?.textContent||'']));
 const activeEntries=()=>scope.value?{...full,items:full.items.map(e=>local.get(e.node)||e)}:full;
 function apply(){
  const key=scope.value;
  for(const block of article.querySelectorAll(':scope > [data-hrs-topic-key]'))block.toggleAttribute('data-hrs-topic-hidden',!!key&&owner(block)!==key);
  const entries=activeEntries();
  catalog.applyDisplay(article,show,showEquations,entries);catalog.tableChrome(article,'free',null,entries);
  for(const entry of entries.items)if(entry.kind==='equation'){
   const number=entry.node.querySelector('.equation-number'),template=numbers.get(entry.number);
   if(number&&template&&(!key||owner(entry.node)===key)&&number.dataset.hrsReaderNumber!==String(entry.number)){
    number.replaceChildren(...template.map(n=>n.cloneNode(true)));number.dataset.hrsReaderNumber=String(entry.number);
   }
  }
  const headings=key?catalog.headingNumbers(outline.filter(h=>owner(h.node)===key&&h.node.querySelector(':scope > .hrs-heading-number')),true):[];
  const numbered=new Map(headings.map(h=>[h.node,h.number]));
  for(const heading of outline){const prefix=heading.node.querySelector(':scope > .hrs-heading-number');if(prefix){const text=key&&numbered.has(heading.node)?(numbered.get(heading.node)?numbered.get(heading.node)+' ':''):originals.get(heading.node);if(prefix.textContent!==text)prefix.textContent=text;}}
  for(const link of article.querySelectorAll('a.object-xref')){
   const id=link.getAttribute('href')?.replace(/^#object-/,'');const target=full.byId.get(id);
   if(key&&target&&owner(target.node)!==key)link.prepend('“'+(names.get(owner(target.node))||'其他专题')+'” · ');
  }
  const used=new Set(Array.from(article.querySelectorAll('[data-hrs-footnote-ref]')).filter(a=>!a.closest('[data-hrs-topic-hidden]')).map(a=>a.getAttribute('href')?.slice(1)));
  for(const section of article.querySelectorAll('.hrs-footnotes')){
   const notes=[...section.querySelectorAll('li[data-hrs-note-key]')];
   for(const note of notes)note.toggleAttribute('data-hrs-topic-hidden',!!key&&!used.has(note.id));
   section.toggleAttribute('data-hrs-topic-hidden',!!key&&!notes.some(note=>!note.hasAttribute('data-hrs-topic-hidden')));
  }
  onChange(entries);
 }
 function reveal(hash){
  let id;try{id=decodeURIComponent(hash.replace(/^#/,''));}catch{return;}
  const node=doc.getElementById(id),key=owner(node);
  if(scope.value&&key&&key!==scope.value&&names.has(key)){scope.value=key;apply();}
 }
 scope.addEventListener('change',()=>{apply();root.scrollTo({top:0});});depth.addEventListener('change',()=>onChange(activeEntries()));
 doc.addEventListener('click',event=>{const link=event.target.closest?.('a[href^="#"]');if(link)reveal(link.getAttribute('href'));},{capture:true});
 root.addEventListener('hashchange',()=>reveal(root.location.hash));
 return {apply,reveal,allows(node,heading=false){return !!node&&(!scope.value||!owner(node)||owner(node)===scope.value)&&(!heading||depth.value==='all'||+node.tagName.slice(1)<=+depth.value);}};
}
function headingOutline(article,limit=MAX_NAV){
 const headings=[...article.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(node=>!node.closest('pre,code,.report-table-wrap,.report-figure-wrap'));
 return headings.slice(0,limit).map((node,index)=>({node,id:node.id||'hrs-section-'+(index+1),title:node.textContent.trim().slice(0,190)||'未命名章节',level:+node.tagName.slice(1)}));
}
/** A single semantic view over figure, table and numbered equation DOM.
 * Nav modes share this array and the same original target anchors.
 * No body reordering or source-number/report-source changes.
 */
function objectOutline(article,entries=catalog.indexDOM(article)){
 // The same policy powers editor numbers, fold summaries and offline navigation.
 const records=entries.items.slice(0,MAX_NAV);
 return records.map((entry,index)=>{
  const element=entry.node,{kind:type,number}=entry,pipe=entry.sourceKind==='gfm-pipe';
  let title='';
  if(pipe&&!element.id)element.id='hrs-md-table-'+(index+1);
  if(type==='equation'){
   title=article.dataset.hrsShowEquationNumbers==='1'?'公式（'+number+'）':'公式';
   const description=element.getAttribute('data-equation-description')||element.querySelector('.equation-description')?.textContent?.trim();
   if(description)title+=' '+description.slice(0,150);
  }else{
   const label=element.querySelector(type==='table'?'caption,.report-table-caption':'figcaption,.report-figure-caption');
   title=catalog.objectTitle(entry,article.dataset.hrsShowObjectNumbers!=='0',article.dataset.hrsRenderProfile||'engineering');
  }
  return {element,type,title:title.slice(0,190),number,id:element.id||'',caption:{figure:'图',table:'表',equation:'公式'}[type]};
 });
}
function makeButton(doc,label,className,title){
 const btn=doc.createElement('button');btn.type='button';btn.textContent=label;btn.className=className;
 if(title)btn.title=title;return btn;
}
function docElement(doc,tag,className){const el=doc.createElement(tag);if(className)el.className=className;return el;}
function installThemePicker(doc,article,tools){
 if(doc.documentElement.dataset.hrsOfflineThemes!=='1'||!root.ReportTheme||!root.ReportSettings)return;
 const theme=root.ReportTheme,initial=theme.normalize(doc.documentElement.dataset.hrsColorTheme);
 const key='hrs-reader-theme-v1:'+(root.location?.pathname||'')+':'+(article.dataset.hrsTaskSnapshot||'');
 let selected=initial;
 try{const saved=root.localStorage.getItem(key);if(saved!==null)selected=theme.normalize(saved);}catch{/* Reading preferences are optional. */}
 const label=docElement(doc,'label','hrs-reader-theme-control'),caption=docElement(doc,'span');caption.textContent='配色';
 const select=docElement(doc,'select','hrs-reader-theme-select');select.setAttribute('aria-label','阅读配色');
 for(const choice of root.ReportSettings.color_themes.choices){
  const option=doc.createElement('option');option.value=choice.id;option.textContent=choice.label;select.append(option);
 }
 select.value=theme.applyOffline(doc,selected);
 select.addEventListener('change',()=>{
  try{select.value=theme.applyOffline(doc,select.value);}catch{select.value=doc.documentElement.dataset.hrsColorTheme;return;}
  try{root.localStorage.setItem(key,select.value);}catch{/* Storage restrictions never block reading. */}
 });
 label.append(caption,select);tools.prepend(label);
}
function installCodeCards(doc,article){
 for(const pre of article.querySelectorAll('pre')){
  const code=pre.querySelector('code');if(!code||pre.closest('.hrs-code-panel,.docs-code,.hrs-table-source'))continue;
  const card=docElement(doc,'div','hrs-code-panel');const head=docElement(doc,'div','hrs-code-head');
  const language=docElement(doc,'span','hrs-code-language');
  const lang=(code.className.match(/(?:^|\s)language-([a-z0-9_+-]+)/i)||[])[1]||'text';
  language.textContent=lang.toUpperCase();head.append(language);pre.before(card);card.append(head,pre);
 }
 for(const panel of article.querySelectorAll('.hrs-code-panel,.docs-code')){
  let header=panel.querySelector('.hrs-code-head,.docs-code-head');if(!header){header=docElement(doc,'div','hrs-code-head');panel.prepend(header);}
  if(!header.querySelector('.hrs-code-copy,.copy-snippet')){
   const copy=makeButton(doc,'复制','hrs-code-copy','复制这段代码到剪贴板');header.append(copy);
  }
  if(!header.querySelector('.hrs-code-fold')){
   const fold=makeButton(doc,'折叠','hrs-code-fold','收起或展开代码块');fold.setAttribute('aria-expanded','true');header.append(fold);
  }
  // Exactly two groups: language on the left, copy/fold on the right.
  // Old generated code panels (which already contain a copy button) also use
  // this grouping, so the HTML report and offline help cannot diverge.
  let actions=header.querySelector('.hrs-code-actions');
  if(!actions){actions=docElement(doc,'span','hrs-code-actions');header.append(actions);}
  for(const control of [...header.querySelectorAll('.hrs-code-copy,.copy-snippet,.hrs-code-fold')])actions.append(control);
 }
}
/** Copy table cells, never HTML layout. All rows get a rectangular TSV grid.
 * Quoted values with embedded newlines or tabs use Excel-compatible quoting.
 * This helper is also exported for offline safety / integration testing. */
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
function installTableCards(doc,article){
 for(const wrap of article.querySelectorAll('.report-table-wrap')){
  const table=wrap.querySelector('table');if(!table)continue;
  table.classList.add('hrs-table-rendered');
  let tools=wrap.querySelector('.hrs-table-tools');if(tools){catalog.tableHeading(wrap);continue;}
  tools=docElement(doc,'div','hrs-table-tools');
  const kind=docElement(doc,'span','hrs-table-kind');kind.textContent='表格';
  const controls=docElement(doc,'div','hrs-table-actions');
  const source=wrap.querySelector('.hrs-table-source');
  if(source){const toggle=makeButton(doc,'查看 MD','hrs-table-toggle','切换原始 Markdown 与可视表格');toggle.dataset.tableToggle='1';toggle.setAttribute('aria-pressed','false');controls.append(toggle);}
  const copy=makeButton(doc,'复制表格','hrs-table-copy','复制为 TSV，粘贴 Excel/WPS 自动分列');copy.dataset.tableCopy='1';
  controls.append(copy);tools.append(kind,controls);wrap.prepend(tools);catalog.tableHeading(wrap);
 }
}
function copyText(doc,value){
 const plain=String(value);
 const fallback=()=>{
  const area=doc.createElement('textarea');area.value=plain;area.readOnly=true;
  area.style.cssText='position:fixed;left:-9999px;top:0;width:1px;height:1px;';
  doc.body.append(area);area.focus();area.select();
  let ok=false;try{ok=!!doc.execCommand('copy');}finally{area.remove();}return ok;
 };
 if(root.navigator?.clipboard?.writeText)return root.navigator.clipboard.writeText(plain).then(()=>true,()=>fallback());
 return Promise.resolve(fallback());
}
/** PF11: read-only, lazy PDF resolver. Re-compilable exports reuse the v2
 * archive blob; pure-reading and historical exports keep the old PDF script.
 * A click opens a blank viewer synchronously to avoid popup blocking while
 * we decompress / hash-check, and the PDF is not expanded until requested.
 */
function pdfAssetStore(doc,host=root){
 const direct=doc.getElementById('hrs-pdf-originals');
 const source=doc.getElementById('report-source');
 const urls=new Map(),pending=new Map();let decoded=0,archive=null,legacy=null;
 const validName=name=>/^[a-f0-9]{16}\.pdf$/i.test(name);
 function safe64(text){
  if(typeof text!=='string'||text.length>16*1024*1024||text.length%4!==0||!/^[A-Za-z0-9+/]*={0,2}$/.test(text))throw Error('PDF Base64 不合法');
  const str=host.atob(text);return Uint8Array.from(str,c=>c.charCodeAt(0));
 }
 async function sha(bytes){
  if(!host.crypto?.subtle)throw Error('当前浏览器无法校验 PDF 附件');
  return [...new Uint8Array(await host.crypto.subtle.digest('SHA-256',bytes))].map(v=>v.toString(16).padStart(2,'0')).join('');
 }
 function pdfStructure(bytes){
  if(bytes.length<32||bytes.length>12*1024*1024)throw Error('PDF 附件大小不合法');
  const text=new TextDecoder();
  if(!text.decode(bytes.subarray(0,1024)).trimStart().startsWith('%PDF-')||!text.decode(bytes.subarray(-4096)).includes('%%EOF'))throw Error('PDF 附件不完整');
 }
 function readMeta(name){
  if(!validName(name))throw Error('PDF 路径不合法');
  // Reject duplicate legacy entries even when an archive exists; PF10 reading
  // output uses this script, while new recompilable output has no direct copy.
  if(direct){
   if(!legacy){legacy=JSON.parse(direct.textContent);if(!legacy||typeof legacy!=='object'||Array.isArray(legacy)||Object.keys(legacy).length>100)throw Error('PDF 清单无效');}
   const record=legacy[name];
   if(!record||!Number.isInteger(record.bytes)||record.bytes<32||record.bytes>12*1024*1024||!/^[a-f0-9]{64}$/.test(record.sha256)||typeof record.base64!=='string')throw Error('PDF 清单中的附件无效');
   return {length:record.bytes,hash:record.sha256,encoded:record.base64,codec:null};
  }
  if(!source)throw Error('当前 HTML 没有携带 PDF 原件');
  if(!archive){archive=JSON.parse(source.textContent);if(archive?.format!=='html-report-studio-v2'||archive?.profile?.sourceMode!=='recompilable')throw Error('不是可回编 PDF 资源索引');}
  const items=archive.assetIndex,blobs=archive.blobs;
  if(!items||typeof items!=='object'||!blobs||typeof blobs!=='object'||Array.isArray(items)||Array.isArray(blobs)||Object.keys(items).length>2000||Object.keys(blobs).length>2000)throw Error('资源归档索引无效');
  const item=items['assets/'+name],id=item?.blobId;
  if(!/^sha256:[a-f0-9]{64}$/.test(id||''))throw Error('PDF 原件索引不存在或哈希无效');
  const blob=blobs[id];
  if(!blob||blob.mime!=='application/pdf'||!Number.isSafeInteger(blob.bytes)||blob.bytes<32||blob.bytes>12*1024*1024||blob.domRef!==undefined||typeof blob.base64!=='string'||(blob.codec!==undefined&&blob.codec!=='deflate'))throw Error('归档 PDF 类型或长度无效');
  return {length:blob.bytes,hash:id.slice(7),encoded:blob.base64,codec:blob.codec||null};
 }
 async function inflate(input,length){
  if(typeof host.DecompressionStream!=='function')throw Error('浏览器不支持离线 Deflate 解压，请使用最新版 Edge');
  const reader=new Blob([input]).stream().pipeThrough(new host.DecompressionStream('deflate')).getReader();
  let size=0;const chunks=[];
  try{
   for(;;){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;
    if(size>length||size>12*1024*1024)throw Error('PDF 解压超过大小限制');chunks.push(value);}
  }catch(e){try{await reader.cancel();}catch{}throw Error('PDF 无损解压失败：'+e.message);}
  const bytes=new Uint8Array(size);let pos=0;for(const v of chunks){bytes.set(v,pos);pos+=v.byteLength;}return bytes;
 }
 async function get(name){
  if(urls.has(name))return urls.get(name);
  if(pending.has(name))return pending.get(name);
  const task=(async()=>{
   const item=readMeta(name),packed=safe64(item.encoded);
   const bytes=item.codec==='deflate'?await inflate(packed,item.length):packed;
   if(bytes.length!==item.length)throw Error('PDF 原件长度校验失败');
   pdfStructure(bytes);
   if(await sha(bytes)!==item.hash)throw Error('PDF 原件 SHA-256 校验失败');
   if(decoded+bytes.byteLength>30*1024*1024)throw Error('PDF 原件总量超限');
   decoded+=bytes.byteLength;
   const uri=host.URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));urls.set(name,uri);
   return uri;
  })();pending.set(name,task);
  try{return await task;}finally{pending.delete(name);}
 }
 function revoke(){for(const uri of urls.values())host.URL.revokeObjectURL(uri);urls.clear();}
 return {get,revoke,readMeta};
}
function installPDFOriginals(doc,article){
 const links=[...article.querySelectorAll('a[data-figure-source="pdf"]')];
 const pictures=[...article.querySelectorAll('img[data-pdf-asset]')];
 if(!links.length&&!pictures.length)return;
 const store=pdfAssetStore(doc);
 const open=async(name,event)=>{
  if(event){event.preventDefault();event.stopPropagation();}
  // Browser popup policies require the new tab to be allocated synchronously.
  let viewer=root.open('about:blank','_blank');
  if(viewer){try{viewer.opener=null;viewer.document.title='PDF 原件校验中…';}catch{}}
  try{const pdf=await store.get(name);
   if(viewer&&!viewer.closed)viewer.location.replace(pdf);
   else root.open(pdf,'_blank','noopener,noreferrer');
  }catch(error){
   if(viewer&&!viewer.closed){try{viewer.document.body.textContent='PDF 原件打开失败：'+error.message;}catch{viewer.close();}}
   for(const link of links)if(link.dataset.pdfAsset===name){link.title='PDF 原件不可用：'+error.message;link.classList.add('pdf-source-error');}
  }
 };
 for(const link of links){
  const name=link.dataset.pdfAsset;
  try{store.readMeta(name);}catch(e){link.title='PDF 原件不可用：'+e.message;link.classList.add('pdf-source-error');continue;}
  link.href='#';link.setAttribute('role','button');link.title='点击校验并打开离线 PDF 原件';
  link.addEventListener('click',event=>open(name,event));
 }
 article.addEventListener('dblclick',event=>{const picture=event.target.closest('img[data-pdf-asset]');if(picture)open(picture.dataset.pdfAsset,event);});
 root.addEventListener('pagehide',store.revoke,{once:true});
}
function taskInteraction(article,profile){
 const snapshot=article.dataset.hrsTaskSnapshot;
 for(const box of article.querySelectorAll('input[type="checkbox"]')){
  const key=box.dataset.hrsTaskKey;
  const interactive=profile==='free'&&box.classList.contains('hrs-task-checkbox')&&/^[a-f0-9]{64}$/.test(snapshot||'')&&/^\d+$/.test(key||'');
  box.disabled=!interactive;if(!interactive)continue;
  const storageKey='hrs-task-v2:'+(root.location?.pathname||'')+':'+snapshot+':'+key;
  try{const checked=root.localStorage.getItem(storageKey);if(checked==='0'||checked==='1')box.checked=checked==='1';}catch{/* Local reading state is optional. */}
  box.addEventListener('change',()=>{try{root.localStorage.setItem(storageKey,box.checked?'1':'0');}catch{/* Do not block reading without storage. */}});
 }
}
function mount(doc=root.document){
 if(!doc)return null;
 const article=doc.querySelector('[data-hrs-reader-root]');
 if(!article||article.dataset.hrsReaderReady==='1')return null;
 article.dataset.hrsReaderReady='1';
 for(const anchor of article.querySelectorAll('a[href]')){
  if(/^https?:\/\//i.test(anchor.getAttribute('href'))){anchor.target='_blank';anchor.rel='noopener noreferrer';}
 }
 installPDFOriginals(doc,article);
 const originalDocs=!!article.closest('.docs-shell');
 let profile='engineering',show=article.dataset.hrsShowObjectNumbers!=='0',showEquations=article.dataset.hrsShowEquationNumbers==='1';
 if(!originalDocs){
  const declared=doc.documentElement.dataset.hrsRenderProfile;
  profile=declared==='engineering'?'engineering':declared==='free'?'free':null;
  const archiveNode=doc.getElementById('report-source');
  if(archiveNode){try{const saved=JSON.parse(archiveNode.textContent);profile=profile||(saved.renderProfile==='engineering'?'engineering':'free');show=saved.renderOptions?.show_object_numbers!==false;showEquations=saved.renderOptions?.show_equation_numbers===true;}catch{/* Archive validity belongs to the existing inert reader. */}}
  profile=profile||'engineering';
  doc.body.dataset.renderProfile=profile;article.dataset.hrsRenderProfile=profile;
  installTableCards(doc,article);catalog.applyDisplay(article,profile==='engineering'||show,showEquations);catalog.tableChrome(article,profile);
  taskInteraction(article,profile);
 }
 const shell=article.closest('.docs-shell');
 let sidebar,nav,layout;
 if(originalDocs){
  sidebar=shell.querySelector('.docs-nav');nav=sidebar;
 }else{
  layout=docElement(doc,'div','hrs-reader-layout');
  sidebar=docElement(doc,'aside','hrs-reader-sidebar');sidebar.setAttribute('aria-label','报告导航');
  const heading=docElement(doc,'div','hrs-reader-brand');heading.textContent=profile==='free'?'笔记阅读':'报告阅读';sidebar.append(heading);
  const desc=docElement(doc,'p','hrs-reader-subtitle');desc.textContent=(profile==='free'?'自由笔记':'工程报告')+' · 离线 HTML';sidebar.append(desc);
  const links=docElement(doc,'nav','hrs-reader-links');links.setAttribute('aria-label','章节目录');sidebar.append(links);
  nav=links;
  const parent=article.parentNode;parent.insertBefore(layout,article);layout.append(sidebar,article);
  doc.body.classList.add('hrs-reader-mode');article.classList.add('hrs-reader-main');
 }
 const tools=docElement(doc,'div','hrs-reader-tools');
 const search=docElement(doc,'input','hrs-reader-search');search.type='search';search.placeholder='查找目录或正文';
 search.setAttribute('aria-label','在报告目录和正文中查找文字');search.maxLength=120;
 const searchSteps=docElement(doc,'span','hrs-reader-search-steps');searchSteps.hidden=true;
 const prevMatch=makeButton(doc,'↑','hrs-reader-search-step','上一处正文匹配（Shift+Enter）');
 prevMatch.setAttribute('aria-label','上一处正文匹配');prevMatch.dataset.searchStep='prev';
 const nextMatch=makeButton(doc,'↓','hrs-reader-search-step','下一处正文匹配（Enter）');
 nextMatch.setAttribute('aria-label','下一处正文匹配');nextMatch.dataset.searchStep='next';
 searchSteps.append(prevMatch,nextMatch);
 const result=docElement(doc,'span','hrs-reader-result');result.setAttribute('role','status');result.setAttribute('aria-live','polite');
 const back=makeButton(doc,'↑ 返回顶部','hrs-reader-top','返回报告顶部');
 tools.append(search,searchSteps,result,back);
 if(!originalDocs&&article.querySelector('.hrs-block-times')){
  const label=docElement(doc,'label','hrs-reader-time-toggle'),toggle=doc.createElement('input');toggle.type='checkbox';toggle.checked=article.dataset.hrsShowTimestamps!=='0';
  toggle.addEventListener('change',()=>{article.dataset.hrsShowTimestamps=toggle.checked?'1':'0';});label.append(toggle,' 显示时间');back.before(label);
 }
 if(!originalDocs)installThemePicker(doc,article,tools);
 if(originalDocs){const actions=sidebar.querySelector('.docs-actions');if(actions)actions.after(tools);else sidebar.prepend(tools);}
 else sidebar.insertBefore(tools,nav);
 const outline=headingOutline(article),seen=new Set();
 const ensureId=(element,proposed)=>{
  let id=proposed||'hrs-anchor';let n=1;
  while(seen.has(id)||(doc.getElementById(id)&&doc.getElementById(id)!==element))id=proposed+'-'+(++n);
  element.id=id;seen.add(id);return id;
 };
 const nodes=[],headingItems=[],headingById=new Map(),headingLinkSet=new Set(),collapsedHeadings=new Set();
 const singleTitle=!originalDocs&&outline.length>1&&outline[0].level===1&&outline.filter(h=>h.level===1).length===1;
 const treeStack=[];
 for(let idx=0;idx<outline.length;idx++){
  const entry=outline[idx];
  entry.id=ensureId(entry.node,entry.id);
  if(originalDocs&&entry.level===1)continue;
  if(originalDocs){
   const old=sidebar.querySelector('a[href="#'+entry.id+'"]');if(old){nodes.push(old);continue;}
  }
  const link=docElement(doc,'a',`hrs-reader-nav-link hrs-reader-level-${entry.level}`);link.href='#'+entry.id;
  link.textContent=entry.title;link.title=entry.title;nav.append(link);nodes.push(link);
  if(!originalDocs){
   let parent=null;
   if(!(singleTitle&&idx===0)){
    while(treeStack.length&&treeStack[treeStack.length-1].entry.level>=entry.level)treeStack.pop();
    parent=treeStack.length?treeStack[treeStack.length-1]:null;
   }
   const item={entry,link,parent,children:[],toggle:null,allowed:true,ancestorCollapsed:false};
   if(parent)parent.children.push(item);
   if(!(singleTitle&&idx===0))treeStack.push(item);
   headingItems.push(item);headingById.set(entry.id,item);headingLinkSet.add(link);
  }
 }
 let outlineHead=null,outlineAllBtn=null;
 if(!originalDocs)nav.hidden=!headingItems.length;
 if(!originalDocs&&headingItems.length){
  if(headingItems.some(item=>item.children.length))nav.classList.add('hrs-reader-has-tree');
  outlineHead=docElement(doc,'div','hrs-reader-outline-head');
  const title=docElement(doc,'span');title.textContent='章节目录';
  outlineAllBtn=makeButton(doc,'全部收起','hrs-reader-outline-all','收起或展开全部子章节');
  outlineAllBtn.setAttribute('aria-pressed','false');
  outlineHead.append(title,outlineAllBtn);sidebar.insertBefore(outlineHead,nav);
  for(const item of headingItems){
   if(!item.children.length)continue;
   const toggle=makeButton(doc,'▾','hrs-reader-outline-toggle','收起或展开子章节');
   toggle.setAttribute('aria-expanded','true');
   toggle.setAttribute('aria-label','收起或展开子章节：'+item.entry.title);
   nav.insertBefore(toggle,item.link);item.toggle=toggle;
   toggle.addEventListener('click',()=>{
    if(collapsedHeadings.has(item.entry.id))collapsedHeadings.delete(item.entry.id);
    else collapsedHeadings.add(item.entry.id);
    syncOutline(search.value.trim().toLocaleLowerCase());
    if(rawTargetId)updateActive(rawTargetId);
   });
  }
 }
 let objectNav=null;
 if(!originalDocs){
  const objects=objectOutline(article);
  if(objects.length){
   const section=docElement(doc,'section','hrs-reader-object-section');
   section.setAttribute('aria-label','图表与公式导航');sidebar.append(section);
   const group=docElement(doc,'div','hrs-reader-group-title');group.textContent='图表与公式导航';section.append(group);
   // Small, neutral segmented switch matching the existing light sidebar.
   const tabs=docElement(doc,'div','hrs-reader-object-tabs');
   tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','图表与公式的排列方式');section.append(tabs);
   const orderBtn=makeButton(doc,'按正文顺序','hrs-reader-object-tab');
   const typeBtn=makeButton(doc,'按类型分类','hrs-reader-object-tab');
   const panels=[docElement(doc,'div','hrs-reader-object-panel hrs-reader-object-order'),
                 docElement(doc,'div','hrs-reader-object-panel hrs-reader-object-types')];
   const names=['order','type'];
   for(let i=0;i<2;i++){
    const button=[orderBtn,typeBtn][i];button.setAttribute('role','tab');
    button.id='hrs-reader-tab-'+names[i];button.setAttribute('aria-controls','hrs-reader-panel-'+names[i]);
    panels[i].id='hrs-reader-panel-'+names[i];panels[i].setAttribute('role','tabpanel');
    panels[i].setAttribute('aria-labelledby',button.id);
    tabs.append(button);section.append(panels[i]);
   }
   const typeGroups={};
   for(const [type,title] of [['figure','图'],['table','表'],['equation','公式']]){
    const detail=docElement(doc,'details','hrs-reader-type-group');detail.dataset.readerType=type;detail.open=true;
    const summary=docElement(doc,'summary','hrs-reader-type-summary');
    const count=objects.filter(item=>item.type===type).length;
    summary.textContent=title+'（'+count+'）';detail.append(summary);
    const entries=docElement(doc,'div','hrs-reader-type-entries');detail.append(entries);
    panels[1].append(detail);typeGroups[type]={detail,entries};
   }
   objects.forEach((item,index)=>{
    const id=ensureId(item.element,item.id||'hrs-object-'+(index+1));item.id=id;
    for(const [place,parent] of [['order',panels[0]],['type',typeGroups[item.type].entries]]){
     const link=docElement(doc,'a','hrs-reader-nav-link hrs-reader-object hrs-reader-object-'+item.type);
     link.href='#'+id;link.textContent=item.title;link.title=item.title;
     link.dataset.readerType=item.type;link.dataset.readerMode=place;parent.append(link);
    }
   });
   let active='order';
   const switchMode=(mode,focus=false)=>{
    active=mode;
    for(let i=0;i<2;i++){
     const on=names[i]===mode,button=[orderBtn,typeBtn][i];
     button.setAttribute('aria-selected',String(on));button.tabIndex=on?0:-1;
     panels[i].hidden=!on;
     if(on&&focus)button.focus();
    }
    if(objectNav?.refreshSearch)objectNav.refreshSearch();
   };
   orderBtn.addEventListener('click',()=>switchMode('order'));
   typeBtn.addEventListener('click',()=>switchMode('type'));
   tabs.addEventListener('keydown',event=>{
    if(event.defaultPrevented||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();
    const mode=event.key==='Home'?'order':event.key==='End'?'type':active==='order'?'type':'order';
    switchMode(mode,true);
   });
   objectNav={objects,section,tabs,panels,typeGroups,get mode(){return active;},switchMode,refreshSearch:null};
   switchMode('order');
  }
 }
 const navLinks=[...sidebar.querySelectorAll('a[href^="#"]')];
 const linksByHref=new Map();
 for(const link of navLinks){
  const href=link.getAttribute('href');
  let group=linksByHref.get(href);
  if(!group){group=[];linksByHref.set(href,group);}
  group.push(link);
 }
 // Explicit navigation wins over automatic tracking until a reading gesture.
 let clickedTarget=null,rawTargetId=null,hadSearchQuery=false,cachedAllowedOutline=null;
 let allowedObjects=objectNav?.objects||[];
 const objectIds=new Set(allowedObjects.map(item=>item.id));
 const allowedOutline=()=>{
  if(cachedAllowedOutline&&(!cachedAllowedOutline.length||(cachedAllowedOutline[0].node.isConnected&&cachedAllowedOutline[cachedAllowedOutline.length-1].node.isConnected)))return cachedAllowedOutline;
  cachedAllowedOutline=outline.filter(h=>h.node.isConnected&&h.id&&linksByHref.has('#'+h.id)&&(!notebook||notebook.allows(h.node,true)));
  return cachedAllowedOutline;
 };
 const findEnclosingHeading=node=>{
  const list=allowedOutline();
  if(!node||!list.length)return null;
  let lo=0,hi=list.length-1,hit=0;
  while(lo<=hi){
   const mid=(lo+hi)>>>1,heading=list[mid].node;
   if(heading===node||heading.contains(node)){hit=mid;break;}
   // Node.DOCUMENT_POSITION_FOLLOWING === 4: target node comes after heading.
   if(heading.compareDocumentPosition(node)&4){hit=mid;lo=mid+1;}
   else hi=mid-1;
  }
  return list[hit]||null;
 };
 // Each directory owns its highlight and scroll offset. A manual scroll remains
 // in place until its target changes, or the user explicitly restores the list.
 const trackLinks=()=>{
  let selected=null,links=[],highlighted=false;
  const reveal=()=>{
   const link=links.find(a=>!a.hidden&&!a.closest('[hidden]'));
   if(!link?.isConnected)return;
   // In narrow layouts the whole navigation is above the article. Leave
   // that container alone so two targets cannot fight over its scrollTop.
   const box=originalDocs?sidebar:link.closest('.hrs-reader-links,.hrs-reader-object-panel');
   if(!box||box.scrollHeight<=box.clientHeight+1||!box.clientHeight)return;
   const lr=link.getBoundingClientRect();
   if(!lr.height)return;
   const sr=box.getBoundingClientRect();
   const pad=Math.max(0,Math.min(24,box.clientHeight*.12,(sr.height-lr.height)/2));
   if(lr.top<sr.top+pad)box.scrollTop+=lr.top-sr.top-pad;
   else if(lr.bottom>sr.bottom-pad)box.scrollTop+=Math.min(lr.bottom-sr.bottom+pad,lr.top-sr.top-pad);
  };
  const set=(id,highlight=true)=>{
   const changed=id!==selected;
   if(!changed&&highlighted===highlight)return;
   if(changed){
    for(const link of links)link.classList.remove('hrs-reader-active');
    selected=id;
    links=id?(linksByHref.get('#'+id)||[]):[];
   }
   highlighted=highlight;
   for(const link of links)link.classList.toggle('hrs-reader-active',highlight);
   if(changed&&id)reveal();
  };
  return {set,reveal};
 };
 const headings=trackLinks(),objects=trackLinks();
 const updateActive=id=>{
  rawTargetId=id||null;
  let item=headingById.get(id);
  while(item?.ancestorCollapsed&&item.parent)item=item.parent;
  headings.set(item?.entry.id||rawTargetId);
 };
 const lastAbove=(items,guide,nodeOf)=>{
  let lo=0,hi=items.length;
  while(lo<hi){
   const mid=(lo+hi)>>>1;
   if(nodeOf(items[mid]).getBoundingClientRect().top<=guide)lo=mid+1;
   else hi=mid;
  }
  return lo-1;
 };
 const syncReadingPosition=()=>{
  const guide=root.innerHeight*.15;
  if(!clickedTarget){
   const list=allowedOutline();
   updateActive(list[Math.max(0,lastAbove(list,guide,h=>h.node))]?.id);
  }
  if(!objectNav||(clickedTarget&&objectIds.has(clickedTarget)))return;
  // A fast jump may skip every object. Track the adjacent entry even in a
  // text-only viewport, but reserve the highlight for an object on screen.
  const at=lastAbove(allowedObjects,guide,item=>item.element);
  const previous=allowedObjects[at],next=allowedObjects[at+1];
  const bottom=previous?.element.getBoundingClientRect().bottom??0;
  const upcoming=bottom<guide&&next&&next.element.getBoundingClientRect().top<root.innerHeight;
  const nearest=upcoming?next:previous||next;
  objects.set(nearest?.id||null,!!upcoming||bottom>0);
 };
 let scrollQueued=false;
 const queueReadingSync=()=>{
  if(scrollQueued)return;
  scrollQueued=true;
  const run=()=>{scrollQueued=false;syncReadingPosition();};
  if(root.requestAnimationFrame)root.requestAnimationFrame(run);else run();
 };
 const releaseClickedTarget=event=>{
  if(!clickedTarget)return;
  if(event?.target&&sidebar.contains(event.target))return; // scrolling the nav is not reading the article
  clickedTarget=null;
  queueReadingSync();
 };
 sidebar.addEventListener('click',event=>{
  const link=event.target.closest('a[href^="#"]');
  if(!link||!sidebar.contains(link))return;
  const id=link.getAttribute('href').slice(1);
  const target=doc.getElementById(id);if(!target)return;
  clickedTarget=id;
  if(objectIds.has(id)){
   objects.set(id);
   updateActive(findEnclosingHeading(target)?.id);
  }else updateActive(id);
 });
 // Only physical user input cancels an explicit navigation. Programmatic smooth
 // scroll, hash updates and IO callbacks do NOT. This works without scrollend
 // support and avoids a brittle 300/800ms selection timeout.
 doc.addEventListener('wheel',releaseClickedTarget,{passive:true,capture:true});
 doc.addEventListener('touchmove',releaseClickedTarget,{passive:true,capture:true});
 doc.addEventListener('pointerdown',event=>{
  if(event.isPrimary&&event.pointerType==='mouse')releaseClickedTarget(event);
 },{passive:true,capture:true});
 doc.addEventListener('keydown',event=>{
  const intent=root.ReportNavigationKeys.navigationIntent(event);
  if(!intent||event.defaultPrevented||!overlay.hidden)return;
  // After a link click Chrome can still scroll the sidebar even with focus on body.
  if(intent==='start'||intent==='end'){
   event.preventDefault();
   clickedTarget=null;
   root.scrollTo({top:intent==='start'?0:doc.documentElement.scrollHeight,behavior:'instant'});
   queueReadingSync();
  }else releaseClickedTarget(event);
 },{capture:true});
 back.addEventListener('click',()=>{clickedTarget=null;root.scrollTo({top:0,behavior:'smooth'});});
 let priorTypeOpen=null,notebook=null,bodyMatches=[],bodyTruncated=false,bodyIndex=-1,lastNavHits=0;
 const syncOutline=(query,hits=null)=>{
  cachedAllowedOutline=null;
  if(!headingItems.length)return;
  let hasHeadings=false;
  for(const item of headingItems){
   item.allowed=!notebook||notebook.allows(item.entry.node,true);
   if(item.allowed)hasHeadings=true;
   item.ancestorCollapsed=!query&&!!item.parent&&(item.parent.ancestorCollapsed||collapsedHeadings.has(item.parent.entry.id));
   const textHit=!query||item.link.textContent.toLocaleLowerCase().includes(query);
   const show=item.allowed&&!item.ancestorCollapsed&&textHit;
   item.link.hidden=!show;
   if(show&&query&&hits)hits.add(item.link.getAttribute('href'));
  }
  nav.hidden=!hasHeadings;
  if(outlineHead)outlineHead.hidden=!hasHeadings;
  const activeParents=[];
  for(const item of headingItems){
   if(!item.toggle)continue;
   const hasAllowedChild=item.children.some(child=>child.allowed);
   const open=!collapsedHeadings.has(item.entry.id);
   item.toggle.hidden=!!query||item.link.hidden||!hasAllowedChild;
   item.toggle.setAttribute('aria-expanded',String(open));
   item.toggle.textContent=open?'▾':'▸';
   if(item.allowed&&hasAllowedChild)activeParents.push(item);
  }
  if(outlineAllBtn){
   outlineAllBtn.hidden=!!query||!activeParents.length;
   const allCollapsed=activeParents.length>0&&activeParents.every(item=>collapsedHeadings.has(item.entry.id));
   outlineAllBtn.textContent=allCollapsed?'全部展开':'全部收起';
   outlineAllBtn.setAttribute('aria-pressed',String(allCollapsed));
  }
 };
 if(outlineAllBtn){
  outlineAllBtn.addEventListener('click',()=>{
   const activeParents=headingItems.filter(item=>item.toggle&&item.allowed&&item.children.some(child=>child.allowed));
   if(!activeParents.length)return;
   const allCollapsed=activeParents.every(item=>collapsedHeadings.has(item.entry.id));
   for(const item of activeParents){if(allCollapsed)collapsedHeadings.delete(item.entry.id);else collapsedHeadings.add(item.entry.id);}
   syncOutline(search.value.trim().toLocaleLowerCase());
   if(rawTargetId)updateActive(rawTargetId);
  });
 }
 const expandAncestors=id=>{
  let item=headingById.get(id),changed=false;
  while(item?.parent){
   item=item.parent;
   if(collapsedHeadings.delete(item.entry.id))changed=true;
  }
  if(changed)syncOutline(search.value.trim().toLocaleLowerCase());
 };
 if(headingById.size){
  const revealHash=hash=>{if(!hash)return;let id;try{id=decodeURIComponent(hash.replace(/^#/,''));}catch{return;}expandAncestors(id);};
  article.addEventListener('click',event=>{const link=event.target.closest?.('a[href^="#"]');if(link)revealHash(link.getAttribute('href'));});
  root.addEventListener('hashchange',()=>revealHash(root.location.hash));
 }
 const clearBodyHighlights=()=>{
  if(root.CSS?.highlights){root.CSS.highlights.delete('hrs-reader-search-all');root.CSS.highlights.delete('hrs-reader-search-current');}
 };
 const paintBodyHighlights=()=>{
  clearBodyHighlights();
  const HighlightCtor=root.Highlight;
  if(typeof HighlightCtor!=='function'||!root.CSS?.highlights||!bodyMatches.length)return;
  const all=new HighlightCtor();
  for(const match of bodyMatches)if(match.range.startContainer.isConnected)all.add(match.range);
  if(all.size)root.CSS.highlights.set('hrs-reader-search-all',all);
  const currentRange=bodyMatches[bodyIndex]?.range;
  if(currentRange?.startContainer.isConnected){
   const cur=new HighlightCtor(currentRange);cur.priority=1;
   root.CSS.highlights.set('hrs-reader-search-current',cur);
  }
 };
 const updateSearchStatus=query=>{
  if(!query){searchSteps.hidden=true;result.textContent='';return;}
  searchSteps.hidden=false;prevMatch.disabled=nextMatch.disabled=!bodyMatches.length;
  const total=bodyMatches.length+(bodyTruncated?'+':'');
  const navPart=lastNavHits?' · 导航 '+lastNavHits:'';
  if(bodyMatches.length){
   result.textContent=(bodyIndex>=0?'正文 '+(bodyIndex+1)+' / '+total:'正文 '+total+' 处')+navPart;
  }else if(lastNavHits){
   result.textContent='导航 '+lastNavHits+' · 正文 0';
  }else{
   result.textContent='未找到匹配';
  }
 };
 const refreshNavFilter=lowerQuery=>{
  const active=objectNav?.mode||'order';
  const hits=new Set();
  syncOutline(lowerQuery,hits);
  for(const link of navLinks){
   if(headingLinkSet.has(link))continue;
   const target=doc.getElementById(link.getAttribute('href').slice(1));
   const show=(!notebook||notebook.allows(target,link.className.includes('hrs-reader-level-')))&&(!lowerQuery||link.textContent.toLocaleLowerCase().includes(lowerQuery));
   link.hidden=!show;
   if(show&&lowerQuery&&(!link.dataset.readerMode||link.dataset.readerMode===active))hits.add(link.getAttribute('href'));
  }
  if(objectNav){
   if(lowerQuery&&priorTypeOpen===null)priorTypeOpen=Object.fromEntries(Object.entries(objectNav.typeGroups).map(([name,group])=>[name,group.detail.open]));
   for(const [type,group] of Object.entries(objectNav.typeGroups)){
    const any=[...group.entries.querySelectorAll('a')].some(link=>!link.hidden);
    group.detail.hidden=!any;
    if(lowerQuery&&any)group.detail.open=true;
    if(!lowerQuery&&priorTypeOpen!==null)group.detail.open=priorTypeOpen[type];
   }
   if(!lowerQuery)priorTypeOpen=null;
  }
  lastNavHits=hits.size;
  return hits.size;
 };
 const refreshBodyMatches=query=>{
  bodyIndex=-1;
  if(!query){bodyMatches=[];bodyTruncated=false;clearBodyHighlights();return;}
  const found=findBodyMatches(doc,article,query);
  bodyMatches=found.matches;bodyTruncated=found.truncated;
  paintBodyHighlights();
 };
 const refreshSearch=()=>{
  const query=search.value.trim();
  const clearing=hadSearchQuery&&!query;
  hadSearchQuery=!!query;
  refreshNavFilter(query.toLocaleLowerCase());
  refreshBodyMatches(query);
  updateSearchStatus(query);
  if(clearing){
   const reveal=()=>{
    // The native search control may finish moving the caret after input.
    if(search.value.trim())return;
    if(rawTargetId)updateActive(rawTargetId);
    else syncReadingPosition();
    headings.reveal();objects.reveal();
   };
   if(root.requestAnimationFrame)root.requestAnimationFrame(reveal);
   else reveal();
  }
 };
 const stepBody=delta=>{
  const query=search.value.trim();if(!query)return;
  if(!bodyMatches.length||!bodyMatches[Math.max(0,bodyIndex)]?.range.startContainer.isConnected)refreshBodyMatches(query);
  if(!bodyMatches.length){updateSearchStatus(query);return;}
  bodyIndex=bodyIndex<0?(delta<0?bodyMatches.length-1:0):(bodyIndex+delta+bodyMatches.length)%bodyMatches.length;
  const range=bodyMatches[bodyIndex].range;
  const host=range.startContainer.nodeType===1?range.startContainer:range.startContainer.parentElement;
  for(let ancestor=host;ancestor&&article.contains(ancestor);ancestor=ancestor.parentElement)if(ancestor.tagName==='DETAILS')ancestor.open=true;
  if(typeof root.Highlight==='function'&&root.CSS?.highlights){
   paintBodyHighlights();
  }else{
   const selection=root.getSelection?.();
   if(selection){selection.removeAllRanges();selection.addRange(range);}
  }
  const heading=findEnclosingHeading(host);
  clickedTarget=heading?heading.id:null;
  if(heading)updateActive(heading.id);
  const rect=range.getBoundingClientRect?.();
  if(rect&&(rect.width||rect.height))root.scrollTo({top:Math.max(0,root.scrollY+rect.top-root.innerHeight/2+rect.height/2),behavior:'smooth'});
  else host?.scrollIntoView({block:'center',behavior:'smooth'});
  updateSearchStatus(query);
 };
 if(objectNav)objectNav.refreshSearch=()=>{
  const query=search.value.trim();
  refreshNavFilter(query.toLocaleLowerCase());updateSearchStatus(query);
  objects.reveal();
 };
 if(!originalDocs&&profile==='free'){
  notebook=notebookReader(doc,article,tools,outline,{show,showEquations,onChange:entries=>{
   clickedTarget=null;cachedAllowedOutline=null;
   const titles=new Map(outline.map(h=>[h.id,h.node.textContent.trim()]));
   if(objectNav){
    objectNav.objects=objectOutline(article,entries);
    for(const item of objectNav.objects)titles.set(item.id,item.title);
    allowedObjects=objectNav.objects.filter(item=>notebook?.allows(item.element)!==false);
    objectNav.section.hidden=!allowedObjects.length;
    for(const [type,group] of Object.entries(objectNav.typeGroups)){
     const count=objectNav.objects.filter(item=>item.type===type&&notebook?.allows(item.element)!==false).length;
     group.detail.querySelector('summary').textContent=({figure:'图',table:'表',equation:'公式'}[type])+'（'+count+'）';
    }
   }
   for(const link of navLinks){const title=titles.get(link.getAttribute('href').slice(1));if(title){link.textContent=title;link.title=title;}}
   refreshSearch();
   // A depth change can hide the active heading without moving the viewport.
   queueReadingSync();
  }});
  notebook?.apply();
 }else{
  syncOutline('');
 }
 search.addEventListener('input',refreshSearch);
 prevMatch.addEventListener('click',()=>stepBody(-1));
 nextMatch.addEventListener('click',()=>stepBody(1));
 search.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&search.value){event.preventDefault();search.value='';refreshSearch();return;}
  if(event.key!=='Enter')return;event.preventDefault();
  stepBody(event.shiftKey?-1:1);
 });
 installCodeCards(doc,article);
 installTableCards(doc,article);
 root.ReportReferencePreview?.attach(article);
 const overlay=docElement(doc,'div','hrs-reader-lightbox');overlay.hidden=true;
 overlay.setAttribute('role','dialog');overlay.setAttribute('aria-modal','true');overlay.setAttribute('aria-label','查看图片');
 const close=makeButton(doc,'×','hrs-reader-lightbox-close','关闭图片放大');
 close.setAttribute('aria-label','关闭图片放大');
 const light=docElement(doc,'img','hrs-reader-lightbox-image');light.alt='放大查看图片';
 const name=docElement(doc,'div','hrs-reader-lightbox-caption');name.hidden=true;
 overlay.append(close,light,name);doc.body.append(overlay);
 let previousFocus=null,zoomTimer=null;
 const hide=()=>{clearTimeout(zoomTimer);if(overlay.hidden)return;overlay.hidden=true;light.removeAttribute('src');previousFocus?.focus?.();};
 close.addEventListener('click',hide);
 overlay.addEventListener('click',event=>{if(event.target===overlay)hide();});
 doc.addEventListener('keydown',event=>{if(event.key==='Escape'&&!overlay.hidden){event.preventDefault();hide();}});
 article.addEventListener('click',async event=>{
  const action=event.target.closest('[data-table-copy],[data-table-toggle],[data-table-fold]');
  if(action&&article.contains(action)){
   event.preventDefault();event.stopPropagation();
   const wrap=action.closest('.report-table-wrap'),table=wrap?.querySelector('table');if(!table)return;
   const source=wrap.querySelector('.hrs-table-source');
   if(action.dataset.tableFold){
    const pre=source?.querySelector('.hrs-table-source-pre');if(!pre)return;
    pre.hidden=!pre.hidden;action.textContent=pre.hidden?'展开源码':'折叠源码';
    action.setAttribute('aria-expanded',String(!pre.hidden));return;
   }
   if(action.dataset.tableToggle){
    if(!source)return;
    const showing=source.hidden;source.hidden=!showing;table.hidden=showing;
    action.textContent=showing?'查看表格':'查看 MD';action.setAttribute('aria-pressed',String(showing));
    const q=search.value.trim();if(q){refreshBodyMatches(q);updateSearchStatus(q);}
   }else{
    try{
     const ok=await copyText(doc,tableToTSV(table));action.textContent=ok?'已复制 TSV':'复制失败';
    }catch{action.textContent='复制失败';}
    root.setTimeout(()=>{if(action.isConnected)action.textContent='复制表格';},1300);
   }return;
  }
  const button=event.target.closest('.hrs-code-copy,.copy-snippet,.hrs-code-fold');
  if(button&&article.contains(button)){
   const panel=button.closest('.hrs-code-panel,.docs-code');if(!panel)return;
   const pre=panel.querySelector('pre');if(!pre)return;
   if(button.classList.contains('hrs-code-fold')){
    pre.hidden=!pre.hidden;
    const lines=(panel.querySelector('pre code')?.textContent||'').split('\n').length;
    button.textContent=pre.hidden?'展开 · '+lines+' 行':'折叠';
    button.setAttribute('aria-expanded',String(!pre.hidden));
    const q=search.value.trim();if(q){refreshBodyMatches(q);updateSearchStatus(q);}
    return;
   }
   try{
    const ok=await copyText(doc,panel.querySelector('pre code')?.textContent||'');
    button.textContent=ok?'已复制':'复制失败';
   }catch{button.textContent='复制失败';}
   root.setTimeout(()=>{button.textContent=button.classList.contains('copy-snippet')?'复制代码':'复制';},1300);
   return;
  }
  const image=event.target.closest('img');if(!image||!article.contains(image)||image.closest('a'))return;
  if(!image.getAttribute('src')||image.naturalWidth===0)return;
  clearTimeout(zoomTimer);if(event.detail>1)return;zoomTimer=root.setTimeout(()=>{
  previousFocus=doc.activeElement;light.src=image.src;light.alt=image.alt||'报告图片';
  name.textContent=image.alt||image.closest('figure')?.querySelector('figcaption')?.textContent||'图片预览';
  overlay.hidden=false;close.focus();
  },320);
 });
 for(const image of article.querySelectorAll('img')){
  if(!image.closest('a')){image.classList.add('hrs-reader-zoomable');image.setAttribute('tabindex','0');
   image.setAttribute('role','button');image.setAttribute('aria-label','放大图片：'+(image.alt||'图片'));
   image.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();image.click();}});}
 }
 if(outline.length||objectNav){
  // Layout changes (including images loading) and scroll use one frame budget.
  if('IntersectionObserver' in root){
   const observer=new root.IntersectionObserver(queueReadingSync);
   for(const item of outline)observer.observe(item.node);
   if(objectNav)for(const item of objectNav.objects)observer.observe(item.element);
  }
  root.addEventListener('scroll',queueReadingSync,{passive:true});
  queueReadingSync();
 }
 return {article,outline,navigation:navLinks.length,tools,lightbox:overlay,objectNav,version:VERSION};
}
function init(){return mount(root.document);}
const api={VERSION,headingOutline,objectOutline,pdfAssetStore,tableToTSV,installTableCards,taskInteraction,mount,init};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.HRSReportReader=api;
if(root.document){if(root.document.readyState==='loading')root.document.addEventListener('DOMContentLoaded',init,{once:true});else init();}
})(typeof window!=='undefined'?window:globalThis);
