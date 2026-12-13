import { useEffect, useRef } from 'react';
import { api } from '../lib/api';

const VIBE_LEVELS = ['none', 'subtle', 'present', 'strong'];
export const VIBE_LEVEL_WEIGHTS = [0, 25, 50, 100];

export function vibePosition(amount) {
  if (amount >= 60) return 3;
  if (amount >= 30) return 2;
  return amount > 0 ? 1 : 0;
}

export function vibeIntensity(amount) {
  return VIBE_LEVELS[vibePosition(amount)];
}

export default function useVibeAudio(gender, active) {
  const library = useRef(null);
  const context = useRef(null);
  const source = useRef(null);
  const timer = useRef(null);
  const request = useRef(0);
  const lastPath = useRef(null);

  function stop() {
    request.current += 1;
    clearTimeout(timer.current);
    source.current?.stop();
    source.current = null;
  }

  function getClip(current, path) {
    if (current.clips.has(path)) return current.clips.get(path);
    if (!current.manifest || Date.now() >= current.refreshAt) {
      current.refreshAt = Infinity;
      current.manifest = api.getStudioVibeAudio(current.gender).then(manifest => {
        current.refreshAt = Date.now() + Math.max(0, manifest.expires_in - 30) * 1000;
        return manifest.urls;
      }).catch(error => {
        current.manifest = null;
        throw error;
      });
    }
    const clip = current.manifest.then(async urls => {
      if (!urls[path]) throw new Error('Vibe audio clip unavailable');
      const response = await fetch(urls[path], { signal: current.controller.signal });
      if (!response.ok) throw new Error('Vibe audio clip could not be loaded');
      return response.arrayBuffer();
    }).catch(error => {
      current.clips.delete(path);
      throw error;
    });
    current.clips.set(path, clip);
    return clip;
  }

  useEffect(() => {
    if (gender !== 'Female' && gender !== 'Male') return;
    const current = {
      gender: gender.toLowerCase(),
      controller: new AbortController(),
      clips: new Map(),
    };
    library.current = current;
    // Warm only the first row's neutral and default-weight samples.
    for (const level of ['none', 'present']) {
      getClip(current, `calm/${current.gender}/${level}.mp3`).catch(() => {});
    }
    return () => {
      current.controller.abort();
      library.current = null;
      lastPath.current = null;
      stop();
    };
  }, [gender]);

  useEffect(() => {
    if (!active) {
      lastPath.current = null;
      stop();
    }
  }, [active]);

  useEffect(() => () => {
    stop();
    context.current?.close().catch(() => {});
    context.current = null;
  }, []);

  return (tone, amount) => {
    const current = library.current;
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!active || !current || !AudioContext) return;
    const trait = tone === 'Serious' ? 'professional' : tone.toLowerCase();
    const level = vibeIntensity(amount);
    // The Strong samples were uploaded under the original level name.
    const clipLevel = level === 'strong' ? 'defining' : level;
    const path = `${trait}/${current.gender}/${clipLevel}.mp3`;
    if (lastPath.current === path) return;
    stop();
    lastPath.current = path;
    const selection = request.current;
    // Unlock sound inside the slider gesture, before waiting for the clip.
    let ready;
    try {
      context.current ??= new AudioContext();
      ready = context.current.resume().then(() => true, () => false);
    } catch {
      lastPath.current = null;
      return;
    }
    timer.current = setTimeout(async () => {
      const audio = context.current;
      try {
        const started = await ready;
        if (selection !== request.current) return;
        if (!started) {
          lastPath.current = null;
          return;
        }
        const bytes = await getClip(current, path);
        if (selection !== request.current) return;
        const buffer = await audio.decodeAudioData(bytes.slice(0));
        if (selection !== request.current) return;
        const node = audio.createBufferSource();
        node.buffer = buffer;
        node.connect(audio.destination);
        node.onended = () => {
          if (source.current === node) source.current = null;
        };
        node.start();
        source.current = node;
      } catch {
        if (selection === request.current) lastPath.current = null;
      }
    }, 180);
  };
}
