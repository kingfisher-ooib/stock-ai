'use strict';

const token=document.querySelector('meta[name="pilot-token"]').content;
const PROFILE_PREFIX='stock-pilot-daily-v1:';
let state={history:[],policy:null};
const $=(selector,root=document)=>root.querySelector(selector);
const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
const form=$('#ticket-form');
const quickForm=$('#quick-form');

function jst(value){return value?`${value}:00+09:00`:''}
function number(data,name){return data.get(name)===''?null:data.get(name)}
function integer(data,name){const value=data.get(name);return value===''?null:Number(value)}
function checked(data,name){return data.get(name)==='on'}
function todayString(offset=0){const value=new Date();value.setDate(value.getDate()+offset);return `${value.getFullYear()}-${String(value.getMonth()+1).padStart(2,'0')}-${String(value.getDate()).padStart(2,'0')}`}
function localDateTime(){const d=new Date();return `${todayString()}T${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`}
function compactStamp(){return localDateTime().replace(/[-:T]/g,'')}
function profileKey(symbol){return `${PROFILE_PREFIX}${todayString()}:${symbol}`}

function readProfile(symbol){
  try{
    const value=JSON.parse(localStorage.getItem(profileKey(symbol))||'null');
    return value&&value.trade_date===todayString()&&value.symbol===symbol?value:null;
  }catch{return null}
}

function writeProfile(profile){localStorage.setItem(profileKey(profile.symbol),JSON.stringify(profile))}
function removeProfile(symbol){localStorage.removeItem(profileKey(symbol))}

function updateProfileStatus(){
  const symbol=quickForm.elements.symbol.value;
  const profile=readProfile(symbol);
  const status=$('#profile-status'),detail=$('#profile-detail'),blocker=$('#quick-blocker');
  $('.profile-dot').classList.toggle('ready',Boolean(profile));
  status.textContent=profile?`${symbol} の今日の設定あり`:'今日の設定なし';
  detail.textContent=profile?`${profile.saved_at.slice(11,16)} 保存 · 翌日自動失効`:`${symbol} を一度だけ設定します`;
  blocker.textContent=profile?'5項目と最終確認だけで安全判定できます。':'先に、この銘柄の今日の日次設定を保存してください。';
  blocker.classList.toggle('ready',Boolean(profile));
  $('.quick-action').disabled=!profile;
  quickPreview();
}

function profileFromDetailed(){
  const d=new FormData(form);
  const required=['lot_size','tick_size','lower_price_limit','upper_price_limit',
    'available_cash_yen','entry_fee_yen','exit_fee_yen','spread_bps','slippage_bps',
    'round_trip_cost_reserve_yen','open_positions','orders_today','unresolved_orders',
    'realized_pnl_today_yen','lot_source_id','tick_source_id','corporate_source_id','clear_through'];
  for(const name of required){if(d.get(name)==='')throw new Error(`${name} を入力してください`)}
  if(!checked(d,'lot_certified')||!checked(d,'tick_certified')||!checked(d,'corporate_certified')){
    throw new Error('売買単位・呼値・企業行動と分配金の確認が必要です');
  }
  const sourceIds=[d.get('lot_source_id'),d.get('tick_source_id'),d.get('corporate_source_id')];
  if(new Set(sourceIds).size!==sourceIds.length)throw new Error('証拠IDは重複できません');
  return {schema:'stock-pilot-browser-daily-profile-1',trade_date:todayString(),
    saved_at:jst(localDateTime()),symbol:d.get('symbol'),lot_size:integer(d,'lot_size'),
    tick_size:number(d,'tick_size'),lower_price_limit:number(d,'lower_price_limit'),
    upper_price_limit:number(d,'upper_price_limit'),available_cash_yen:number(d,'available_cash_yen'),
    entry_fee_yen:number(d,'entry_fee_yen'),exit_fee_yen:number(d,'exit_fee_yen'),
    spread_bps:number(d,'spread_bps'),slippage_bps:number(d,'slippage_bps'),
    round_trip_cost_reserve_yen:number(d,'round_trip_cost_reserve_yen'),
    open_positions:integer(d,'open_positions'),orders_today:integer(d,'orders_today'),
    unresolved_orders:integer(d,'unresolved_orders'),
    realized_pnl_today_yen:number(d,'realized_pnl_today_yen'),
    lot_source_id:d.get('lot_source_id'),tick_source_id:d.get('tick_source_id'),
    corporate_source_id:d.get('corporate_source_id'),clear_through:d.get('clear_through')};
}

function intentFromQuick(){
  const d=new FormData(quickForm),symbol=d.get('symbol'),profile=readProfile(symbol);
  if(!profile)throw new Error(`${symbol} の今日の日次設定がありません`);
  if(!checked(d,'all_confirmed'))throw new Error('最終確認が必要です');
  const observed=localDateTime(),stamp=compactStamp();
  return {intent_id:`pilot-${symbol}-${stamp}`,trade_date:todayString(),symbol,
    account_type:'cash',side:'BUY',signal_source:'user_decision_not_system_recommendation',
    limit_price:number(d,'limit_price'),stop_price:number(d,'stop_price'),
    exit_deadline:d.get('exit_deadline'),lot_size:profile.lot_size,tick_size:profile.tick_size,
    available_cash_yen:profile.available_cash_yen,entry_fee_yen:profile.entry_fee_yen,
    exit_fee_yen:profile.exit_fee_yen,spread_bps:profile.spread_bps,
    slippage_bps:profile.slippage_bps,round_trip_cost_reserve_yen:profile.round_trip_cost_reserve_yen,
    open_positions:profile.open_positions,orders_today:profile.orders_today,
    unresolved_orders:profile.unresolved_orders,realized_pnl_today_yen:profile.realized_pnl_today_yen,
    quote_evidence:{source_id:`marketspeed-quick-quote-${symbol}-${stamp}`,
      observed_at:jst(observed),reference_price:number(d,'reference_price')},
    market_evidence:{source_id:`marketspeed-quick-market-${symbol}-${stamp}`,
      observed_at:jst(observed),trading_state:'open',restriction_state:'none',
      acceptance_state:'accepting',lower_price_limit:profile.lower_price_limit,
      upper_price_limit:profile.upper_price_limit},
    lot_evidence:{source_id:profile.lot_source_id,certified:true},
    tick_evidence:{source_id:profile.tick_source_id,certified:true},
    corporate_evidence:{source_id:profile.corporate_source_id,certified:true,
      action_state:'no_action',distribution_state:'no_event',clear_through:profile.clear_through},
    user_confirmations:{symbol_selected_by_user:true,gap_risk_acknowledged:true,
      strategy_not_validated_acknowledged:true,manual_order_entry_only:true}};
}

function intentFromForm(){const d=new FormData(form),observed=jst(d.get('observed_at'));return {
  intent_id:d.get('intent_id'),trade_date:d.get('trade_date'),symbol:d.get('symbol'),account_type:'cash',side:'BUY',signal_source:'user_decision_not_system_recommendation',limit_price:number(d,'limit_price'),stop_price:number(d,'stop_price'),exit_deadline:d.get('exit_deadline'),lot_size:integer(d,'lot_size'),tick_size:number(d,'tick_size'),available_cash_yen:number(d,'available_cash_yen'),entry_fee_yen:number(d,'entry_fee_yen'),exit_fee_yen:number(d,'exit_fee_yen'),spread_bps:number(d,'spread_bps'),slippage_bps:number(d,'slippage_bps'),round_trip_cost_reserve_yen:number(d,'round_trip_cost_reserve_yen'),open_positions:integer(d,'open_positions'),orders_today:integer(d,'orders_today'),unresolved_orders:integer(d,'unresolved_orders'),realized_pnl_today_yen:number(d,'realized_pnl_today_yen'),quote_evidence:{source_id:d.get('quote_source_id'),observed_at:observed,reference_price:number(d,'reference_price')},market_evidence:{source_id:d.get('market_source_id'),observed_at:observed,trading_state:d.get('trading_state'),restriction_state:d.get('restriction_state'),acceptance_state:d.get('acceptance_state'),lower_price_limit:number(d,'lower_price_limit'),upper_price_limit:number(d,'upper_price_limit')},lot_evidence:{source_id:d.get('lot_source_id'),certified:checked(d,'lot_certified')},tick_evidence:{source_id:d.get('tick_source_id'),certified:checked(d,'tick_certified')},corporate_evidence:{source_id:d.get('corporate_source_id'),certified:checked(d,'corporate_certified'),action_state:checked(d,'corporate_certified')?'no_action':'unknown',distribution_state:checked(d,'corporate_certified')?'no_event':'unknown',clear_through:d.get('clear_through')},user_confirmations:{symbol_selected_by_user:checked(d,'symbol_selected_by_user'),gap_risk_acknowledged:checked(d,'gap_risk_acknowledged'),strategy_not_validated_acknowledged:checked(d,'strategy_not_validated_acknowledged'),manual_order_entry_only:checked(d,'manual_order_entry_only')}}}

async function api(path,options={}){const response=await fetch(path,options);const value=await response.json();if(!response.ok)throw new Error(value.message||value.error||'処理に失敗しました');return value}
async function post(path,value){return api(path,{method:'POST',headers:{'Content-Type':'application/json','X-Pilot-Token':token},body:JSON.stringify(value)})}

function riskPreview(limit,stop,profile){
  const lot=Number(profile?.lot_size),reserve=Number(profile?.round_trip_cost_reserve_yen);
  const cash=Number(profile?.available_cash_yen);
  if(!limit||!stop||!lot||limit<=stop||!Number.isFinite(reserve)){setRisk(null);return}
  const riskLot=(limit-stop)*lot+reserve;
  const qty=riskLot<=100&&limit*lot<=10000&&limit*lot<=cash?lot:0;
  setRisk(qty?riskLot:null,qty,qty*limit);
}
function quickPreview(){const d=new FormData(quickForm);riskPreview(Number(d.get('limit_price')),Number(d.get('stop_price')),readProfile(d.get('symbol')))}
function detailedPreview(){const d=new FormData(form);riskPreview(Number(d.get('limit_price')),Number(d.get('stop_price')),{lot_size:d.get('lot_size'),round_trip_cost_reserve_yen:d.get('round_trip_cost_reserve_yen'),available_cash_yen:d.get('available_cash_yen')})}
function setRisk(risk,quantity='—',notional='—'){const capped=risk===null?0:Math.min(100,Math.max(0,risk));$('#risk-fill').style.height=`${capped}%`;$('#risk-value').textContent=risk===null?'—':Math.round(risk);$('#quantity-preview').textContent=quantity==='—'?'—':`${quantity}株`;$('#notional-preview').textContent=notional==='—'?'—':`${Math.round(notional).toLocaleString()}円`}

function renderResult(value,file){const result=value.result,ready=Boolean(result.manual_ticket);$('#status-preview').textContent=ready?'手動確認へ':'停止';$('#status-preview').className=`status ${ready?'ready':'blocked'}`;const reasons=result.reason_codes||[];$('#result-panel').innerHTML=ready?`<strong>READY</strong><p>${result.manual_ticket.quantity}株・指値 ${result.manual_ticket.limit_price}円。ファイル: ${escapeHtml(file)}</p><p>注文は送信していません。証券画面で直前確認してください。</p>`:`<strong>BLOCKED</strong><ul>${reasons.map(x=>`<li>${escapeHtml(x)}</li>`).join('')}</ul><p>ファイル: ${escapeHtml(file)}</p>`;if(result.calculation){const c=result.calculation;setRisk(Number(c.modeled_loss_yen||0),c.quantity||0,Number(c.notional_yen||0))}}
function renderError(error){$('#status-preview').textContent='入力エラー';$('#status-preview').className='status blocked';$('#result-panel').innerHTML=`<strong>保存していません</strong><p>${escapeHtml(error.message)}</p>`}

quickForm.addEventListener('input',quickPreview);
quickForm.elements.symbol.addEventListener('change',updateProfileStatus);
quickForm.addEventListener('submit',async event=>{event.preventDefault();const button=$('button[type="submit"]',quickForm);button.disabled=true;button.textContent='検査中…';try{const value=await post('/api/tickets',intentFromQuick());renderResult(value,value.file);await loadState()}catch(error){renderError(error)}finally{button.disabled=!readProfile(quickForm.elements.symbol.value);button.textContent='安全判定を実行'}});

form.addEventListener('input',detailedPreview);
form.addEventListener('submit',async event=>{event.preventDefault();const button=$('button[type="submit"]',form);button.disabled=true;button.textContent='検査中…';try{const value=await post('/api/tickets',intentFromForm());renderResult(value,value.file);await loadState()}catch(error){renderError(error)}finally{button.disabled=false;button.textContent='詳細入力のまま判定'}});
$('#save-daily-profile').addEventListener('click',()=>{try{const profile=profileFromDetailed();writeProfile(profile);quickForm.elements.symbol.value=profile.symbol;updateProfileStatus();$('#daily-settings').open=false;window.scrollTo({top:0,behavior:'smooth'})}catch(error){$('#daily-settings').open=true;renderError(error)}});
$('#open-daily-settings').addEventListener('click',()=>{form.elements.symbol.value=quickForm.elements.symbol.value;$('#daily-settings').open=true;$('#daily-settings').scrollIntoView({behavior:'smooth',block:'start'})});
$('#toggle-full-details').addEventListener('click',event=>{const panel=$('#daily-settings');const showing=panel.classList.toggle('show-full');event.currentTarget.textContent=showing?'日次設定だけを表示':'全項目の詳細判定を表示'});

$$('.tab').forEach(button=>button.addEventListener('click',()=>{$$('.tab').forEach(x=>x.classList.toggle('active',x===button));$$('.view').forEach(x=>x.classList.toggle('active',x.id===button.dataset.view));if(button.dataset.view==='history')renderHistory()}));
function renderHistory(){const root=$('#history-list');if(!state.history.length){root.innerHTML='<div class="result-panel">まだ保存記録がありません。</div>';return}root.innerHTML=state.history.map(row=>`<div class="history-row"><strong>${row.kind==='ticket'?'注文票':'結果記録'} · ${escapeHtml(row.symbol||'—')}</strong><code>${escapeHtml(row.file)}</code><span>${escapeHtml(row.status)}</span></div>`).join('')}
function fillTicketSelect(){const select=$('#ticket-file'),tickets=state.history.filter(x=>x.kind==='ticket'&&x.manual_ticket);select.innerHTML=tickets.length?tickets.map(x=>`<option value="${escapeHtml(x.file)}">${escapeHtml(x.symbol)} · ${escapeHtml(x.intent_id)}</option>`).join(''):'<option value="">READY注文票なし</option>'}
async function sha256(text){const data=new TextEncoder().encode(text);const hash=await crypto.subtle.digest('SHA-256',data);return [...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,'0')).join('')}
$('#receipt-form').addEventListener('submit',async event=>{event.preventDefault();const d=new FormData(event.currentTarget),outcome=d.get('outcome'),filled=Number(d.get('filled_quantity')),average=d.get('average_price');try{const value=await post('/api/receipts',{ticket_file:d.get('ticket_file'),report:{reported_at:jst(d.get('reported_at')),source_id:d.get('source_id'),outcome,filled_quantity:filled,average_price:average===''?null:average,broker_order_id_sha256:await sha256(d.get('broker_order_id')),protective_exit_status:d.get('protective_exit_status')}});removeProfile(value.result.symbol);updateProfileStatus();$('#receipt-result').innerHTML=`<strong>${escapeHtml(value.result.status)}</strong><p>${escapeHtml(value.file)} に新規保存しました。日次設定は安全のため失効しました。</p>`;await loadState()}catch(error){$('#receipt-result').innerHTML=`<strong>保存していません</strong><p>${escapeHtml(error.message)}</p>`}});
function escapeHtml(value){return String(value).replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]))}
async function loadState(){state=await api('/api/state');renderHistory();fillTicketSelect()}
$('#refresh-history').addEventListener('click',loadState);

document.addEventListener('DOMContentLoaded',()=>{
  form.elements.trade_date.value=todayString();form.elements.exit_deadline.value=todayString(3);
  form.elements.clear_through.value=todayString(3);form.elements.observed_at.value=localDateTime();
  quickForm.elements.exit_deadline.value=todayString(3);
  $('#receipt-form').elements.reported_at.value=localDateTime();
  updateProfileStatus();loadState().catch(error=>{$('#history-list').textContent=error.message});
});
