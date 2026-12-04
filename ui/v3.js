// ================= v3.0: «О модели», индекс рынка, сервер, аккаунт, новостройки, языки =================
function renderModelTab(){
 $("mt").innerHTML=`<tr><th>${T("Модель")}</th><th>R²</th><th>MAE, ₸</th><th>RMSE, ₸</th></tr>`+M.metrics.map(m=>`<tr${m.final?' style="font-weight:700"':""}><td>${m.name}${m.final?" ✓":""}</td><td>${m.r2.toFixed(3)}</td><td>${Math.round(m.mae).toLocaleString("ru-RU")}</td><td>${Math.round(m.rmse).toLocaleString("ru-RU")}</td></tr>`).join("");
 $("mi").innerHTML=`<b>${T("Данные и метод")}</b><p style="color:var(--mu);margin:6px 0 0">${T(M.info)}</p>`;
 $("ms").innerHTML=`<b>${T("Подбор жилых комплексов")}</b><p style="color:var(--mu);margin:6px 0 0">${hasK?Tf("Каталог: {n} объявлений в {c} ЖК во всех 8 районах ({src}). Подбор работает методом ближайших соседей (kNN): каждому объявлению считается расстояние до запроса по площади, году постройки и цене, ЖК сортируются от самого похожего. Сначала показывается выбранный район, соседние районы — отдельной кнопкой.",{n:K.meta.listings,c:K.meta.complexes,src:K.meta.sources_text}):T("Каталог объявлений не подключён.")}</p>`}
function renderTicker(){const D=M.district_ppm,v=Object.values(D),avg=v.reduce((s,x)=>s+x,0)/v.length;
 const e=Object.entries(D).sort((a,b)=>b[1]-a[1]),fin=M.metrics.find(m=>m.final)||M.metrics[0],k=x=>Math.round(x/1000).toLocaleString("ru-RU")+" "+T("тыс.");
 const rows=[[T("Средняя цена м²"),k(avg)+" ₸",""],[TD(e[0][0]),k(e[0][1])+" ₸","up"],[TD(e[e.length-1][0]),k(e[e.length-1][1])+" ₸",""],
  [T("Объявлений / ЖК"),hasK?K.meta.listings+" / "+K.meta.complexes:"—",""],[T("Новостроек в разделе"),String(nbItems().length),""],[T("Точность модели, R²"),fin.r2.toFixed(3),""]];
 $("tk").innerHTML=rows.map(([a,b,c])=>`<div class="tr"><span>${esc(a)}</span><b class="${c}">${esc(b)}</b></div>`).join("");
 $("hpl").textContent=hasK?K.meta.listings+" "+T("объявлений")+" · "+K.meta.complexes+" "+T("ЖК"):T("Подбор ЖК")}

// ---------- сервер (FastAPI + SQLite). Если сервера нет (GitHub Pages), сайт работает как раньше ----------
const onServer=location.protocol.startsWith("http")&&!location.hostname.endsWith("github.io");
const API=onServer?"":(API_URL||null);
let apiOK=false,user=null,token=store.get("ph_tok",null),srvNB=[];
async function api(path,o={}){if(API===null)throw new Error(T("Сервер недоступен"));
 const h={"Content-Type":"application/json"};if(token)h.Authorization="Bearer "+token;
 const r=await fetch(API+path,{method:o.method||"GET",headers:h,body:o.body?JSON.stringify(o.body):undefined});
 let j=null;try{j=await r.json()}catch(e){}
 if(!r.ok){let m=j&&j.detail;if(Array.isArray(m))m=m.map(x=>x.msg).join("; ");throw new Error(m||("HTTP "+r.status))}return j}
async function initApi(){if(API===null){setApiState();return}
 try{const ctl=new AbortController(),t=setTimeout(()=>ctl.abort(),5000);const r=await fetch(API+"/api/v1/health",{signal:ctl.signal});clearTimeout(t);apiOK=r.ok}catch(e){apiOK=false}
 setApiState();if(!apiOK)return;
 if(token){try{user=(await api("/api/v1/auth/me")).user;await loadHist()}catch(e){token=null;store.set("ph_tok",null);user=null}}
 try{srvNB=(await api("/api/v1/newbuilds")).items.filter(x=>x.source==="developer")}catch(e){}
 renderAuthBtn();renderTicker();if(!$("p5").classList.contains("hid"))renderNB();if(!$("p6").classList.contains("hid"))renderAccount()}
function setApiState(){$("apist").innerHTML=`<i class="dot" style="background:${apiOK?"var(--up)":"var(--mu)"}"></i> API: ${apiOK?"online":"offline"}`}
async function loadHist(){if(!user)return;try{srvHist=(await api("/api/v1/history")).items}catch(e){}renderHistory()}
function renderAuthBtn(){$("accn").textContent=user?user.name:T("Войти")}

// ---------- аккаунт: вход, регистрация, профиль ----------
let amode="login";
$("atabs").onclick=e=>{const b=e.target.closest("button");if(!b)return;amode=b.dataset.m;renderAuthForm()};
function renderAuthForm(){[...$("atabs").children].forEach(b=>b.classList.toggle("on",b.dataset.m===amode));
 $("aname").classList.toggle("hid",amode!=="reg");$("arole").classList.toggle("hid",amode!=="reg");
 $("ago").textContent=T(amode==="reg"?"Зарегистрироваться":"Войти");$("ap").autocomplete=amode==="reg"?"new-password":"current-password";$("aerr").textContent=""}
function renderAccount(){renderAuthBtn();$("accs").classList.toggle("hid",!!user);$("auth").classList.toggle("hid",!!user);$("prof").classList.toggle("hid",!user);
 if(!user){renderAuthForm();const off=!apiOK;$("ago").disabled=off;
  $("aoff").textContent=off?(API_URL&&!onServer?Tf("Вход и регистрация работают в полной версии сайта с сервером: {u}",{u:API_URL}):T("Вход и регистрация работают в полной версии сайта с сервером (python main.py). Без сервера история хранится только в этом браузере.")):"";
  if(off&&API_URL&&!onServer)$("aoff").innerHTML=esc(T("Вход и регистрация работают в полной версии сайта с сервером:"))+` <a href="${esc(API_URL)}">${esc(API_URL)}</a>`;return}
 $("pn").textContent=user.name;$("pe").textContent=user.email+" · "+T({buyer:"покупатель",developer:"застройщик",admin:"администратор"}[user.role]||user.role);
 renderHistory();$("myl").classList.toggle("hid",user.role==="buyer");$("adm").classList.toggle("hid",user.role!=="admin");
 if(user.role!=="buyer")loadMine();if(user.role==="admin")loadAdmin()}
$("ago").onclick=async()=>{const n=$("an").value.trim(),em=$("ae").value.trim(),pw=$("ap").value,role=$("ar").value;let e="";
 if(amode==="reg"&&n.length<2)e=T("Укажите имя (от 2 до 60 символов).");else if(!/^\S+@\S+\.\S+$/.test(em))e=T("E-mail указан некорректно (пример: name@mail.kz).");
 else if(pw.length<8)e=T("Пароль — не короче 8 символов.");
 $("aerr").textContent=e;if(e)return;$("ago").disabled=true;
 try{const r=await api(amode==="reg"?"/api/v1/auth/register":"/api/v1/auth/login",{method:"POST",body:amode==="reg"?{name:n,email:em,password:pw,role}:{email:em,password:pw}});
  token=r.token;user=r.user;store.set("ph_tok",token);$("ap").value="";
  const local=store.get("ph_hist",[]);if(local.length)await api("/api/v1/history/import",{method:"POST",body:{items:local}}).catch(()=>{});
  await loadHist();renderAccount();toast(Tf("Вы вошли как {n}",{n:user.name}))}
 catch(err){$("aerr").textContent=T(err.message)}finally{$("ago").disabled=!apiOK}};
$("ap").addEventListener("keydown",e=>{if(e.key==="Enter")$("ago").click()});
$("aout").onclick=async()=>{try{await api("/api/v1/auth/logout",{method:"POST"})}catch(e){}token=null;user=null;srvHist=null;store.set("ph_tok",null);renderHistory();renderAccount();toast(T("Вы вышли из аккаунта"))};

// ---------- новостройки ----------
function nbItems(){const seen=new Set(),out=[];for(const x of [...srvNB,...(NBD.items||[])]){const k=(x.name+"|"+x.district).toLowerCase();if(!seen.has(k)){seen.add(k);out.push(x)}}return out}
function nbStatus(x){return x.status==="construction"?`<span class="tag acc">${T("строится")}</span>`:`<span class="tag">${T("сдан")}</span>`}
function renderNB(){const d=$("nbd"),cur=d.value;d.innerHTML=`<option value="">${T("Все районы")}</option>`+Object.keys(M.D).map(k=>`<option value="${k}">${esc(TD(k))}</option>`).join("");d.value=cur;
 const st=$("nbs").value,ord=$("nbo").value;let L=nbItems().filter(x=>(!d.value||x.district===d.value)&&(!st||x.status===st));
 const key={deadline:x=>x.deadline_sort||9999,price:x=>x.price_from||9e12,name:x=>x.name.toLowerCase()}[ord];
 L.sort((a,b)=>{const p=key(a),q=key(b);return p<q?-1:p>q?1:a.name.localeCompare(b.name)});
 $("nbl").innerHTML=L.map(x=>`<div class="nbi"><div class="zh"><h3>${T("ЖК")} ${esc(x.name)}</h3>${nbStatus(x)}</div>
  ${x.price_from?`<div class="pr">${T("от")} ${fmtM(x.price_from)}</div>`:""}
  <div class="bx num" style="font-size:12.5px">${[x.ppm_from?T("от")+" "+Math.round(x.ppm_from/1000).toLocaleString("ru-RU")+" "+T("тыс.")+" ₸/м²":"",x.rooms?x.rooms+" "+T("комн."):"",x.area?x.area+" м²":""].filter(Boolean).join(" · ")}</div>
  <div class="mt">${esc(TD(x.district))} ${T("р-н")}${x.developer?" · "+esc(x.developer):""}${x.klass?" · "+esc(T(x.klass)):""}</div>
  ${x.deadline?`<div class="mt">${T(x.status==="construction"?"Сдача":"Сдан")}: <b class="num" style="color:var(--tx);font-weight:500">${esc(x.deadline)}</b></div>`:""}
  ${x.description?`<div class="mt">${esc(x.description)}</div>`:""}
  <div class="mt" style="display:flex;gap:12px;flex-wrap:wrap;margin-top:2px">${x.url?`<a href="${esc(/^https?:/.test(x.url)?x.url:"tel:"+x.url.replace(/[^+0-9]/g,""))}" target="_blank" rel="noopener">${T(/^https?:/.test(x.url)?"Источник":"Позвонить")} ↗</a>`:""}<a href="https://2gis.kz/almaty/search/${encodeURIComponent("ЖК "+x.name)}" target="_blank" rel="noopener">${T("На карте")} ↗</a></div>
  <div class="cap" style="margin:0">${esc(x.source==="developer"?T("Размещено застройщиком, проверено модератором"):x.source_label||x.source||"")}</div></div>`).join("");
 $("nbe").classList.toggle("hid",!!L.length);
 $("nbsrc").textContent=T("Источники")+": "+(NBD.meta&&NBD.meta.sources_text||"—")+". "+T("Цены «от» — стартовые цены застройщика; сроки сдачи указаны по данным застройщика и могут измениться.")}
["nbd","nbs","nbo"].forEach(i=>$(i).onchange=renderNB);

// ---------- объявления от застройщиков ----------
function openListing(){if(!user){tab(6);toast(T("Войдите или зарегистрируйтесь как застройщик, чтобы разместить объявление"));return}
 ["lz","ldv","ldl","lpr","lppm","lrm","lurl","lds"].forEach(i=>{$(i).value="";$(i).classList.remove("bad")});$("lerr").textContent="";$("ovl").classList.remove("hid");$("lz").focus()}
$("addb").onclick=openListing;$("addb2").onclick=openListing;$("lcan").onclick=()=>$("ovl").classList.add("hid");
$("lsend").onclick=async()=>{const v=i=>$(i).value.trim(),pr=num(v("lpr")),ppm=v("lppm")?num(v("lppm")):null;let e="",bad=null;
 ["lz","ldv","ldl","lpr","lppm","lurl"].forEach(i=>$(i).classList.remove("bad"));
 if(v("lz").length<2){e=T("Укажите название ЖК.");bad="lz"}else if(v("ldv").length<2){e=T("Укажите застройщика.");bad="ldv"}
 else if($("lst").value==="construction"&&!v("ldl")){e=T("Укажите срок сдачи, например IV кв. 2027.");bad="ldl"}
 else if(!(pr>0&&pr<=5e9)){e=T("Цена от — число в тенге больше 0 и не выше 5 млрд ₸.");bad="lpr"}
 else if(ppm!==null&&!(ppm>50000&&ppm<=1e7)){e=T("Цена за м² — число от 50 000 до 10 000 000 ₸.");bad="lppm"}
 else if(v("lurl").length<5){e=T("Укажите сайт или телефон отдела продаж.");bad="lurl"}
 $("lerr").textContent=e;if(e){$(bad).classList.add("bad");$(bad).focus();return}
 try{await api("/api/v1/listings",{method:"POST",body:{name:v("lz"),developer:v("ldv"),district:$("ld").value,status:$("lst").value,deadline:v("ldl")||null,price_from:pr,ppm_from:ppm,rooms:v("lrm")||null,klass:$("lcl").value,url:v("lurl"),description:v("lds")||null}});
  $("ovl").classList.add("hid");toast(T("Объявление отправлено на проверку модератору"));if(!$("p6").classList.contains("hid"))loadMine()}
 catch(err){$("lerr").textContent=T(err.message)}};
const stPill=s=>`<span class="pill ${{pending:"pend",approved:"ok",rejected:"no"}[s]}">${T({pending:"на проверке",approved:"опубликовано",rejected:"отклонено"}[s])}</span>`;
async function loadMine(){try{const L=(await api("/api/v1/listings/mine")).items;$("mylist").innerHTML=L.length?L.map(x=>`<div class="adm"><div><b>${T("ЖК")} ${esc(x.name)}</b><div class="mt hint" style="margin:0">${esc(TD(x.district))} · ${T("от")} ${fmtM(x.price_from)}</div></div>${stPill(x.status)}</div>`).join(""):`<p class="hint">${T("Объявлений пока нет.")}</p>`}catch(e){}}
async function loadAdmin(){try{const L=(await api("/api/v1/admin/listings?status=pending")).items;
 $("admlist").innerHTML=L.length?L.map(x=>`<div class="adm"><div><b>${T("ЖК")} ${esc(x.name)}</b> · ${esc(x.developer)}<div class="hint" style="margin:0">${esc(TD(x.district))} · ${T("от")} ${fmtM(x.price_from)} · ${esc(x.deadline||"")} · ${esc(x.url)}<br>${T("Автор")}: ${esc(x.author_email)}</div></div><div class="row"><button class="btn s" data-id="${x.id}" data-s="approved">${T("Опубликовать")}</button><button class="btn r s" data-id="${x.id}" data-s="rejected">${T("Отклонить")}</button></div></div>`).join(""):`<p class="hint">${T("Новых объявлений на проверке нет.")}</p>`}catch(e){}}
$("admlist").onclick=async e=>{const b=e.target.closest("button");if(!b)return;try{await api("/api/v1/admin/listings/"+b.dataset.id,{method:"POST",body:{status:b.dataset.s}});
 toast(T(b.dataset.s==="approved"?"Объявление опубликовано":"Объявление отклонено"));loadAdmin();srvNB=(await api("/api/v1/newbuilds")).items.filter(x=>x.source==="developer");renderTicker()}catch(err){toast(T(err.message))}};

// ---------- языки: статичный текст страницы переводится по словарю, динамичный — перерисовывается ----------
const STATIC=[],ATTRS=[];
(function collect(){const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode:n=>/[А-Яа-яЁё]/.test(n.nodeValue)&&!n.parentNode.closest("script,style,[data-ih]")?1:2});
 let n;while(n=w.nextNode())STATIC.push([n,n.nodeValue]);
 document.querySelectorAll("[data-ih]").forEach(el=>ATTRS.push([el,"innerHTML",el.innerHTML.trim()]));
 document.querySelectorAll("[placeholder],[title],[aria-label]").forEach(el=>["placeholder","title","aria-label"].forEach(a=>{const v=el.getAttribute(a);if(v&&/[А-Яа-яЁё]/.test(v))ATTRS.push([el,a,v])}))})();
function applyStatic(){for(const [n,ru] of STATIC){const m=ru.match(/^(\s*)([\s\S]*?)(\s*)$/);n.nodeValue=m[1]+T(m[2])+m[3]}
 for(const [el,a,ru] of ATTRS){if(a==="innerHTML")el.innerHTML=T(ru);else el.setAttribute(a,T(ru))}
 document.title=T("PropTech Platform · оценка стоимости квартир в Алматы")}
function setLang(l){LANG=l;try{localStorage.setItem("ph_lang",l)}catch(e){}document.documentElement.lang=l;
 [...$("lang").children].forEach(b=>b.classList.toggle("on",b.dataset.l===l));
 applyStatic();fillSelects();applySec();renderTicker();renderModelTab();renderHistory();renderAuthBtn();renderAuthForm();
 if(last){renderResult();if(last.listing)renderListing();else setSum("lp",T(LP_HINT));renderZ()}
 if(!$("p5").classList.contains("hid"))renderNB();if(!$("p6").classList.contains("hid"))renderAccount()}
$("lang").onclick=e=>{const b=e.target.closest("button");if(b&&b.dataset.l!==LANG)setLang(b.dataset.l)};
renderModelTab();renderTicker();if(LANG!=="ru")setLang(LANG);renderAuthForm();initApi();
