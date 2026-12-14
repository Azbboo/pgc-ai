function insights(k,i) {
 const now=position(k,i),prev=position(k,i-1),move=prev-now;
 const amount=row(k,i)[6],before=row(k,i-1)[6];
 const headline=move===0?'排名维持第 '+now+' 位':prev===1?'从领涨退至第 '+now+' 位':
   now===1?'上升 '+move+' 位，居首':(move>0?'前进 ':'回落 ')+Math.abs(move)+' 位';
 const activity=before>0?'成交额较前日'+(amount>=before?'增加 ':'减少 ')+Math.abs((amount/before-1)*100).toFixed(1)+'%。':'当日成交额 '+price(amount)+' 亿。';
 const text=mmdd(i-1)+' 收盘排第 '+prev+'，'+mmdd(i)+' 排第 '+now+'。'+activity;
 return {now,prev,move,headline,text};
}
function discrepancy(k,i){
 return Math.abs(row(k,i)[5]-delta(k,i))>.05;
}
function story(){
 const k=st.stock,i=st.at,d=delta(k),r=row(k);
 const {now,headline,text}=insights(k,i);
 const title=st.view==='stock'?'回到轨迹':'查看个股';
 const compare=st.view==='pair';
 const compareButton=compare?'<button id="swap" class="subtle">'+icon('ArrowRightLeft',15)+'互换主次</button>':
 '<button id="pickOther" class="subtle">'+icon('GitCompareArrows',16)+'加入对照</button>';
 const key=k+days[i];
 const warning=discrepancy(k,i);
 return '<div class="detail-top"><span class="eyeline">'+icon('ScanLine',17)+'当日解读</span><button id="method" class="icon" title="数据与计算口径" aria-label="数据与计算口径">'+icon('Info',16)+'</button></div>'+
 '<div class="story-main"><div class="sec-id"><h2>'+name(k)+'</h2><span>'+code(k)+'</span></div>'+
 '<div class="quote"><strong>'+price(r[4])+'</strong><span class="'+color(d)+'">'+pct(d)+'</span></div>'+
 '<div class="spark-block">'+mini(k,true)+'<div><span>'+mmdd(i-15)+'</span><span>收盘价</span><span>'+mmdd(i)+'</span></div></div>'+
 '<div class="ohlc">'+[['开盘',r[1]],['最高',r[2]],['最低',r[3]],['成交额',r[6]]].map(([n,v],j)=>'<div><span>'+n+'</span><b>'+price(v)+(j===3?' 亿':'')+'</b></div>').join('')+'</div>'+
 '<section class="insight"><span class="ruler">'+icon('Activity',16)+interval()+'强弱</span><h3>'+headline+'</h3><p>'+text+'</p>'+
 '<div class="history7">'+Array.from({length:7},(_,j)=>{
   const date=i-6+j;
   return '<button class="rank-chip" data-day="'+date+'" title="'+mmdd(date)+' 第 '+position(k,date)+' 位" aria-label="回到 '+mmdd(date)+' 第 '+position(k,date)+' 位">'+position(k,date)+'</button>';
 }).join('')+'</div></section>'+
 (warning?'<button id="discrepancy" class="diff">'+icon('TriangleAlert',15)+'涨跌幅口径有差异'+icon('ChevronRight',14)+'</button>':'<button id="discrepancy" class="verified">'+icon('Check',15)+'收盘计算与原记录基本一致'+icon('ChevronRight',14)+'</button>')+
 '</div><div class="actions"><div><button id="to-stock" class="subtle">'+icon(st.view==='stock'?'Waypoints':'ChartCandlestick',15)+title+'</button>'+compareButton+
 '</div><button id="capture" class="primary">'+icon('PenLine',16)+(book.has(key)?'查看这天的手记':'记下这一天')+'</button></div>';
}
function pop(title,body){
 stop();
 $('modalTitle').textContent=title;$('inside').innerHTML=body;
 if(!$('modal').open)$('modal').showModal();
 $('modal').scrollTop=0;
}
function method(){
 const k=st.stock,i=st.at,d=delta(k),r=row(k,i),f=discrepancy(k,i);
 pop('数据与计算口径','<h3>'+name(k)+'　'+days[i]+'</h3>'+
 '<div class="audit"><span>上日收盘<b>'+price(row(k,i-1)[4])+'</b></span><span>本日收盘<b>'+price(r[4])+'</b></span></div>'+
 '<div class="audit"><span>按收盘价计算<b class="'+color(d)+'">'+pct(d)+'</b></span><span>原记录涨跌幅<b class="'+color(r[5])+'">'+pct(r[5])+'</b></span></div>'+
 '<p>'+(f?'两者相差 '+Math.abs(d-r[5]).toFixed(2)+' 个百分点。缺少复权及昨收口径资料，无法确定差异原因。':'两者相差不超过 0.05 个百分点。')+'</p>'+
 '<p>图中所有区间涨跌幅都用期末收盘价除以起点收盘价再减一。单日以此前一个交易日为起点。名次仅比较这 9 只股票，同值并列，未另作复权。</p>'+
 '<p>数据来自本地日线样本，覆盖 '+days[0]+' 至 '+days[last]+'。仅演示历史研究，不连接实盘或模型。文字按确定的规则计算。</p>');
}
function editNote(k=st.stock,i=st.at){
 const key=k+days[i],saved=book.get(key);
 const ref=saved?.ref||[days[i],name(k),code(k),'收盘 '+price(row(k,i)[4]),interval()+' '+pct(delta(k,i,st.period)),'观察池第 '+position(k,i)+' 名',discrepancy(k,i)?'原记录与相邻收盘涨跌幅有差异':''].filter(Boolean).join('　');
 pop(saved?'编辑研究手记':'记下这一天','<p class="evidence-ref">'+html(ref)+'</p><form id="journal"><label for="thesis">我的判断</label><textarea rows="4" id="thesis" maxlength="1000" required placeholder="哪一段变化值得继续观察？"></textarea>'+
 '<label for="reverse">什么会推翻判断</label><textarea rows="2" id="reverse" maxlength="500" placeholder="写下下一次要核对的变化"></textarea>'+
 '<p>只在当前页面保留。刷新前可在研究手记中导出。</p><button class="primary">保存在本页</button></form>');
 $('thesis').value=saved?.thesis||'';$('reverse').value=saved?.reverse||'';$('thesis').focus();
 const period=saved?.period||st.period;
 $('journal').onsubmit=e=>{
   e.preventDefault();
   const thesis=$('thesis').value.trim();
   if(!thesis){$('thesis').focus();return}
   book.set(key,{k,i,period,ref,thesis,reverse:$('reverse').value.trim()});
   refreshCount();
   $('modal').close();render();notify('已记下 '+mmdd(i)+' 的判断');
 };
}
function journal(){
 const notes=[...book.values()].reverse();
 if(!notes.length&&!attempts.length){
   pop('研究手记','<h3>哪一天值得回看？</h3><p>记下当前标的和日期。以后点手记，就能回到当时的强弱轨迹。</p><button id="begin" class="primary">记录 '+mmdd(st.at)+' 的'+name(st.stock)+'</button>');
   $('begin').onclick=()=>editNote();return;
 }
 pop('研究手记','<p>当前页面有 '+notes.length+' 条手记、'+attempts.length+' 次练习，刷新后清空。</p>'+oldAttempts()+notes.map((n,j)=>
   '<article><button data-back="'+j+'">'+icon('History')+'回到 '+mmdd(n.i)+'　'+name(n.k)+'</button><p>'+html(n.thesis)+'</p>'+
   (n.reverse?'<p>反证条件　'+html(n.reverse)+'</p>':'')+'<button data-change="'+j+'">编辑</button></article>').join('')+
   '<button id="download" class="primary">'+icon('Download')+'导出手记</button>');
 $('inside').querySelectorAll('[data-back]').forEach(el=>el.onclick=()=>{
   const n=notes[+el.dataset.back];$('modal').close();
   st.period=n.period;st.view='rank';selectStock(n.k,n.i);
 });
 $('inside').querySelectorAll('[data-change]').forEach(el=>el.onclick=()=>{
   const n=notes[+el.dataset.change];editNote(n.k,n.i);
 });
 $('inside').querySelectorAll('[data-trial]').forEach(el=>el.onclick=()=>{
   $('modal').close();st.view='rank';st.period=+el.dataset.window;selectStock(el.dataset.for,+el.dataset.trial);
 });
 $('download').onclick=()=>{
   const txt=attempts.map(({day,k,result})=>days[day]+'　'+name(k)+'　判断次日名次'+result.answer+'，实际'+result.actual+'。').concat(notes.map(n=>n.ref+'\n'+n.thesis+(n.reverse?'\n反证条件　'+n.reverse:''))).join('\n\n');
   const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([txt],{type:'text/plain;charset=UTF-8'}));
   link.download='PGC-研究手记.txt';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1500);
 };
}
function us(){
 pop('美股期权演练','<p>这组历史数据只包含 A 股。没有合约报价，你可以自行设定三个假设值，推演单张合约的买方到期盈亏。</p>'+
  '<select id="side" aria-label="看涨或看跌"><option value="1">看涨 Call</option><option value="-1">看跌 Put</option></select>'+
  ['行权价','每股权利金','到期标的价'].map((t,j)=>'<label for="v'+j+'">'+t+'（美元）</label><input id="v'+j+'" type="number" min="0" placeholder="手动输入">').join('')+
  '<h3 id="output"></h3><p>按每张 100 股换算，未计费用，不写入账户。</p>');
 const calc=()=>{
   const [k,c,p]=[0,1,2].map(j=>$('v'+j).valueAsNumber);
   const pl=(Math.max(0,(p-k)*Number($('side').value))-c)*100;
   $('output').textContent=k>0&&c>0&&p>=0&&Number.isFinite(pl)?'每张到期盈亏　$'+price(pl):'请输入完整假设';
 };
 $('inside').querySelectorAll('input,select').forEach(a=>a.oninput=calc);calc();
}
