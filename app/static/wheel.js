// /wheel/ drawing: six looks for the same data. STYLE is chosen in the page; ?gallery=1 shows all six.
const $=s=>document.querySelector(s), ESPN={LA:'lar',WAS:'wsh'};
let D=null, sortKey='LB', team='', STYLE='broadcast', MODE='dark';
try{MODE=localStorage.getItem('wheelMode')||'dark'}catch(e){}
const logo=t=>'https://a.espncdn.com/i/teamlogos/nfl/500/'+(ESPN[t]||t.toLowerCase())+'.png';
const mix=(stops,f)=>{const n=stops.length-1,i=Math.min(n-1,Math.floor(f*n)),t=f*n-i;
  return 'rgb('+stops[i].map((v,j)=>Math.round(v+(stops[i+1][j]-v)*t)).join(',')+')'};
const frac=(r,n)=>(r-1)/Math.max(1,n-1);
const fmt=(k,v)=>v==null?'–':k==='p2s'?v.toFixed(1)+'%':v.toFixed(1);
const short=(k,v)=>v==null?'–':v.toFixed(k==='p2s'||k==='pass_block'?0:1);
const ordinal=n=>n+((n%100>10&&n%100<14)?'th':['th','st','nd','rd'][n%10]||'th');
const tier=(r,n)=>r<=Math.round(n/3)?0:r<=Math.round(2*n/3)?1:2;

const STYLES={
 poster:{name:'1 · Poster',bg:'#14183a',card:'#fffaf0',ink:'#14183a',font:'"Arial Black",Impact,sans-serif',
   color:(r,n)=>mix([[0,135,62],[140,205,70],[255,214,10],[255,122,0],[214,18,45]],frac(r,n)),num:'#fff',halo:'#14183a'},
 neon:{name:'2 · Neon',bg:'#000',card:'#05010f',ink:'#f4f7ff',font:'"Segoe UI",sans-serif',glow:true,
   color:(r,n)=>mix([[57,255,20],[0,240,255],[120,80,255],[255,0,200],[255,30,60]],frac(r,n)),num:'#000',halo:'#fff'},
 broadcast:{name:'3 · Broadcast',bg:'#0a3cc9',card:'#ffffff',ink:'#0b0b0b',font:'Arial,Helvetica,sans-serif',
   color:(r,n)=>['#12a418','#ffd400','#e3000f'][tier(r,n)],num:(r,n)=>tier(r,n)===1?'#000':'#fff'},
 watercolor:{name:'4 · Watercolor',bg:'#e9e1d0',card:'#fbf7ee',ink:'#2b2a4a',font:'Georgia,"Times New Roman",serif',wash:true,
   color:(r,n)=>mix([[0,128,128],[72,170,90],[238,190,40],[232,110,50],[180,40,110]],frac(r,n)),num:'#1d1b33',halo:'#fbf7ee'},
 rose:{name:'5 · Petals',bg:'#1b0b3b',card:'#220f4a',ink:'#fff',font:'"Trebuchet MS",sans-serif',petal:['#ff2e63','#ff9f1c','#ffe600','#2ee66b','#19c8ff','#b45cff'],num:'#fff',halo:'#220f4a'},
 grid:{name:'6 · Big board',bg:'#101010',card:'#ffffff',ink:'#111',font:'"Arial Narrow","Segoe UI",sans-serif',
   color:(r,n)=>mix([[0,150,70],[170,215,40],[255,205,0],[255,110,0],[205,0,40]],frac(r,n)),num:'#fff',halo:'#111'}
};

const pt=(r,a)=>[600+r*Math.sin(a*Math.PI/180),600-r*Math.cos(a*Math.PI/180)];
function arc(r0,r1,a0,a1){const p=[pt(r1,a0),pt(r1,a1),pt(r0,a1),pt(r0,a0)].map(q=>q.map(v=>v.toFixed(2)).join(' '));
  return 'M'+p[0]+'A'+r1+' '+r1+' 0 0 1 '+p[1]+'L'+p[2]+'A'+r0+' '+r0+' 0 0 0 '+p[3]+'Z'}
const txt=(x,y,s,size,fill,extra)=>'<text x="'+x+'" y="'+y+'" text-anchor="middle" dominant-baseline="central" font-size="'+size+'" font-weight="800" fill="'+fill+'" '+(extra||'')+'>'+s+'</text>';
const halo=c=>c?'stroke="'+c+'" stroke-width="3" paint-order="stroke"':'';
const sorted=()=>Object.keys(D.teams).sort((a,b)=>(D.teams[b].ranks[sortKey]||99)-(D.teams[a].ranks[sortKey]||99)||a.localeCompare(b));
const span=w=>w.length===1?'week '+w[0]:(w[w.length-1]-w[0]+1===w.length?'weeks '+w[0]+'–'+w[w.length-1]:'weeks '+w.join(', '));

function wheelSVG(key){
  const S=STYLES[key], n=Object.keys(D.teams).length, m=D.metrics, k=m.find(x=>x.key===sortKey), opp=D.opponents[team];
  const gap=52, step=(360-gap)/n, R0=235, W=47, out=R0+W*m.length;
  let s='<svg class="wheel" viewBox="0 0 1200 1200" style="font-family:'+S.font.replace(/"/g,"'")+'">';
  s+='<defs><filter id="glow-'+key+'" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'+
     '<filter id="wash-'+key+'" x="-20%" y="-20%" width="140%" height="140%"><feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves="4" seed="7" result="t"/><feDisplacementMap in="SourceGraphic" in2="t" scale="16" xChannelSelector="R" yChannelSelector="G"/><feGaussianBlur stdDeviation="0.8"/></filter>'+
     '<filter id="paper-'+key+'"><feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves="3"/><feColorMatrix values="0 0 0 0 .45  0 0 0 0 .38  0 0 0 0 .25  0 0 0 .22 0"/></filter></defs>';
  s+='<rect width="1200" height="1200" rx="24" fill="'+S.card+'"/>';
  if(S.wash)s+='<rect width="1200" height="1200" filter="url(#paper-'+key+')"/>';
  sorted().forEach((t,i)=>{
    const a0=gap/2+i*step, a1=a0+step, mid=a0+step/2, T=D.teams[t], rk=T.ranks[sortKey];
    s+='<g class="spoke" data-t="'+t+'" opacity="'+(opp&&opp!==t?.6:1)+'">';
    const num=r=>typeof S.num==='function'?S.num(r,n):S.num;
    if(!S.petal){const c=rk?S.color(rk,n):'#888';
      s+='<path d="'+arc(203,R0-3,a0,a1)+'" fill="'+c+'" stroke="'+S.card+'" stroke-width="2"/>'+txt(...pt(218,mid),rk||'–',14,num(rk),halo(S.halo))}
    else s+=txt(...pt(218,mid),rk||'–',14,S.ink);
    m.forEach((c,j)=>{const r1=out-j*W, r0=r1-W, r=T.ranks[c.key], v=T.values[c.key];
      s+='<g><title>'+t+' · '+c.label+': '+fmt(c.key,v)+(r?' ('+ordinal(r)+')':'')+(c.key==='p2s'&&T.qb?' · '+T.qb:'')+'</title>';
      if(S.petal){const f=r?1-frac(r,n):0;
        s+='<path d="'+arc(r0+1,r1-1,a0+.4,a1-.4)+'" fill="'+S.petal[j]+'" opacity=".16"/><path d="'+arc(r0+1,r0+3+f*(W-4),a0+.4,a1-.4)+'" fill="'+S.petal[j]+'"/>'}
      else if(S.wash){const col=r?S.color(r,n):'#999';
        s+='<g filter="url(#wash-'+key+')" style="mix-blend-mode:multiply"><path d="'+arc(r0-2,r1+2,a0-.6,a1+.6)+'" fill="'+col+'" opacity=".85"/><path d="'+arc(r0+7,r1-7,a0+1.5,a1-1.5)+'" fill="'+col+'" opacity=".7"/></g>'}
      else s+='<path d="'+arc(r0,r1,a0,a1)+'" fill="'+(r?S.color(r,n):'#999')+'" stroke="'+S.card+'" stroke-width="'+(S.glow?5:2.5)+'"'+(S.glow?' filter="url(#glow-'+key+')"':'')+'/>';
      s+=txt(...pt((r0+r1)/2,mid),short(c.key,v),15,num(r),halo(S.halo))+'</g>'});
    const [x,y]=pt(out+34,mid);
    s+='<circle cx="'+x+'" cy="'+y+'" r="28" fill="#fff" stroke="'+(opp===t?'#ff007a':rk&&S.color?S.color(rk,n):S.ink)+'" stroke-width="'+(opp===t?7:3.5)+'"/><image href="'+logo(t)+'" x="'+(x-23)+'" y="'+(y-23)+'" width="46" height="46"/></g>';
  });
  m.forEach((c,j)=>{s+=txt(600,600-(out-j*W-W/2),c.label,16,S.petal?S.petal[j]:S.ink,halo(S.card))});
  s+=txt(600,534,D.season+' · '+span(D.weeks),17,S.ink)+txt(600,578,k.label,46,S.ink)+txt(600,626,'offense faced, ordered by this ring',17,S.ink)+
     txt(600,662,'clockwise '+ordinal(n)+' → 1st',17,S.ink)+txt(600,688,'1st = best for IDPs',17,S.ink)+
     (S.petal?txt(600,714,'longer petal = better matchup',17,S.ink):'');
  return s+'</svg>';
}

function boardHTML(key){
  const S=STYLES[key], n=Object.keys(D.teams).length, opp=D.opponents[team];
  let h='<div style="background:'+S.card+';color:'+S.ink+';border-radius:14px;padding:14px;font-family:'+S.font.replace(/"/g,"'")+'"><div style="font-size:22px;font-weight:900;margin-bottom:8px">IDP MATCHUP BOARD · '+D.season+' '+span(D.weeks)+'</div>'+
    '<table style="width:100%;border-collapse:separate;border-spacing:3px;font-size:15px;font-weight:800;text-align:center"><tr><th></th>'+D.metrics.map(c=>'<th style="font-size:13px">'+c.label+'</th>').join('')+'</tr>';
  sorted().reverse().forEach(t=>{const T=D.teams[t];
    h+='<tr class="spoke" data-t="'+t+'" style="opacity:'+(opp&&opp!==t?.6:1)+'"><td style="text-align:left;white-space:nowrap;color:#111"><img src="'+logo(t)+'" width="28" height="28" style="vertical-align:middle"> '+t+'</td>'+
      D.metrics.map(c=>{const r=T.ranks[c.key];return '<td style="background:'+(r?S.color(r,n):'#999')+';color:#fff;text-shadow:0 0 3px #000,0 0 3px #000;padding:5px;border-radius:4px">'+fmt(c.key,T.values[c.key])+' <small>'+(r||'')+'</small></td>'}).join('')+'</tr>'});
  return h+'</table></div>';
}
// light/dark: the page colours follow MODE, and so does the Broadcast card
function setMode(m){MODE=m;try{localStorage.setItem('wheelMode',m)}catch(e){}
  document.body.classList.toggle('wh-light',m==='light');
  Object.assign(STYLES.broadcast,m==='light'?{card:'#ffffff',ink:'#0b0b0b',bg:'#0a3cc9'}:{card:'#11141d',ink:'#ffffff',bg:'#06206e'});
  const b=$('#mode'); if(b){b.textContent=m==='light'?'☀ Light':'☾ Dark';b.setAttribute('aria-checked',m==='light')}}
const render=key=>key==='grid'?boardHTML(key):wheelSVG(key);

function spark(vals,color){
  const have=vals.filter(v=>v!=null); if(!have.length)return '–';
  const lo=Math.min(...have), hi=Math.max(...have), x=i=>vals.length===1?110:6+i*208/(vals.length-1), y=v=>hi===lo?22:38-(v-lo)/(hi-lo)*32;
  let s='<svg viewBox="0 0 220 44" width="100%" height="44">', prev=null;
  vals.forEach((v,i)=>{if(v==null)return;const p=[x(i),y(v)];if(prev)s+='<line x1="'+prev[0]+'" y1="'+prev[1]+'" x2="'+p[0]+'" y2="'+p[1]+'" stroke="'+color+'" stroke-width="3"/>';
    s+='<circle cx="'+p[0]+'" cy="'+p[1]+'" r="4" fill="'+color+'"><title>week '+D.weeks[i]+': '+v.toFixed(1)+'</title></circle>';prev=p});
  return s+'</svg>';
}
// later half of the selected weeks against the earlier half; byes are skipped
function change(vals){const v=vals.filter(x=>x!=null);if(v.length<2)return null;const h=Math.floor(v.length/2),avg=a=>a.reduce((s,x)=>s+x,0)/a.length;return avg(v.slice(-h))-avg(v.slice(0,h))}

function side(){
  const n=Object.keys(D.teams).length, opp=D.opponents[team]; let h='';
  if(team){h+='<div class="wh-card">';
    if(opp&&D.teams[opp]){const T=D.teams[opp];
      h+='<h3>'+team+' IDPs vs '+opp+' · week '+D.matchup+'</h3>'+D.metrics.map(c=>{const r=T.ranks[c.key], col=!r?'#888':['#12a418','#e0a800','#e3000f'][tier(r,n)], d=change(T.trend[c.key]);
        // for blocking, a falling grade is what helps the defender
        const good=d==null||Math.abs(d)<.05?null:(c.key==='pass_block'?d<0:d>0);
        return '<div class="wh-row" title="'+c.help+'"><div>'+c.label+(c.key==='p2s'&&T.qb?'<br><small title="listed starter; dropbacks in the selected weeks">'+T.qb+' · '+T.qb_dropbacks+' db</small>':'')+'</div><div><div class="wh-track"><div class="wh-fill" style="width:'+(r?100*(n-r+1)/n:0)+'%;background:'+col+'"></div><span class="wh-num">'+fmt(c.key,T.values[c.key])+(r?' ('+ordinal(r)+')':'')+'</span></div>'+
          (D.weeks.length>1?'<div class="wh-trend">'+spark(T.trend[c.key],col)+'<small style="color:'+(good==null?'inherit':good?'var(--good)':'var(--bad)')+'">'+(d==null?'':(d>0?'▲ ':'▼ ')+Math.abs(d).toFixed(1)+(good==null?' flat':good?' better':' worse'))+'</small></div>':'')+'</div></div>'}).join('')+
        '<small>Trend: later half of the selected weeks against the earlier half. Green 1st–11th, yellow 12th–21st, red 22nd–'+ordinal(n)+'.</small>'}
    else h+='<h3>'+team+' has no game in week '+D.matchup+'</h3>';
    h+='</div>'}
  const best=sorted().reverse().filter(t=>D.teams[t].ranks[sortKey]).slice(0,3);
  h+='<div class="wh-card" style="margin-top:14px"><h3>Best matchups: '+D.metrics.find(x=>x.key===sortKey).label+'</h3>'+best.map(t=>{const d=Object.keys(D.opponents).find(x=>D.opponents[x]===t);
    return '<p style="margin-top:8px"><b>'+t+'</b> '+fmt(sortKey,D.teams[t].values[sortKey])+' · '+(d?d+' IDPs get them in week '+D.matchup:'no game in week '+D.matchup)+'</p>'+(D.weeks.length>1?spark(D.teams[t].trend[sortKey],'#19c8ff'):'')}).join('')+
    '<p style="margin-top:12px"><small>'+D.season+' regular season, '+span(D.weeks)+'. Tackles and grades: PFF.</small></p></div>';
  $('#side').innerHTML=h;
}

// the wheel takes the height left under the controls, but leaves the side panel room
function fit(){
  const g=$('.wh-grid'), w=g.clientWidth, narrow=window.innerWidth<=820;
  const h=window.innerHeight-(g.getBoundingClientRect().top+window.scrollY)-24;
  g.style.setProperty('--fit',Math.floor(narrow?w-12:Math.max(360,Math.min(h,w-310)))+'px');
}

// PNG of what is on screen: title, the wheel, and the picked team's matchup bars. Logos are inlined first,
// because an SVG drawn to a canvas cannot load anything itself.
const logoData={};
async function inlineLogo(url){
  if(!(url in logoData))logoData[url]=await fetch(url).then(r=>{if(!r.ok)throw 0;return r.blob()})
    .then(b=>new Promise(res=>{const f=new FileReader();f.onload=()=>res(f.result);f.readAsDataURL(b)})).catch(()=>null);
  return logoData[url];
}
async function exportPNG(){
  const S=STYLES[STYLE].petal||STYLE==='grid'?STYLES.broadcast:STYLES[STYLE], key=S===STYLES[STYLE]?STYLE:'broadcast';
  const n=Object.keys(D.teams).length, opp=D.opponents[team], T=opp&&D.teams[opp], W=T?1760:1200, H=1270;
  const box=document.createElement('div'); box.innerHTML=wheelSVG(key);
  const wheel=box.firstChild; wheel.setAttribute('y','70'); wheel.setAttribute('width','1200'); wheel.setAttribute('height','1200');
  let failed=0;
  await Promise.all([...wheel.querySelectorAll('image')].map(async im=>{const d=await inlineLogo(im.getAttribute('href'));
    if(d)im.setAttribute('href',d);else{failed++;const t=document.createElementNS('http://www.w3.org/2000/svg','text');
      t.setAttribute('x',+im.getAttribute('x')+23);t.setAttribute('y',+im.getAttribute('y')+28);t.setAttribute('text-anchor','middle');
      t.setAttribute('font-size','15');t.setAttribute('fill','#000');t.textContent=im.closest('.spoke').dataset.t;im.replaceWith(t)}}));
  const left=(x,y,s,size,fill)=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" font-weight="800" fill="'+fill+'">'+s+'</text>';
  let s='<svg xmlns="http://www.w3.org/2000/svg" width="'+W+'" height="'+H+'" style="font-family:Arial,Helvetica,sans-serif"><rect width="'+W+'" height="'+H+'" fill="'+S.card+'"/>'+
    left(32,48,'IDP MATCHUP WHEEL · '+D.season+' week '+D.matchup+' · data '+span(D.weeks),30,S.ink)+new XMLSerializer().serializeToString(wheel);
  if(T){s+=left(1215,200,team+' IDPs vs '+opp,34,S.ink);
    D.metrics.forEach((c,j)=>{const r=T.ranks[c.key], y=270+j*110, col=!r?'#888':['#12a418','#e0a800','#e3000f'][tier(r,n)];
      s+=left(1215,y,c.label+(c.key==='p2s'&&T.qb?' · '+T.qb:''),21,S.ink)+'<rect x="1215" y="'+(y+14)+'" width="'+(r?500*(n-r+1)/n:0)+'" height="44" rx="5" fill="'+col+'"/>'+
        '<text x="1227" y="'+(y+44)+'" font-size="23" font-weight="800" fill="#fff" stroke="#000" stroke-width="3" paint-order="stroke">'+fmt(c.key,T.values[c.key])+(r?' ('+ordinal(r)+')':'')+'</text>'});
    s+=left(1215,950,'Bar length = matchup rank; 1st is best for IDPs.',19,S.ink)}
  s+=left(32,H-12,'Tackles and grades: PFF',16,S.ink)+'</svg>';
  const url=URL.createObjectURL(new Blob([s],{type:'image/svg+xml'}));
  const img=new Image(); await new Promise((res,rej)=>{img.onload=res;img.onerror=rej;img.src=url});
  const cv=document.createElement('canvas'); cv.width=W; cv.height=H; cv.getContext('2d').drawImage(img,0,0); URL.revokeObjectURL(url);
  const a=document.createElement('a'); a.download='idp_wheel_'+D.season+'_wk'+D.matchup+(T?'_'+team:'')+'.png';
  a.href=cv.toDataURL('image/png'); document.body.appendChild(a); a.click(); a.remove();
  return {name:a.download,bytes:a.href.length,logosMissing:failed,dataUrl:a.href};
}

function draw(){
  fit();
  const gallery=window.WHEEL_GALLERY||new URLSearchParams(location.search).has('gallery');
  if(gallery){
    $('#wheel').innerHTML=Object.keys(STYLES).map(k=>'<div class="wh-ex" style="background:'+STYLES[k].bg+'">'+(window.WHEEL_GALLERY?'<a>'+STYLES[k].name+'</a>':'<a href="?style='+k+'">'+STYLES[k].name+' — open</a>')+''+render(k)+'</div>').join('');
    $('#wheel').classList.add('wh-gallery'); $('#side').style.display='none';
  }else $('#wheel').innerHTML='<div class="wh-ex" style="background:'+STYLES[STYLE].bg+'">'+render(STYLE)+'</div>';
  document.querySelectorAll('#wheel .spoke').forEach(g=>g.onclick=()=>{const d=Object.keys(D.opponents).find(x=>D.opponents[x]===g.dataset.t);if(d){team=d;$('#team').value=d;draw()}});
  if(!gallery)side();
}

function controls(){
  const opt=(v,l,sel)=>'<option value="'+v+'"'+(String(v)===String(sel)?' selected':'')+'>'+l+'</option>';
  $('#season').innerHTML=D.seasons.map(y=>opt(y,y,D.season)).join('');
  $('#matchup').innerHTML=Array.from({length:D.last_week},(_,i)=>i+1).map(w=>opt(w,w,D.matchup)).join('');
  if(!D.teams[team])team='';
  $('#team').innerHTML=opt('','All teams',team)+Object.keys(D.teams).sort().map(t=>opt(t,t,team)).join('');
  $('#sort').innerHTML=D.metrics.map(c=>opt(c.key,c.label,sortKey)).join('');
  $('#weeks').innerHTML=D.loaded.map(w=>'<button data-w="'+w+'" class="'+(D.weeks.includes(w)?'on':'')+'">'+w+'</button>').join('')+
    '<button data-set="all">All</button><button data-set="4">Last 4</button><button data-set="6">Last 6</button>';
  $('#weeks').querySelectorAll('button').forEach(b=>b.onclick=()=>{
    const set=b.dataset.set; let w;
    if(set)w=set==='all'?D.loaded:D.loaded.slice(-Number(set));
    else{const v=Number(b.dataset.w);w=D.weeks.includes(v)?D.weeks.filter(x=>x!==v):D.weeks.concat(v).sort((a,c)=>a-c);if(!w.length)return}
    load(D.season,w,D.matchup)});
}
async function load(season,weeks,matchup){
  const q=new URLSearchParams(); if(season)q.set('season',season); if(weeks)q.set('weeks',weeks.join(',')); if(matchup)q.set('matchup',matchup);
  D=window.WHEEL_DATA||await (await fetch('/api/wheel/data?'+q)).json();
  if(D.error){$('#wheel').textContent=D.error;return}
  controls(); draw();
}
function start(){
  window.addEventListener('resize',fit); $('#png').onclick=()=>exportPNG().catch(e=>alert('PNG export failed: '+(e&&e.message||e)));
  setMode(MODE); $('#mode').onclick=()=>{setMode(MODE==='light'?'dark':'light');draw()};
  const s=new URLSearchParams(location.search).get('style'); if(STYLES[s])STYLE=s;
  $('#season').onchange=e=>load(e.target.value);
  $('#matchup').onchange=e=>load(D.season,D.weeks,e.target.value);
  $('#team').onchange=e=>{team=e.target.value;draw()};
  $('#sort').onchange=e=>{sortKey=e.target.value;draw()};
  load();
}
