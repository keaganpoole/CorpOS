import React, {useState} from 'react';
import {createRoot} from 'react-dom/client';
import {CallerAuthenticationPreferences} from '../src/sonar/pages/SettingsPage.jsx';
import '../src/index.css';
function Fixture(){
 const [calls,setCalls]=useState({verify_new_bookings:false,verify_new_registrations:false,unrelated:true});
 window.savedCalls=calls;
 return <div className="settings-preferences max-w-2xl p-4"><CallerAuthenticationPreferences compact={innerWidth<600} calls={calls} onChange={(key,value)=>setCalls(prev=>({...prev,[key]:value}))}/></div>;
}
createRoot(document.getElementById('root')).render(<Fixture/>);
