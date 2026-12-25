/* Source search/replace and read-only rendered search over the same document. */
(function(root){
'use strict';
function occurrences(text,query,matchCase){
 if(!query)return [];
 const escaped=query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),pattern=new RegExp(escaped,matchCase?'gu':'giu'),found=[];
 for(const match of text.matchAll(pattern))found.push({start:match.index,end:match.index+match[0].length});
 return found;
}
function renderedMatches(article,query,matchCase){
 const groups=[],visibility=new WeakMap(),walker=document.createTreeWalker(article,NodeFilter.SHOW_ELEMENT|NodeFilter.SHOW_TEXT);
 let group=null,lineBreak=false,node;
 function searchable(element){
  if(visibility.has(element))return visibility.get(element);
  let okay=!element.closest('script,style,textarea,input,button,select,option,.hrs-table-source,.hrs-note-back,.hrs-block-times');
  if(element.closest('.hrs-table-tools')&&!element.closest('.hrs-table-kind,.hrs-table-heading-caption'))okay=false;
  if(okay)for(let e=element;e&&e!==article;e=e.parentElement){if(e.hidden||getComputedStyle(e).display==='none'){okay=false;break;}}
  visibility.set(element,okay);return okay;
 }
 while((node=walker.nextNode())){
  if(node.nodeType===Node.ELEMENT_NODE){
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
 const matches=[];
 for(const item of groups)for(const found of occurrences(item.text,query,matchCase)){
  const a=item.nodes.find(n=>n.start<=found.start&&found.start<n.end),b=item.nodes.find(n=>n.start<found.end&&found.end<=n.end);
  if(!a||!b)continue;
  const range=document.createRange();range.setStart(a.node,found.start-a.start);range.setEnd(b.node,found.end-b.start);matches.push({range});
 }
 return matches;
}
function revealSource(editor,match){
 const {foldedRanges,unfoldEffect}=root.SourceEditor.extensionAPI,view=editor.view,effects=[];
 foldedRanges(view.state).between(match.start,match.end,(from,to)=>{
  if(from<match.end&&to>match.start)effects.push(unfoldEffect.of({from,to}));
 });
 if(effects.length)view.dispatch({effects});
 editor.setSelectionRange(match.start,match.end);editor.highlightRange(match.start,match.end,{select:false});
}
function attach({panel,editor,preview,getSource,getView,prepare,getRange=()=>({start:0,end:getSource().length}),replace,historyEntry,undo,canReplace=()=>getView()!=='reading',revealSource:reveal=async()=>{},canOpen=()=>true,beforeOpen=()=>true,onError=()=>{}}){
 const query=panel.querySelector('#search-query'),scope=panel.querySelector('#search-scope'),count=panel.querySelector('#search-count');
 const matchCase=panel.querySelector('#search-case'),previous=panel.querySelector('#search-prev'),next=panel.querySelector('#search-next');
 const replacement=panel.querySelector('#replace-query'),replaceScope=panel.querySelector('#replace-scope'),one=panel.querySelector('#replace-current'),all=panel.querySelector('#replace-all'),replaceStatus=panel.querySelector('#replace-status');
 const toggle=panel.querySelector('#replace-toggle'),row=panel.querySelector('#replace-row'),undoButton=panel.querySelector('#replace-undo');
 let cached=null,painted=null,receipt=null;
 function expand(value){
  row.hidden=!value;toggle.setAttribute('aria-expanded',String(value));toggle.textContent=value?'替换 ▾':'替换 ▸';
 }
 toggle.onclick=()=>{expand(row.hidden);(row.hidden||replacement.disabled?query:replacement).focus();};
 function forgetReplacement(){receipt=null;undoButton.hidden=true;}
 function undoReplacement(){
  if(!receipt||receipt!==historyEntry()||!canReplace())return;
  forgetReplacement();undo();update();replaceStatus.textContent='已撤销本次替换';
 }
 undoButton.onclick=undoReplacement;
 replacement.addEventListener('input',()=>{forgetReplacement();replaceStatus.textContent='仅替换源码 · 可撤销';});
 let matches=[],index=-1,lastSide='source',sequence=0,hadTopic=false;
 const scroller=preview.closest('.page-scroll');
 function clearPaint(){
  painted=null;cached=null;
  if(root.CSS?.highlights){CSS.highlights.delete('hrs-search-all');CSS.highlights.delete('hrs-search-current');}
 }
 function paint(){
  if(panel.hidden||scope.value!=='preview'||typeof root.Highlight!=='function'||!root.CSS?.highlights)return;
  if(painted!==matches){
   const allHits=new Highlight();
   for(const m of matches)if(m.range?.startContainer.isConnected)allHits.add(m.range);
   if(allHits.size)CSS.highlights.set('hrs-search-all',allHits);
   else CSS.highlights.delete('hrs-search-all');
   painted=matches;
  }
  CSS.highlights.delete('hrs-search-current');
  const currentRange=matches[index]?.range;
  if(currentRange?.startContainer.isConnected){
   const current=new Highlight(currentRange);current.priority=1;
   CSS.highlights.set('hrs-search-current',current);
  }
 }
 function update(){
  if(panel.hidden)return;
  document.body.dataset.hrsSearchScope=scope.value;
  const hasTopic=!!getRange('topic');
  replaceScope.querySelector('option[value=topic]').disabled=!hasTopic;
  if(!hasTopic||!hadTopic)replaceScope.value=hasTopic?'topic':'all';
  hadTopic=hasTopic;
  panel.querySelector('.search-help').textContent=scope.value==='source'?(replaceScope.value==='topic'?'当前专题，含折叠源码':'全文查找，含折叠源码'):'按渲染正文全文查找，显示全部专题';
  const range=getRange(replaceScope.value);
  const source=getSource(),key=JSON.stringify([scope.value,query.value,matchCase.checked,range.start,range.end]);
  if(!cached||cached.source!==source||cached.key!==key){
   clearPaint();cached={source,key};
   matches=!query.value?[]:scope.value==='source'
    ?occurrences(source,query.value,matchCase.checked).filter(m=>m.start>=range.start&&m.end<=range.end)
    :renderedMatches(preview,query.value,matchCase.checked);
  }
  index=matches.length?Math.max(0,Math.min(index,matches.length-1)):-1;
  count.textContent=(index+1)+' / '+matches.length;previous.disabled=next.disabled=!matches.length;paint();
  const editable=scope.value==='source'&&canReplace();replacement.disabled=replaceScope.disabled=!editable;
  toggle.hidden=getView()==='reading';
  if(toggle.hidden)expand(false);
  if(receipt&&(!editable||historyEntry()!==receipt))forgetReplacement();
  one.disabled=all.disabled=!editable||!matches.length;
  replaceStatus.textContent=editable?'仅替换源码 · 可撤销':getView()==='reading'?'阅读视图只查找':'渲染查找不替换；请选择 Markdown 源码';
 }
 async function navigate(step=0,reset=false){
  const run=++sequence;if(!query.value){update();return;}
  try{
   await prepare(scope.value);if(run!==sequence||panel.hidden)return;
   update();if(!matches.length)return;
   index=reset?0:(index+step+matches.length)%matches.length;count.textContent=(index+1)+' / '+matches.length;
   const match=matches[index];
   if(scope.value==='source'){
    const snapshot=editor.view.state.doc;
    await reveal(match);
    if(run!==sequence||panel.hidden||editor.view.state.doc!==snapshot)return;
    revealSource(editor,match);
   }
   else{
    for(let ancestor=match.range.startContainer.parentElement;ancestor&&preview.contains(ancestor);ancestor=ancestor.parentElement)if(ancestor.tagName==='DETAILS')ancestor.open=true;
    const rect=match.range.getBoundingClientRect(),bounds=scroller.getBoundingClientRect();
    scroller.scrollTop+=rect.top-bounds.top-scroller.clientHeight/2+rect.height/2;
   }
   if(run!==sequence||panel.hidden)return;
   paint();query.focus({preventScroll:true});
  }catch(error){onError(error.message);}
 }
 function chooseSide(){return getView()==='reading'?'preview':getView()==='source'||editor.hasFocus()?'source':scroller.contains(document.activeElement)?'preview':lastSide;}
 function open({reuse=false,step=0,replace:focusReplace=false}={}){
  if(!canOpen()||!beforeOpen())return;
  if(panel.hidden){
   const side=chooseSide();if(scope.value!==side)index=-1;scope.value=side;
   if(!reuse){
    const selection=scope.value==='source'?getSource().slice(editor.selectionStart,editor.selectionEnd):
     (preview.contains(window.getSelection()?.anchorNode)?window.getSelection().toString():'');
    if(selection&&selection.length<=200&&!/[\r\n]/.test(selection))query.value=selection;
   }
   panel.hidden=false;document.body.dataset.hrsSearchOpen='1';if(!reuse)index=-1;
  }
  if(!reuse)expand(focusReplace&&getView()!=='reading');
  if(focusReplace&&getView()!=='reading')scope.value='source';
  update();query.focus({preventScroll:true});query.select();if(query.value)navigate(step).then(()=>{if(focusReplace&&!replacement.disabled)replacement.focus();});
  else if(focusReplace&&!replacement.disabled)replacement.focus();
 }
 function close(){
  sequence++;forgetReplacement();matches=[];panel.hidden=true;hadTopic=false;delete document.body.dataset.hrsSearchOpen;delete document.body.dataset.hrsSearchScope;clearPaint();editor.clearHighlight();
  if(scope.value==='source')editor.focus();else scroller.focus({preventScroll:true});
 }
 query.addEventListener('input',()=>{index=-1;update();navigate(0,true);});
 query.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.isComposing){event.preventDefault();navigate(event.shiftKey?-1:1);}});
 scope.addEventListener('change',()=>{index=-1;update();navigate(0,true);});
 matchCase.addEventListener('change',()=>{index=-1;update();navigate(0,true);});
 async function apply(allMatches){
  if(scope.value!=='source'||!canReplace()||!replace)return;
  const source=getSource();update();const selected=allMatches?matches.slice():matches[index]?[matches[index]]:[];
  if(!selected.length)return;
  const start=selected[0].start;
  try{
   const run=++sequence,entry=await replace({source,matches:selected,text:replacement.value,all:allMatches,range:getRange(replaceScope.value),scope:replaceScope.value});
   if(panel.hidden||run!==sequence)return;
   if(!entry||entry!==historyEntry()){update();return;}
   update();index=matches.findIndex(m=>m.start>=start+replacement.value.length);if(index<0&&matches.length)index=0;
   receipt=entry;undoButton.hidden=false;
   count.textContent=(index+1)+' / '+matches.length;replaceStatus.textContent='已替换 '+selected.length+' 处 · Ctrl+Z 撤销';
   (allMatches?undoButton:replacement).focus({preventScroll:true});
  }catch(error){onError(error.message);}
 }
 one.onclick=()=>apply(false);all.onclick=()=>apply(true);
 replacement.addEventListener('keydown',event=>{
  if(event.isComposing)return;
  if(event.key==='Enter'){event.preventDefault();apply(false);}
  else if(receipt&&event.key.toLowerCase()==='z'&&(event.ctrlKey||event.metaKey)&&!event.shiftKey&&!event.altKey){
   event.preventDefault();undoReplacement();
  }
 });
 replaceScope.onchange=()=>{index=-1;update();navigate(0,true);};
 previous.onclick=()=>navigate(-1);next.onclick=()=>navigate(1);panel.querySelector('#search-close').onclick=close;
 document.addEventListener('pointerdown',event=>{if(editor.view.dom.contains(event.target))lastSide='source';else if(preview.contains(event.target))lastSide='preview';},true);
 document.addEventListener('keydown',event=>{
  if(event.isComposing||!canOpen())return;
  if((event.ctrlKey||event.metaKey)&&!event.altKey&&event.key.toLowerCase()==='f'){event.preventDefault();event.stopPropagation();open();}
  else if((event.ctrlKey||event.metaKey)&&!event.altKey&&event.key.toLowerCase()==='h'){event.preventDefault();event.stopPropagation();open({replace:true});}
  else if(event.key==='F3'){event.preventDefault();event.stopPropagation();if(panel.hidden)open({reuse:true,step:event.shiftKey?-1:1});else navigate(event.shiftKey?-1:1);}
  else if(event.key==='Escape'&&!panel.hidden){event.preventDefault();event.stopPropagation();close();}
 },true);
 return {open,close,refresh(){if(scope.value==='preview')clearPaint();update();},invalidate:clearPaint};
}
root.ReportDocumentSearch={attach};
})(window);
