/* Local application navigation must never be replaced by a document's URL. */
(function(root){
'use strict';
function localPath(href){
 if(typeof href!=='string'||!href||href.length>8192||/[\x00-\x1f\x7f-\x9f]/.test(href))return null;
 const trimmed=href.trim();
 if(!trimmed)return null;
 if(/^file:\/\//i.test(trimmed)||/^[A-Za-z]:[\\/]/.test(trimmed)||trimmed.startsWith('\\\\'))return trimmed;
 if(/^(?:[A-Za-z][A-Za-z0-9+.-]*:|#|\/)/.test(trimmed))return null;
 return trimmed;
}
function isExportFileLink(href){
 if(typeof href!=='string')return false;
 const trimmed=href.trim();
 return /^file:/i.test(trimmed)||trimmed.startsWith('\\\\')||trimmed.startsWith('//')||/^(?:%5c%5c|%2f%2f)/i.test(trimmed);
}
function safeLink(href){
 if(typeof href!=='string'||/[\x00-\x1f\x7f-\x9f]/.test(href))return null;
 const trimmed=href.trim();
 if(!trimmed)return null;
 if(localPath(trimmed)){
  if(/^[A-Za-z]:[\\/]/.test(trimmed)){
   let path;try{path=decodeURIComponent(trimmed);}catch{return null;}
   const parts=path.replace(/\\/g,'/').split('/');return 'file:///'+parts.map((part,i)=>i?encodeURIComponent(part):part).join('/');
  }
  return trimmed;
 }
 if(/[\x20]/.test(trimmed))return null;
 if(/^(?:https?:\/\/|mailto:|#)/i.test(trimmed))return trimmed;
 return trimmed.startsWith('/')&&!trimmed.startsWith('//')&&!trimmed.includes('\\')?trimmed:null;
}
function externalURL(href){
 try{const url=new URL(href,root.location.href);return /^https?:$/.test(url.protocol)&&url.origin!==root.location.origin?url.href:null;}catch{return null;}
}
function decorate(container,textOnly=null){
 for(const anchor of container.querySelectorAll('a[href]')){
  const href=anchor.getAttribute('href');
  if(textOnly&&(textOnly.has(href)||textOnly.has(href.trim()))){
   const label=anchor.textContent.trim(),span=anchor.ownerDocument.createElement('span');
   while(anchor.firstChild)span.appendChild(anchor.firstChild);
   if(label!==href)span.append(label?' ('+href+')':href);
   anchor.replaceWith(span);
  }else if(externalURL(href)||localPath(href)){
   anchor.target='_blank';anchor.rel='noopener noreferrer';
  }
 }
}
function attach(container,{open,openPath,onError}={}){
 container.addEventListener('click',event=>{
  const a=event.target.closest('a[href]');if(!a||!container.contains(a)||a.hasAttribute('download'))return;
  const href=a.getAttribute('href'),path=localPath(href),url=externalURL(href);if(!url&&!(path&&openPath))return;
  event.preventDefault();event.stopPropagation();
  Promise.resolve().then(()=>path?openPath(path):open(url)).catch(error=>onError?.((path?'无法打开路径：':'无法调用系统浏览器：')+error.message));
 },true);
 // Middle-button activation must follow the same application boundary.
 container.addEventListener('auxclick',event=>{const a=event.target.closest('a[href]');if(event.button===1&&a&&(externalURL(a.getAttribute('href'))||openPath&&localPath(a.getAttribute('href')))){event.preventDefault();a.click();}},true);
}
root.ReportLinks={attach,decorate,externalURL,isExportFileLink,localPath,safeLink};
if(typeof module!=='undefined'&&module.exports)module.exports=root.ReportLinks;
})(typeof window==='undefined'?globalThis:window);
