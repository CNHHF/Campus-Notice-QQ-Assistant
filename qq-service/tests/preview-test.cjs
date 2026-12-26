const fs=require('fs'), vm=require('vm'),assert=require('assert/strict')
const src=fs.readFileSync('qq-service/web/app.js','utf8').replaceAll("\r\n","\n")
const nodes={},calls=[]
function make(){
 return {value:"",dataset:{},children:[],addEventListener(event,f){this['on'+event]=f},click(){return this.onclick()},append(...xs){this.children.push(...xs)},replaceChildren(){this.children=[]},scrollIntoView(){},before(){},querySelectorAll(selector){const boxes=this.children.map(l=>l.children[0]);return selector==='input:checked'?boxes.filter(b=>b.checked):boxes}}
}
const el=id=>nodes[id]??=make()
const ctx={el,document:{createElement:make},manualSelection:new Set(['https://example.org/a']),api:async(path,data)=>{if(data.action==='agent_status')return {message:'ready'};calls.push([path,data]);return {ids:['00123456','12345678'],addresses:['test'],body:'通知',token:'abc'}},renderManualBatch(){},toast(){calls.push(['toast'])}}
vm.runInNewContext(src.slice(src.indexOf('async function checkMailAuth'),src.indexOf("el('manual-send').addEventListener"))+src.slice(src.indexOf(';(()=>{',src.indexOf('setInterval(()=>{if(!el(\'connect\')')),src.indexOf(';(()=>{\n const m=id')),ctx)
;(async()=>{
 el('em-channel').value='agent'
 await el('open-compose').click()
 assert.equal(el('em-check').textContent,'ready')
 assert.equal(el('em-list').querySelectorAll('input:checked').length,2)
 await el('manual-preview').click();await new Promise(setImmediate)
 assert.equal(calls.at(-1)[0],'/api/mail')
 assert.equal(calls.at(-1)[1].action,'preview')
 assert.equal(calls.at(-1)[1].ids.length,2)
 el('em-list').children[0].children[0].checked=false
 await el('manual-preview').click();await new Promise(setImmediate)
 assert.equal(calls.at(-1)[1].ids.join(),'12345678')
 el('manual-targets').children=[{children:[{checked:true,value:'12345',dataset:{kind:'group'}}]}]
 await el('manual-preview').click();await new Promise(setImmediate)
 assert.equal(calls.at(-1)[0],'/api/manual/preview')
 el('manual-targets').children=[]
 el('em-all').click();el('em-all').click()
 await el('manual-preview').click();await new Promise(setImmediate)
 assert.equal(calls.at(-1)[0],'toast')
 console.log('preview checks passed')
})()
