import { useDemoRestriction } from '../lib/demoRestriction';
import React, { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, CheckCircle2, Download, FileText, Search, ShieldCheck } from 'lucide-react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';

const card='settings-compact-card rounded-[24px] border border-white/[0.06] bg-zinc-950/50 p-5 sm:p-6';
const muted='text-[12px] leading-5 text-zinc-400';
const button='inline-flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-[10px] font-black uppercase tracking-widest text-zinc-200 transition hover:bg-white/[0.06] active:scale-95 disabled:opacity-50';
const primary=button+' border-cyan-300/20 bg-cyan-300/10 text-cyan-200';
const checks=[
  ['reviewed_information','I reviewed the research, corrections, gaps and fictional information.'],
  ['evaluated_receptionists','I evaluated both receptionists and verified the custom receptionist is the default.'],
  ['tested_demo','I confirmed a human tested this prepared demo and it is ready to present.'],
];
const emptyChecks=()=>Object.fromEntries(checks.map(([key])=>[key,false]));
const timestamp=value=>value ? new Date(value).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'}) : '';

function EvidenceRow({ row }) {
  const [expanded,setExpanded]=useState(false);
  return <article className="border-t border-white/[0.06] py-4 first:border-t-0">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <h3 className="min-w-0 break-words text-[13px] font-semibold text-zinc-100">{row.label}</h3>
      {row.tag && <span className="max-w-full break-words rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[10px] leading-4 text-zinc-300">{row.tag}</span>}
    </div>
    <p className="mt-2 whitespace-pre-wrap break-words text-[13px] leading-6 text-zinc-300">{row.value}</p>
    {row.media?.portrait && <img className="mt-3 h-28 w-28 rounded-xl border border-white/10 object-cover" src={row.media.portrait} alt={row.label} />}
    {row.media?.preview && <audio className="mt-3 max-w-full" controls preload="none" src={row.media.preview} aria-label={row.label+' voice preview'} />}
    {!!row.sources?.length && <div className="mt-3">
      <button className="text-xs font-semibold text-cyan-200 underline underline-offset-4" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>{expanded?'Hide':'Show'} {row.sources.length} source{row.sources.length===1?'':'s'}</button>
      {expanded && <ul className="mt-2 space-y-2 border-l border-white/10 pl-3">{row.sources.map((source,index)=><li key={index} className={muted}>
        {source.url ? <a href={source.url} target="_blank" rel="noreferrer" className="break-all text-cyan-200 underline underline-offset-2">{source.url}</a> : 'No public URL'}
        <p>{source.origin}{source.observed_at ? ` · ${timestamp(source.observed_at)}` : ''}</p>
      </li>)}</ul>}
    </div>}
  </article>;
}

export default function DemoPreparationReport() {
  const restrictDemo = useDemoRestriction();
  const { reportId }=useParams();
  const [params]=useSearchParams();
  const version=params.get('version');
  const [report,setReport]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [checked,setChecked]=useState(emptyChecks);
  const [search,setSearch]=useState('');
  const [loading,setLoading]=useState(true);
  const load=async()=>{
    setLoading(true);setError('');setChecked(emptyChecks());
    try { setReport(await api.demoReport(reportId,version)); }
    catch(e){setReport(null);setError(e.message||'No saved preparation report is available.');}
    finally{setLoading(false);}
  };
  useEffect(()=>{load();},[reportId,version]);
  const sections=useMemo(()=>{
    const q=search.trim().toLowerCase();
    if (!report) return [];
    if (!q) return report.sections;
    return report.sections.map(s=>({...s,rows:s.rows.filter(r=>[s.title,r.label,r.value,r.tag,...(r.sources||[]).map(x=>x.url||x.origin)].join(' ').toLowerCase().includes(q))})).filter(s=>s.rows.length);
  },[report,search]);
  const approved=report?.approval_state==='approved' && report?.approved_version===report?.version;
  const approve=async()=>{
    setBusy(true);setError('');
    try{setReport(await api.approveDemoReport(report.report_id,{version:report.version,...checked}));}
    catch(e){setError(e.message||'Approval could not be recorded. Refresh the report.');}
    finally{setBusy(false);}
  };
  const download=async()=>{
    if (restrictDemo()) { setError('Unavailable in demo'); return; }
    setBusy(true);setError('');
    try{
      const blob=await api.downloadDemoReport(report.report_id,report.version);
      const url=URL.createObjectURL(blob);
      const anchor=document.createElement('a');
      anchor.href=url;anchor.download=`nodemere-demo-v${report.version}.pdf`;anchor.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){setError(e.message||'PDF download failed.');}
    finally{setBusy(false);}
  };
  return <main className="sonar-dashboard-shell min-h-screen bg-[#020202] px-4 py-8 font-sans text-zinc-100 sm:px-6 sm:py-12">
    <div className="mx-auto max-w-6xl space-y-4">
      <Link className="inline-flex items-center gap-2 text-xs text-zinc-400 hover:text-white" to={reportId?'/locker':'/dashboard'}><ArrowLeft size={14}/>{reportId?'Locker':'Dashboard'}</Link>
      {loading && <p className={muted} role="status">Loading saved report…</p>}
      {error && <p className="rounded-xl border border-rose-300/15 bg-rose-300/[0.04] p-3 text-xs text-rose-300" role="alert">{error}</p>}
      {!loading && !report && <section className={card}>
        <h1 className="text-lg font-semibold">Preparation report unavailable</h1>
        <p className={'mt-2 '+muted}>The owner must save the prepared demo in Locker before its report can be reviewed. If a newer version was saved, open it from Locker.</p>
        <button onClick={load} className={button+' mt-4'}>Refresh</button>
      </section>}
      {report && <>
        <header className={card}>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="flex items-center gap-2 text-xs font-semibold text-zinc-400"><FileText size={16}/>Preparation report</p>
              <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight sm:text-3xl">{report.name}</h1>
              <p className={'mt-2 '+muted}>Saved {timestamp(report.saved_at)} · Version {report.version}</p>
              <p className="mt-1 break-all text-[11px] text-zinc-500">Demo ID · {report.snapshot_id}</p>
            </div>
            <button className={primary} disabled={busy} onClick={download}><Download size={14}/>Download PDF</button>
          </div>
          <div className="mt-5 border-t border-white/[0.06] pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className={'flex items-center gap-2 text-sm font-semibold '+(approved?'text-emerald-300':'text-amber-200')}>{approved?<CheckCircle2 size={16}/>:<ShieldCheck size={16}/>} {approved?'Approved saved version':'Awaiting human approval'}</p>
              <button className={button} disabled={busy} onClick={load}>Refresh</button>
            </div>
            {approved && <p className={'mt-2 '+muted}>Approved {timestamp(report.approved_at)}.</p>}
            {!report.current_ready && <p className={'mt-2 '+muted}>{report.current?'The active setup needs attention. Return to the demo to make corrections, then save changes in Locker and review the new version.':'This report belongs to a saved business. Restore the demo to review and test its current setup.'}</p>}
            {report.role==='rep' && <Link to="/dashboard" className="mt-3 inline-flex text-xs font-semibold text-cyan-200 underline">Open demo dashboard</Link>}
            {!approved && report.can_approve && <div className="mt-4 space-y-3">
              <p className={muted}>Review the report below and the actual demo before approving. Fictional and unverified information retains its label.</p>
              {checks.map(([key,label])=><label key={key} className="flex items-start gap-3 text-[13px] leading-5 text-zinc-300"><input className="mt-1 h-4 w-4 accent-cyan-300" type="checkbox" checked={checked[key]} onChange={e=>setChecked(prev=>({...prev,[key]:e.target.checked}))}/>{label}</label>)}
              <button className={primary} disabled={busy || !checks.every(([key])=>checked[key])} onClick={approve}>Approve version {report.version}</button>
            </div>}
          </div>
        </header>
        <div className="grid min-w-0 gap-4 lg:grid-cols-[218px_minmax(0,1fr)]">
          <aside className="min-w-0 lg:sticky lg:top-5 lg:self-start">
            <div className={card}>
              <label className="flex items-center gap-2 text-xs text-zinc-400"><Search size={14}/>Search report</label>
              <input aria-label="Search report" value={search} onChange={e=>setSearch(e.target.value)} className="mt-3 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-xs outline-none focus:border-cyan-300/40" placeholder="Search sections and facts"/>
              <nav aria-label="Report sections" className="mt-4 flex flex-wrap gap-1 lg:flex-col">
                {sections.map(section=><a key={section.id} href={'#report-'+section.id} className="rounded-lg px-2.5 py-2 text-xs text-zinc-300 hover:bg-white/[0.05] hover:text-white">{section.title}</a>)}
              </nav>
            </div>
          </aside>
          <div className="min-w-0 space-y-4">
            {!sections.length && <p className={card+' '+muted}>No report entries match your search.</p>}
            {sections.map(section=><section key={section.id} id={'report-'+section.id} className={card+' scroll-mt-4'}>
              <div className="flex items-center justify-between gap-3"><h2 className="text-[16px] font-semibold">{section.title}</h2><span className="text-[11px] text-zinc-500">{section.rows.length}</span></div>
              <div className="mt-3">{section.rows.map((row,index)=><EvidenceRow key={index} row={row}/>)}</div>
            </section>)}
          </div>
        </div>
      </>}
    </div>
  </main>;
}
