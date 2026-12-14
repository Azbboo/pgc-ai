// A private, local replay. The answer is evaluated only after an explicit choice.
let exercise=null;
const attempts=[];
function enterExercise(){
 stop();
 const origin=st.at;
 if(st.at===last)st.at=Math.max(start,last-9);
 exercise={origin,k:st.stock,day:st.at,period:st.period};
 render();
}
function leaveExercise(restore=true){
 if(!exercise)return;
 if(restore)st.at=exercise.origin;
 exercise=null;
 render();
}
function answerExercise(answer){
 if(!exercise || exercise.result)return;
 const {k,day}=exercise;
 const before=position(k,day),after=position(k,day+1);
 const actual=after>before?'下降':after<before?'上升':'不变';
 exercise.result={before,after,actual,answer};
 attempts.push({...exercise});
 st.at=day+1;
 refreshCount();
 render();
}
function refreshCount(){
 const count=book.size+attempts.length;
 $('count').hidden=count===0;
 $('count').textContent=count;
}
function oldAttempts(){
 return attempts.slice().reverse().map(({day,k,period,result})=>'<article><button data-trial="'+day+'" data-for="'+k+'" data-window="'+period+'">'+icon('History')+mmdd(day)+'　'+name(k)+'</button>'+
 '<p>判断次日名次'+result.answer+'，实际'+result.actual+'。第 '+result.before+' 位 → 第 '+result.after+' 位。</p></article>').join('');
}
function exercisePanel(){
 const {k,day,result,origin}=exercise;
 const rank=position(k,day);
 const quit='<button id="exitTest" aria-label="退出练习" title="退出练习">'+icon('X',17)+'</button>';
 const caption='<div class="exercise-title">'+icon('Timer',16)+(result?'已揭晓':'回放练习　·　后续行情已隐藏')+quit+'</div>';
 const choices=['上升','不变','下降'];
 const issue=discrepancy(k,day)||Boolean(result&&discrepancy(k,day+1));
 const pick=choices.map((c,j)=>'<button class="subtle" data-answer="'+c+'" '+(j===0&&rank===1||j===2&&rank===ids.length?'disabled':'')+'>'+c+'</button>').join('');
 const question='<h3>'+mmdd(day)+' 排第 '+rank+'，次日呢？</h3><p>按'+interval()+'收盘涨跌幅在观察池中排名。选定后揭晓下一交易日。</p><div class="choices">'+pick+'</div>';
 const outcome=result?'<h3>'+(result.actual===result.answer?'与判断一致':'与判断不同')+'　'+result.before+' → '+result.after+'</h3>'+
     '<p>'+mmdd(day)+' 判断名次'+result.answer+'，'+mmdd(day+1)+' 实际'+result.actual+'。已记入本页手记。</p>'+
     '<div class="choices"><button id="restore" class="subtle">回到 '+mmdd(origin)+'</button><button class="primary" id="again">'+(st.at===last?'换一天':'继续练习')+'</button></div>':'';
 $('evidence').innerHTML='<div class="exercise-price"><h2>'+name(k)+'</h2><span>'+mmdd(st.at)+'</span><b class="'+color(delta(k))+'">'+price(row(k)[4])+'　'+pct(delta(k))+'</b></div>'+
   '<div class="exercise-spark">'+mini(k,true)+'</div><div class="exercise-box" aria-live="polite">'+caption+(outcome||question)+'</div>'+
   '<button id="discrepancy" class="'+(issue?'diff':'verified')+'">'+icon(issue?'TriangleAlert':'Info',14)+(issue?'涨跌幅口径有差异':'查看计算口径')+icon('ChevronRight',14)+'</button>';
 $('discrepancy').onclick=method;
 $('exitTest').onclick=()=>leaveExercise();
 if(result){
    $('restore').onclick=()=>leaveExercise();
    $('again').onclick=()=>{
      if(st.at===last)st.at=Math.max(start,day-7);
      exercise={origin,k,day:st.at,period:st.period};
      render();
    };
 }else{
   $('evidence').querySelectorAll('[data-answer]').forEach(el=>el.onclick=()=>answerExercise(el.dataset.answer));
 }
 one('.hint').textContent=result?'判断和结果已记入本页手记':'回放暂停，等待判断';
 $('bottomAction').innerHTML='退出练习'+icon('X',15);
 $('bottomAction').onclick=()=>leaveExercise();
}
function lockExercise(){
 const on=Boolean(exercise);
 document.body.classList.toggle('practising',on);
 for(const el of document.querySelectorAll('#pool,footer,#surface,#canvasHead,#mobile-pool,nav,.exchange,#logbook')){
   el.inert=on;
 }
}
