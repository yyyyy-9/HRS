/* Offline MathJax TeX validation, inline math masking, bounded LRU SVG cache, and formula modal bridge. */
(function(root){
'use strict';

const MATH_CACHE_LIMIT=4096,MATH_CACHE_BYTES=8*1024*1024,MATH_SLICE_MS=12;
const mathDefinitions=/\\(?:[egx]?def|let|futurelet|(?:re)?newcommand|providecommand|(?:re)?newenvironment|DeclareMathOperator)\b/;

function checkTeX(tex){
 if(/\\(?:href|url|require|includegraphics|htmlClass|htmlId|htmlStyle|htmlData|html)\b/i.test(tex))
  throw Error('出于离线安全要求，公式不能使用外部链接或 HTML 扩展命令');
}

function makeMathElement(item){
 const span=document.createElement('span');span.className='markdown-math '+(item.display?'math-display':'math-inline');
 span.dataset.tex=item.tex;span.dataset.mathId=item.id;span.dataset.display=item.display?'1':'0';span.dataset.raw=item.raw;
 span.setAttribute('contenteditable','false');span.title='双击修改公式';span.textContent=item.tex;
 return span;
}

function replaceMathMarkers(container,records){
 const walker=document.createTreeWalker(container,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
 for(const textNode of nodes){
  let s=textNode.nodeValue;const hits=records.filter(r=>s.includes(r.id));
  if(!hits.length)continue;
  const fragment=document.createDocumentFragment();
  while(s){
   let best=null,pos=Infinity;
   for(const r of hits){const x=s.indexOf(r.id);if(x>=0&&x<pos){pos=x;best=r;}}
   if(!best){fragment.appendChild(document.createTextNode(s));break;}
   if(pos)fragment.appendChild(document.createTextNode(s.slice(0,pos)));
   fragment.appendChild(makeMathElement(best));s=s.slice(pos+best.id.length);
  }
  textNode.replaceWith(fragment);
 }
}

function create(ctx){
 const {state,editor,escapeHTML,freshID}=ctx;
 const mathCache=new Map();
 let mathCacheGeneration=0,mathCacheBytes=0,mathWorkingSet=new Set(),mathQueue=Promise.resolve();
 const renderYields=[],renderChannel=typeof MessageChannel==='function'?new MessageChannel():null;
 if(renderChannel)renderChannel.port1.onmessage=()=>renderYields.shift()?.();

 function yieldRenderTask(){
  if(typeof globalThis.scheduler?.yield==='function')return globalThis.scheduler.yield();
  return new Promise(resolve=>{if(renderChannel){renderYields.push(resolve);renderChannel.port2.postMessage(0);}else setTimeout(resolve,0);});
 }

 function clearCache(){
  mathCacheGeneration++;mathCache.clear();mathCacheBytes=0;mathWorkingSet.clear();
 }

 function trimMathCache(){
  if(mathCache.size<=MATH_CACHE_LIMIT&&mathCacheBytes<=MATH_CACHE_BYTES)return;
  for(const unusedOnly of [true,false])for(const [key,entry] of mathCache){
   if(mathCache.size<=MATH_CACHE_LIMIT&&mathCacheBytes<=MATH_CACHE_BYTES)return;
   if(unusedOnly&&mathWorkingSet.has(key))continue;
   mathCacheBytes-=entry.bytes;mathCache.delete(key);
  }
 }

 function maskInlineMath(source,records,offset=0,{includeDisplay=false,prefix='MATHHOLDER'+offset+'P'}={}){
  const parts=root.ReportTableContent.tokenize(source);
  if(source.includes(prefix))prefix+='X'+freshID().replace(/[^A-Za-z0-9]/g,'')+'P';
  let out='';
  for(const part of parts){
   if(part.kind!=='math'||part.display&&!includeDisplay){out+=part.text??part.raw;continue;}
   const id=prefix+records.length+'HOLDER';
   records.push({id,tex:part.tex,raw:part.raw,start:offset+part.from,end:offset+part.to,display:part.display});
   out+=id;
  }
  return out;
 }

 async function formulaSVG(tex,display,{cache=true,isCurrent=()=>true}={}){
  if(!isCurrent())return null;
  if(mathDefinitions.test(tex)){clearCache();cache=false;}
  const key=(display?'D':'I')+tex,generation=mathCacheGeneration;
  const cached=cache&&mathCache.get(key);
  if(cached){mathCache.delete(key);mathCache.set(key,cached);return cached.svg;}
  const pending=mathQueue.then(async()=>{
   if(!isCurrent())return null;
   const existing=cache&&generation===mathCacheGeneration&&mathCache.get(key);if(existing)return existing.svg;
   const node=await root.MathJax.tex2svgPromise(tex,{display});
   if(node.querySelector('merror,[data-mml-node="merror"],[data-mjx-error]'))throw Error('LaTeX 语法错误');
   const svg=node.querySelector('svg');if(!svg)throw Error('未生成 SVG');
   if(cache&&isCurrent()&&generation===mathCacheGeneration){
    const bytes=(svg.outerHTML.length+key.length)*2;
    if(bytes<=MATH_CACHE_BYTES){mathCache.set(key,{svg,bytes});mathCacheBytes+=bytes;trimMathCache();}
   }
   return svg;
  });
  mathQueue=pending.then(()=>{},()=>{});return pending;
 }

 async function typesetMath(container,isCurrent=()=>true,{cache=true}={}){
  await (root.MathJax?.startup?.promise||Promise.reject(Error('MathJax 尚未加载')));
  if(!isCurrent())return [];
  const spans=[],workingSet=new Set();
  for(const span of container.querySelectorAll('.markdown-math,.equation-number[data-number-tex]')){
   const number=span.classList.contains('equation-number');if(number&&span.hidden)continue;
   const raw=span.dataset.tex||span.dataset.numberTex,display=span.dataset.display==='1';
   const tex=display?root.ReportEquations.presentation(raw).tex:raw;
   if(!span.hidden)workingSet.add((display?'D':'I')+tex);
   if(!span._reuseSVG&&!span.closest('.doc-block')?._reuseMath)spans.push({span,tex,display,number});
  }
  mathWorkingSet=workingSet;trimMathCache();
  const mount=(span,svg,number)=>{
   const rendered=svg.cloneNode(true);
   if(number){rendered.setAttribute('aria-hidden','true');span.dataset.typeset='1';span.append(rendered);}
   else{span.textContent='';span.appendChild(rendered);}
  };
  const fail=(span,tex,e,failures)=>{
   span.innerHTML='<code class="math-error">'+escapeHTML(tex)+'</code>';span.title=e.message;failures.push('公式 '+tex.slice(0,22)+'：'+e.message);
  };
  const failures=[],uncached=[];
  for(let index=0;index<spans.length;index++){
   const item=spans[index];
   if(cache&&!mathDefinitions.test(item.tex)){
    const key=(item.display?'D':'I')+item.tex,cached=mathCache.get(key);
    if(cached){
     try{checkTeX(item.tex);mathCache.delete(key);mathCache.set(key,cached);mount(item.span,cached.svg,item.number);continue;}
     catch(e){fail(item.span,item.tex,e,failures);continue;}
    }
   }
   uncached.push({...item,index});
  }
  if(cache&&uncached.length>16){
   const caretPos=Number(editor?.selectionStart)||0;
   for(const item of uncached)item.dist=Math.abs((Number(item.span.closest('.doc-block')?.dataset.start)||0)-caretPos);
   uncached.sort((a,b)=>a.dist-b.dist||a.index-b.index);
  }
  let deadline=performance.now()+MATH_SLICE_MS;
  for(const {span,tex,display,number} of uncached){
   if(!isCurrent())break;
   if(performance.now()>=deadline){await yieldRenderTask();if(!isCurrent())break;deadline=performance.now()+MATH_SLICE_MS;}
   try{
    checkTeX(tex);
    const svg=await formulaSVG(tex,display,{cache,isCurrent});if(!svg||!isCurrent())break;
    mount(span,svg,number);
   }catch(e){fail(span,tex,e,failures);}
  }
  return failures;
 }

 async function editMath(span,override=null){
  const block=span.closest('.doc-block');if(!block||state.saving)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  if(override){
   const snapshot=state.md,session=state.session,display=span.dataset.display==='1';
   const accepted=await root.ReportFormulaEditor.open({
    modal:ctx.modal,tex:override.value,id:null,display,
    validate:tex=>{checkTeX(tex);override.write(tex);},
    render:(tex,isDisplay,options)=>formulaSVG(isDisplay?root.ReportEquations.presentation(tex).tex:tex,isDisplay,options)
   });
   if(!accepted||accepted.tex===override.value)return;
   try{
    if(state.md!==snapshot||state.session!==session)throw Error('文稿已变化，请重新打开公式');
    const range=ctx.currentBlockRange(block),next=override.write(accepted.tex);
    ctx.changed(state.md.slice(0,range.start)+next+state.md.slice(range.end),'equation');await ctx.render();
   }catch(e){ctx.toast(e.message);ctx.scheduleRender();}
   return;
  }
  const anchor=ctx.getMathRecords().get(span.dataset.mathId),oldTex=span.dataset.tex,oldRaw=span.dataset.raw;
  if(!anchor||state.md.slice(anchor.start,anchor.end).trim()!==oldRaw.trim()){ctx.toast('公式原文已变化，请重新打开');await ctx.render();return;}
  const snapshot=state.md,session=state.session,display=span.dataset.display==='1';
  const accepted=await root.ReportFormulaEditor.open({
   modal:ctx.modal,tex:oldTex,id:anchor.equationId||null,display,
   validate:(tex,id)=>{
    checkTeX(tex);root.ReportEquations.snippet(tex,id);
    if(id&&id!==anchor.equationId&&ctx.getPositionMap()?.blocks.some(x=>x.objectId===id))throw Error('公式 ID 已被使用');
   },
   render:(tex,isDisplay,options)=>formulaSVG(isDisplay?root.ReportEquations.presentation(tex).tex:tex,isDisplay,options)
  });
  if(!accepted)return;
  try{ctx.currentBlockRange(block);}catch(e){ctx.toast(e.message);ctx.scheduleRender();return;}
  if(state.md!==snapshot||state.session!==session)return ctx.toast('文稿已变化，请重新打开公式');
  if(accepted.tex===oldTex&&accepted.id===(anchor.equationId||null))return;
  const nl=oldRaw.includes('\r\n')?'\r\n':'\n';
  let next=display?root.ReportEquations.snippet(accepted.tex,accepted.id,nl,root.ReportEquations.parse(oldRaw)?.delimiter||'dollar'):(oldRaw.startsWith('\\(')?'\\('+accepted.tex+'\\)':'$'+accepted.tex+'$');
  if(display)next=root.SourceBlocks.replacement(oldRaw,next);
  ctx.changed(state.md.slice(0,anchor.start)+next+state.md.slice(anchor.end),'equation');await ctx.render();
 }

 return {
  checkTeX,hasDefinitions:source=>mathDefinitions.test(source),
  getGeneration:()=>mathCacheGeneration,clearCache,
  maskInlineMath,makeMathElement,replaceMathMarkers,
  formulaSVG,typesetMath,editMath
 };
}

const api={checkTeX,makeMathElement,replaceMathMarkers,create};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
root.ReportMathTypeset=api;
})(typeof window!=='undefined'?window:globalThis);
