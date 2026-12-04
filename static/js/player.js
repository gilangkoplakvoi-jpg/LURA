/* LURA - pemutar: dua mesin (audio langsung / YouTube embed), acak/ulangi, antrean & lirik */
let player=null,ready=false,queue=[],qi=-1;
let shuffle=false,repeat=0,hist=[],played=new Set(),errCount=0,lyricsId=null;
const SRC_MODES=['auto','embed','aud'];
const SRC_LABEL={auto:'otomatis (mulai cepat via YouTube, lalu pindah ke audio langsung)',embed:'pemutar YouTube saja',aud:'audio langsung saja (mulai lebih lambat)'};
let caps={ytdlp:false},srcPref=(v=>SRC_MODES.includes(v)?v:'auto')(load_('lura_src2','auto'));
let engine=null,triedAud=false,triedYt=false,wantYt=false,audReady=false,audFailed=false;
const aud=$('#aud');aud.volume=.8;

api('capabilities').then(c=>{caps=c;paintSrc()}).catch(()=>{});

/* --- mesin YouTube (IFrame) --- */
const tag=document.createElement('script');tag.src='https://www.youtube.com/iframe_api';document.head.appendChild(tag);
window.onYouTubeIframeAPIReady=()=>{
  player=new YT.Player('yt',{width:'320',height:'180',playerVars:{playsinline:1,rel:0,controls:1},events:{
    onReady:()=>{ready=true;player.setVolume(+$('#vol').value);if(wantYt)playYt()},
    onStateChange:e=>{
      if(engine!=='yt')return;
      const playing=e.data===YT.PlayerState.PLAYING;
      if(playing){errCount=0;setLoading(false)}
      if(e.data===YT.PlayerState.ENDED)onEnded();
      setPlayIcon(playing);
    },
    onError:()=>{if(engine==='yt')playFail()}
  }});
};
function playYt(){
  const t=queue[qi];if(!t)return;
  if(!ready){wantYt=true;return}
  wantYt=false;player.loadVideoById(t.videoId);
}

/* --- mesin audio langsung (lewat backend + yt-dlp) --- */
let loadTimer=null,loadStart=0,loadMsg='Memuat…';
function setLoading(v,msg){
  const pp=$('#pp'),t=queue[qi];
  pp.classList.toggle('loading',v);
  clearInterval(loadTimer);
  if(!v){loadStart=0;if(t)$('#npArtist').textContent=t.artist;return}
  if(msg)loadMsg=msg;
  if(!loadStart)loadStart=Date.now();
  const paint=()=>{ // tampilkan tahap + detik berjalan supaya jelas apa yang ditunggu
    const s=Math.floor((Date.now()-loadStart)/1000),el=$('#npArtist');
    el.textContent=loadMsg+(s>=2?' '+s+' dtk':'');
    if(s===20)toast('Lama? Coba ganti sumber lewat ikon headphone, atau buka /api/diag');
  };
  paint();loadTimer=setInterval(paint,500);
}
function warm(id){ // siapkan audio lagu yang kemungkinan besar diputar (mis. lagu pertama di album)
  if(caps.ytdlp&&srcPref!=='embed'&&id)fetch('/api/prefetch/'+encodeURIComponent(id)).catch(()=>{});
}
let prefetchedFor=-1;
function prefetchNext(){ // siapkan lagu berikutnya di server supaya pindah lagu terasa instan
  if(!caps.ytdlp||srcPref==='embed'||shuffle)return;
  const n=queue[qi+1];if(n&&n.videoId)fetch('/api/prefetch/'+encodeURIComponent(n.videoId)).catch(()=>{});
}
aud.onplaying=()=>{
  if(engine!=='aud')return;
  errCount=0;lastAudErr='';setPlayIcon(true);setLoading(false);
  if(prefetchedFor!==qi){prefetchedFor=qi;prefetchNext()}
};
aud.onpause=()=>{if(engine==='aud')setPlayIcon(false)};
/* mode otomatis: audio sudah siap -> gantikan pemutar YouTube tanpa memutus lagu */
aud.oncanplay=()=>{audReady=true;handoff()};
function handoff(){
  if(engine!=='yt'||srcPref!=='auto'||!audReady)return;
  const st=ready&&player.getPlayerState?player.getPlayerState():-1;
  const pos=(ready&&st===1&&player.getCurrentTime)?player.getCurrentTime():0;
  engine='aud';wantYt=false;
  if(ready){try{player.stopVideo()}catch(e){}}
  if(pos>.3){try{aud.currentTime=pos+.25}catch(e){}}
  if(st!==2)aud.play().catch(()=>{});else setPlayIcon(false);
  setLoading(false);
  prefetchNext();
}
aud.onended=()=>{if(engine==='aud')onEnded()};
let lastAudErr='';
/* ambil alasan gagalnya dari server (tanpa mengulang ekstraksi) supaya penyebabnya terlihat */
function reportAudioFail(id,quiet){
  return fetch('/api/why/'+encodeURIComponent(id)).then(r=>r.json()).then(d=>{
    lastAudErr=String(d.error||'tanpa pesan dari server').replace(/\s+/g,' ').slice(0,110);
    console.warn('LURA: audio langsung gagal ->',lastAudErr);
    if(!quiet)toast('Audio langsung gagal: '+lastAudErr);
  }).catch(()=>{});
}
aud.onerror=()=>{
  if(!aud.getAttribute('src'))return;
  const t=queue[qi];
  if(engine==='aud'){(t?reportAudioFail(t.videoId,true):Promise.resolve()).then(playFail)}
  else{audFailed=true;if(t)reportAudioFail(t.videoId,true)} // mode otomatis: YouTube tetap jalan, cukup dicatat
};

const setPlayIcon=p=>{$('#pp').innerHTML=ic(p?'pause':'play');document.body.classList.toggle('playing',!!p)};
function startEngine(kind){
  const t=queue[qi];if(!t)return;
  setLoading(true,kind==='aud'&&caps.ytdlp?'Menyiapkan audio…':'Memuat…');audReady=false;audFailed=false;
  if(kind==='auto'&&caps.ytdlp){
    // mulai cepat lewat pemutar YouTube; audio disiapkan paralel lalu menggantikannya (handoff)
    triedAud=true;triedYt=true;engine='yt';
    aud.pause();aud.src='/api/audio/'+encodeURIComponent(t.videoId);aud.load();
    playYt();
  }else if(kind==='aud'&&caps.ytdlp){
    triedAud=true;engine='aud';wantYt=false;
    if(ready){try{player.stopVideo()}catch(e){}}
    aud.src='/api/audio/'+encodeURIComponent(t.videoId);
    aud.play().catch(()=>{});
  }else{
    triedYt=true;engine='yt';
    aud.pause();aud.removeAttribute('src');aud.load();
    playYt();
  }
}
/* gagal -> coba mesin satunya -> kalau sama-sama gagal, lewati lagu */
function playFail(){
  if(engine==='yt'&&srcPref==='auto'&&caps.ytdlp&&!audFailed){ // YouTube menolak -> pakai audio yang sedang disiapkan
    engine='aud';wantYt=false;setLoading(true,'Dibatasi YouTube, menyiapkan audio…');
    if(ready){try{player.stopVideo()}catch(e){}}
    aud.play().catch(()=>{});return;
  }
  if(engine==='aud'&&!triedYt)return startEngine('yt');
  if(engine==='yt'&&!triedAud&&caps.ytdlp)return startEngine('aud');
  const why=lastAudErr?' ('+lastAudErr+')':'';
  if(++errCount>2){ // jangan melompati seluruh playlist: berhenti dan tampilkan alasannya
    setLoading(false);$('#npArtist').textContent='Gagal diputar'+why;
    return toast('Beberapa lagu berturut-turut gagal'+why+'. Coba ganti sumber lewat ikon headphone.');
  }
  toast('Lagu tidak bisa diputar'+why+', dilewati');
  const n=pickNext(false);if(n>=0)go(n);
}
const isPlaying=()=>engine==='aud'?!aud.paused:(ready&&player.getPlayerState&&player.getPlayerState()===1);
function curTime(){return engine==='aud'?aud.currentTime:(ready&&player.getCurrentTime?player.getCurrentTime():0)}
function durTime(){const d=engine==='aud'?aud.duration:(ready&&player.getDuration?player.getDuration():0);return isFinite(d)?d:0}
function seekTo(s){if(engine==='aud')aud.currentTime=s;else if(ready)player.seekTo(s,true)}

function paintSrc(){
  const b=$('#src');b.classList.toggle('on',srcPref!=='embed'&&!!caps.ytdlp);
  b.title='Sumber: '+SRC_LABEL[srcPref]+(caps.ytdlp?'':' (yt-dlp belum terpasang)');
}
$('#src').onclick=()=>{
  if(!caps.ytdlp)return toast('yt-dlp belum terpasang di server, memakai pemutar YouTube');
  srcPref=SRC_MODES[(SRC_MODES.indexOf(srcPref)+1)%SRC_MODES.length];store('lura_src2',srcPref);paintSrc();
  toast('Sumber: '+SRC_LABEL[srcPref]+' · berlaku di lagu berikutnya');
};

/* --- memuat lagu --- */
function load(){
  const t=queue[qi];if(!t)return;
  lyricsId=null;triedAud=false;triedYt=false;loadStart=0;
  document.body.classList.add('has-track');
  $('#npImg').style.backgroundImage=t.thumb?`url("${t.thumb}")`:'';
  const nm=$('#np .m');nm.classList.remove('swap');void nm.offsetWidth;nm.classList.add('swap');
  $('#npTitle').textContent=t.title;$('#npArtist').textContent=t.artist;
  document.title=t.title+' · LURA';
  if('mediaSession' in navigator){
    const ms=navigator.mediaSession;
    ms.metadata=new MediaMetadata({title:t.title,artist:t.artist,artwork:t.thumb?[{src:t.thumb}]:[]});
    ms.setActionHandler('nexttrack',next);ms.setActionHandler('previoustrack',prev);
    ms.setActionHandler('play',()=>$('#pp').click());ms.setActionHandler('pause',()=>$('#pp').click());
  }
  startEngine(srcPref);
  paintFav();paintRows();if(panelMode)openPanel(panelMode);
}
function go(i,push=true){if(push&&qi>=0)hist.push(qi);qi=i;load()}
function playList(list,i){
  const t=list[i];queue=list.filter(x=>x.videoId);qi=Math.max(0,queue.indexOf(t));
  hist=[];played=new Set();load();
}
async function playRadio(t){ // 1 lagu + lanjutan otomatis (radio)
  queue=[t];qi=0;hist=[];played=new Set();load();
  try{
    const w=await api('watch/'+t.videoId);
    if(queue[0]!==t)return;
    queue=[t,...(w.tracks||[]).filter(x=>x.videoId&&x.videoId!==t.videoId).map(x=>tr(x))];
    lyricsId=w.lyrics||null;
    if(audReady)prefetchNext();
    if(panelMode==='q')openPanel('q');
  }catch(e){}
}

/* --- urutan putar: acak & ulangi --- */
function pickNext(auto){
  if(!queue.length)return -1;
  if(shuffle&&queue.length>1){
    played.add(qi);
    let c=queue.map((_,i)=>i).filter(i=>!played.has(i));
    if(!c.length){
      if(auto&&repeat===0)return -1;
      played=new Set([qi]);c=queue.map((_,i)=>i).filter(i=>i!==qi);
    }
    return c[Math.floor(Math.random()*c.length)];
  }
  if(qi<queue.length-1)return qi+1;
  return repeat===2?0:-1;
}
function onEnded(){
  if(repeat===1){seekTo(0);engine==='aud'?aud.play():player.playVideo();return}
  const n=pickNext(true);if(n>=0)go(n);
}
function next(){const n=pickNext(false);if(n>=0)go(n);else toast('Ini lagu terakhir di antrean')}
function prev(){
  if(curTime()>4)return seekTo(0);
  if(hist.length)go(hist.pop(),false);else if(qi>0)go(qi-1,false);
}
function setShuffle(v){shuffle=v;played=new Set();$('#shuf').classList.toggle('on',v);$('#shuf').title='Acak: '+(v?'nyala':'mati')}
function setRepeat(v){
  repeat=v;const b=$('#rep');b.classList.toggle('on',v>0);
  b.innerHTML=ic(v===1?'repeat1':'repeat');
  b.title='Ulangi: '+['mati','satu lagu','semua lagu'][v];
}

/* --- kontrol --- */
$('#shuf').onclick=()=>{setShuffle(!shuffle);toast('Acak '+(shuffle?'nyala':'mati'))};
$('#rep').onclick=()=>{setRepeat((repeat+1)%3);toast('Ulangi: '+['mati','satu lagu','semua lagu'][repeat])};
$('#pp').onclick=()=>{
  if(qi<0)return;
  if(engine==='aud')return aud.paused?aud.play():aud.pause();
  if(!ready)return;
  isPlaying()?player.pauseVideo():player.playVideo();
};
$('#next').onclick=next;$('#prev').onclick=prev;
$('#vol').oninput=e=>{aud.volume=e.target.value/100;e.target.style.setProperty('--p',e.target.value+'%');if(ready)player.setVolume(+e.target.value)};
$('#prog').oninput=e=>{const d=durTime();e.target.style.setProperty('--p',e.target.value/10+'%');if(d)seekTo(d*e.target.value/1000)};
$('#npFav').onclick=()=>toggleFav(queue[qi]);
$('#npAdd').onclick=()=>queue[qi]?pickPlaylist(queue[qi]):toast('Putar lagu dulu');
$('#bVid').onclick=e=>{
  if(engine==='aud')toast('Video hanya tersedia di mode pemutar YouTube');
  $('#ytbox').classList.toggle('hide');e.currentTarget.classList.toggle('on');
};
addEventListener('keydown',e=>{if(e.code==='Space'&&!/INPUT|TEXTAREA|BUTTON/.test(e.target.tagName)){e.preventDefault();$('#pp').click()}});
setInterval(()=>{
  if(qi<0)return;
  const d=durTime(),c=curTime()||0;
  $('#cur').textContent=fmt(c);$('#dur').textContent=fmt(d);
  if(d&&document.activeElement!==$('#prog')){$('#prog').value=c/d*1000;$('#prog').style.setProperty('--p',(c/d*100)+'%')}
},500);

/* --- panel: antrean & lirik (bergerak mengikuti lagu + terjemahan) --- */
let panelMode=null,trOn=load_('lura_tr',true);
const lyr={lines:null,texts:null,idx:-1,manual:0,track:null,tr:null,src:''};
const panelHead=(title,extra='')=>`<div class="ph"><h2>${title}</h2><div class="phb">${extra}<button class="ib" data-close title="Tutup">${ic('x')}</button></div></div>`;
const trBtn=()=>`<button class="ib nf ${trOn?'on':''}" data-tr title="Terjemahan ke Bahasa Indonesia">${ic('languages')}</button>`;
function closePanel(){
  panelMode=null;lyr.lines=null;
  const p=$('#panel');p.classList.remove('open','lyr');document.body.classList.remove('panel-open');
  $('#bQ').classList.remove('on');$('#bLyr').classList.remove('on');
}
async function openPanel(mode){
  panelMode=mode;const p=$('#panel');p.classList.add('open');p.classList.toggle('lyr',mode==='l');
  document.body.classList.add('panel-open');
  $('#bQ').classList.toggle('on',mode==='q');$('#bLyr').classList.toggle('on',mode==='l');
  const t=queue[qi];lyr.lines=null;lyr.texts=null;lyr.idx=-1;lyr.tr=null;
  if(t&&t.thumb)p.style.setProperty('--cv',`url("${t.thumb}")`);
  if(mode==='q'){
    p.innerHTML=panelHead('Antrean')+'<div class="pbody">'+(queue.length?queue.map((x,i)=>`<div class="row ${i===qi?'cur':''}" data-q="${i}"><div class="t" style="background-image:url('${esc(x.thumb)}')"></div><div class="m"><b>${esc(x.title)}</b><small>${esc(x.artist)}</small></div><span></span><span class="d">${esc(x.dur)}</span></div>`).join(''):'<p class="msg">Antrean kosong</p>')+'</div>';
    const cur=p.querySelector('.row.cur');if(cur)cur.scrollIntoView({block:'center'});
    return;
  }
  p.innerHTML=panelHead('Lirik',trBtn())+'<div class="pbody" id="pbody"><div class="msg">Memuat lirik…</div></div>';
  if(!t){$('#pbody').innerHTML='<div class="msg">Putar lagu dulu.</div>';return}
  let data=null;
  try{
    if(!lyricsId){const w=await api('watch/'+t.videoId);lyricsId=w.lyrics||null}
    if(lyricsId){try{data=await api('lyrics/'+lyricsId)}catch(e){}}
  }catch(e){}
  if(queue[qi]!==t||panelMode!=='l')return;
  if(!(data&&data.lines&&data.lines.length)){ // cadangan: LRCLIB
    const clean=(t.title||'').replace(/\s*[\(\[][^\)\]]*[\)\]]/g,'').trim()||t.title;
    const artist=(t.artist||'').split(',')[0].trim();
    const secs=(t.dur||'').split(':').reduce((a,x)=>a*60+(+x||0),0);
    try{
      const d2=await api(`lrc?title=${encodeURIComponent(clean)}&artist=${encodeURIComponent(artist)}&dur=${secs}`);
      if(d2&&d2.lines&&d2.lines.length)data=d2;
    }catch(e){}
    if(queue[qi]!==t||panelMode!=='l')return;
  }
  showLyrics(data,t);
}
function showLyrics(data,t){
  const body=$('#pbody');if(!body)return;
  lyr.track=t;lyr.tr=null;lyr.src=(data&&data.source)||'';
  let texts=null,synced=false;
  if(data&&data.lines&&data.lines.length){lyr.lines=data.lines;texts=data.lines.map(l=>l.text);synced=true}
  else if(data&&data.lyrics){texts=String(data.lyrics).split('\n')}
  lyr.texts=texts;
  if(!texts){body.innerHTML='<div class="msg">Lirik tidak tersedia untuk lagu ini.</div>';return}
  body.innerHTML=`<div class="lyr-lines ${synced?'':'plain'} ${trOn?'show-tl':''}" id="lyrLines">${texts.map((x,i)=>`<p class="ll ${synced?'':'pt'}" data-i="${i}"><span class="o">${esc(x)||'&nbsp;'}</span><span class="tl"></span></p>`).join('')}</div><small id="lyrNote">${esc(lyr.src)}${synced?'':' · tanpa penanda waktu, tidak bisa bergerak otomatis'}</small>`;
  if(synced){
    lyr.idx=-1;lyr.manual=0;
    ['wheel','touchmove'].forEach(ev=>body.addEventListener(ev,()=>{lyr.manual=Date.now()+3500},{passive:true}));
    tickLyrics(true);
  }
  if(trOn)loadTranslation();
}
const langName=c=>{try{return new Intl.DisplayNames(['id'],{type:'language'}).of(c)||c}catch(e){return c}};
async function loadTranslation(){
  const t=lyr.track,texts=lyr.texts;if(!t||!texts)return;
  if(lyr.tr&&lyr.tr.vid===t.videoId)return applyTranslation();
  const note=$('#lyrNote');if(note)note.textContent='Menerjemahkan…';
  try{
    const r=await apiPost('translate',{lines:texts,target:'id'});
    if(lyr.track!==t||panelMode!=='l')return;
    lyr.tr={vid:t.videoId,data:r};applyTranslation();
  }catch(e){
    const n=$('#lyrNote');if(n)n.textContent=lyr.src;
    toast('Terjemahan gagal dimuat');
  }
}
function applyTranslation(){
  const r=lyr.tr&&lyr.tr.data,note=$('#lyrNote');if(!r||!note)return;
  if(!r.lines){note.textContent=(lyr.src?lyr.src+' · ':'')+'Lagu ini sudah berbahasa Indonesia';return}
  document.querySelectorAll('#lyrLines .ll').forEach((e,i)=>{
    const o=(lyr.texts[i]||'').trim(),x=(r.lines[i]||'').trim();
    e.querySelector('.tl').textContent=(x&&x.toLowerCase()!==o.toLowerCase())?x:'';
  });
  note.textContent=(lyr.src?lyr.src+' · ':'')+'Diterjemahkan dari '+langName(r.lang)+' (Google Translate)';
  tickLyrics(true);
}
function tickLyrics(force){
  if(panelMode!=='l'||!lyr.lines)return;
  const L=lyr.lines,ms=curTime()*1000+250;
  let i=-1;for(let k=0;k<L.length;k++){if(L[k].t<=ms)i=k;else break}
  if(i===lyr.idx&&!force)return;
  lyr.idx=i;
  const els=document.querySelectorAll('#lyrLines .ll');
  els.forEach((e,k)=>{e.classList.toggle('on',k===i);e.classList.toggle('past',k<i)});
  const body=$('#pbody');
  if(i>=0&&body&&els[i]&&Date.now()>lyr.manual){
    body.scrollTo({top:els[i].offsetTop-body.clientHeight/2+els[i].offsetHeight/2,behavior:'smooth'});
  }
}
setInterval(tickLyrics,150);
$('#bQ').onclick=()=>panelMode==='q'?closePanel():openPanel('q');
$('#bLyr').onclick=()=>panelMode==='l'?closePanel():openPanel('l');
$('#panel').onclick=e=>{
  if(e.target.closest('[data-close]'))return closePanel();
  const tb=e.target.closest('[data-tr]');
  if(tb){
    trOn=!trOn;store('lura_tr',trOn);tb.classList.toggle('on',trOn);
    const box=$('#lyrLines');if(box)box.classList.toggle('show-tl',trOn);
    if(trOn&&lyr.texts&&!lyr.tr)loadTranslation();else tickLyrics(true);
    return toast('Terjemahan '+(trOn?'nyala':'mati'));
  }
  const r=e.target.closest('[data-q]');if(r)return go(+r.dataset.q);
  const ll=e.target.closest('.ll');
  if(ll&&lyr.lines){seekTo(lyr.lines[+ll.dataset.i].t/1000);lyr.manual=0;tickLyrics(true)}
};
