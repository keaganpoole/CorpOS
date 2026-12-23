import React, { useEffect, useRef, useState } from 'react';
import { ArrowRight, Camera } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { api } from '../sonar/lib/api';
import { LEGAL_ACCEPTANCE_VERSION } from '../legal/legalDocuments';
import CubePreloader from '../sonar/components/CubePreloader';
import './DemoInvitePage.css';

const headings = ['Create your profile', 'Create your password', 'Add a profile photo'];
const descriptions = ['Enter your name and email.', 'Choose and confirm a password.', 'Add a photo to personalize your profile.'];

async function preparePhoto(file) {
  if (!file.type.startsWith('image/') || file.size > 12_000_000) throw new Error('Choose an image under 12 MB.');
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 256;
    const crop = Math.min(bitmap.width, bitmap.height);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Could not prepare image.');
    context.drawImage(bitmap, (bitmap.width-crop)/2, (bitmap.height-crop)/2, crop, crop, 0, 0, 256, 256);
    return canvas.toDataURL('image/jpeg', .82).split(',')[1];
  } finally { bitmap.close(); }
}

export default function DemoInvitePage() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') || '');
  const { session, login, logout, isLoading } = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState(0);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [photo, setPhoto] = useState(null);
  const [valid, setValid] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [joined, setJoined] = useState(false);
  const [error, setError] = useState('');
  const fileRef = useRef(null);

  useEffect(() => {
    let active = true;
    if (!token) { setError('This invitation is no longer available.'); return undefined; }
    api.demoTeamPreview(token).then(result => {
      if (active) { setEmail(result.email); setValid(true); }
    }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [token]);

  const submit = async event => {
    event.preventDefault();
    setError('');
    if (step === 0) { setStep(1); return; }
    if (step === 1) {
      if (password !== confirmPassword) { setError('Your passwords do not match.'); return; }
      setStep(2); return;
    }
    setBusy(true);
    try {
      if (!joined) {
        await api.demoTeamJoin({ token, email, name: name.trim(), password, photo,
          legal_version: LEGAL_ACCEPTANCE_VERSION, terms_accepted: accepted });
        setJoined(true);
      }
      await login(email, password);
      navigate('/dashboard', { replace: true });
    } catch (err) { setError(err.message || 'Could not complete your setup.'); }
    finally { setBusy(false); }
  };

  const canContinue = step === 0 ? Boolean(name.trim() && email) : step === 1 ? password.length >= 12 && confirmPassword.length >= 12 : accepted;
  return <main className="demo-portal-onboarding"><section className="demo-portal-auth-panel">
    <div className="demo-portal-brand"><img src="/logo/nodemere.svg" alt=""/><span>Nodemere</span></div>
    {valid && <div className="demo-portal-step-progress" role="progressbar" aria-label="Onboarding progress" aria-valuemin={1} aria-valuemax={3} aria-valuenow={step+1}>
      {headings.map((heading,index) => <span key={heading} className={index<=step?'filled':''}/>)}
    </div>}
    <div className="demo-portal-auth-heading"><h1>{headings[step]}</h1><p>{descriptions[step]}</p></div>
    {!valid || isLoading ? (error ? <div className="demo-portal-auth-form"><p className="demo-portal-error" role="alert">{error}</p><Link to="/auth" className="demo-portal-primary">Sign in</Link></div> : <div className="demo-portal-loading"><CubePreloader/></div>) : session ?
      <div className="demo-portal-auth-form"><p className="demo-portal-error">Sign out of your current account to accept this invitation.</p><button className="demo-portal-primary" onClick={logout}>Sign out</button></div> :
      <form onSubmit={submit} className="demo-portal-auth-form">
        {step === 0 && <><label className="demo-portal-field">Full name<input required maxLength={100} autoComplete="name" value={name} onChange={e=>setName(e.target.value)} placeholder="Your name" /></label>
        <label className="demo-portal-field">Email<input type="email" required autoComplete="email" value={email} readOnly /></label></>}
        {step === 1 && <><label className="demo-portal-field">Create a password<input required type="password" autoComplete="new-password" minLength={12} maxLength={72} value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 12 characters" /></label>
        <label className="demo-portal-field">Confirm password<input required type="password" autoComplete="new-password" minLength={12} maxLength={72} value={confirmPassword} onChange={e=>setConfirmPassword(e.target.value)} placeholder="Confirm password" /></label></>}
        {step === 2 && <><div className="demo-portal-photo-row"><button className="demo-portal-photo" type="button" aria-label="Upload profile photo" disabled={busy || photoBusy} onClick={()=>fileRef.current?.click()}>{photoBusy?<CubePreloader size={9}/>:photo?<img src={`data:image/jpeg;base64,${photo}`} alt="Your profile"/>:<Camera size={23}/>}</button>
          <div><label>Profile photo <small>(optional)</small></label><button type="button" className="demo-portal-text-button" onClick={()=>photo?setPhoto(null):fileRef.current?.click()}>{photo?'Remove photo':'Upload image'}</button></div>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={async event=>{const file=event.target.files?.[0]; if(!file)return;setPhotoBusy(true);setError('');try{setPhoto(await preparePhoto(file));}catch(err){setError(err.message);}finally{setPhotoBusy(false);event.target.value='';}}}/></div>
          <label className="demo-portal-terms"><input type="checkbox" checked={accepted} onChange={e=>setAccepted(e.target.checked)} required/> <span>I agree to the <Link to="/terms" target="_blank">Terms</Link> and <Link to="/acceptable-use-policy" target="_blank">Acceptable Use Policy</Link>.</span></label></>}
        {error && <p className="demo-portal-error" role="alert">{error}</p>}
        <button type="submit" className="demo-portal-primary" disabled={busy || photoBusy || !canContinue}>{busy?<CubePreloader size={8}/>:<>{step===2?'Open Nodemere':'Continue'}<ArrowRight size={15}/></>}</button>
        {step>0 && !joined && <button className="demo-portal-back" type="button" disabled={busy || photoBusy} onClick={()=>{setError('');setStep(step-1);}}>Back</button>}
      </form>}
  </section></main>;
}
