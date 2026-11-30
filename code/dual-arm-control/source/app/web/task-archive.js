const $=id=>document.getElementById(id);
let modules=[],busy=false,csrf=null;
const selected=new URLSearchParams(location.search).get('archive');
const verified=m=>!!m.verification;
const date=value=>Number.isFinite(value)?new Date(value*1000).toLocaleString('zh-CN',{hour12:false}):'—';
function message(text,bad=false){$('archive-message').textContent=text;$('archive-message').classList.toggle('archive-error',bad);}
async function api(path,body){
 if(body!==undefined&&!csrf)csrf=(await api('/session')).csrf;
 const r=await fetch('/api/teaching'+path,body===undefined?{cache:'no-store',signal:AbortSignal.timeout(5000)}:{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(body)});
 const data=await r.json();if(!r.ok)throw Error(data.error||'请求失败');return data;
}
function controls(){for(const el of document.querySelectorAll('#saved-tasks button,#saved-tasks input,#saved-tasks select'))el.disabled=busy;}
async function action(work){if(busy)return;busy=true;controls();try{await work();}catch(e){message(e.message,true);}finally{busy=false;controls();}}
function render(){
 const query=$('archive-search').value.trim().toLocaleLowerCase(),filter=$('archive-filter').value;
 const items=modules.filter(m=>(filter==='all'||verified(m)===(filter==='verified'))&&[m.name,m.source?.name].some(v=>String(v||'').toLocaleLowerCase().includes(query)));
 $('archive-count').textContent=`${items.length} / ${modules.length}`;$('archive-list').replaceChildren();
 if(!items.length){const p=document.createElement('p');p.className='archive-empty';p.textContent=modules.length?'没有符合搜索条件的任务。':'暂无任务存档。在机器人示教中保存步骤、填写任务名称后，即可存档到这里。';$('archive-list').append(p);return;}
 for(const item of items){
  const card=document.createElement('article');card.className='archive-card';card.dataset.archive=item.id;card.classList.toggle('archive-selected',item.id===selected);
  card.innerHTML='<div class="panel-heading"><h3></h3><span class="badge"></span></div><div class="archive-meta"><span data-meta="steps"></span><span data-meta="source"></span><span data-meta="date"></span></div><div class="archive-actions"><button type="button" class="primary" data-action="load">载入示教副本</button><button type="button" data-action="rename">重命名</button></div><form class="archive-rename" hidden><label>新的任务名称<input maxlength="80" required></label><button type="submit">保存名称</button><button type="button" data-action="cancel">取消</button></form>';
  card.querySelector('h3').textContent=item.name;
  const badge=card.querySelector('.badge');badge.textContent=verified(item)?'已完整执行验证':'待实机验证';badge.classList.add(verified(item)?'good':'warn');
  card.querySelector('[data-meta="steps"]').textContent=`${item.frame_count} 步 · 双臂与双手`;
  card.querySelector('[data-meta="source"]').textContent=`来源：${item.source?.name||'示教序列'} · 版本 ${item.source?.revision??'—'}`;
  card.querySelector('[data-meta="date"]').textContent=`存档：${date(item.created_at)}`;
  const form=card.querySelector('form'),input=form.querySelector('input');input.value=item.name;
  card.querySelector('[data-action="rename"]').onclick=()=>{form.hidden=false;input.focus();input.select();};
  card.querySelector('[data-action="cancel"]').onclick=()=>{input.value=item.name;form.hidden=true;};
  form.onsubmit=e=>{e.preventDefault();void action(async()=>{const updated=await api('/rename-task',{module_id:item.id,expected_name:item.name,name:input.value});modules=modules.map(m=>m.id===item.id?updated:m);render();message(`已重命名为「${updated.name}」。步骤与参数保持不变。`);});};
  card.querySelector('[data-action="load"]').onclick=()=>action(async()=>{const copy=await api('/load-task',{module_id:item.id});location.assign('/teaching.html?recording='+encodeURIComponent(copy.id));});
  $('archive-list').append(card);
 }
 controls();
}
async function refresh(){const result=await api('/task-library');modules=result.modules.sort((a,b)=>b.created_at-a.created_at);render();message(`已读取 ${modules.length} 个任务存档。载入只创建副本，不启动设备。`);}
$('archive-search').oninput=render;$('archive-filter').onchange=render;
$('archive-refresh').onclick=()=>action(refresh);
window.addEventListener('pageshow',e=>{if(e.persisted)void action(refresh);});
void action(refresh);
