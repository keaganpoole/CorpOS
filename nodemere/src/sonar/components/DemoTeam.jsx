import React, { useCallback, useEffect, useState } from 'react';
import { Check, Copy, KeyRound, Plus, RefreshCw, Users, X } from 'lucide-react';
import { api } from '../lib/api';
import CubePreloader from './CubePreloader';
import './DemoTeam.css';

const stamp = value => value ? new Date(value).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'}) : '—';
function invitationStatus(invite) {
  if (invite.joined_at) return 'Joined';
  if (invite.revoked_at) return 'Revoked';
  if (Date.parse(invite.expires_at)<=Date.now()) return 'Expired';
  return invite.opened_at ? 'Opened' : 'Pending';
}

export default function DemoTeam() {
  const [data,setData]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [inviteOpen,setInviteOpen]=useState(false);
  const [label,setLabel]=useState('');
  const [email,setEmail]=useState('');
  const [link,setLink]=useState('');
  const [copied,setCopied]=useState(false);
  const [reset,setReset]=useState(null);
  const [password,setPassword]=useState('');
  const load=useCallback(async()=>{
    try {setData(await api.demoTeam());setError('');}
    catch(err){setError(err.message);}
  },[]);
  useEffect(()=>{
    void load();
    const timer=setInterval(()=>{if(!document.hidden)void load();},10000);
    return()=>clearInterval(timer);
  },[load]);
  const run=async fn=>{
    setBusy(true);setError('');
    try{await fn();await load();}catch(err){setError(err.message);}finally{setBusy(false);}
  };
  const openInvite=()=>{setInviteOpen(true);setLink('');setLabel('');setEmail('');setCopied(false);};
  const close=()=>{setInviteOpen(false);setReset(null);setPassword('');setLink('');};
  const copy=async()=>{
    try{await navigator.clipboard.writeText(link);setCopied(true);}
    catch{setError('Select the invitation link to copy it.');}
  };
  return <section className="locker-team">
    <header className="locker-team-heading"><h2>Team</h2><div className="locker-team-actions"><button className="locker-team-button" onClick={()=>void load()} aria-label="Refresh team"><RefreshCw size={14}/></button><button className="locker-team-button locker-team-primary" disabled={busy} onClick={openInvite}><Plus size={14}/>Invite rep</button></div></header>
    {error && <p className="locker-team-error" role="alert">{error}</p>}
    {!data ? !error && <div className="locker-team-loader"><CubePreloader/></div> : <>
      <div className="locker-team-metrics">
        <div><Users size={16}/><span>Representatives</span><strong>{data.reps.length}</strong></div>
        <div><i className="locker-team-presence online"/><span>Online</span><strong>{data.reps.filter(rep=>rep.online).length}</strong></div>
        <div><span>Invitations pending</span><strong>{data.invites.filter(i=>['Pending','Opened'].includes(invitationStatus(i))).length}</strong></div>
        <div><span>Joined</span><strong>{data.invites.filter(i=>invitationStatus(i)==='Joined').length}</strong></div>
      </div>
      <div className="locker-team-section"><h3>Representatives</h3><div className="locker-team-table-scroll"><table><thead><tr><th>Name</th><th>Status</th><th>Joined</th><th>Last active</th><th>Actions</th></tr></thead><tbody>
        {data.reps.map(rep=><tr key={rep.id}><td><div className="locker-team-person"><span className="locker-team-avatar">{rep.photo?<img src={`data:image/jpeg;base64,${rep.photo}`} alt=""/>:(rep.name||rep.email).split(/\s+/).slice(0,2).map(word=>word[0]).join('').toUpperCase()}</span><div><strong>{rep.name}</strong><small>{rep.email}</small></div></div></td>
          <td><span className="locker-team-status"><i className={`locker-team-presence ${rep.online?'online':''}`}/>{!rep.enabled?'Disabled':rep.online?'Online':'Offline'}</span></td><td>{stamp(rep.joined_at)}</td><td>{stamp(rep.last_active_at)}</td>
          <td><div className="locker-team-actions"><button className="locker-team-button" disabled={busy} onClick={()=>{setReset(rep);setPassword('');}}><KeyRound size={12}/>Reset password</button><button className="locker-team-button" disabled={busy} onClick={()=>void run(()=>api.demoTeamAccess(rep.id,!rep.enabled))}>{rep.enabled?'Disable':'Enable'}</button></div></td></tr>)}
      </tbody></table>{!data.reps.length&&<div className="locker-team-empty">No representatives yet.</div>}</div></div>
      <div className="locker-team-section"><h3>Invitations</h3><div className="locker-team-table-scroll"><table><thead><tr><th>Invitation</th><th>Status</th><th>Created</th><th>Opened</th><th>Joined</th><th>Expires</th><th/></tr></thead><tbody>
        {data.invites.map(i=><tr key={i.id}><td><div className="locker-team-person"><div><strong>{i.label||i.email}</strong>{i.label&&<small>{i.email}</small>}</div></div></td><td><span className="locker-team-status"><i className={`locker-team-presence ${['Joined','Opened'].includes(invitationStatus(i))?'online':''}`}/>{invitationStatus(i)}</span></td><td>{stamp(i.created_at)}</td><td>{stamp(i.opened_at)}</td><td>{stamp(i.joined_at)}</td><td>{stamp(i.expires_at)}</td><td>{['Pending','Opened'].includes(invitationStatus(i))&&<button className="locker-team-button" disabled={busy} onClick={()=>void run(()=>api.demoTeamRevoke(i.id))}>Revoke</button>}</td></tr>)}
      </tbody></table>{!data.invites.length&&<div className="locker-team-empty">No invitations yet.</div>}</div></div>
    </>}
    {(inviteOpen||reset)&&<div className="locker-team-modal-backdrop" onClick={()=>{if(!busy)close();}}><section className="locker-team-modal" role="dialog" aria-modal="true" aria-label={reset?'Reset password':'Invite representative'} onClick={e=>e.stopPropagation()}>
      <header><h2>{reset?`Reset password for ${reset.name}`:'Invite representative'}</h2><button className="locker-team-button" aria-label="Close" disabled={busy} onClick={close}><X size={15}/></button></header>
      {reset?<form onSubmit={e=>{e.preventDefault();void run(async()=>{await api.demoTeamPassword(reset.id,password);close();});}}><label className="locker-team-field">New password<input type="password" autoComplete="new-password" minLength={12} maxLength={72} value={password} required onChange={e=>setPassword(e.target.value)}/></label><button className="locker-team-submit" disabled={busy||password.length<12}>{busy?<CubePreloader size={8}/>:'Reset password'}</button></form>:link?<div><label className="locker-team-field">Invitation link<input readOnly value={link} onFocus={e=>e.target.select()}/></label><button className="locker-team-submit" onClick={()=>void copy()}>{copied?<><Check size={15}/>Copied</>:<><Copy size={15}/>Copy link</>}</button></div>:<form onSubmit={e=>{e.preventDefault();void run(async()=>{const result=await api.demoTeamInvite({email,label});setLink(`${window.location.origin}/demo/join#token=${result.token}`);});}}><label className="locker-team-field">Name or label (optional)<input maxLength={100} value={label} onChange={e=>setLabel(e.target.value)} placeholder="Representative name"/></label><label className="locker-team-field">Email<input required type="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="rep@example.com"/></label><button className="locker-team-submit" disabled={busy}>{busy?<CubePreloader size={8}/>:'Create invitation'}</button></form>}
      {error&&<p className="locker-team-error" role="alert">{error}</p>}
    </section></div>}
  </section>;
}
