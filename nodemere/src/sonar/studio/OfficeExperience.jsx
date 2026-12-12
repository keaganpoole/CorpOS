import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useReducedMotion } from 'framer-motion';
import { ArrowLeft } from 'lucide-react';
import OfficeEnvironment from './OfficeEnvironment';
import SplashScreenAlternate from '../../components/SplashScreenAlternate';
import CubePreloader from '../components/CubePreloader';
import HireReceptionistModal from '../pages/HireReceptionistModal';
import { api } from '../lib/api';
import { STUDIO_PORTRAITS } from './studioPortraits';
import './studio.css';

const Studio = lazy(() => import('./NodemereStudio'));
export default function OfficeExperience({ initialDestination = 'catalog', onReturn, onBackToChoices, onHire, onDirtyChange, onSaved, hiredCatalogIds = [], hiredVoiceIds = [], portraitAssets = STUDIO_PORTRAITS }) {
  const [destination, setDestination] = useState(initialDestination);
  const creationQuotaRequest = useRef(null);
  const [createdCatalogId, setCreatedCatalogId] = useState(null);
  const [ready, setReady] = useState(false), [failed, setFailed] = useState(false), [attempt, setAttempt] = useState(0);
  const [definition, setDefinition] = useState({ stage: 0, values: { toneWeights: {} }, previewOption: null, quiet: false, mode: 'design', playing: false });
  const reducedMotion = useReducedMotion();
  const updateScene = useCallback(next => setDefinition(next), []);
  const finishCreateSplash = useCallback(() => setDestination('studio'), []);
  useEffect(() => {
    if (destination === 'create' && !creationQuotaRequest.current) {
      creationQuotaRequest.current = api.getStudioCreationQuota().catch(() => null);
    }
  }, [destination]);
  return <div className={`ns-office is-${destination} ${ready?'is-ready':''} ${reducedMotion?'is-reduced-motion':''} ${definition.stage===4?'is-room':''} ${definition.stage===5?'is-audition':''} ${definition.mode==='clone'?'is-office-clone':''} ${definition.playing?'is-playing':''}`}>
    <OfficeEnvironment key={attempt} destination={destination} definition={definition} ready={ready} reducedMotion={reducedMotion} portraitAssets={portraitAssets} onReady={()=>setReady(true)} onError={()=>setFailed(true)}/>
    {ready && destination !== 'studio' ? <div className="ns-persistent-wordmark" aria-label={destination === 'catalog' ? 'Receptionist collection' : 'Nodemere Audition'}>{destination === 'catalog' ? <>Receptionist <span>collection</span></> : <>Nodemere <span>Audition</span></>}</div> : null}
    {!ready?<div className="ns-office-loading" role="status">{failed?<><span>The office image couldn’t load.</span><button className="ns-text-button" onClick={()=>{setFailed(false);setAttempt(a=>a+1);}}>Try again</button></>:<><CubePreloader size={28}/><span>Loading Collection</span></>}<button className="ns-return" onClick={onReturn}><ArrowLeft size={15}/> Return to Team</button></div>:null}
    {destination==='create'?<SplashScreenAlternate label="Audition" onAnimationEnd={finishCreateSplash}/>:null}
    {destination==='catalog'?<div className="ns-catalog-route">
      <button className="ns-return ns-catalog-back" onClick={onBackToChoices || onReturn}><ArrowLeft size={15}/> Back</button>
      <HireReceptionistModal
        embedded
        initialCreatedId={createdCatalogId}
        hiredCatalogIds={hiredCatalogIds}
        hiredVoiceIds={hiredVoiceIds}
        hideVoiceButton
        compactVoicePreview
        compactPhoneDescription
        galleryIntroReveal
        portalDetail
        onClose={onReturn}
        onHire={async receptionist => {
          await onHire?.(receptionist);
        }}
      />
    </div>:null}
    {destination==='studio'?<Suspense fallback={<div className="ns-office-loading"><CubePreloader size={28}/></div>}><Studio skipIntro creationQuotaRequest={creationQuotaRequest.current} onSceneState={updateScene} onReturn={onReturn} onDirtyChange={onDirtyChange} onSaved={onSaved} onOpenCatalog={id=>{setCreatedCatalogId(id);setDestination('catalog');}}/></Suspense>:null}
  </div>;
}
