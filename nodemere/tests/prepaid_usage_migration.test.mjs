import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const {PGlite}=require('@electric-sql/pglite');
const db=new PGlite();
const user_id='11111111-1111-4111-8111-111111111111', business_id=1;
await db.exec(`create role anon; create role authenticated; create role service_role bypassrls;
create table users(id uuid primary key,stripe_subscription_id text, plan text default 'free',account_status text default 'active',subscription_status text,source text,billing_period text,months_subscribed int,trial_start_date date,trial_end_date date,started_trial boolean,card_retries int,log text);
create table businesses(id bigint primary key,user_id uuid not null,is_demo boolean,current_cycle_started_at timestamptz,current_cycle_ends_at timestamptz,current_cycle_included_seconds bigint,current_cycle_used_seconds bigint,current_cycle_overage_seconds bigint);
create table plans(slug text primary key, entitlements jsonb not null);
insert into users values('${user_id}');
insert into businesses(id,user_id,is_demo) values(1,'${user_id}',false);
insert into plans values('essentials','{"included_call_minutes":200,"overage_enabled":true,"overage_price_per_minute_cents":30,"overage_cap_cents":2500}');`);
await db.exec(`alter default privileges in schema public grant all on tables to anon,authenticated,service_role;
alter default privileges in schema public grant all on sequences to anon,authenticated,service_role;
alter default privileges in schema public grant execute on functions to anon,authenticated,service_role;`);
await db.exec(await readFile(new URL('../supabase/migrations/20261230023740_nodemere_prepaid_usage.sql',import.meta.url),'utf8'));
const call=async(action,data={})=>(await db.query('select public.nodemere_prepaid_usage_action($1,$2::jsonb) v',[action,JSON.stringify(data)])).rows[0].v;
const id={user_id,business_id}, term={...id,subscription_id:'sub_test',invoice_id:'in_first',plan:'Essentials',term_months:3,period_start:'2028-01-31T00:00:00Z',period_end:'2028-04-30T00:00:00Z',paid_at:'2028-01-31T00:00:00Z'};
const snap=at=>call('snapshot',{...id,at});
assert.equal((await snap('2027-01-01')).managed,false);
await db.exec("update users set stripe_subscription_id='sub_conflict',plan='pro'"); await assert.rejects(()=>call('activate',term)); await db.exec("update users set stripe_subscription_id=null,plan='free'");
assert.equal((await call('activate',term)).managed,true);
await call('activate',term); assert.equal((await call('has_history',id)).has_history,true); assert.equal((await db.query('select months_subscribed from users')).rows[0].months_subscribed,3);
await assert.rejects(()=>call('activate',{...term,paid_at:'2028-02-01T00:00:00Z'}));
assert.equal((await snap('2028-02-01')).period_end,'2028-02-29T00:00:00+00:00');
assert.equal((await snap('2028-03-01')).period_end,'2028-03-31T00:00:00+00:00');
const record=async(call_id,started_at,duration_seconds)=>call('record',{...id,call_id,started_at,duration_seconds,at:'2028-03-01T00:00:00Z'});
await record('pre-anchor','2028-01-30T23:59:30Z',90); assert.equal((await snap('2028-02-01')).used_seconds,60);
await record('call1','2028-02-28T20:00:00Z',12600);
await record('call1','2028-02-28T20:00:00Z',12000); // stale callback
await record('split','2028-02-28T23:59:30Z',90); // 30 sec old, 60 new
assert.equal((await snap('2028-02-28')).used_seconds,12690);
assert.equal((await snap('2028-03-01')).used_seconds,60);
await call('close',{at:'2028-03-01T00:00:00Z'});
let items=(await call('pending')).items;
assert.equal(items.reduce((s,x)=>s+x.amount_cents,0),360);
assert.equal((await snap('2028-03-01')).billing_blocked,true);
for(const item of items){const claimed=await call('claim',{outbox_id:item.id}); assert.ok(claimed.idempotency_key); assert.equal((await call('overage',{outbox_id:item.id})).state,'unknown'); assert.ok((await call('pending')).items.some(x=>x.id===item.id && x.state==='unknown')); await assert.rejects(()=>call('claim',{outbox_id:item.id})); await call('resolve',{outbox_id:item.id,state:'paid',provider_id:'pi_'+item.id});}
assert.equal((await snap('2028-03-01')).billing_blocked,false);
await record('late','2028-02-28T11:00:00Z',36000);
items=(await call('pending')).items;
assert.equal(items.reduce((s,x)=>s+x.amount_cents,0),2140); // total max $25
await record('late','2028-02-28T11:00:00Z',36000);
assert.equal((await call('pending')).items.length,1);
await assert.rejects(()=>record('late','2028-02-28T12:00:00Z',36000));
await assert.rejects(()=>snap('2028-05-01'));
await call('activate',{...term,invoice_id:'in_renewal',period_start:'2028-04-30T00:00:00Z',period_end:'2028-07-31T00:00:00Z',paid_at:'2028-04-30T00:00:00Z'});
assert.equal((await snap('2028-06-01')).period_end,'2028-06-30T00:00:00+00:00');
await call('cancel',{user_id,subscription_id:'sub_test',ended_at:'2028-07-01T00:00:00Z',at:'2028-07-01T00:00:00Z'});
assert.equal((await snap('2028-07-02')).managed,false); assert.equal((await db.query('select plan from users')).rows[0].plan,'free'); await call('activate',term);assert.equal((await db.query('select plan from users')).rows[0].plan,'free');
assert.equal((await call('recognize',{subscription_id:'sub_test'})).managed,true);
assert.equal((await record('postcancel','2028-07-02T00:00:00Z',120)).managed,false);
assert.equal((await record('latecancel','2028-06-29T00:00:00Z',120)).managed,true);
await call('activate',{...term,subscription_id:'sub_next',invoice_id:'in_next',period_start:'2028-08-01T00:00:00Z',period_end:'2028-11-01T00:00:00Z',paid_at:'2028-08-01T00:00:00Z'}); await call('cancel',{user_id,subscription_id:'sub_next',ended_at:'2028-11-10T00:00:00Z',at:'2028-11-10T00:00:00Z'});
assert.equal((await call('recognize',{subscription_id:'sub_next'})).ended_at,'2028-11-10T00:00:00+00:00');
assert.equal((await db.query("select has_function_privilege('authenticated','public.nodemere_prepaid_usage_action(text,jsonb)','EXECUTE') as yes")).rows[0].yes,false);
for(const role of ['anon','authenticated']){
  assert.equal((await db.query('select has_sequence_privilege($1,\'public.nodemere_prepaid_overages_id_seq\',\'USAGE\') as yes',[role])).rows[0].yes,false);
  assert.equal((await db.query('select has_table_privilege($1,\'public.nodemere_prepaid_overages\',\'SELECT\') as yes',[role])).rows[0].yes,false);
}
await db.exec('set role service_role');
assert.equal((await call('recognize',{subscription_id:'sub_next'})).managed,true);
await db.exec('reset role');
console.log('Prepaid usage: leap-year anchor, monthly reset, cumulative callback, late charge, capped delta, claim lock, renewal/cancel, grants passed');
await db.close();





