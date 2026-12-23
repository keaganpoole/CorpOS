// Test only: the browser receives the Python report model and PDF through intercepted local routes.
import React from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import DemoPreparationReport from '../src/sonar/components/DemoPreparationReport';
import { api } from '../src/sonar/lib/api';
import '../src/index.css';
import '../src/sonar/dashboard-responsive.css';
import '../src/sonar/dashboard-phone.css';
let data;
api.demoReport=async()=>data || (data=await (await fetch('/tests/report-model.json')).json());
api.downloadDemoReport=async()=>await (await fetch('/tests/report-fixture.pdf')).blob();
api.approveDemoReport=async(id,review)=>{
  window.lastReview=review;
  data={...data,approval_state:'approved',approved_version:data.version,approved_at:'2026-12-23T13:00:00Z'};
  return data;
};
createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={['/locker/report/fixture?version=1']}>
  <Routes><Route path="/locker/report/:reportId" element={<DemoPreparationReport/>}/></Routes>
</MemoryRouter>);
