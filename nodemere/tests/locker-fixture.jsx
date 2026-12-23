// Test-only fixture served by local Vite. No account, provider or backend access.
import React from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { Locker } from '../src/sonar/components/DemoControl';
import { api } from '../src/sonar/lib/api';
import '../src/index.css';
import '../src/sonar/dashboard-responsive.css';
import '../src/sonar/dashboard-phone.css';

const id = 'aa9e5bb3-1f0d-486e-9e2b-5bb41c3a3ae1';
const old = 'ba9e5bb3-1f0d-486e-9e2b-5bb41c3a3ae2';
const now = '2026-12-23T12:00:00Z';
const role = new URLSearchParams(location.search).get('role') || 'owner';
const status = {role, business: {name:"Judy's Salon", demo_state:'active', demo_generation:4}, history:[],
  viewers:[], line_configured:true,email_configured:true};
const saved = {role, generation:4, state:'active', active:{id, state:'Unsaved Changes',can_save:true},
  cleanup:[],items:[
    {id,name:"Judy's Salon",created_at:now,saved_at:now,version:1,report_id:'report-a',assets:'References present',approval_state:'draft',deletion_state:'available'},
    {id:old,name:"Pat's Salon",created_at:now,saved_at:now,version:1,report_id:'report-b',assets:'References present',approval_state:'draft',deletion_state:'available'}
  ]};
const clone = value => JSON.parse(JSON.stringify(value));
api.demoStatus = async () => clone(status);
api.demoSnapshots = async () => clone(saved);
const reset = () => {
  status.business = {name:'Demo',demo_state:'ready',demo_generation:5};
  saved.generation=5;saved.state='ready';saved.active={id:null,state:'Not Saved',can_save:false};
};
api.demoControl = async () => { reset(); return {outcome:'completed'}; };
window.fixtureActions=[];
api.demoSnapshotAction = async body => {
  window.fixtureActions.push(body);
  const item=saved.items.find(row=>row.id===body.snapshot_id);
  if (body.action==='reveal') return {code:'00123456'};
  if (body.action==='save' || body.action==='save_reset') {
    saved.active.state='Saved';saved.items[0].version++;
    if (body.action==='save_reset') reset();
    return {saved:true};
  }
  if (body.action==='restore') {
    status.business={name:item.name,demo_state:'active',demo_generation:5};
    saved.active={id:item.id,state:'Saved',can_save:true};saved.state='active';
    return {restored:true};
  }
  if (body.action==='delete_preview') return {keep_voice:true,active:saved.active.id===body.snapshot_id};
  if (body.action==='delete') {
    if (saved.active.id===body.snapshot_id) reset();
    saved.items=saved.items.filter(row=>row.id!==body.snapshot_id);return {accepted:true};
  }
  return {ok:true};
};
createRoot(document.getElementById('root')).render(<MemoryRouter><Locker/></MemoryRouter>);
