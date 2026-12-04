/* Complete text/output checks over the existing IR and current Marked model. */
(function(root){
'use strict';
const CURRENCY_TEXT_BLOCKS=new Set(['paragraph','heading','blockquote','list','hrsStyledList','hrsFootnoteDef','table']);
const CURRENCY_NUM_Y=/\d[\d,]*(?:\.\d+)?/y;
const FIRST_NUM_RE=/^\d[\d,]*(?:\.\d+)?(?![0-9A-Za-z\\])/;
const LEADING_PIPE_RE=/^\s*\|/;
const UNESCAPED_PIPE_RE=/(?<!\\)\|/;
const UNESCAPED_DOLLAR_RE=/(?<!\\)\$/;
const BARE_CJK_RE=/[\u4e00-\u9fff]/;
const TEX_TEXT_CMD_RE=/\\(?:text|mathrm|textrm|mbox)\b/;
const PROSE_BRIDGE_RE=/^\d[\d,]*(?:\.\d+)?(?:\s*(?:k|m|bn|usd)\b)?\s+(?:to|and|or|vs\.?|from|per|at|in|for)\s*$/i;
function isEscaped(text,pos){let n=0;while(pos>0&&text[--pos]==='\\')n++;return n%2===1;}
function containsBlockCode(token){
 if(token.type==='code'||token.type==='hrsStyledList')return true;
 const children=token.items||(['list_item','blockquote'].includes(token.type)?token.tokens:null);
 return !!children?.some(containsBlockCode);
}
function scanCurrencyWarnings(model){
 const tokenize=root.ReportTableContent?.tokenize;if(typeof tokenize!=='function')return [];
 if(!model.source||model.source.indexOf('$')<0)return [];
 const rawBlocks=model.map?.sourceBlocks||root.SourceBlocks?.scan(model.source,model.tokens)||[];
 const fences=rawBlocks.filter(f=>f.language&&f.language!=='gfm-pipe');
 const results=[];let fenceCursor=0;
 for(const block of model.map?.blocks||[]){
  if(!CURRENCY_TEXT_BLOCKS.has(block.type))continue;
  const rawBlock=String(block.raw||'');
  if(rawBlock.indexOf('$')<0)continue;
  while(fenceCursor<fences.length&&fences[fenceCursor].to<=block.start)fenceCursor++;
  if(fenceCursor<fences.length&&block.start>=fences[fenceCursor].from&&block.end<=fences[fenceCursor].to)continue;
  const isTable=block.type==='table',lines=rawBlock.split('\n');
  const nestedCode=containsBlockCode(block.token)?root.SourceMap.literalRanges(model.source,block,root.marked,'code'):[];
  let offset=0,codeIndex=0;
  for(const rawLine of lines){
   const lineStart=block.start+offset;offset+=rawLine.length+1;
   const line=rawLine.replace(/\r$/,'');
   if(line.indexOf('$')<0)continue;
   while(codeIndex<nestedCode.length&&nestedCode[codeIndex].end<=lineStart)codeIndex++;
   if(codeIndex<nestedCode.length&&nestedCode[codeIndex].start<lineStart+line.length)continue;
   const parts=tokenize(line,{table:isTable});
   let cursor=0;
   for(const part of parts){
    if(part.kind==='text'){
     const text=part.text;
     for(let j=0;j<text.length;j++){
      if(text[j]==='`'){
       let ticks=1;while(text[j+ticks]==='`')ticks++;
       const close=text.indexOf('`'.repeat(ticks),j+ticks);
       if(close>=0){j=close+ticks-1;continue;}
       j+=ticks-1;continue;
      }
      if(text.startsWith('<!--',j)){
       const close=text.indexOf('-->',j+4);
       if(close>=0){j=close+2;continue;}
      }
      if(text[j]==='$'&&!isEscaped(text,j)&&text[j+1]!=='$'&&(j===0||text[j-1]!=='$')){
       CURRENCY_NUM_Y.lastIndex=j+1;
       const num=CURRENCY_NUM_Y.exec(text);
       if(num){
        const start=lineStart+cursor+j,end=start+1+num[0].length;
        results.push({code:'UNESCAPED_CURRENCY',severity:'warning',start,end,line:model.map.lineAt(start),
         message:'疑似未转义的美元金额符号 $；若表示金额请转义为 \\$，以免与公式定界符混淆'});
        j+=num[0].length;
       }
      }
     }
     cursor+=text.length;
    }else{
     if(!part.display&&part.raw.startsWith('$')&&!part.raw.startsWith('$$')){
      const tex=part.tex;
      const firstNum=FIRST_NUM_RE.exec(tex);
      if(firstNum){
       CURRENCY_NUM_Y.lastIndex=part.to;
       const nextAlsoAmount=CURRENCY_NUM_Y.test(line);
       const hasTablePipe=(isTable||LEADING_PIPE_RE.test(line))&&UNESCAPED_PIPE_RE.test(tex);
       const hasBareCjk=BARE_CJK_RE.test(tex)&&!TEX_TEXT_CMD_RE.test(tex);
       const hasProseBridge=nextAlsoAmount&&PROSE_BRIDGE_RE.test(tex);
       if(hasTablePipe||(nextAlsoAmount&&hasBareCjk)||hasProseBridge){
        const stolenMathDelimiter=UNESCAPED_DOLLAR_RE.test(line.slice(part.to));
        const start=lineStart+part.from,end=stolenMathDelimiter?start+1+firstNum[0].length:lineStart+part.to;
        results.push({code:'UNESCAPED_CURRENCY',severity:'warning',start,end,line:model.map.lineAt(start),
         message:stolenMathDelimiter?'疑似未转义的美元金额符号 $ 吞并了后续公式定界符；请转义为 \\$':
          '疑似两处未转义的美元金额符号 $ 被误配对为行内公式；若表示金额请转义为 \\$'});
       }
      }
     }
     cursor=part.to;
    }
   }
  }
 }
 return results;
}
function complete(contract,model,profile,options){
 if(contract.source_snapshot?.utf16_length!==undefined&&contract.source_snapshot.utf16_length!==model.source.length)throw Error('检查快照不一致');
 const blocked=new Set(profile==='engineering'?contract.output_blockers:[]);
 const diagnostics=contract.diagnostics.map(d=>blocked.has(d.code)?{...d,severity:'error'}:d),seen=new Set(diagnostics.map(d=>[d.code,d.start,d.end].join(':')));
 const extras=[...root.ReportProfile.plan(model.source,profile,model.map.blocks,options).diagnostics,...model.notes.problems,...scanCurrencyWarnings(model)];
 for(const item of extras){
  const key=[item.code,item.start,item.end].join(':');if(seen.has(key))continue;seen.add(key);
  diagnostics.push({...item,severity:item.severity||'warning',line:item.line||model.map.lineAt(item.start||0)});
 }
 const valid=!diagnostics.some(d=>d.severity==='error');
 const acceptNumbered=Boolean(options?.acceptNumberedHeadings);
 const ready=Boolean(valid&&profile==='engineering'&&(acceptNumbered||!diagnostics.some(d=>d.code==='HEADING_SOURCE_PREFIX')));
 return {...contract,schema:'hrs-output-preflight-v1',diagnostics,valid,safeToCompile:ready,word_compile_ready:ready,
  preflight:{scope:profile==='engineering'?'engineering-text':'free-text',complete:true,engine:'HRS/Marked',assets_checked:false,downstream_verified:false}};
}
root.ReportPreflight={complete,scanCurrencyWarnings};
if(typeof module!=='undefined'&&module.exports)module.exports=root.ReportPreflight;
})(typeof window==='undefined'?globalThis:window);
