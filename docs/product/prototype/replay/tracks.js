// Each ribbon connects consecutive ranks. There is no interpolated observation between dates.
let previousFrame=null;
function drawTracks(el) {
 const w=el.clientWidth,h=el.clientHeight;
 const tight=w<560,small=w<440;
 const n=small?5:7;
 const daysShown=Array.from({length:n},(_,j)=>st.at-n+1+j);
 const x=d3.scalePoint().domain(daysShown).range([small?26:42,w-(small?86:tight?109:146)]);
 const top=small?34:44, gap=(h-top-8)/ids.length;
 const animate=!matchMedia('(prefers-reduced-motion: reduce)').matches;
 const advance=animate&&previousFrame?.w===w&&previousFrame?.h===h&&previousFrame?.period===st.period&&previousFrame?.at===st.at-1;
 const spotlight=animate&&previousFrame?.selected!==st.stock;
 previousFrame={at:st.at,period:st.period,w,h,selected:st.stock};
 const y=d3.scalePoint().domain(d3.range(1,10)).range([top+gap/2,top+gap*8.5]);
 const end=x(st.at);
 const svg=d3.create('svg').attr('width',w).attr('height',h).attr('class','tracks')
  .attr('viewBox',[0,0,w,h]).attr('aria-label',interval()+'收盘涨跌幅在观察池中的名次变化，第 1 名在上方。');
 const defs=svg.append('defs');
 const ramp=(id,a,b)=>{
   const g=defs.append('linearGradient').attr('id',id);
   g.append('stop').attr('stop-color',a);
   g.append('stop').attr('offset','100%').attr('stop-color',b);
 };
 const bright=st.skin==='light';
 ramp('highlight',bright?'#286ab5':'#5cd5fc',bright?'#8334c7':'#dd9bff');
 if(advance)defs.append('clipPath').attr('id','film').append('rect')
   .attr('x',x(daysShown[0])-14).attr('width',end-x(daysShown[0])+28).attr('height',h);
 const backdrop=defs.append('radialGradient').attr('id','lake');
 backdrop.append('stop').attr('stop-color',bright?'#7661d4':'#6e57d8').attr('stop-opacity',bright?.12:.2);
 backdrop.append('stop').attr('offset',1).attr('stop-color','#7064dc').attr('stop-opacity',0);
 svg.append('ellipse').attr('pointer-events','none').attr('cx',w*.55).attr('cy',h*.46).attr('rx',w*.62).attr('ry',h*.63).attr('fill','url(#lake)');
 const lines=svg.append('g');
 for(const i of daysShown){
   const group=lines.append('g').attr('transform','translate('+x(i)+',0)').attr('class','column');
   group.append('rect').attr('x',-x.step()/2).attr('width',x.step()).attr('height',h).attr('fill','transparent');
   group.append('line').attr('x1',0).attr('x2',0).attr('y1',top-3).attr('y2',h-7).attr('stroke','var(--line)').attr('stroke-dasharray','3 5');
   group.append('text').attr('y',small?18:22).attr('text-anchor','middle').text(mmdd(i))
      .attr('class',i===st.at?'isnow':'');
   group.on('click',()=>seek(i));
 }
 for (let j=1;j<=9;j++)svg.append('text').attr('x',small?0:5).attr('y',y(j)+4).attr('class','row-number').text(j);
 const order=orderAt(st.at);
 const groups=new Map();
 const weight=Math.min(10,Math.max(4,gap*.145));
 const lanes=new Map(daysShown.map(i=>[i,orderAt(i)]));
 const lane=(k,i)=>(lanes.get(i)??orderAt(i)).indexOf(k)+1;
 const path=d3.line().curve(d3.curveBumpX).x(d=>x(d.i)).y(d=>y(d.lane));
 const tip=document.createElement('div');tip.className='hoverTip';tip.hidden=true;
 let hot=st.stock;
 const present=k=>{
   if(!groups.has(k))return;
   groups.forEach((g,s)=>{
    g.classed('chosen',s===k).classed('secondary',s===st.other&&st.view==='pair');
    g.select('.river').attr('stroke',s===k?'url(#highlight)':swatches[st.skin][ids.indexOf(s)])
     .attr('stroke-width',s===k?weight*1.34:weight);
    g.selectAll('.knot').attr('r',s===k?Math.min(12,gap*.30):Math.min(2.8,weight*.31));
   });
   groups.get(k).raise();
   hot=k;
 };
 order.forEach(k=>{
   const pts=daysShown.map(i=>({i,r:position(k,i),lane:lane(k,i)}));
   const d=advance?d3.line().curve(d3.curveBumpX).x(p=>x(p.i)??x(daysShown[0])-x.step()).y(p=>y(p.lane))(
     [{i:daysShown[0]-1,lane:lane(k,daysShown[0]-1)},...pts]):path(pts);
   const g=svg.append('g').attr('class','trace').attr('data-for',k);
   groups.set(k,g);
   const clip=g.append('g');
   const strand=clip.append('g');
   if(advance){
     clip.attr('clip-path','url(#film)');
     const slide=strand.node().animate([{transform:'translateX('+x.step()+'px)'},{transform:'translateX(0px)'}],
       {duration:300,easing:'cubic-bezier(.18,.72,.34,1)'});
     slide.onfinish=()=>{
       strand.selectAll('path').attr('d',path(pts));
       clip.attr('clip-path',null);
     };
   }
   const ribbon=kind=>strand.append('path').attr('d',d).attr('fill','none').attr('class',kind).attr('stroke-linecap','round');
   ribbon('undercut').attr('stroke','var(--panel)').attr('stroke-width',weight+3);
   ribbon('halo').attr('stroke','url(#highlight)').attr('stroke-width',weight*2.5);
   const river=ribbon('river');
   if(spotlight&&!advance&&k===st.stock){
     river.attr('pathLength',1);
     river.node().animate([{strokeDasharray:'1',strokeDashoffset:1},{strokeDasharray:'1',strokeDashoffset:0}],
        {duration:480,easing:'cubic-bezier(.42,0,.16,1)'});
   }
   ribbon('catch').attr('stroke','transparent').attr('stroke-width',Math.max(18,weight*1.65));
   for(const p of pts){
     const dot=strand.append('g').attr('transform','translate('+x(p.i)+','+y(p.lane)+')');
     dot.append('circle').attr('class','knot');
     dot.append('text').attr('text-anchor','middle').attr('dy','.36em').attr('class','dot-rank').text(p.r);
   }
   const lastPoint=pts[n-1];
   const py=y(lastPoint.lane);
   const tied=order.some(s=>s!==k&&position(s)===lastPoint.r);
   const label=g.append('g').attr('transform','translate('+(end+(small?15:23))+','+py+')');
   if(advance) label.node().animate([{transform:'translate('+(end+(small?15:23))+'px,'+y(pts[n-2].lane)+'px)'},{transform:'translate('+(end+(small?15:23))+'px,'+py+'px)'}],{duration:300,easing:'cubic-bezier(.18,.72,.34,1)'});
   label.append('rect').attr('x',-6).attr('y',-gap*.44).attr('width',w-end-12).attr('height',gap*.88).attr('fill','transparent');
   label.append('text').attr('class','end-label').attr('y',-2).text(name(k));
   const dlt=delta(k,st.at,st.period);
   label.append('text').attr('y',small?12:16).attr('class','end-value').attr('fill',ink(dlt)).text(tied?'并'+lastPoint.r+' '+pct(dlt,1):pct(dlt));
   const change=position(k,st.at-1)-lastPoint.r;
   if(!tight){
     label.append('text').attr('x',w-end-32).attr('text-anchor','end').attr('y',4).attr('class','lift')
        .text(change?(change>0?'↑ ':'↓ ')+Math.abs(change):'—');
   }
   const near=e=>{
     const [mx]=d3.pointer(e,svg.node());
     return daysShown[d3.leastIndex(daysShown,i=>Math.abs(mx-x(i)))];
   };
   g.on('pointerenter',e=>{if(e.pointerType==='mouse'&&!playing)present(k);});
   g.on('pointermove',e=>{
      if(e.pointerType!=='mouse'||playing)return;
      const i=near(e);
      const [mx,my]=d3.pointer(e,svg.node());
      if(mx>end+16){tip.hidden=true;return}
      tip.innerHTML='<div>'+name(k)+'<span>'+mmdd(i)+'</span></div><strong>第 '+position(k,i)+' 名</strong><em class="'+color(delta(k,i,st.period))+'">'+pct(delta(k,i,st.period))+'</em>';
      tip.hidden=false;
      tip.style.left=Math.min(w-174,Math.max(0,mx-82))+'px';
      tip.style.top=(my<94?my+23:my-87)+'px';
   });
   g.on('pointerleave',()=>{tip.hidden=true;});
   g.on('click',e=>{
      if(e.shiftKey){compareWith(k);return}
      const i=near(e);
      if(k===st.stock && i===st.at){view('stock');return}
      selectStock(k,i);
   });
 });
 svg.on('pointermove',e=>{if(hot!==st.stock&&!e.target.closest('.trace'))present(st.stock)});
 svg.on('pointerleave',()=>{if(hot!==st.stock)present(st.stock);tip.hidden=true});
 present(st.stock);
 el.append(svg.node(),tip);
 return ()=>{svg.node().getAnimations({subtree:true}).forEach(a=>a.cancel());svg.remove();tip.remove()};
}
