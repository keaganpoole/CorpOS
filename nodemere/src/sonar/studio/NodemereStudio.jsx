import React, { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion';
import { ArrowLeft, ArrowRight, Check, ChevronDown, Headphones, Pause, Play, RotateCcw, SlidersHorizontal, Sparkles } from 'lucide-react';
import SplashScreenAlternate from '../../components/SplashScreenAlternate';
import CubePreloader from '../components/CubePreloader';
import useInstrumentTilt from '../hooks/useInstrumentTilt';
import { api } from '../lib/api';
import ReceptionistReviewDetails from './ReceptionistReviewDetails';
import {
  ACCENT_LANDSCAPES, ACCENT_PALETTES, CHARACTERISTICS, DEFAULT_PREVIEW, MAX_GENERATED_VOICE_PROMPT_LENGTH, MAX_VOICE_PROMPT_LENGTH,
  SUB_ACCENTS, SUB_ACCENT_PALETTES, VIBE_LEVEL_WEIGHTS, buildToneDirection, composeDescription, describeToneWeights,
  inferLoudnessFromToneWeights, vibeIntensity, vibePosition, voiceAccentNames,
} from './voiceDefinition';
import useAudition from './useAudition';
import useVibeAudio from './useVibeAudio';
import IntercomVoiceLine from '../nest/IntercomVoiceLine';
import useDashboardViewport, { useMediaQuery } from '../hooks/useDashboardViewport';
import './studio.css';
import './studio-phone.css';

const Clone = lazy(() => import('../../pages/VoiceCloneExperience'));
const EMPTY_PREVIEWS = [];
// Matches the tablet Audition styles in studio.css.
const TABLET_AUDITION_QUERY = '(min-width: 768px) and (max-width: 1023px), (min-width: 768px) and (max-width: 1440px) and (any-pointer: coarse)';
const EASE = [.22,1,.36,1];
const ROOM_STAGE = CHARACTERISTICS.length;
const AUDITION_STAGE = ROOM_STAGE + 1;
const VOICES_PER_AUDITION_SET = 3;
const PORTRAIT_STAGE = ROOM_STAGE + 2;
const PREVIEW_STAGE = ROOM_STAGE + 3;
const COMPLETE_STAGE = ROOM_STAGE + 4;
const TONE_STAGE = CHARACTERISTICS.findIndex(item => item.key === 'tone');
const DEFAULT_TONE_WEIGHTS = Object.fromEntries((CHARACTERISTICS[TONE_STAGE]?.options || []).map(option => [option, 50]));
const accentSelections = values => values.accents?.length ? values.accents : values.accent ? [{accent:values.accent,subAccent:values.subAccent||''}] : [];
const accentDnaSelections = values => {
  const seen = new Set();
  return accentSelections(values).filter(item => {
    if (seen.has(item.accent)) return false;
    seen.add(item.accent);
    return true;
  });
};
const accentName = item => item.subAccent || item.accent;
const accentColors = item => SUB_ACCENT_PALETTES[item.subAccent] || ACCENT_PALETTES[item.accent] || ACCENT_PALETTES.American;
const accentLandscape = item => ACCENT_LANDSCAPES[item.accent] || '';
const accentVisualName = item => item.accent === 'Hispanic / Latina' ? 'Latina' : item.accent;
const accentLandscapePosition = item => ({
  American: 'center 28%',
  Chinese: 'center 20%',
  Japanese: 'center 20%',
}[item.accent] || 'center center');
const sampledImageColors = new Map();
const accentLandscapePreloads = new Map();

function preloadAccentLandscapes() {
  for (const src of new Set(Object.values(ACCENT_LANDSCAPES).filter(Boolean))) {
    if (accentLandscapePreloads.has(src)) continue;
    const image = new Image();
    image.crossOrigin = 'anonymous';
    image.decoding = 'async';
    image.fetchPriority = 'low';
    image.src = src;
    accentLandscapePreloads.set(src, image);
  }
}

function rgbToHex(r, g, b) {
  return `#${[r, g, b].map(value => Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, '0')).join('')}`;
}

function hexToRgb(hex) {
  const value = hex.replace('#', '');
  return [0, 2, 4].map(index => parseInt(value.slice(index, index + 2), 16));
}

function mixHex(a, b, amount = .5) {
  const left = hexToRgb(a);
  const right = hexToRgb(b);
  return rgbToHex(...left.map((channel, index) => channel * (1 - amount) + right[index] * amount));
}

function colorDistance(a, b) {
  return Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2]);
}

function colorStats([r, g, b]) {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const brightness = (r + g + b) / 3;
  const saturation = max ? (max - min) / max : 0;
  return { brightness, saturation };
}

function representativeColor(data, width, height, startX, endX, fallback) {
  const clusters = [];
  for (let y = 0; y < height; y += 2) {
    for (let x = startX; x < endX; x += 2) {
      const index = (y * width + x) * 4;
      const alpha = data[index + 3];
      if (alpha < 180) continue;
      const color = [data[index], data[index + 1], data[index + 2]];
      const { brightness, saturation } = colorStats(color);
      if (brightness < 34 || brightness > 238 || saturation < .08) continue;
      const existing = clusters.find(cluster => colorDistance(cluster.color, color) < 48);
      if (existing) {
        existing.count += 1;
        existing.saturation += saturation;
        existing.brightness += brightness;
        existing.color = existing.color.map((channel, channelIndex) => (channel * .76) + (color[channelIndex] * .24));
      } else {
        clusters.push({ color, count: 1, saturation, brightness });
      }
    }
  }
  const best = clusters.sort((a, b) => {
    const score = cluster => {
      const saturation = cluster.saturation / cluster.count;
      const brightness = cluster.brightness / cluster.count;
      const brightnessScore = brightness > 205 ? .86 : brightness < 65 ? .78 : 1;
      return cluster.count * (1 + saturation * 2.4) * brightnessScore;
    };
    return score(b) - score(a);
  })[0]?.color;
  return best ? rgbToHex(...best) : fallback;
}

async function sampleImageGlow(src, fallback) {
  const fallbackStops = { left: fallback, center: fallback, right: fallback };
  if (!src) return fallbackStops;
  if (sampledImageColors.has(src)) return sampledImageColors.get(src);
  const sampled = new Promise(resolve => {
    const image = new Image();
    image.crossOrigin = 'anonymous';
    image.decoding = 'async';
    image.onload = () => {
      try {
        const canvas = document.createElement('canvas');
        const width = 96;
        const height = 28;
        canvas.width = width;
        canvas.height = height;
        const context = canvas.getContext('2d', { willReadFrequently: true });
        if (!context) throw new Error('Canvas unavailable');
        const cropRatio = width / height;
        const imageRatio = image.naturalWidth / image.naturalHeight;
        const sourceWidth = imageRatio > cropRatio ? image.naturalHeight * cropRatio : image.naturalWidth;
        const sourceHeight = imageRatio > cropRatio ? image.naturalHeight : image.naturalWidth / cropRatio;
        const sourceX = (image.naturalWidth - sourceWidth) / 2;
        const sourceY = (image.naturalHeight - sourceHeight) / 2;
        context.drawImage(image, sourceX, sourceY, sourceWidth, sourceHeight, 0, 0, width, height);
        const { data } = context.getImageData(0, 0, width, height);
        resolve({
          left: representativeColor(data, width, height, 0, Math.floor(width * .34), fallback),
          center: representativeColor(data, width, height, Math.floor(width * .25), Math.floor(width * .75), fallback),
          right: representativeColor(data, width, height, Math.floor(width * .66), width, fallback),
        });
      } catch {
        resolve(fallbackStops);
      }
    };
    image.onerror = () => resolve(fallbackStops);
    image.src = src;
  });
  sampledImageColors.set(src, sampled);
  return sampled;
}

function Range({ label, value, onChange, min, max, step = .1, hint }) {
  return <label className="ns-range"><span>{label}<output>{value}</output></span><input type="range" aria-label={label} min={min} max={max} step={step} value={value} onChange={e=>onChange(Number(e.target.value))}/><small>{hint}</small></label>;
}

function ChoiceCheck({ small = false }) {
  return <svg className={`ns-choice-check${small ? ' ns-choice-check-small' : ''}`} width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
    <path d="m3.5 8 3 3 6-6" pathLength="1" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}

function BlendChoice({ option, note, value = 0, selected, onChange, onPreview, onSelect, index = 0 }) {
  const label = option === 'Serious' ? 'Professional' : option;
  const position = vibePosition(value);
  const lastPosition = VIBE_LEVEL_WEIGHTS.length - 1;
  const descriptor = vibeIntensity(value);
  return <div className={`ns-blend-row ${selected ? 'is-selected' : ''}`} style={{ '--weight': `${position / lastPosition * 100}%`, '--option-index': index }} onPointerEnter={onPreview} onFocus={onPreview}>
    <button type="button" className="ns-blend-name" aria-pressed={position > 0} onClick={() => onChange(position ? 0 : VIBE_LEVEL_WEIGHTS[2])}>
      <span>{label}</span><small>{note}</small>
    </button>
    <input type="range" aria-label={`${label} amount`} aria-valuetext={descriptor} min="0" max={lastPosition} step="1" value={position} onFocus={onSelect} onPointerDown={onSelect} onChange={event => onChange(VIBE_LEVEL_WEIGHTS[Number(event.target.value)])}/>
    <output>{descriptor}</output>
  </div>;
}

function AccentDna({ values, previewOption }) {
  const chosen=accentDnaSelections(values);
  const reducedMotion=useReducedMotion();
  const [imageGlows,setImageGlows]=useState({});
  let strands=chosen.map(item=>({...item,preview:false}));
  const glowRequestKey=strands.map(item=>`${item.accent}:${item.subAccent||''}:${accentLandscape(item)}:${accentColors(item)[1]}`).join('|');
  const glowRequests=useMemo(()=>strands.map(item=>{
    const [,primary]=accentColors(item);
    return {accent:item.accent,image:accentLandscape(item),fallback:primary};
  }),[glowRequestKey]);
  useEffect(()=>{
    let cancelled=false;
    Promise.all(glowRequests.map(async item=>[item.accent,await sampleImageGlow(item.image,item.fallback)])).then(entries=>{
      if(cancelled)return;
      setImageGlows(Object.fromEntries(entries));
    });
    return()=>{cancelled=true;};
  },[glowRequests]);
  if(previewOption?.key==='accent'){
    const index=strands.findIndex(item=>item.accent===previewOption.option);
    if(index>=0)strands[index]={...strands[index],preview:true};
  }
  const previewName=previewOption?.key==='accent' ? previewOption.option : '';
  const strandGlows=strands.map(item=>{
    const [,primary]=accentColors(item);
    return imageGlows[item.accent]||{left:primary,center:primary,right:primary};
  });
  const glowStops=strandGlows.flatMap((glow,index)=>{
    const segment=100/Math.max(strandGlows.length,1);
    const start=index*segment;
    const end=start+segment;
    const inner=Math.min(7, segment*.22);
    const previous=strandGlows[index-1];
    const next=strandGlows[index+1];
    const startColor=previous?mixHex(previous.right,glow.left,.5):glow.left;
    const endColor=next?mixHex(glow.right,next.left,.5):glow.right;
    return [
      `${startColor} ${start.toFixed(2)}%`,
      `${glow.left} ${(start+inner).toFixed(2)}%`,
      `${glow.center} ${(start+segment*.5).toFixed(2)}%`,
      `${glow.right} ${(end-inner).toFixed(2)}%`,
      `${endColor} ${end.toFixed(2)}%`,
    ];
  });
  const ribbonGlow=glowStops.length?`linear-gradient(90deg,${glowStops.join(',')})`:'linear-gradient(90deg,#ffffff,#ffffff)';
  const glowStrength=strands.length<=1?1:strands.length===2?.78:.64;
  if(!chosen.length)return null;
  return <section className={`ns-accent-dna ${strands.length?'has-strands':''} ${previewOption?.key==='accent'?'is-previewing':''}`} aria-label="Accent DNA preview">
    <header><span>ACCENT DNA</span><small>{chosen.length} / 3 influences</small></header>
    <div className="ns-dna-ribbon" style={{'--preview-name':`"${previewName}"`,'--dna-ribbon-glow':ribbonGlow,'--dna-glow-strength':glowStrength}} role="img" aria-label={chosen.length?`${chosen.length} selected accent${chosen.length===1?'':'s'}: ${chosen.map(accentName).join(', ')}`:'Select an accent to begin the blend'}>
      <AnimatePresence initial={false}>
      {strands.map(item=>{
        const colors=accentColors(item);
        const [base,primary,secondary]=colors;
        const image=accentLandscape(item);
        const glow=imageGlows[item.accent]||{left:primary,center:primary,right:primary};
        return <motion.div
          key={item.accent}
          layout
          className={`ns-dna-strand ${item.preview?'is-preview':''} ${image?'has-image':'is-fallback'}`}
          style={{'--dna-base':base,'--dna-primary':primary,'--dna-secondary':secondary,'--dna-glow-left':glow.left,'--dna-glow-center':glow.center,'--dna-glow-right':glow.right,'--dna-image':image?`url("${image}")`:'none','--dna-image-position':accentLandscapePosition(item)}}
          initial={{opacity:0,scaleX:reducedMotion?1:.96}}
          animate={{opacity:1,scaleX:1}}
          exit={{opacity:0,scaleX:reducedMotion?1:.98}}
          transition={{opacity:{duration:reducedMotion?0:.2,ease:EASE},scaleX:{duration:reducedMotion?0:.26,ease:EASE},layout:{duration:reducedMotion?0:.28,ease:EASE}}}
        >
        <span className="ns-dna-image"/>
      </motion.div>})}
      </AnimatePresence>
    </div>
  </section>;
}

export default function NodemereStudio({ onReturn, onDirtyChange, onSaved, onOpenCatalog, skipIntro = false, onSceneState, creationQuotaRequest }) {
  const reducedMotion = useReducedMotion();
  const { isPhone } = useDashboardViewport();
  const isTablet = useMediaQuery(TABLET_AUDITION_QUERY);
  const stackedAudition = isPhone || isTablet;
  const swipeStart = useRef(null);
  const [swipeUsed, setSwipeUsed] = useState(false);
  const [canHoverFine,setCanHoverFine]=useState(()=>typeof window !== 'undefined' ? Boolean(window.matchMedia?.('(hover: hover) and (pointer: fine)').matches) : false);
  const [intro,setIntro]=useState(!skipIntro), [showWelcome,setShowWelcome]=useState(true), [identityReady,setIdentityReady]=useState(false), [mode,setMode]=useState('design'), [stage,setStage]=useState(0);
  const [values,setValues]=useState({toneWeights:{},accents:[]}), [manual,setManual]=useState(null);
  const [additionalDirection, setAdditionalDirection] = useState('');
  const [promptBudget, setPromptBudget] = useState(MAX_GENERATED_VOICE_PROMPT_LENGTH);
  const [preparedPrompt, setPreparedPrompt] = useState(null);
  const [promptRevision, setPromptRevision] = useState(0);
  const promptRequest = useRef(null);
  const [previewOption,setPreviewOption]=useState(null);
  const [selectedTone, setSelectedTone] = useState(null);
  const [settings,setSettings]=useState({ loudness:.5,guidance_scale:5,model_id:'eleven_ttv_v3',seed:'',should_enhance:false,quality:0 });
  const [previewText,setPreviewText]=useState('');
  const [businessName,setBusinessName]=useState('Nodemere');
  const [previews,setPreviews]=useState(EMPTY_PREVIEWS), [generation,setGeneration]=useState(null), [selected,setSelected]=useState(null);
  const [portraitOptions,setPortraitOptions]=useState([]), [selectedPortrait,setSelectedPortrait]=useState(null), [portraitBusy,setPortraitBusy]=useState(false);
  const reviewSummaryRequests = useRef(new Map());
  const [reviewSummary, setReviewSummary] = useState(null);
  const [busy,setBusy]=useState(false), [saving,setSaving]=useState(false), [error,setError]=useState(''), [name,setName]=useState('');
  const [creationQuota,setCreationQuota]=useState(undefined);
  const [saved,setSaved]=useState(null), [cloneToken,setCloneToken]=useState('');
  const reachedVoicePrompt = useRef(false);
  const [cloneLink,setCloneLink]=useState('');
  const panel=useRef(null), heading=useRef(null), advance=useRef(null), mounted=useRef(true), dirty=useRef({design:false,clone:false});
  const returnToRoom=useRef(false), guidedSurface=useRef(null);
  const toneDefaultsInitialized=useRef(false);
  useEffect(()=>{preloadAccentLandscapes();},[]);
  useEffect(()=>{let active=true;api.getBusinessProfile().then(profile=>{if(active)setBusinessName(String(profile?.name||'Nodemere').trim()||'Nodemere');}).catch(()=>{});return()=>{active=false;};},[]);
  useEffect(() => {
    let active = true;
    const request = creationQuotaRequest ?? api.getStudioCreationQuota();
    request.then(quota => { if (active) setCreationQuota(quota); })
      .catch(() => { if (active) setCreationQuota(null); });
    return () => { active = false; };
  }, [creationQuotaRequest]);
  const focusHeading=useCallback(node=>{heading.current=node;node?.focus({preventScroll:true});if(isPhone){const area=node?.closest('.ns-guided-space');if(area)area.scrollTop=0;}},[isPhone]);
  const audition=useAudition(previews);
  const playVibeAudio = useVibeAudio(values.gender, stage === TONE_STAGE && mode === 'design' && !intro);
  const room=stage===ROOM_STAGE, auditioning=stage===AUDITION_STAGE, portraits=stage===PORTRAIT_STAGE, previewing=stage===PREVIEW_STAGE, complete=stage===COMPLETE_STAGE;
  useEffect(() => {
    if (room) reachedVoicePrompt.current = true;
  }, [room]);
  useInstrumentTilt(panel, room&&!intro);
  useInstrumentTilt(guidedSurface, stage<ROOM_STAGE&&!intro&&mode==='design');
  useEffect(()=>{onSceneState?.({stage,values,previewOption,quiet:busy,mode,playing:Boolean(audition.playing),welcome:showWelcome});},[stage,values,previewOption,busy,mode,audition.playing,showWelcome,onSceneState]);
  useEffect(()=>{
    const media=window.matchMedia?.('(hover: hover) and (pointer: fine)');
    if(!media)return;
    const update=()=>setCanHoverFine(media.matches);
    update();
    media.addEventListener?.('change',update);
    return()=>media.removeEventListener?.('change',update);
  },[]);
  useEffect(()=>setPreviewOption(null),[stage,mode]);
  const finishIntro=useCallback(()=>setIntro(false),[]);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;clearTimeout(advance.current);};},[]);
  useEffect(()=>{
    if(intro)return;
    heading.current?.focus({preventScroll:true});
    const studio=heading.current?.closest('.ns-studio');
    if(studio)studio.scrollTop=0;
  },[stage,intro,mode]);
  const markDirty=(key,value)=>{dirty.current[key]=value;onDirtyChange(dirty.current.design||dirty.current.clone);};
  const touch=()=>{markDirty(mode,true);if(mode==='design')setSaved(null);};
  const showPlanLimit=detail=>window.dispatchEvent(new CustomEvent('nodemere:plan-limit',{detail:{...detail,resource:'receptionists'}}));
  const changeSetting=(key,value)=>{touch();setSettings(s=>({...s,[key]:value}));};
  const promptDraft = composeDescription(values, '');
  const promptKey = JSON.stringify([values.age, values.gender, voiceAccentNames(values), promptDraft, promptBudget, promptRevision]);
  const canWritePrompt = room && mode === 'design' && manual === null && values.gender && values.age && values.accent && !creationQuota?.capped;
  const currentPrompt = preparedPrompt?.key === promptKey ? preparedPrompt : null;
  const writingPrompt = Boolean(canWritePrompt && !currentPrompt);
  const addition = additionalDirection.trim();
  const basePrompt = currentPrompt?.generated ? currentPrompt.description : '';
  const available = MAX_VOICE_PROMPT_LENGTH - (addition ? addition.length + 1 : 0);
  const shortened = basePrompt.slice(0, available).trimEnd();
  const lastSentence = shortened.lastIndexOf('.');
  const fittedPrompt = basePrompt.length > available && lastSentence >= 0 ? shortened.slice(0, lastSentence + 1) : shortened;
  const description = manual ?? (fittedPrompt ? [fittedPrompt, addition].filter(Boolean).join(' ') : '');
  useEffect(() => {
    if (!canWritePrompt) return;
    if (promptRequest.current?.key !== promptKey) {
      const profile = {
        age: values.age,
        gender: values.gender,
        accents: voiceAccentNames(values),
        vibes: Object.fromEntries(CHARACTERISTICS[TONE_STAGE].options.map(tone => [
          tone === 'Serious' ? 'Professional' : tone, vibeIntensity(values.toneWeights?.[tone]),
        ])),
        delivery: buildToneDirection(values.toneWeights, values.tone),
      };
      promptRequest.current = {
        key: promptKey,
        result: api.generateStudioVoicePrompt({voice_description: promptDraft, profile, max_description_chars: promptBudget})
          .catch(() => ({voice_description: promptDraft, generated: false})),
      };
    }
    let active = true;
    promptRequest.current.result.then(result => {
      if (active) {
        setPreparedPrompt({key: promptKey, description: result.voice_description, generated: result.generated});
        if (!result.generated && promptRequest.current?.key === promptKey) promptRequest.current = null;
      }
    });
    return () => { active = false; };
  }, [canWritePrompt, promptDraft, promptKey, promptBudget, values]);
  useEffect(()=>{
    if(stage!==TONE_STAGE || toneDefaultsInitialized.current || Object.keys(values.toneWeights||{}).length)return;
    toneDefaultsInitialized.current=true;
    setValues(current=>({...current,toneWeights:DEFAULT_TONE_WEIGHTS,tone:CHARACTERISTICS[TONE_STAGE]?.options[0]||''}));
    setSettings(settings=>({...settings,loudness:inferLoudnessFromToneWeights(DEFAULT_TONE_WEIGHTS)}));
  },[stage,values.toneWeights]);
  const choose=(key,value)=>{
    touch(); clearTimeout(advance.current);
    setPreviewOption({key,option:value});
    setValues(s=>({...s,[key]:value,...(key==='accent'?{subAccent:'',accents:[{accent:value,subAccent:''}]}:{})}));
    if(canHoverFine&&!isPhone&&key!=='accent'){
      advance.current=setTimeout(continueGuided,reducedMotion?0:520);
    }
  };
  const chooseSubAccent=value=>{
    const current=accentSelections(values), parent=Object.keys(SUB_ACCENTS).find(accent=>SUB_ACCENTS[accent].includes(value));
    const selectedIndex=current.findIndex(item=>item.accent===parent&&item.subAccent===value);
    if(selectedIndex<0&&current.length>=3)return;
    touch();
    setValues(s=>{
      const selected=current.findIndex(item=>item.accent===parent&&item.subAccent===value);
      const accents=selected>=0?current.filter((_,index)=>index!==selected):[...current,{accent:parent,subAccent:value}];
      const primary=accents[0];
      return {...s,accents,accent:primary?.accent||'',subAccent:primary?.subAccent||''};
    });
  };
  const toggleAccent=value=>{
    const current=accentSelections(values);
    const selected=current.some(item=>item.accent===value);
    if(!selected&&current.length>=3)return;
    touch(); clearTimeout(advance.current);
    setPreviewOption(selected?null:{key:'accent',option:value});
    setValues(s=>{
      const current=accentSelections(s), selected=current.some(item=>item.accent===value);
      const accents=selected?current.filter(item=>item.accent!==value):current.length<3?[...current,{accent:value,subAccent:''}]:current;
      const primary=accents[0];
      return {...s,accents,accent:primary?.accent||'',subAccent:primary?.subAccent||''};
    });
  };
  const continueGuided=()=>{
    clearTimeout(advance.current);
    setPreviewOption(null);
    const returnToEditing=returnToRoom.current;
    returnToRoom.current=false;
    setStage(s=>returnToEditing?ROOM_STAGE:Math.min(s+1,ROOM_STAGE));
  };
  const previewTone = (option, amount) => setPreviewOption({ key: 'tone', option: amount > 0 ? option : 'Caring' });
  const blendTone=(option, amount)=>{
    touch(); clearTimeout(advance.current);
    setSelectedTone(option);
    previewTone(option, amount);
    playVibeAudio(option, amount);
    setValues(current=>{
      const toneWeights={...(current.toneWeights||{}),[option]:amount};
      const [dominant]=Object.entries(toneWeights).filter(([,weight])=>Number(weight)>0).sort((a,b)=>Number(b[1])-Number(a[1]))[0]||[];
      setSettings(settings=>({...settings,loudness:inferLoudnessFromToneWeights(toneWeights)}));
      return {...current,toneWeights,tone:dominant||''};
    });
  };
  const generate=async()=>{
    if(busy||saving||writingPrompt)return; touch();setBusy(true);setError('');audition.stop();
    try {
      const script=previewText.trim();
      const payload={...settings, voice_description:description, gender:values.gender||null, auto_generate_text:!script, ...(script?{text:script}:{}), seed:settings.seed===''?null:Number(settings.seed)};
      if(settings.model_id==='eleven_ttv_v3')delete payload.quality;
      const result=await api.designVoice(payload);
      if(!result?.previews?.length)throw new Error('No auditions were returned. Please try again.');
      const usedDescription = result.voice_description ?? description;
      if(mounted.current){
        setPreviews(result.previews);
        setGeneration({description:usedDescription, text:result.text, values:{...values,toneWeights:{...(values.toneWeights||{})}}});
        setSelected(null);
        setStage(AUDITION_STAGE);
      }
      if (isPhone) {
        const quota = await api.getStudioCreationQuota().catch(() => null);
        if (mounted.current) setCreationQuota(quota);
      }
    }catch(err){if(mounted.current){if(err.detail?.code==='audition_creation_limit_reached'){setCreationQuota(err.detail);showPlanLimit(err.detail);}else setError(err.message||'The audition could not be generated. Try again.');}}
    finally{if(mounted.current)setBusy(false);}
  };
  const continueToPortraits=async()=>{
    if(!selected||portraitBusy||saving)return;
    audition.stop(); setError(''); setPortraitBusy(true); touch();
    try {
      const voiceDescription = (generation?.description || description).trim();
      let summaryRequest = reviewSummaryRequests.current.get(voiceDescription);
      if (!summaryRequest) {
        summaryRequest = api.generateStudioReviewSummary(selected.ticket)
          .then(result => result.summary || '')
          .catch(() => '');
        reviewSummaryRequests.current.set(voiceDescription, summaryRequest);
      }
      if (portraitOptions.length) {
        const summary = await summaryRequest;
        if (mounted.current) {
          setReviewSummary({description: voiceDescription, text: summary});
          setStage(PORTRAIT_STAGE);
        }
        return;
      }
      const voiceValues=generation?.values||values;
      const traits=[...accentSelections(voiceValues).map(accentName), ...describeToneWeights(voiceValues.toneWeights||{}).split(', ').filter(Boolean)].filter(Boolean).slice(0,8);
      const [result, summary] = await Promise.all([
        api.generateReceptionistPortraits({generation_ticket:selected.ticket,gender:voiceValues.gender||null, age:voiceValues.age||null, voice_traits:traits, voice_description:voiceDescription}),
        summaryRequest,
      ]);
      if(!result?.images?.length)throw new Error('No portrait options were returned. Please try again.');
      if(mounted.current){
        setReviewSummary({description: voiceDescription, text: summary});
        setPortraitOptions(result.images.slice(0,2));
        setSelectedPortrait(null);
        setStage(PORTRAIT_STAGE);
      }
    } catch(err) { if(mounted.current){if(err.detail?.code==='audition_creation_limit_reached'){setCreationQuota(err.detail);showPlanLimit(err.detail);}else setError(err.message||'The portrait studio could not finish these options.');} }
    finally { if(mounted.current)setPortraitBusy(false); }
  };
  const continueToPreview=()=>{
    if(!selectedPortrait)return;
    touch(); setError(''); setStage(PREVIEW_STAGE);
  };
  const save=async()=>{
    if(!selected||!selectedPortrait||!name.trim()||saving)return;setSaving(true);setError('');audition.stop();
    try{
      const voiceValues=generation.values;
      const toneTraits=describeToneWeights(voiceValues.toneWeights).split(', ').filter(Boolean);
      const accentTraits=accentSelections(voiceValues).map(accentName);
      const traits=[...accentTraits.slice(0,6),...toneTraits].filter(Boolean).slice(0,6);
      const result=await api.saveDesignedVoice({ticket:selected.ticket,voice_name:name.trim(),traits,gender:voiceValues.gender,age:voiceValues.age,portrait_image:selectedPortrait.data_url,preview_audio:selected.audio_base_64});
      if(mounted.current){setSaved(result);markDirty('design',false);setStage(COMPLETE_STAGE);}
      await Promise.resolve(onSaved?.()).catch(()=>{});
    }catch(err){if(mounted.current){if(err.detail?.code==='audition_creation_limit_reached'){setCreationQuota(err.detail);showPlanLimit(err.detail);}else setError(err.message||'Your voice could not be saved.');}}
    finally{if(mounted.current)setSaving(false);}
  };
  const beginClone=async()=>{
    touch();setBusy(true);setError('');
    try{const result=await api.createStudioCloneSession();const token=new URL(result.clone_url,window.location.origin).pathname.split('/').pop();if(!token)throw new Error('No clone session was returned.');setCloneToken(token);}
    catch(err){if(err.detail?.code==='audition_creation_limit_reached'){setCreationQuota(err.detail);showPlanLimit(err.detail);}else setError(err.message);}finally{setBusy(false);}
  };
  const useCloneLink=()=>{
    try{const url=new URL(cloneLink,window.location.origin);if(url.origin!==window.location.origin||!/^\/clone\/[A-Za-z0-9_-]+\/?$/.test(url.pathname))throw new Error();touch();setCloneToken(url.pathname.split('/').filter(Boolean).pop());setError('');}
    catch{setError('Use a Nodemere clone link from this workspace.');}
  };
  const switchMode=next=>{clearTimeout(advance.current);audition.stop();setMode(next);setError('');};
  const scriptLength=previewText.trim().length;
  const scriptValid=!scriptLength||(scriptLength>=100&&previewText.length<=1000);
  const valid=!writingPrompt&&description.trim().length>=20&&description.length<=MAX_VOICE_PROMPT_LENGTH&&scriptValid&&(settings.seed===''||(Number.isInteger(Number(settings.seed))&&Number(settings.seed)>=0&&Number(settings.seed)<=2147483647));
  const namedReceptionist=name.trim();
  const hasShortName=namedReceptionist.length>0&&namedReceptionist.length<=50;
  const guidedHint=stage===0&&!identityReady
    ? 'Give your receptionist a name people will remember.'
    : stage===0&&identityReady
      ? `Set the gender for ${namedReceptionist||'your receptionist'}.`
      : stage===1
        ? (hasShortName?`Choose the age range that best fits ${namedReceptionist}.`:CHARACTERISTICS[stage].hint)
        : stage===2
          ? (namedReceptionist?`Give ${namedReceptionist} an authentic sound rooted in place and culture.`:CHARACTERISTICS[stage].hint)
          : stage===TONE_STAGE
            ? (namedReceptionist?`Give ${namedReceptionist} a personality people can feel and remember.`:CHARACTERISTICS[stage].hint)
            : CHARACTERISTICS[stage]?.hint;
  const mobileGuided = isPhone && mode === 'design' && !showWelcome && stage < ROOM_STAGE;
  const mobileAccentStep = mobileGuided && CHARACTERISTICS[stage]?.key === 'accent';
  const guidedTitle = stage === 0 && identityReady ? 'Choose a\ngender.' : CHARACTERISTICS[stage]?.title;
  const remainingVoices = Number.isInteger(creationQuota?.remaining) ? creationQuota.remaining * VOICES_PER_AUDITION_SET : null;
  const canOpenVoicePrompt = stage >= ROOM_STAGE || (
    reachedVoicePrompt.current && creationQuota !== undefined && !creationQuota?.capped && !busy && !saving
    && Boolean(namedReceptionist) && CHARACTERISTICS.every(({ key }) => (
      key === 'tone' || Boolean(values[key])
    ))
  );
  const canAdvance = creationQuota !== undefined && !creationQuota?.capped && !busy && !saving && (stage === 0 ? Boolean(name.trim()) && (!identityReady || Boolean(values.gender)) : stage === TONE_STAGE || Boolean(values[CHARACTERISTICS[stage]?.key]));
  const mobileNext = () => { if (!canAdvance) return; if (stage === 0 && !identityReady) setIdentityReady(true); else continueGuided(); };
  const mobileBack = () => { clearTimeout(advance.current); if (stage === 0) setIdentityReady(false); else setStage(s => s - 1); };
  const navigateGuide = (target) => {
    if (isPhone) {
      if (stage === target || (target === 0 && stage < ROOM_STAGE)) {
        if (!busy && !saving) switchMode('design');
        return;
      }
      if (stage < ROOM_STAGE) returnToRoom.current = false;
    }
    setStage(target);
    if (target === 0) setMode('design');
  };
  const voiceInstruments = room ? (
    <motion.div layoutId="studio-primary-panel" className="ns-instrument-wrap" inert={busy?'':undefined} transition={{duration:reducedMotion?0:.5,ease:EASE}}><aside ref={panel} className="ns-instrument">
      <span className="ns-eyebrow"><SlidersHorizontal size={12}/> VOICE INSTRUMENTS</span>
      <h2>Define your voice.</h2>
      <Range label="Guidance" value={settings.guidance_scale} min={0} max={100} step={1} onChange={v=>changeSetting('guidance_scale',v)} hint="Higher follows the description more strictly. Lower often sounds more natural."/>
      <div className="ns-revisit"><span className="ns-eyebrow">CHARACTER</span>{CHARACTERISTICS.map((item,i)=><button key={item.key} onClick={()=>{returnToRoom.current=true;setStage(i);}}><span>{item.label}</span><b>{item.key==='tone'?describeToneWeights(values.toneWeights)||values.tone:item.key==='accent'?accentSelections(values).map(accentName).join(' · '):values[item.key]} <ArrowRight size={11}/></b></button>)}</div>
    </aside></motion.div>
  ) : null;
  const generateButton = room ? <button className={`ns-primary${stackedAudition ? ' ns-mobile-generate' : ''}`} disabled={!valid||busy} onClick={generate}>{busy?'Preparing the audition…':'Give them a voice'} {busy?<span className="ns-busy-dot"/>:<ArrowRight size={17}/>}</button> : null;
  return <section onTouchStart={event => {
    if (!mobileGuided || event.target.closest('input, textarea, select, button')) return;
    const t = event.touches[0]; swipeStart.current = t.clientX > 24 && t.clientX < window.innerWidth - 24 ? { x: t.clientX, y: t.clientY } : null;
  }} onTouchEnd={event => {
    const start = swipeStart.current; swipeStart.current = null;
    if (!mobileGuided || !start) return;
    const t = event.changedTouches[0], dx = t.clientX - start.x, dy = t.clientY - start.y;
    if (Math.abs(dx) < 65 || Math.abs(dx) < Math.abs(dy) * 1.6) return;
    if (dx < 0 && canAdvance) { mobileNext(); setSwipeUsed(true); }
    else if (dx > 0 && (stage > 0 || identityReady)) { mobileBack(); setSwipeUsed(true); }
  }} onScroll={event=>event.currentTarget.closest('.ns-office')?.style.setProperty('--office-scroll',`${-event.currentTarget.scrollTop}px`)} className={`ns-studio ${mobileGuided?'is-mobile-guided':''} ${room?'is-room':''} ${auditioning?'is-audition':''} ${mode==='clone'?'is-clone':''} ${busy?'is-processing':''}`}>
    {intro?<div className="ns-intro"><SplashScreenAlternate label="Audition" onAnimationEnd={finishIntro}/><button className="ns-skip" onClick={finishIntro}>Enter Audition <ArrowRight size={14}/></button></div>:null}
    <div className="ns-content" data-mobile-accent-step={mobileAccentStep || undefined} inert={intro?'':undefined}>
    <header className="ns-topbar">
      <button className="ns-return" onClick={onReturn}><ArrowLeft size={15}/> Return to Team</button>
      <div className="ns-wordmark">Nodemere <span>Audition</span></div>
      {(!isPhone || mode !== 'design') && <nav aria-label="Audition mode"><button disabled={busy||saving} aria-pressed={mode==='design'} onClick={()=>switchMode('design')}>Design a Voice</button></nav>}
    </header>
     {mode==='design'&&(isPhone||(stage>=ROOM_STAGE&&!showWelcome))?<nav className="ns-audition-guide" aria-label="Audition progress">
      <button type="button" aria-current={stage<ROOM_STAGE?'step':undefined} data-complete={isPhone && canOpenVoicePrompt || undefined} disabled={isPhone && showWelcome} onClick={()=>navigateGuide(0)}>Edit voice</button>
      <button type="button" aria-current={room?'step':undefined} data-complete={isPhone && previews.length>0 || undefined} disabled={isPhone && !canOpenVoicePrompt} onClick={()=>navigateGuide(ROOM_STAGE)}>Voice prompt</button>
      <button type="button" aria-current={auditioning?'step':undefined} data-complete={isPhone && portraitOptions.length>0 || undefined} disabled={!previews.length || (isPhone && !canOpenVoicePrompt)} onClick={()=>navigateGuide(AUDITION_STAGE)}>Voice options</button>
      <button type="button" aria-current={portraits?'step':undefined} data-complete={isPhone && Boolean(selectedPortrait) || undefined} disabled={!portraitOptions.length || (isPhone && !canOpenVoicePrompt)} onClick={()=>navigateGuide(PORTRAIT_STAGE)}>Portrait</button>
      <button type="button" aria-current={previewing||complete?'step':undefined} data-complete={isPhone && complete || undefined} disabled={!selectedPortrait || (isPhone && !canOpenVoicePrompt)} onClick={()=>navigateGuide(PREVIEW_STAGE)}>Review</button>
    </nav>:null}
    {mobileGuided && <nav className="ns-mobile-progress" aria-label="Audition steps"><button type="button" aria-label="Previous step" disabled={stage === 0 && !identityReady} onClick={mobileBack}><ArrowLeft size={19} /></button><div><span>{stage === 0 ? identityReady ? 2 : 1 : stage + 2} / {ROOM_STAGE + 1}</span>{!swipeUsed && <small>Swipe left to continue</small>}</div><button type="button" aria-label="Next step" disabled={!canAdvance} onClick={mobileNext}><ArrowRight size={19} /></button></nav>}
    {mode==='design'?<>
      {mobileAccentStep && <div className="ns-mobile-accent-overlay"><AccentDna values={values} previewOption={previewOption}/></div>}
      {audition.playing || complete ? <div className="ns-scene-caption"><span className={audition.playing ? 'is-speaking' : ''}/>{complete && name}</div> : null}
      <LayoutGroup id="studio-primary-surface">{showWelcome?<div className="ns-welcome ns-fade-in">
        <div className="ns-welcome-copy"><span className="ns-eyebrow">NODEMERE AUDITION</span><h1>Build your dream{isPhone?' ':<br/>}<span>receptionist.</span></h1><p>Create a receptionist that feels made for your business, from the voice customers hear to the personality they remember.</p><button className="ns-primary" onClick={()=>setShowWelcome(false)}>Create a receptionist <ArrowRight size={16}/></button></div>
      </div>:stage<ROOM_STAGE?<>
        <nav className="ns-chapters" aria-label="Voice characteristics">{CHARACTERISTICS.map((item,i)=><button key={item.key} disabled={i>stage} aria-current={stage===i?'step':undefined} onClick={()=>{clearTimeout(advance.current);setStage(i);}}><span>{String(i+1).padStart(2,'0')}</span>{item.label}{(item.key==='tone'?Object.values(values.toneWeights||{}).some(weight=>Number(weight)>0):values[item.key]?.length)?<Check size={11}/>:null}</button>)}</nav>
        <motion.div layoutId="studio-primary-panel" className="ns-guided-space" transition={{duration:reducedMotion?0:.7,ease:EASE}}><div ref={guidedSurface} className="ns-guided-surface"><AnimatePresence mode="wait"><motion.div key={stage} className={`ns-guided ${CHARACTERISTICS[stage].control==='blend'?'is-blend':''}`} initial={{opacity:0,y:reducedMotion?0:18}} animate={{opacity:1,y:0}} exit={{opacity:0,y:reducedMotion?0:-12}} transition={{duration:reducedMotion?0:.4,ease:EASE}}>
           {stage===0&&!creationQuota?.capped?<nav className="ns-identity-slides" aria-label="Identity steps"><button type="button" className={!identityReady?'is-active':''} onClick={()=>setIdentityReady(false)}>Name</button><button type="button" className={identityReady?'is-active':''} disabled={!name.trim()} onClick={()=>setIdentityReady(true)}>Gender</button></nav>:null}
           <span className="ns-eyebrow">{stage===0?'IDENTITY':CHARACTERISTICS[stage].label} / VOICE DIRECTION</span>
           <h1 ref={focusHeading} tabIndex={-1}>{isPhone ? guidedTitle?.replaceAll('\n', ' ') : guidedTitle}</h1><p>{guidedHint}</p>
           {stage===0&&!identityReady?(creationQuota===undefined?<div className="ns-age-name ns-creation-limit" role="status"><p>Loading Audition…</p></div>:creationQuota?.capped?<div className="ns-age-name ns-creation-limit" role="status"><span>MONTHLY CREATION LIMIT</span><p>You’ve used all {creationQuota.limit} monthly Audition creations. Your allowance resets next month.</p><a className="ns-primary" href="/pricing">Upgrade plan <ArrowRight size={14}/></a></div>:<label className="ns-age-name"><div className="ns-identity-name-shell"><input aria-label="Name your receptionist" placeholder="Sarah Smith" value={name} disabled={busy||saving} onChange={e=>{touch();setName(e.target.value);}}/><button type="button" aria-label="Continue to gender" disabled={!name.trim()||busy||saving} onClick={()=>setIdentityReady(true)}><ArrowRight size={17}/></button></div></label>):null}
          {stage===2&&!mobileAccentStep?<AccentDna values={values} previewOption={previewOption}/>:null}
           {stage===0&&!identityReady?null:CHARACTERISTICS[stage].control==='blend'?<div className="ns-blend">{CHARACTERISTICS[stage].options.map((option,i)=>{
            const weight=values.toneWeights?.[option]??50;
            return <BlendChoice key={option} index={i} option={option} note={CHARACTERISTICS[stage].notes[i]} value={weight} selected={selectedTone===option} onPreview={()=>previewTone(option,weight)} onSelect={()=>setSelectedTone(option)} onChange={amount=>blendTone(option,amount)}/>;
          })}</div>:<div className={`ns-decisions ${CHARACTERISTICS[stage].options.length>3?'ns-decisions--grid':''} ${CHARACTERISTICS[stage].key==='accent'?'ns-accent-decisions':''}`}>{CHARACTERISTICS[stage].options.map((option,i)=>{
            const key=CHARACTERISTICS[stage].key;
            if(key==='accent'){
              const selected=accentSelections(values).filter(item=>item.accent===option), active=Boolean(selected.length), subAccents=active?(SUB_ACCENTS[option]||[]):[];
              return <div key={option} className={`ns-accent-choice ${active?'is-selected':''}`} style={{ '--option-index': i }} onPointerEnter={()=>setPreviewOption({key,option})}>
                <button type="button" className="ns-accent-main" aria-pressed={active} aria-disabled={!active&&accentSelections(values).length>=3} onFocus={()=>setPreviewOption({key,option})} onClick={()=>toggleAccent(option)}>
                   <span>{option}</span><small>{CHARACTERISTICS[stage].notes[i]}</small>{isPhone&&active&&<ChoiceCheck/>}
                </button>
                {subAccents.length?<div className="ns-inline-subaccents" aria-label={`${option} regional accents`}>{subAccents.map(sub=>{const isSelected=selected.some(item=>item.subAccent===sub);return <button type="button" key={sub} className={isSelected?'is-selected':''} aria-pressed={isSelected} onFocus={()=>setPreviewOption({key,option,subAccent:sub})} onBlur={()=>setPreviewOption(current=>current?.subAccent===sub?null:current)} onClick={()=>chooseSubAccent(sub)}>{sub}{isPhone&&isSelected&&<ChoiceCheck small/>}</button>;})}</div>:null}
              </div>;
            }
            const active=values[key]===option;
             return <button key={option} disabled={stage===0&&!name.trim()} className={active?'is-selected':''} style={{ '--option-index': i }} aria-pressed={active} onPointerEnter={()=>setPreviewOption({key,option})} onFocus={()=>setPreviewOption({key,option})} onClick={()=>choose(key,option)}><span>{option}</span><small>{CHARACTERISTICS[stage].notes[i]}</small>{isPhone&&active&&<ChoiceCheck/>}</button>;
          })}</div>}
          {CHARACTERISTICS[stage].control==='blend'?<button className="ns-primary" onClick={()=>setStage(ROOM_STAGE)}>Continue <ArrowRight size={16}/></button>:values[CHARACTERISTICS[stage].key]&&(!canHoverFine||CHARACTERISTICS[stage].key==='accent')?<button className={`ns-primary ${CHARACTERISTICS[stage].key==='accent'?'':'ns-touch-continue'}`} onClick={continueGuided}>Continue <ArrowRight size={16}/></button>:null}
        </motion.div></AnimatePresence></div></motion.div>
      </>:null}
      {room?<div className="ns-control-room ns-fade-in">
        {!stackedAudition && voiceInstruments}
        <div className="ns-writing" aria-busy={busy || writingPrompt}>
          <span className="ns-eyebrow">VOICE PROMPT</span><h1 tabIndex={-1} ref={focusHeading}>Describe the{stackedAudition?' ':<br/>}<span>voice.</span></h1>
          <div className="ns-writing-scroll">
            <label className="ns-description-label" htmlFor="studio-description">Voice prompt {description.length>500?<span className="ns-description-remaining" aria-label={`${MAX_VOICE_PROMPT_LENGTH-description.length} characters left`}>{MAX_VOICE_PROMPT_LENGTH-description.length} characters left</span>:null}</label>
            <textarea id="studio-description" className="ns-description" readOnly={busy || writingPrompt} maxLength={MAX_VOICE_PROMPT_LENGTH} value={writingPrompt ? '' : description} onChange={e=>{touch();setManual(e.target.value);}} spellCheck/>
            {writingPrompt && <p className="ns-manual-note" role="status">Writing your voice prompt…</p>}
            {manual === null && currentPrompt && <div className="ns-manual-note">
              <span role="status">{currentPrompt.generated ? 'Written with OpenRouter' : 'OpenRouter did not return a usable prompt. Retry or write your own.'}</span>
              <button type="button" disabled={busy} onClick={() => setPromptRevision(revision => revision + 1)}>{currentPrompt.generated ? 'Rewrite with AI' : 'Retry with AI'}</button>
            </div>}
            {manual!==null?<div className="ns-manual-note">Your writing is in control. Character choices won’t overwrite it.<button disabled={busy} onClick={()=>{touch();setManual(null);}}>Rebuild from choices</button></div>:null}
            {manual === null && <details className="ns-script" inert={busy?'':undefined}>
              <summary>Additional direction <ChevronDown size={14}/></summary>
              <textarea aria-label="Additional direction" maxLength={250} value={additionalDirection} placeholder="Add any details you want the voice to follow" onChange={event=>{touch();setAdditionalDirection(event.target.value);}} onBlur={() => setPromptBudget(Math.min(MAX_GENERATED_VOICE_PROMPT_LENGTH, available))}/>
              <small>{additionalDirection.length} / 250 characters</small>
            </details>}
            <details className="ns-script" inert={busy?'':undefined}><summary>Audition script <ChevronDown size={14}/></summary><textarea aria-label="Audition script" value={previewText} maxLength={1000} placeholder={`Hello, thank you for calling ${businessName}. I’m here to help you find what you need. How can I make your day easier?`} onChange={e=>{touch();setPreviewText(e.target.value);}}/><small>{previewText.length} / 1000 characters · leave blank to auto-generate</small></details>
            {error?<p className="ns-error" role="alert">{error}</p>:null}
          </div>
          {!stackedAudition && generateButton}

        </div>
        {stackedAudition && <>{voiceInstruments}{generateButton}</>}
      </div>:null}</LayoutGroup>
      {auditioning?<div className="ns-audition-layout ns-fade-in">
        <div className="ns-audition-heading"><span className="ns-eyebrow"><Headphones size={13}/> VOICE OPTIONS</span><h1 ref={focusHeading} tabIndex={-1}>Review your{stackedAudition?' ':<br/>}<span>voice.</span></h1><p>{previews.length} interpretations. One receptionist.<br/>Choose the one that fits.</p><button className="ns-text-button" disabled={busy||saving} onClick={()=>{audition.stop();setStage(ROOM_STAGE);}}><ArrowLeft size={14}/> Return to editing</button></div>
        <div className="ns-auditions"><div className="ns-audition-list" role="group" aria-label="Generated voice auditions">{audition.tracks.map((track,i)=>{
          const isSelected = selected?.generated_voice_id === track.generated_voice_id;
          const selectVoice = <button className="ns-select-take" disabled={busy||saving} aria-pressed={isSelected} onClick={()=>{touch();setSelected(track);}}>{isSelected?<><Check size={13}/> Selected voice</>:'Choose this voice'}</button>;
          return <div key={track.generated_voice_id} className={`ns-take ${isSelected?'is-selected':''}`}>
          <div className="ns-take-header"><span>AUDITION {String(i+1).padStart(2,'0')}</span>{stackedAudition && selectVoice}<span>{Number(track.duration_secs||0).toFixed(1)}s</span></div>
          <div className="ns-take-player"><button aria-label={`${audition.playing===track.generated_voice_id?'Pause':'Play'} audition ${i+1}`} onClick={()=>audition.play(track)}>{audition.playing===track.generated_voice_id?<Pause size={21}/>:<Play size={21}/>}</button>
            {track.peaks.length?<IntercomVoiceLine enabled={audition.playing===track.generated_voice_id} level={audition.playing===track.generated_voice_id?track.peaks[Math.min(track.peaks.length-1,Math.floor(audition.progress*(track.peaks.length-1)))] : 0}/>:<span className="ns-footnote">Audio preview ready</span>}
          </div>{!stackedAudition && selectVoice}
        </div>})}</div>
          <div className="ns-audition-repeat">
            <button className="ns-text-button" disabled={busy||saving} onClick={generate}><RotateCcw size={13}/>{busy?'Preparing new auditions…':'Audition another set'}</button>
            {isPhone && remainingVoices !== null && remainingVoices < 10 && <span className="ns-audition-remaining" role="status">({remainingVoices} auditions left)</span>}
          </div>
           <div className="ns-save"><button className="ns-primary" onClick={continueToPortraits} disabled={!selected||portraitBusy||saving||busy}>{portraitBusy?'Preparing their portrait…':isPhone?'Continue':'Continue to their portrait'} {portraitBusy?<span className="ns-busy-dot"/>:<ArrowRight size={15}/>}</button></div>
           {error||audition.error?<p role="alert" className="ns-error">{error||audition.error}</p>:null}
         </div>
      </div>:null}
      {portraits?<div className="ns-portrait-stage ns-fade-in">
        <div className="ns-portrait-stage-heading"><h1 ref={focusHeading} tabIndex={-1}>Choose a <span>portrait.</span></h1></div>
        <div className="ns-portrait-panel">
          <div className="ns-portrait-options" role="group" aria-label="Generated receptionist portraits">
            {portraitOptions.map((portrait,index)=><button type="button" key={portrait.id} className={`ns-portrait-option ${selectedPortrait?.id===portrait.id?'is-selected':''}`} onClick={()=>{touch();setSelectedPortrait(portrait);}} aria-pressed={selectedPortrait?.id===portrait.id}>
              <span className="ns-portrait-option-image"><img src={portrait.data_url} alt={`Portrait option ${index+1}`} /></span><span className="ns-portrait-option-label">{selectedPortrait?.id===portrait.id?<><Check size={13}/> Selected</>:`Option ${String(index+1).padStart(2,'0')}`}</span>
            </button>)}
          </div>
          <div className="ns-portrait-panel-footer"><button className="ns-primary" disabled={!selectedPortrait||portraitBusy||saving} onClick={continueToPreview}>Continue with this portrait <ArrowRight size={16}/></button></div>
          {error?<p role="alert" className="ns-error">{error}</p>:null}
        </div>
      </div>:null}
      {previewing?<div className="ns-receptionist-preview-stage ns-fade-in">
        <div className="ns-review-stage-heading"><h1 ref={focusHeading} tabIndex={-1}>Review &amp; confirm</h1></div>
        <div className="ns-receptionist-preview-card">
          <div className="ns-receptionist-preview-image"><img src={selectedPortrait?.data_url} alt="Selected receptionist portrait" /><div className="ns-receptionist-preview-image-wash" /></div>
           <div className="ns-receptionist-preview-body"><ReceptionistReviewDetails name={name} gender={generation?.values?.gender} age={generation?.values?.age} accent={accentSelections(generation?.values || {}).map(accentName).join(' · ')} personality={describeToneWeights(generation?.values?.toneWeights || {}) || generation?.values?.tone} summary={reviewSummary?.description === generation?.description?.trim() ? reviewSummary?.text : ''}/>
            <div className="ns-receptionist-preview-actions">{!isPhone&&<button className="ns-text-button" disabled={saving} onClick={()=>setStage(PORTRAIT_STAGE)}><ArrowLeft size={14}/> Change portrait</button>}<button className="ns-primary" onClick={save} disabled={!name.trim()||saving||portraitBusy}>{saving?(isPhone?'Hiring…':'Adding to your collection…'):isPhone?`Hire ${name.trim()}`:'Add to receptionist collection'}<ArrowRight size={15}/></button></div>{error?<p role="alert" className="ns-error">{error}</p>:null}</div>
        </div>
      </div>:null}
      {complete ? <div className="ns-complete">
        {stackedAudition && selectedPortrait?.data_url && <img className="ns-complete-portrait" src={selectedPortrait.data_url} alt={`Portrait of ${name.trim()}`} />}
        <span className="ns-eyebrow"><Check size={14}/> ADDED TO YOUR COLLECTION</span>
        <h1 ref={focusHeading} tabIndex={-1}>Hello,{stackedAudition?' ':<br/>}<span>{name}.</span></h1>
        <p>Your receptionist and portrait are saved in your private collection.<br/>Open the collection and choose Hire when you're ready to add them to your team.</p>
        <button className="ns-primary" onClick={()=>onOpenCatalog?.(saved?.created_receptionist_id)}>View your collection<ArrowRight size={16}/></button>
        <button className="ns-text-button" onClick={onReturn}>Return to Team</button>
        {error ? <p role="alert" className="ns-error">{error}</p> : null}
      </div> : null}
    </>:null}
    <div hidden={mode!=='clone'}>{cloneToken?<Suspense fallback={<CubePreloader/>}><Clone embedded active={mode==='clone'} sessionToken={cloneToken} skipSplash onDirty={()=>markDirty('clone',true)} onComplete={()=>markDirty('clone',false)} onFinish={onReturn}/></Suspense>:mode==='clone'?<div className="ns-clone-entry"><span className="ns-eyebrow">YOUR VOICE. A NEW POSSIBILITY.</span><h1 ref={focusHeading} tabIndex={-1}>Already one<br/><span>of a kind.</span></h1><p>Bring your own voice into Audition. Review your consent, record or upload a sample, then shape your receptionist.</p>{creationQuota?.capped?<div className="ns-age-name ns-creation-limit" role="status"><span>MONTHLY CREATION LIMIT</span><p>You’ve used all {creationQuota.limit} monthly Audition creations. Your allowance resets next month.</p><a className="ns-primary" href="/pricing">Upgrade plan <ArrowRight size={14}/></a></div>:<button className="ns-primary" disabled={busy||creationQuota===undefined} onClick={beginClone}>{busy?'Preparing your session…':'Begin voice cloning'}<ArrowRight size={16}/></button>}<details className="ns-script"><summary>Continue an existing clone session <ChevronDown size={14}/></summary><label>Clone session link<input value={cloneLink} placeholder="Paste your Nodemere clone link" onChange={e=>{touch();setCloneLink(e.target.value);}}/></label><button className="ns-text-button" onClick={useCloneLink}>Continue session <ArrowRight size={13}/></button></details>{error?<p className="ns-error" role="alert">{error}</p>:null}</div>:null}</div>
    </div>
  </section>;
}
