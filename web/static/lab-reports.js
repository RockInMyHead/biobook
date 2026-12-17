(() => {
    const root = document.querySelector('.ar');
    const find = sel => root.querySelector(sel);
    find('#ar-choose').onchange = e => location.assign(e.target.value);
    const form = find('.ar-filter');
    const f = form.elements;
    f.end.onchange = () => { f.start.max=f.end.value; };
    f.project.onchange=() => { f.assignee.value=''; f.version.value=''; };
    const reset=find('#ar-all');
    function showGroup(key) {
        const panel = find('#ar-issues');
        if(!panel) return;
        panel.open=true;
        panel.querySelectorAll('tr[data-value]').forEach(tr => tr.hidden=key!==null && tr.dataset.value!==key);
        reset.hidden=key===null;
        panel.scrollIntoView({block:'start',behavior:'smooth'});
    }
    root.querySelectorAll('.ar-group').forEach(el => el.onclick=()=>showGroup(el.dataset.group));
    if(reset) reset.onclick=()=>showGroup(null);
    const box=find('#ar-chart');
    if(!box) return;
    const {kind, labels, series, unit}=JSON.parse(find('#ar-data').textContent);
    const colors=['#4879e8','#21b5c5','#f6a440','#a07be7','#2ab381','#e8728e','#7691ba','#48b9e8'];
    const color=i=>colors[i%colors.length];
    const fmt=v=>v==null?'—':v.toLocaleString('ru-RU',{maximumFractionDigits:3});
    const legend=find('#ar-legend');
    function key(name,i) {
        const span=document.createElement('span'), mark=document.createElement('i');
        mark.style.background=color(i);span.append(mark,document.createTextNode(name));legend.append(span);
    }
    const tip=document.createElement('div');
    tip.className='ar-tip';tip.hidden=true;document.body.append(tip);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    function el(name,attrs,txt) {
        const node=document.createElementNS(svg.namespaceURI,name);
        for(const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
        if(txt!=null) node.textContent=txt;
        svg.append(node);return node;
    }
    const line=(x1,y1,x2,y2,stroke)=>el('line',{x1,y1,x2,y2,stroke});
    const text=(x,y,value,anchor='middle')=>el('text',{x,y,'text-anchor':anchor},value);
    function hover(target,txt) {
        target.addEventListener('pointermove',ev=>{
            tip.textContent=txt;tip.hidden=false;
            tip.style.left=Math.max(6,Math.min(innerWidth-tip.offsetWidth-8, ev.clientX+12))+'px';
            tip.style.top=Math.max(5,Math.min(innerHeight-tip.offsetHeight-8, ev.clientY+12))+'px';
        });
        target.addEventListener('pointerleave',()=>tip.hidden=true);
    }
    window.addEventListener('scroll',()=>tip.hidden=true,{passive:true});
    const n=labels.length;
    const vals=series.map(s=>s[1]);
    if(!n || !vals.some(row=>row.some(v=>v!=null))) {
        box.textContent='За этот период значений нет.';return;
    }
    box.append(svg);
    if(kind==='pie'){
        const sum=vals[0].reduce((a,b)=>a+b,0);
        const length=2*Math.PI*93;
        svg.setAttribute('viewBox','0 0 310 280');
        svg.style.width='100%';
        let offset=0;
        vals[0].forEach((value,i)=>{
            const size=length*value/sum;
            const arc=el('circle',{cx:155,cy:140,r:93,fill:'none',stroke:color(i),'stroke-width':37,
                transform:'rotate(-90 155 140)','stroke-dasharray':Math.max(0,size-1)+' '+length,'stroke-dashoffset':-offset});
            offset+=size;
            const label=labels[i]+' · '+fmt(value)+' ('+fmt(Math.round(1000*value/sum)/10)+'%)';
            hover(arc,label);key(label,i);
            arc.style.cursor='pointer';arc.onclick=()=>{tip.hidden=true;showGroup(labels[i]);};
        });
        text(155,139,fmt(sum)).setAttribute('class','ar-value');text(155,161,'задач');return;
    }
    series.forEach(([s],i)=>key(s,i));
    const stacked=kind==='area'||kind==='stack';
    const peak=vals.reduce((m,r)=>r.reduce((k,v)=>Math.max(k,v||0),m),0);
    const max=stacked?labels.reduce((m,_,i)=>Math.max(m,vals.reduce((s,r)=>s+(r[i]||0),0)),0):peak;
    const step=Math.max(unit==='задач'?1:0.01,Math.ceil(max/4*100)/100);
    const tick=unit==='задач'?Math.ceil(step):step;
    const W=Math.max(540, Math.min(1150,box.clientWidth),Math.min(3800,n*(kind==='bar'&&n<20?68:5)));
    const H=288,L=57,R=W-20,T=18,B=249;
    svg.setAttribute('width',W);svg.setAttribute('height',H);
    const dx=(R-L)/n, x=i=>L+dx*(i+.5), y=v=>B-v/(tick*4)*(B-T);
    for(let i=0;i<5;i++){
        const y0=y(i*tick);
        line(L,y0,R,y0,'var(--b)');text(L-9,y0+4,fmt(i*tick),'end');
    }
    const path=(p,attrs)=>el('path',{d:p,...attrs});
    let base=labels.map(()=>0);
    vals.forEach((v,j)=>{
        if(kind==='area') {
            const total=v.map((val,i)=>base[i]+val);
            const steps=(values)=>values.flatMap((val,i)=>[[L+i*dx,y(val)],[L+(i+1)*dx,y(val)]]);
            path('M'+steps(total).concat(steps(base).reverse()).map(p=>p.join(',')).join('L')+'Z',
                {fill:color(j),opacity:.88});base=total;
        } else if(kind==='line' || kind==='scatter'){
            let p='', last=false;
            v.forEach((a,i)=>{
                if(a!=null) p+=(last?'L':'M')+x(i)+','+y(a);
                last=a!=null;
            });
            if(kind==='line') path(p,{fill:'none',stroke:color(j),'stroke-width':2.6,'stroke-linejoin':'round'});
            if(kind==='scatter'){
                const avg=v.reduce((s,a)=>s+a,0)/n;
                line(L,y(avg),R,y(avg),color(2)).setAttribute('stroke-dasharray','6 5');
                key('Среднее · '+fmt(avg)+' ч',2);
            }
            v.forEach((a,i)=>{if(a!=null)el('circle',{cx:x(i),cy:y(a),r:kind==='scatter'?5:3,fill:color(j),stroke:'var(--paper)','stroke-width':1})});
        } else {
            const width=Math.min(90,dx*.76),part=stacked?width:width/vals.length;
            v.forEach((a,i)=>{
                if(a==null || !a) return;
                const y0=y(base[i]+a);
                el('rect',{x:x(i)-width/2+(stacked?0:j*part),y:y0,width:Math.max(.5,part*.94),height:y(base[i])-y0,rx:Math.min(4,part/5),fill:color(j)});
                if(stacked)base[i]+=a;
            });
        }
    });
    const skip=Math.ceil((labels.some(l=>l.length>9)?120:68)/dx);
    labels.forEach((label,i)=>{
        if(i%skip===0) text(Math.max(70,Math.min(R-32,x(i))),B+25,label.length>15?label.slice(0,14)+'…':label);
        const area=el('rect',{x:L+i*dx,y:T,width:dx,height:B-T,fill:'transparent'});
        hover(area,[label,...series.map(([s,row])=>s+' · '+fmt(row[i]))].join('\n'));
        area.addEventListener('pointerenter',()=>area.setAttribute('fill','#789ccd1a'));
        area.addEventListener('pointerleave',()=>area.setAttribute('fill','transparent'));
        if(find('.ar-group')){area.style.cursor='pointer';area.onclick=()=>{tip.hidden=true;showGroup(label);};}
    });
})();
