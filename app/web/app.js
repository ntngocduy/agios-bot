const $=id=>document.getElementById(id);
const TOKEN=new URLSearchParams(location.search).get("t")||sessionStorage.getItem("t")||"";sessionStorage.setItem("t",TOKEN);
if(location.search)history.replaceState(null,"","/");
async function api(p,b){try{const r=await fetch(p,b===undefined?{headers:{"X-Token":TOKEN}}:{method:"POST",headers:{"X-Token":TOKEN,"Content-Type":"application/json"},body:JSON.stringify(b)});return await r.json()}catch(e){return{error:"App đã tắt. Mở lại từ biểu tượng Agios Bot.",off:1}}}
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const num=n=>n==null?"":Number(n).toLocaleString("vi-VN");
const short=n=>n==null?"":n>=1e9?(n/1e9).toLocaleString("vi-VN",{maximumFractionDigits:3})+"B":n>=1e6?(n/1e6).toLocaleString("vi-VN",{maximumFractionDigits:1})+"M":num(n);
function toast(m,err){document.querySelectorAll(".toast").forEach(e=>e.remove());const t=el("div","toast"+(err?" err":""),m);t.setAttribute("role","status");document.body.append(t);setTimeout(()=>t.remove(),err?7000:3500)}
let S=null,last="";
function cls(s){return /^xong|^Xong/.test(s)?"ok":/lỗi|cần|thiếu/.test(s)?"bad":/chờ|chưa|dừng/.test(s)||!s?"wait":"run"}
function status(a){const v=S.live[a.name];if(v&&(S.running||v.status!=="chưa chạy"))return v;if(a.gone)return{status:"cần đăng nhập lại",note:""};return S.today[a.name]||{status:"chưa chạy hôm nay",note:""}}
function draw(){
  const A=S.accounts,on=A.filter(a=>a.enabled&&!a.gone),sum=k=>A.reduce((t,a)=>t+(a.res[k]||0),0);
  $("ver").textContent="Bản "+S.version;
  const done=Object.values(S.live).filter(v=>/^xong/.test(v.status)).length,tot=Object.keys(S.live).length;
  $("ttl").textContent=S.running?(S.job==="scan"?"Đang quét acc đã lưu":`Đang chạy, xong ${done}/${tot} acc`):A.length?`Sẵn sàng chạy ${on.length} acc`:"Thêm acc để bắt đầu";
  $("sub").textContent=S.running?"Đừng dùng cửa sổ trình duyệt mà app đang mở.":"Mỗi acc: quay sự kiện, đá GLXH, quay lần nữa, mở BP và Star Point, ghi tài nguyên.";
  $("start").textContent=S.running?"Dừng":"Bắt đầu";$("start").className="gold"+(S.running?" stop":"");$("start").disabled=!S.running&&!on.length;
  $("job").disabled=$("scan").disabled=S.running;
  $("sDone").textContent=A.filter(a=>/^xong/.test((S.today[a.name]||{}).status||"")).length+" / "+A.length;
  $("sBp").textContent=short(sum("bp"));$("sFc").textContent=num(sum("fc"));$("sMc").textContent=num(sum("mc"));$("sBad").textContent=A.filter(a=>status(a).status==="cần đăng nhập lại").length;
  $("none").classList.toggle("hidden",!!A.length);$("all").checked=A.length>0&&A.every(a=>a.enabled);
  if(!(document.activeElement&&document.activeElement.matches("#rows input[type=number]")))$("rows").replaceChildren(...A.map(a=>{
    const r=a.res,tr=el("tr"),td=(x,c)=>{const t=el("td",c,x);tr.append(t);return t},st=status(a);
    const c=el("input");c.type="checkbox";c.checked=a.enabled;c.setAttribute("aria-label","Chọn "+a.name);c.onchange=()=>edit({name:a.name,enabled:c.checked});td(null,"l").append(c);
    const n=td(null,"l");n.append(el("b","",a.name),el("small","",`Bot ${a.bot+1}${a.new?", tên HLV có sau lần chạy đầu":""}${r.updated?", đọc lúc "+r.updated:""}`));
    td(r.level??a.level??"");const sv=td(r.svip==null?"":r.svip?"Có":"Không","l");if(r.svip_until)sv.append(el("small","","đến "+r.svip_until));
    td(short(r.bp)).title=num(r.bp)+" BP";for(const k of["fc","mc","cup","sp","evo","icon","phieu"])td(num(r[k]));td(r.ncl==null?"":r.ncl+" / "+r.tbv);
    const m=el("input");m.type="number";m.min=1;m.max=99;m.value=a.matches||"";m.placeholder=S.def||"";m.setAttribute("aria-label","Số trận của "+a.name);m.onchange=()=>edit({name:a.name,matches:m.value});td(null).append(m);
    const s=td(null,"l");s.append(el("span",cls(st.status),st.status));if(st.note)s.append(el("small","",st.note));
    if(st.status==="cần đăng nhập lại"){const b=el("button","line small","Đăng nhập");b.onclick=()=>{$("dlg").showModal();const c=S.creds.find(c=>c.name===a.name||c.user===a.new);$("cBot").value=a.bot;creds();if(c)pickCred(c)};s.append(b)}return tr}));
  const L=$("log"),bot=L.scrollHeight-L.scrollTop-L.clientHeight<30;L.textContent=S.log.join("\n")||"Nhật ký sẽ hiện ở đây.";if(bot)L.scrollTop=L.scrollHeight;
  const j=S.jp||{};$("jpRead").textContent=j.read?"Đọc từ agios lúc "+j.read+", cập nhật mỗi khi app chạy một acc.":"Số sẽ có sau khi app chạy acc đầu tiên.";
  $("jpPool").textContent=j.pool?num(j.pool)+" FC":"Chưa có số";$("jpInfo").textContent=j.pool?[j.rate&&"Tăng "+num(j.rate)+" FC/phút",j.median&&"mức nổ giữa "+num(j.median)+" FC",j.range&&"thấp đến cao "+j.range+" FC",j.every&&"khoảng "+j.every+" nổ một lần",j.next&&"dự kiến "+j.next].filter(Boolean).join(", "):"";
  $("jpRows").replaceChildren(...(j.wins||[]).map(w=>{const tr=el("tr");tr.append(el("td","l",w.time),el("td","",num(w.level)+" FC"),el("td","l",w.winner),el("td","",w.gap));return tr}));
  const u=S.update;$("upd").classList.toggle("hidden",!(u&&u.available));if(u&&u.available)$("updT").textContent="Có bản mới "+(u.latest||"");
}
async function poll(){const r=await api("/api/state");if(r.error){if(r.off)$("ttl").textContent=r.error;return}r.def=S&&S.def;S=r;const k=JSON.stringify(r);if(k!==last){last=k;draw();if($("dlg").open)creds()}}
let cur=null,skip=new Set();
const have=c=>c.key&&!c.gone;
function creds(){const b=+$("cBot").value,L=S.creds.filter(c=>c.bot===b),all=S.creds.length,n=S.creds.filter(have).length;
  $("extMsg").classList.toggle("hidden",S.ext[b]);$("cCount").textContent=all?`${n}/${all} acc đã có key`:"";
  const t=el("table"),B=el("tbody");t.append(B);for(const c of L){const tr=el("tr",cur===c.user?"sel":""),a=el("td","l"),m=el("td","l "+(have(c)?"ok":c.gone?"bad":"wait"),have(c)?(c.name||"có key"):c.gone?"key hỏng":"chưa có key"),z=el("td");a.append(el("b","",c.user));
    const go=el("button","line small",c.key?"Lấy lại":"Lấy key");go.disabled=S.running;go.onclick=()=>pickCred(c);const mv=el("button","line small","Sang bot "+(b?1:2));mv.onclick=()=>api("/api/cred/edit",{user:c.user,bot:b?0:1}).then(poll);
    const rm=el("button","line small","Xóa");rm.onclick=()=>{if(confirm("Xóa "+c.user+" khỏi danh sách này?"))api("/api/cred/edit",{user:c.user,remove:true}).then(poll)};z.append(go," ",mv," ",rm);tr.append(a,m,z);B.append(tr)}
  $("cList").replaceChildren(L.length?t:el("div","empty","Chưa có acc nào cho bot này."));$("cStart").classList.toggle("hidden",!!cur);$("cStart").disabled=S.running||!S.creds.some(c=>!have(c))}
async function copy(what,btn){const r=await api("/api/cred/copy",{user:cur,what});if(!r.ok)return toast(r.error,true);try{await navigator.clipboard.writeText(r.value)}catch(e){return toast("Trình duyệt chặn chép, hãy bấm vào trang này rồi thử lại",true)}if(btn){const o=btn.textContent;btn.textContent="Đã chép";setTimeout(()=>btn.textContent=o,1200)}}
async function pickCred(c){$("cBot").value=c.bot;if(!S.win[c.bot]){const r=await api("/api/cred/open",{bot:c.bot});if(!r.ok)return toast(r.error,true)}
  cur=c.user;$("curT").textContent=c.user;$("curP").textContent="Dùng cửa sổ trình duyệt của bot "+(c.bot+1)+". Nếu bot đang giữ acc khác, bấm Đăng xuất ở góc phải agios một lần.";$("curE").textContent="";$("curB").classList.remove("hidden");copy("user");poll().then(creds)}
function next(){const c=S.creds.find(c=>!have(c)&&!skip.has(c.user)&&c.bot===+$("cBot").value)||S.creds.find(c=>!have(c)&&!skip.has(c.user));if(c)return pickCred(c);cur=null;$("curB").classList.add("hidden");$("curT").textContent=skip.size?"Đã hết lượt":"Đã đủ key";$("curP").textContent=skip.size?skip.size+" acc bị bỏ qua, bấm Bắt đầu lấy key để làm lại.":"Đóng cửa sổ này rồi bấm Bắt đầu. App tự đăng nhập từng acc.";skip.clear();creds()}
$("cBot").onchange=()=>creds();$("extB").onclick=async()=>{const r=await api("/api/cred/open",{bot:+$("cBot").value});if(!r.ok)toast(r.error,true)};$("cStart").onclick=next;$("cSkip").onclick=()=>{skip.add(cur);next()};
$("cAdd").onclick=async()=>{const two=$("u2").value.trim(),r=await api("/api/cred/import",{text:$("cText").value,bot:two?-1:0});if(!r.ok)return toast(r.error,true);$("cText").value="";toast(`Đã thêm ${r.added} acc${r.bad?", bỏ qua "+r.bad+" dòng sai":""}`);await poll();creds()};
document.querySelectorAll("[data-c]").forEach(b=>b.onclick=()=>copy(b.dataset.c,b));
$("cKey").onclick=async()=>{$("curE").textContent="";let key="";try{key=await navigator.clipboard.readText()}catch(e){key=prompt("Dán sso_key vào đây")||""}const r=await api("/api/cred/key",{user:cur,key});if(!r.ok){$("curE").textContent=r.error;return}await poll();next()};
async function edit(b){await api("/api/account",b);poll()}
async function go(job){const r=await api("/api/start",{job});if(!r.ok)toast(r.error,true);poll()}
$("start").onclick=async()=>{if(S&&S.running){await api("/api/stop",{});toast("Đang dừng. Trận đang đá trên agios vẫn đá tiếp cho xong.")}else go($("job").value)};
$("scan").onclick=()=>go("scan");$("all").onchange=e=>edit({name:"*",enabled:e.target.checked});
$("add").onclick=()=>{$("dlg").showModal();creds()};$("x1").onclick=()=>$("dlg").close();
document.querySelectorAll("[data-open]").forEach(b=>b.onclick=()=>api("/api/open",{what:b.dataset.open}));
document.querySelectorAll("[data-dl]").forEach(b=>b.onclick=async()=>{const r=await fetch(b.dataset.dl,{headers:{"X-Token":TOKEN}}),a=el("a");a.href=URL.createObjectURL(await r.blob());a.download=b.dataset.n;a.click()});
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{document.querySelectorAll("nav button").forEach(x=>x.setAttribute("aria-selected",x===b));for(const i of["main","ev","set"])$(i).hidden=i!==b.dataset.t});
const F=["switch_minutes","matches","browser","discord_mode","update_repo","codes"],C=["gift_svip","gift_mail","gift_club","open_bp","open_sp","predict","headless","discord_enabled","auto_check_updates"];
async function load(){const s=await api("/api/settings");if(s.error)return;F.forEach(k=>$(k).value=s[k]);C.forEach(k=>$(k).checked=s[k]);$("u1").value=s.agios_user;const b=s.extra_bots[0]||{};$("u2").value=b.user||"";
  const ph=x=>x?"Đã lưu, để trống là giữ nguyên":"Mật khẩu";$("p1").placeholder=ph(s.agios_pass_set);$("p2").placeholder=ph(b.pass_set);$("p1").value=$("p2").value="";$("discord_webhook").value="";$("discord_webhook").placeholder=s.discord_webhook_set?"Đã lưu, để trống là giữ nguyên":"https://discord.com/api/webhooks/...";
  if(S)S.def=s.matches;last="";if(!s.welcomed&&!$("wel").open)$("wel").showModal()}
async function save(quiet){const b={agios_user:$("u1").value.trim(),agios_pass:$("p1").value,extra_bots:$("u2").value.trim()?[{user:$("u2").value.trim(),pass:$("p2").value}]:[],discord_webhook:$("discord_webhook").value.trim()};
  F.forEach(k=>b[k]=$(k).value);C.forEach(k=>b[k]=$(k).checked);const r=await api("/api/settings",b);if(!r.ok)return toast(r.error||"Không lưu được",true);await load();poll();if(!quiet)toast("Đã lưu cài đặt")}
$("save").onclick=()=>save();
$("dTest").onclick=async()=>{const r=await api("/api/discord/test",{url:$("discord_webhook").value.trim()});toast(r.ok?"Đã gửi tin thử":r.error,!r.ok)};
$("chk").onclick=async()=>{await save(true);toast("Đang kiểm tra");const r=await api("/api/update/check",{}),u=r.update||{};toast(u.error||(u.available?"Có bản mới":"Bạn đang dùng bản mới nhất"),!!u.error);poll()};
$("updB").onclick=async()=>{const r=await api("/api/update/apply",{});toast(r.ok?"Đang cài bản mới, app sẽ tự mở lại":r.error,!r.ok)};
$("welOk").onclick=async()=>{await api("/api/settings",{welcomed:true});$("wel").close()};
poll().then(load).then(poll);setInterval(poll,1500);
