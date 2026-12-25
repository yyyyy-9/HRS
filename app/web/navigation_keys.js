/* Classify navigation without taking over the browser's selection or caret. */
(function(root){
'use strict';
const navigationKeys=new Set(['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' ']);
function navigationIntent(event,source=false){
 const {key,target}=event;
 if(event.isComposing||event.altKey||!navigationKeys.has(key))return null;
 if(target?.closest?.('input,textarea,select'))return null;
 // CodeMirror owns a contenteditable surface. In other fields the keys are local.
 if(!source&&target?.isContentEditable)return null;
 if(event.ctrlKey||event.metaKey){
  if(key!=='Home'&&key!=='End')return null;
  if(!event.shiftKey)return key==='Home'?'start':'end';
 }
 if(key===' '&&(source||target?.closest?.('a,button,summary,[role="button"]')))return null;
 return 'move';
}
root.ReportNavigationKeys={navigationIntent};
})(typeof window!=='undefined'?window:globalThis);
