import React from 'react';
import { createRoot } from 'react-dom/client';
import { ServiceModal } from '../src/pages/Onboarding2Page';
import { SettingsServiceModal } from '../src/sonar/pages/SettingsPage';
import '../src/index.css';
const params = new URLSearchParams(location.search);
const Modal = params.get('view') === 'onboarding' ? ServiceModal : SettingsServiceModal;
const record = params.has('edit') ? {id:'fixture-service', name:'Haircut', description:'A fictional salon service', duration_minutes:75, price_min:60, unit:'session', is_active:true} : null;
createRoot(document.getElementById('root')).render(<Modal initialService={record} industry="Hair Salon" onClose={() => {window.closedFixture=true;}} onSave={draft => {window.savedFixture=draft;}} />);
