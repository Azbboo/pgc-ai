let dispose,playing,tick,resizeFrame;
function playIcon(){
 label('play',playing?'暂停回放':'开始回放',playing?'Pause':'Play');
}
function stop(){
 clearTimeout(tick);playing=false;playIcon();
}
function roll(){
 if(st.at>=last){stop();return}
 tick=setTimeout(()=>{st.at++;render();roll()},1150/st.speed);
}
function toggle(){
 if(playing){stop();return}
 if(st.at===last)st.at=last-6;
 playing=true;playIcon();render();roll();
}
function view(id){stop();st.view=id;render()}
function seek(i){
 if(i<start){notify('回放从 '+mmdd(start)+' 开始，前 15 天用于计算走势');return}
 stop();st.at=Math.max(start,Math.min(last,i));render();
}
function selectStock(k,i=st.at){
 if(st.other===k)st.other=st.stock;
 st.stock=k;
 seek(i);
}
function compareWith(k){
 if(k!==st.stock)st.other=k;
 view('pair');
}
function populateClock(){
 const slider=$('slider');
 slider.min=start;slider.max=last;
 $('dates').innerHTML=days.slice(start).map((_,j)=>{
   const i=j+start,gain=ids.filter(s=>delta(s,i)>0).length,loss=ids.filter(s=>delta(s,i)<0).length;
   return '<div class="histogram" data-i="'+i+'"><div class="red" style="height:'+gain*5+'%"></div><div class="green" style="height:'+loss*5+'%"></div>'+
     ((i===last||j%6===0&&i<last-3)?'<time>'+mmdd(i)+'</time>':'')+'</div>';
 }).join('');
 slider.oninput=()=>seek(+slider.value);
 slider.onpointerdown=()=>stop();
 slider.onpointermove=e=>{
   const box=slider.getBoundingClientRect(),f=Math.max(0,Math.min(1,(e.clientX-box.left)/box.width));
   const i=Math.min(last,start+Math.floor(f*(last-start+1)));
   const up=ids.filter(k=>delta(k,i)>0).length;
   const down=ids.filter(k=>delta(k,i)<0).length;
   $('preview').textContent=i>st.at?mmdd(i)+'　拖动到这一天':mmdd(i)+'　'+up+' 涨　'+down+' 跌';
   $('preview').style.left='clamp(80px,'+(f*100)+'%,calc(100% - 80px))';
 };
}
function drawClock(){
 $('asOf').textContent=days[st.at].replaceAll('-','.');
 $('slider').value=st.at;
 $('slider').setAttribute('aria-valuetext',days[st.at]);
 $('cursor').style.left=(st.at-start+.5)/(last-start+1)*100+'%';
 $('dates').querySelectorAll('.histogram').forEach(b=>{
   b.classList.toggle('future',+b.dataset.i>st.at);
   b.classList.toggle('current',+b.dataset.i===st.at);
 });
 $('back').disabled=st.at===start;
 $('next').disabled=st.at===last;
 $('toEnd').innerHTML='<small>'+(st.at===last?'样本末日':'回到末日 '+icon('ChevronsRight',14))+'</small><time>'+days[st.at].replaceAll('-','.')+'</time>';
 $('toEnd').disabled=st.at===last;
 $('preview').textContent='';
}
function heading(){
 const rank=st.view==='rank',stock=st.view==='stock';
 const focus='<button class="icon focus-button" aria-label="'+(st.focus?'退出专注':'专注模式')+'" title="专注 F" id="focus">'+icon(st.focus?'Minimize2':'Maximize2',17)+'</button>';
 const k=st.stock;
 if(rank){
   $('canvasHead').innerHTML='<div class="heading"><div><h1>强弱轨迹</h1><span>按'+interval()+'收盘涨跌幅排名</span></div>'+
     '<div class="options">'+periodChoices([1,3,5],st.period,'data-horizon')+focus+'</div></div>';
 }else if(stock){
   $('canvasHead').innerHTML='<div class="heading"><div>'+stockChooser(k,'stock')+'<span class="quote-mini '+color(delta(k))+'">'+price(row(k)[4])+' '+pct(delta(k))+'</span></div>'+
   '<div class="options"><div class="switch"><button aria-pressed="'+st.averages+'" id="ma">均线</button><button aria-pressed="'+st.marks+'" id="mark">标注</button></div>'+focus+'</div></div>';
   $('ma').onclick=()=>{st.averages=!st.averages;render()};
   $('mark').onclick=()=>{st.marks=!st.marks;render()};
 }else{
   $('canvasHead').innerHTML='<div class="heading"><div>'+stockChooser(k,'stock')+icon('ArrowRightLeft',15)+stockChooser(st.other,'other')+'</div>'+
     '<div class="options">'+periodChoices([5,10,20],st.span,'data-span')+focus+'</div></div>';
 }
 $('focus').onclick=toggleFocus;
 if($('pick-stock'))$('pick-stock').onchange=e=>selectStock(e.target.value);
 if($('pick-other'))$('pick-other').onchange=e=>{
   if(e.target.value===st.stock)selectStock(st.other);else compareWith(e.target.value);
 };
 $('canvasHead').querySelectorAll('[data-horizon]').forEach(el=>el.onclick=()=>{st.period=+el.dataset.horizon;stop();render()});
 $('canvasHead').querySelectorAll('[data-span]').forEach(el=>el.onclick=()=>{st.span=+el.dataset.span;stop();render()});
 $('stageFoot').innerHTML='<span class="hint">'+icon('MousePointer2',14)+(rank?'点轨迹回到当天，按住 Shift 选股对照':'点击图表回到当日')+'</span>'+
   '<button id="mobile-pool">'+icon('Rows3',14)+name(k)+icon('ChevronDown',14)+'</button>'+
   '<button id="bottomAction">'+(rank?icon('Timer',16)+'回放练习':'返回强弱轨迹'+icon('ArrowRight',15))+'</button>';
 $('bottomAction').onclick=()=>{if(rank){st.focus=false;enterExercise()}else view('rank')};
 $('mobile-pool').onclick=chooseFromPool;
}
function toggleFocus(){st.focus=!st.focus;render()}
function chooseFromPool(){
 pop('选择观察股','<div class="chooser">'+poolHTML()+'</div>');
 one('.chooser').onclick=e=>{
   const k=e.target.closest('[data-k]')?.dataset.k;
   if(k){$('modal').close();selectStock(k)}
 };
}
function otherDialog(){
 pop('选一只与'+name(st.stock)+'对照','<div class="chooser">'+ids.filter(k=>k!==st.stock).map(k=>'<button class="stock" data-k="'+k+'"><span class="identity">'+name(k)+'<small>'+code(k)+'</small></span>'+
 mini(k)+'<span class="fig '+color(delta(k))+'">'+pct(delta(k))+'</span></button>').join('')+'</div>');
 one('.chooser').onclick=e=>{
   const k=e.target.closest('[data-k]')?.dataset.k;
   if(k){$('modal').close();compareWith(k)}
 };
}
function drawDetail(){
 $('evidence').innerHTML=story();
 $('method').onclick=method;$('discrepancy').onclick=method;
 $('capture').onclick=()=>editNote();
 $('to-stock').onclick=()=>view(st.view==='stock'?'rank':'stock');
 if($('pickOther'))$('pickOther').onclick=otherDialog;
 if($('swap'))$('swap').onclick=()=>selectStock(st.other);
 $('evidence').querySelectorAll('[data-day]').forEach(el=>el.onclick=()=>seek(+el.dataset.day));
}
function paint(){
 dispose?.();
 const node=$('surface');
 node.replaceChildren();
 if(st.view==='rank')dispose=drawTracks(node);
 else{
   const k=st.stock,o=st.other;
   const ctx={...st,theme:st.skin,name:name(k),symbol:k,otherName:name(o),otherSymbol:o,
     rows:records[k].rows.slice(0,st.at+1),otherRows:records[o].rows.slice(0,st.at+1),onPick:i=>seek(i)};
   dispose=st.view==='pair'?window.drawReplayDuo(node,ctx):window.drawReplayCandles(node,ctx);
 }
}
let previousDay=null;
function render(){
 const move=previousDay!==null&&Math.abs(st.at-previousDay)===1&&!matchMedia('(prefers-reduced-motion: reduce)').matches;
 const oldPositions=new Map(move?[...$('list').children].map(a=>[a.dataset.k,a.offsetTop]):[]);
 previousDay=st.at;
 document.documentElement.dataset.skin=st.skin;
 document.body.dataset.view=st.view;
 document.body.classList.toggle('immersive',st.focus);
 document.querySelectorAll('[data-view]').forEach(el=>el.setAttribute('aria-pressed',String(st.view===el.dataset.view)));
 label('switchSkin',st.skin==='dark'?'切换浅色':'切换深色',st.skin==='dark'?'Sun':'Moon');
 drawPool();drawClock();heading();
 if(move)for(const item of $('list').children){
   const dy=oldPositions.get(item.dataset.k)-item.offsetTop;
   if(dy)item.animate([{transform:'translateY('+dy+'px)'},{transform:'translateY(0px)'}],
     {duration:300,easing:'cubic-bezier(.18,.72,.34,1)'});
 }
 if(exercise)exercisePanel();else drawDetail();
 lockExercise();paint();
}
function openSearch(){
 if(getComputedStyle($('pool')).display==='none'){chooseFromPool();return}
 $('filter').hidden=false;$('search').focus();
}
function endSearch(){
 $('filter').hidden=true;$('search').value='';st.filter='';drawPool();
}
$('list').onclick=e=>{
 const k=e.target.closest('[data-k]')?.dataset.k;
 if(!k)return;
 if(e.shiftKey)compareWith(k);
 else if(st.stock===k)view(st.view==='stock'?'rank':'stock');
 else selectStock(k);
};
$('find').onclick=openSearch;$('clear').onclick=endSearch;
$('search').oninput=e=>{st.filter=e.target.value;drawPool()};
$('search').onkeydown=e=>{
 if(e.isComposing)return;
 if(e.key==='Escape')endSearch();
 if(e.key==='Enter'&&one('#list .stock')){selectStock(one('#list .stock').dataset.k);endSearch()}
};
$('sort').onclick=()=>{st.sort=st.sort===-1?1:st.sort===1?0:-1;drawPool()};
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));
$('back').onclick=()=>seek(st.at-1);$('next').onclick=()=>seek(st.at+1);
$('toEnd').onclick=()=>seek(last);$('play').onclick=toggle;
$('speed').onclick=()=>{
 st.speed=st.speed===1?2:st.speed===2?.5:1;
 $('speed').textContent=st.speed+'×';
 if(playing){clearTimeout(tick);roll()}
};
$('switchSkin').onclick=()=>{st.skin=st.skin==='dark'?'light':'dark';render()};
$('close').onclick=()=>$('modal').close();
$('modal').onclick=e=>{if(e.target===$('modal'))$('modal').close()};
$('guide').onclick=method;$('logbook').onclick=journal;
$('goUS').onclick=us;$('goA').onclick=()=>view('rank');
window.addEventListener('keydown',e=>{
 if(e.isComposing||$('modal').open||e.altKey||e.metaKey||e.ctrlKey)return;
 if(exercise){if(e.key==='Escape')leaveExercise();return}
 if(e.key==='Escape'&&st.focus){toggleFocus();return}
 if(e.target.closest('input,select,textarea,[contenteditable=true]'))return;
 if(e.key==='/'){e.preventDefault();openSearch()}
 if(e.key==='f'||e.key==='F')toggleFocus();
 if(e.code==='Space'&&e.target.tagName!=='BUTTON'){e.preventDefault();toggle()}
 if(!e.defaultPrevented&&['ArrowRight','ArrowLeft'].includes(e.key)){
   e.preventDefault();seek(st.at+(e.key==='ArrowRight'?1:-1));
 }
});
populateClock();playIcon();render();
let lastSize='';
const observer=new ResizeObserver(()=>{
 const key=$('surface').clientWidth+'x'+$('surface').clientHeight;
 if(!lastSize||lastSize===key){lastSize=key;return}
 lastSize=key;
 cancelAnimationFrame(resizeFrame);
 resizeFrame=requestAnimationFrame(()=>{if(st.view==='rank')paint()});
});
observer.observe($('surface'));
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
window.addEventListener('pagehide',()=>{clearTimeout(messageTimer);stop();observer.disconnect();cancelAnimationFrame(resizeFrame);dispose?.();dispose=null});
window.addEventListener('pageshow',e=>{if(e.persisted){observer.observe($('surface'));render()}});
