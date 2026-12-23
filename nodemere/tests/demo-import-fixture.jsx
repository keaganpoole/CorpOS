// Synthetic import review. No customer records or external services are contacted.
import React from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Link, Routes, Route } from 'react-router-dom';
import { DemoImportProvider, DemoImportEntry } from '../src/sonar/components/DemoImport';
import { api } from '../src/sonar/lib/api';
import '../src/index.css';
import '../src/sonar/dashboard-responsive.css';
import '../src/sonar/dashboard-phone.css';

const reviewId='12345678-1234-1234-1234-123456789012';
const demoId='87654321-4321-4321-4321-210987654321';
let bio='A partial biography';
const makeReview=()=>({review_id:reviewId,prospect:'Judy’s Salon',revision:bio,
  counts:{profile:{conflict:1},services:{ready:1,conflict:1},activity:{skipped:1}},
  items:[
    {id:'bio',category:'profile',label:'about us',field:'about_us',existing:bio,proposed:'Family business since 1994.',state:'conflict',actions:['keep','overwrite','append'],revision:bio},
    {id:'price',category:'services',label:'Haircut',field:'price',existing:{price_min:50},proposed:{price_min:55},state:'conflict',actions:['keep','overwrite'],revision:'same-price'},
    {id:'name',category:'services',label:'Blowout',field:'record',existing:null,proposed:{name:'Blowout',price_min:35},state:'ready',actions:[],revision:'new'}],
  skipped:[{category:'activity',label:'Call history',reason:'Demo-only data excluded'}]});
api.demoImportAccess=async ({demo_id,code})=>{
  if(demo_id!==demoId||code!=='00001234') throw new Error('The Demo ID or code is incorrect.');
  return {review_id:reviewId};
};
api.demoImportScan=async ()=>makeReview();
api.demoImportApply=async (id,body)=>{
  if(body.revision!==bio) throw new Error('Customer data changed');
  window.lastApply=body;
  return {summary:{added:1,updated:1,retained:1,skipped:1,failed:0},knowledge:'refresh requested'};
};
api.demoImportCancel=async()=>{window.didCancel=true;return {canceled:true};};
createRoot(document.getElementById('root')).render(<MemoryRouter>
  <DemoImportProvider>
    <main className="min-h-screen bg-[#020202] p-6 font-sans text-zinc-100">
      <nav className="mb-5 flex gap-4"><Link to="/">Settings</Link><Link to="/profile">Edit business</Link></nav>
      <Routes><Route path="/" element={<DemoImportEntry/>}/><Route path="/profile" element={<button onClick={()=>{bio='Updated bio from Settings';}}>Save edited bio</button>}/></Routes>
    </main>
  </DemoImportProvider>
</MemoryRouter>);
