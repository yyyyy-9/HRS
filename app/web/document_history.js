/* Compare an explicit disk snapshot with the open editor. Polling never writes. */
(function(root){
'use strict';
function attach({$,state,api,operations,toast,modal,commit,finishDraftWrites,reload,restore,locateLine=null}){
 const badge=$('external-change');
 let key='',checking=false,opening=false;
 const available=()=>state.documentId!=='new'&&!!state.revision;
 const identity=()=>[state.session,state.documentId,state.revision].join('/');
 const inspect=(action,extra={})=>api('/api/document-history','POST',{document_id:state.documentId,action,...extra});
 function sync(){
  if(key===identity())return;
  key=identity();badge.hidden=true;
 }
 function signal(revision){
  badge.hidden=revision===state.revision;
  badge.textContent=revision?'外部已更新 · 对照':'磁盘稿不可读 · 重试';
 }
 async function check(){
  if(document.hidden||!available()||checking||operations.editing||state.saving||state.exiting)return;
  const id=identity();checking=true;
  try{
   const {revision}=await inspect('revision');
   if(id===identity()&&!state.saving)signal(revision);
  }catch{if(id===identity()&&!state.saving)signal(null);}
  finally{checking=false;}
 }
 async function open(){
  $('menu-save').open=false;
  if(!available())return toast('请先保存文稿，再查看历史版本');
  if(opening||!$('modal-layer').hidden||operations.editing||state.saving)return;
  opening=true;
  try{
   commit();
   const id=identity(),source=state.md;
   function ensureCurrent(){
    if(id!==identity()||source!==state.md||state.saving||operations.editing)throw Error('当前稿已变化，请重新对照');
   }
   const list=await inspect('list');ensureCurrent();signal(list.revision);
   if(!$('modal-layer').hidden)return;
   const pick=document.createElement('select'),summary=document.createElement('p'),diff=document.createElement('div');
   const action=$('modal-ok');
   pick.id='history-version';pick.setAttribute('aria-label','与当前编辑对照的版本');
   pick.add(new Option('当前磁盘稿','disk'));
   for(const item of list.items)pick.add(new Option('保存前  '+item.time.replace('T',' ')+'  ·  '+item.id.slice(23,31),item.id));
   if(!state.dirty&&badge.hidden&&list.items.length)pick.selectedIndex=1;
   summary.className='modal-help';summary.setAttribute('role','status');
   diff.className='history-lines';diff.tabIndex=0;
   let generation=0,chosen=null,jumpLine=null;
   diff.onclick=event=>{
    if(!locateLine)return;
    const row=event.target.closest('[data-jump-line]');
    if(!row||!diff.contains(row))return;
    const target=Number(row.dataset.jumpLine);
    if(!Number.isInteger(target)||target<1)return;
    jumpLine=target;$('modal-cancel').click();
   };
   async function compare(){
    const version=pick.value,run=++generation;
    action.hidden=true;chosen=null;diff.replaceChildren();summary.textContent='正在对照…';
    try{
     ensureCurrent();
     const result=await inspect('compare',{version,markdown:source,context:2});
     if(run!==generation||!diff.isConnected)return;
     ensureCurrent();signal(result.revision);
     const {added,removed,identical,clipped,coarse,sha256,revision}=result;
     summary.textContent=(identical?'两份正文一致':!added&&!removed?'仅换行格式或文末换行不同':
      (coarse?'大范围改动，按整段统计 · ':'')+'所选版本 − '+removed+' 行　当前编辑 + '+added+' 行')+
      (clipped?' · 差异较长，以下仅显示部分内容':'');
     for(const [mark,line,text] of result.rows){
      const row=document.createElement('div'),number=document.createElement('span');
      const anchorLine=mark==='-'?result.removed_targets?.[line]:line;
      if(mark==='@'){
       row.className='hunk';number.textContent='@@';
       row.append(number,document.createTextNode(text));
      }else if(mark===' '){
       row.className='context';number.textContent='  '+line;
       row.append(number,document.createTextNode(text||'（空行）'));
      }else{
       row.className=mark==='-'?'removed':'added';number.textContent=mark+' '+line;
       row.append(number,document.createTextNode(text||'（空行）'));
      }
      if(locateLine&&anchorLine>=1){
       row.dataset.jumpLine=String(anchorLine);row.classList.add('jumpable');
       row.title='点击关闭对照并定位到当前稿第 '+anchorLine+' 行';
      }
      diff.append(row);
     }
     diff.scrollTop=0;
     const external=state.revision!==revision;
     if(external&&version!=='disk')summary.textContent+=' · 磁盘稿已变化，请先对照并重新载入磁盘稿';
     const replace=external&&version==='disk';
     action.textContent=replace?'重新载入磁盘稿':'恢复到编辑区';
     action.hidden=external?!replace:(state.view==='reading'||identical);
     chosen={version,sha256,revision,replace};
    }catch(error){if(run===generation)summary.textContent=error.message;}
   }
   let choice;
   try{
    choice=await modal({title:'历史版本与对照',kicker:'保存记录 · 仅比较 Markdown 正文',wide:true,
     note:'− 所选版本　+ 当前编辑　·　点击差异行可定位当前稿；保存前的备份最多保留 30 份，不包含附件。',cancelText:'关闭',
     body:box=>{box.append(pick,summary,diff);pick.onchange=compare;compare();},
     onOk:()=>!action.hidden&&chosen||false});
   }finally{generation++;action.hidden=false;}
   if(!choice){
    if(jumpLine!==null&&locateLine&&source===state.md)await locateLine(jumpLine);
    return;
   }
   if(!choice.replace&&state.view==='reading')return;
   ensureCurrent();
   if(choice.replace){
    if(state.dirty){
     if(!await root.ReportDialogs.confirm('将先备份当前草稿，再载入磁盘稿。当前窗口的撤销记录会清空。',{title:'重新载入磁盘稿',okText:'备份并载入'}))return;
     ensureCurrent();await finishDraftWrites();ensureCurrent();
     if(state.draftSnapshot?.markdown!==source)throw Error('当前草稿备份尚未确认，已保留编辑内容');
    }
    await reload(choice.revision);
   }else{
    const result=await inspect('read',{version:choice.version,sha256:choice.sha256});
    ensureCurrent();
    if(result.revision!==choice.revision)throw Error('磁盘稿已变化，请重新对照');
    await restore(result.markdown);toast('版本已恢复到编辑区，可撤销。Ctrl+S 正式保存');
   }
  }catch(error){toast(error.message);check();}
  finally{opening=false;}
 }
 badge.onclick=$('btn-history').onclick=open;
 root.addEventListener('focus',check);
 document.addEventListener('visibilitychange',check);
 root.addEventListener('hrs-check-disk',()=>setTimeout(check,0));
 root.setInterval(check,15000);
 return {sync};
}
root.ReportDocumentHistory=Object.freeze({attach});
})(window);
