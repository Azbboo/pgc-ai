"use strict";
const $=id=>document.getElementById(id);
const one=q=>document.querySelector(q);
const ids=Object.keys(records);
const days=records[ids[0]].rows.map(d=>d[0]);
const last=days.length-1;
const start=15;
const st={at:last,stock:'000721.SZ',other:'600280.SH',period:1,view:'rank',marks:true,averages:true,
 sort:-1,span:10,skin:'dark',filter:'',speed:1,focus:false};
const book=new Map();
const name=k=>records[k].name.replace('Ａ','A');
const code=k=>k.split('.')[0];
const row=(k,i=st.at)=>records[k].rows[i];
const mmdd=i=>days[i].slice(5).replace('-','/');
const pct=(x,n=2)=>(x>0?'+':'')+x.toFixed(n)+'%';
const price=v=>v.toFixed(2);
const color=x=>x>0?'up':x<0?'down':'';
const ink=x=>x>0?'var(--up)':x<0?'var(--down)':'var(--muted)';
const delta=(k,i=st.at,n=1)=>100*(row(k,i)[4]/row(k,i-n)[4]-1);
const interval=()=>st.period===1?'单日':st.period+'日';
const orderAt=i=>[...ids].sort((a,b)=>{
 const difference=delta(b,i,st.period)-delta(a,i,st.period);
 return Math.abs(difference)<1e-8?a.localeCompare(b):difference;
});
function position(k,i=st.at) {
  const a=delta(k,i,st.period);
  return 1+ids.filter(sym=>delta(sym,i,st.period)>a+1e-8).length;
}
const icon=(key,size=16)=>'<svg class="icon-svg" width="'+size+'" height="'+size+'" aria-hidden="true"><use href="#i-'+key+'"/></svg>';
document.querySelectorAll('[data-i]').forEach(el=>el.outerHTML=icon(el.dataset.i));
function label(id,text,shape) {
 const el=$(id);el.title=text;el.setAttribute('aria-label',text);el.innerHTML=icon(shape,17);
}
function html(text) {
 const tmp=document.createElement('span');tmp.textContent=text;return tmp.innerHTML;
}
let messageTimer;
function notify(text){
 clearTimeout(messageTimer);$('message').textContent=text;$('message').classList.add('show');
 messageTimer=setTimeout(()=>$('message').classList.remove('show'),2700);
}

function mini(k,wide=false){
 const n=wide?16:10;
 const items=records[k].rows.slice(st.at-n+1,st.at+1);
 const y=d3.scaleLinear().domain(d3.extent(items,d=>d[4])).range(wide?[81,9]:[23,3]);
 const x=j=>2+j*(wide?290:61)/(n-1);
 const path=d3.line().x((d,j)=>x(j)).y(d=>y(d[4])).curve(d3.curveMonotoneX);
 const stroke=wide?'var(--accent)':ink(delta(k));
 const h=wide?90:26,w=wide?294:65;
 const id='s'+code(k)+(wide?'a':'b');
 const d=path(items);
 const yend=y(items[n-1][4]);
 return '<svg class="'+(wide?'large-spark':'spark')+'" viewBox="0 0 '+w+' '+h+'" preserveAspectRatio="none" aria-hidden="true">'+
 '<defs><linearGradient x1="0" x2="0" y1="0" y2="1" id="'+id+'"><stop stop-color="'+stroke+'" stop-opacity=".31"/><stop offset="1" stop-color="'+stroke+'" stop-opacity="0"/></linearGradient></defs>'+
 '<path d="'+d+'L'+(w-2)+' '+h+'H2Z" fill="url(#'+id+')"/>'+
 (wide?'<path d="M2 '+yend+'H292" stroke="var(--accent)" stroke-opacity=".38" stroke-dasharray="3 4"/>':'')+
 '<path d="'+d+'" stroke="'+stroke+'" fill="none" stroke-width="'+(wide?2:1.55)+'" vector-effect="non-scaling-stroke"/>'+
 (wide?'<circle cx="292" cy="'+yend+'" r="4" stroke="var(--panel)" stroke-width="2" fill="'+stroke+'"/>':'')+'</svg>';
}
const swatches={
 dark:['#b99fff','#f6b76d','#57c7c1','#f395aa','#88acf9','#91d49a','#9d96d9','#7bdcf7','#c59b87'],
 light:['#7453d3','#b75d18','#138989','#c74876','#3659b4','#408053','#6863a2','#197bb5','#a56355']
};
function poolHTML() {
 const filtered=ids.filter(k=>(name(k)+k).toLowerCase().includes(st.filter.trim().toLowerCase()));
 if(st.sort)filtered.sort((a,b)=>st.sort*(delta(a)-delta(b)));
 return filtered.map(k=>'<button class="stock" data-k="'+k+'" aria-pressed="'+(st.stock===k)+'" title="'+name(k)+' · 按住 Shift 点击加入对照">'+
   '<span class="identity">'+name(k)+'<small>'+code(k)+'</small></span>'+mini(k)+
   '<span class="fig"><b>'+price(row(k)[4])+'</b><em class="'+color(delta(k))+'">'+pct(delta(k))+'</em></span></button>'
 ).join('')||'<p class="empty">样本中没有这只股票</p>';
}
function drawPool(){
 $('list').innerHTML=poolHTML();
 $('sort').innerHTML='涨跌幅'+icon(st.sort<0?'ArrowDown':st.sort>0?'ArrowUp':'ArrowDownUp',13);
 const gain=ids.filter(k=>delta(k)>0).length,loss=ids.filter(k=>delta(k)<0).length,flat=ids.length-loss-gain;
 $('breadth').innerHTML='<div class="breadth-label"><span>池内涨跌</span><span class="up">'+gain+' 涨</span><span>'+flat+' 平</span><span class="down">'+loss+' 跌</span></div>'+
 '<div class="ratio">'+[gain,flat,loss].map((n,j)=>n?'<i style="flex:'+n+';background:'+['var(--up)','var(--muted)','var(--down)'][j]+'"></i>':'').join('')+'</div>';
}
function stockChooser(k,what) {
 return '<label class="stock-pick"><select aria-label="'+(what==='stock'?'当前股票':'对照股票')+'" id="pick-'+what+'">'+ids.map(a=>'<option value="'+a+'" '+(k===a?'selected':'')+'>'+name(a)+'</option>').join('')+'</select>'+icon('ChevronDown',14)+'</label>';
}
function periodChoices(periods,current,tag){
 return '<div class="switch">'+periods.map(n=>'<button '+tag+'="'+n+'" aria-pressed="'+(current===n)+'">'+(n===1?'单日':n+'日')+'</button>').join('')+'</div>';
}
