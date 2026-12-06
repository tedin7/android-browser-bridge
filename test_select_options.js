/* read/locate carry select options so agents skip an inspect turn. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
let handler;
const options=[{value:'alpha',text:'Alpha',selected:true,disabled:false},{value:'beta',text:'Beta',selected:false,disabled:false},{value:'x',text:'x',selected:false,disabled:false}];
const ariaOpts=[
  {innerText:'One',getAttribute:a=>a==='data-value'?'1':a==='aria-selected'?'true':null},
  {innerText:'Two',getAttribute:a=>a==='value'?'2':null},
  {innerText:'Three',getAttribute:()=>null}
];
const listbox={id:'lb',querySelectorAll:s=>s==='[role="option"]'?ariaOpts:[]};
const datalist={id:'dl',querySelectorAll:s=>s==='option'?[{value:'d1',text:'Delta',selected:false,disabled:false},{value:'d2',text:'d2',selected:false,disabled:false},{value:'City-1',text:'',selected:false,disabled:false}]:[]};
const combobox={tagName:'DIV',nodeType:1,isConnected:true,id:'cb',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'combobox':a==='aria-controls'?'lb':null,hasAttribute:a=>a==='role'||a==='aria-controls',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Combo',querySelectorAll:()=>[]};
const listboxEl={tagName:'DIV',nodeType:1,isConnected:true,id:'lb',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'listbox':null,hasAttribute:a=>a==='role',matches:()=>false,getBoundingClientRect:()=>({x:1,y:24,width:30,height:40}),innerText:'',querySelectorAll:s=>s==='[role="option"]'?ariaOpts:[]};
const dlInput={tagName:'INPUT',type:'text',nodeType:1,isConnected:true,id:'dli',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='list'?'dl':null,hasAttribute:a=>a==='list',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'',querySelectorAll:()=>[]};
const ariaSwitch={tagName:'BUTTON',nodeType:1,isConnected:true,id:'sw',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'switch':a==='aria-checked'?'true':null,hasAttribute:a=>a==='role'||a==='aria-checked',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Dark mode',querySelectorAll:()=>[]};
const ariaCheckbox={tagName:'DIV',nodeType:1,isConnected:true,id:'chk',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'checkbox':a==='aria-checked'?'true':null,hasAttribute:a=>a==='role'||a==='aria-checked',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Agree',querySelectorAll:()=>[]};
const plainButton={tagName:'BUTTON',checked:false,nodeType:1,isConnected:true,id:'btn',parentElement:null,getRootNode:()=>document,getAttribute:()=>null,hasAttribute:()=>false,matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Go',querySelectorAll:()=>[]};
const plainLink={tagName:'A',checked:false,nodeType:1,isConnected:true,id:'lnk',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='href'?'#x':null,hasAttribute:a=>a==='href',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Link',querySelectorAll:()=>[]};
const byId={lb:listboxEl,dl:datalist};
const document={title:'Fixture',readyState:'complete',visibilityState:'visible',scrollingElement:{scrollWidth:320,scrollHeight:600},documentElement:{getBoundingClientRect:()=>({width:320})},getElementById:id=>byId[id]||null,querySelectorAll:s=>s==='#cb'?[combobox]:s==='#dli'?[dlInput]:s==='#sw'?[ariaSwitch]:s==='#chk'?[ariaCheckbox]:s==='#btn'?[plainButton]:s==='#lnk'?[plainLink]:s.includes('[role=listbox]')?[combobox,listboxEl]:[target]};
const target={tagName:'SELECT',type:'select-one',name:'kind',options,nodeType:1,isConnected:true,id:'kind',parentElement:null,getRootNode:()=>document,getAttribute:()=>null,hasAttribute:()=>false,matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Kind',querySelectorAll:s=>s==='*'?[]:s.includes('[role=listbox]')?[combobox,listboxEl]:[target]};
document.body=target;
const win={visualViewport:null};
const context=vm.createContext({browser:{runtime:{onMessage:{addListener:fn=>handler=fn,removeListener(){}}}},document,window:win,location:{href:'https://fixture.invalid'},innerWidth:320,innerHeight:600,scrollX:0,scrollY:0,getComputedStyle:()=>({display:'block',visibility:'visible'}),CSS:{escape:s=>s},HTMLSelectElement:function(){},WeakRef,Map,WeakMap,Set});
vm.runInContext(fs.readFileSync('extension/page.js','utf8'),context);
const run=(op,args)=>handler({type:'browser-bridge.command',engineVersion:context.__browserBridgePageVersion,op,args});
(async()=>{
 let out=await run('locate',{selector:'#kind',selectors:false,responseFields:['accessibleName','type']});
 assert(!out.error,JSON.stringify(out.error));
 assert.equal(JSON.stringify(out.result.elements[0].options),JSON.stringify([{value:'alpha',text:'Alpha',selected:true},{value:'beta',text:'Beta'},'x']));
 out=await run('locate',{selector:'#kind',selectors:false,responseFields:['accessibleName']});
 assert(!out.error);assert.equal(out.result.elements[0].options,undefined);
 out=await run('locate',{selector:'#kind',selectors:false,responseFields:['options']});
 assert(!out.error);assert.equal(out.result.elements[0].options.length,3);
 out=await run('locate',{selector:'#cb',selectors:false,responseFields:['accessibleName','type']});
 assert(!out.error);assert.equal(JSON.stringify(out.result.elements[0].options),JSON.stringify([{value:'1',text:'One',selected:true},{value:'2',text:'Two'},'Three']));
 out=await run('locate',{selector:'#dli',selectors:false,responseFields:['accessibleName','type']});
 assert(!out.error);assert.equal(JSON.stringify(out.result.elements[0].options),JSON.stringify([{value:'d1',text:'Delta'},'d2','City-1']));
 out=await run('locate',{selector:'#sw',selectors:false,responseFields:['accessibleName','checked']});
 assert(!out.error);assert.equal(out.result.elements[0].checked,true);
 out=await run('locate',{selector:'#chk',selectors:false,responseFields:['accessibleName','checked']});
 assert(!out.error);assert.equal(out.result.elements[0].checked,true);
 out=await run('locate',{selector:'#btn',selectors:false,responseFields:['accessibleName','checked']});
 assert(!out.error);assert.equal(out.result.elements[0].checked,undefined);
 out=await run('locate',{selector:'#lnk',selectors:false,responseFields:['accessibleName','checked']});
 assert(!out.error);assert.equal(out.result.elements[0].checked,undefined);
 out=await run('read',{selectors:false,responseFields:['accessibleName','options']});
 assert(!out.error);
 assert.equal(out.result.elements.length,1);
 assert.equal(out.result.elements[0].role,'combobox');
 assert.equal(out.result.elements[0].options.length,3);
 // Wave 4: closed shadow root + cross-root ARIA reflection + lazy/portal combobox + sensitive autocomplete masking + checkVisibility
 const lazyCombo={tagName:'DIV',nodeType:1,isConnected:true,id:'lazycb',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'combobox':a==='aria-expanded'?'false':a==='aria-haspopup'?'listbox':null,hasAttribute:a=>a==='role'||a==='aria-expanded'||a==='aria-haspopup',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Lazy',querySelectorAll:()=>[]};
 const portalOpt={tagName:'DIV',nodeType:1,isConnected:true,parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'option':a==='data-value'?'p1':null,hasAttribute:a=>a==='role',matches:()=>false,getBoundingClientRect:()=>({x:1,y:30,width:30,height:20}),innerText:'Portal One',querySelectorAll:()=>[],focus(){},click(){}};
 const portalCombo={tagName:'DIV',nodeType:1,isConnected:true,id:'portalcb',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='role'?'combobox':a==='aria-expanded'?'true':null,hasAttribute:a=>a==='role'||a==='aria-expanded',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Portal',querySelectorAll:()=>[]};
 const ccInput={tagName:'INPUT',type:'text',value:'4111111111111111',nodeType:1,isConnected:true,id:'cc',parentElement:null,getRootNode:()=>document,getAttribute:a=>a==='autocomplete'?'cc-number':null,hasAttribute:a=>a==='autocomplete',matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'',querySelectorAll:()=>[]};
 const reflectedBtn={tagName:'BUTTON',nodeType:1,isConnected:true,id:'refl',parentElement:null,getRootNode:()=>document,ariaLabelledByElements:[{textContent:'Cross-Root Label'}],getAttribute:()=>null,hasAttribute:()=>false,matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Fallback',querySelectorAll:()=>[]};
 const closedBtn={tagName:'BUTTON',nodeType:1,isConnected:true,id:'cbtn',parentElement:null,getRootNode:()=>closedShadow,getAttribute:()=>null,hasAttribute:()=>false,matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'Closed Shadow Btn',querySelectorAll:()=>[]};
 const closedShadow={host:null,querySelectorAll:s=>s==='button'||s==='*'?[closedBtn]:[],getElementById:()=>null};
 const shadowHost={tagName:'DIV',nodeType:1,isConnected:true,id:'sh',parentElement:null,getRootNode:()=>document,openOrClosedShadowRoot:closedShadow,getAttribute:()=>null,hasAttribute:()=>false,matches:()=>false,getBoundingClientRect:()=>({x:1,y:2,width:30,height:20}),innerText:'',querySelectorAll:()=>[]};
 closedShadow.host=shadowHost;
 const prevQSA=document.querySelectorAll;
 document.querySelectorAll=s=>{
   if(s==='#lazycb')return [lazyCombo];
   if(s==='#portalcb')return [portalCombo];
   if(s==='#cc')return [ccInput];
   if(s==='#refl')return [reflectedBtn];
   if(s==='#sh')return [shadowHost];
   if(s==='[role="listbox"]')return [{isConnected:true,getAttribute:()=>'listbox',getBoundingClientRect:()=>({x:1,y:30,width:30,height:20}),querySelectorAll:q=>q==='[role="option"]'?[portalOpt]:[]}];
   return prevQSA(s);
 };
 out=await run('locate',{selector:'#lazycb',selectors:false,responseFields:['accessibleName','type']});
 assert(!out.error);assert.equal(out.result.elements[0].optionsLazy,true);
 out=await run('locate',{selector:'#portalcb',selectors:false,responseFields:['accessibleName','type']});
 assert(!out.error);assert.equal(out.result.elements[0].options[0].value,'p1');
 out=await run('inspect',{selector:'#cc'});
 assert(!out.error);assert.equal(out.result.value,'•••');
 out=await run('locate',{selector:'#refl',selectors:false,responseFields:['accessibleName']});
 assert(!out.error);assert.equal(out.result.elements[0].accessibleName,'Cross-Root Label');
 out=await run('locate',{selector:'#sh >>> button',selectors:false,responseFields:['accessibleName']});
 assert(!out.error);assert.equal(out.result.elements[0].accessibleName,'Closed Shadow Btn');
 console.log('select options ok');
})().catch(error=>{console.error(error);process.exit(1);});
