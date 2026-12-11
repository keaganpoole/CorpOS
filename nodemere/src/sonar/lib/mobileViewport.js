import { PHONE_QUERY } from '../hooks/useDashboardViewport.js';

const editableInput = 'input:is(:not([type]), [type="text"], [type="search"], [type="email"], [type="url"], [type="tel"], [type="number"], [type="password"]):not([readonly]):not([inputmode="none"])';

export function trackMobileViewport() {
  const viewport = window.visualViewport;
  const phone = window.matchMedia(PHONE_QUERY);
  const touch = window.matchMedia('(any-pointer: coarse)');
  const root = document.documentElement;
  let width = 0;
  let restingHeight = 0;
  let keyboardOpen = false;
  let visualOnlyKeyboard = false;
  let frame = 0;

  const update = () => {
    frame = 0;
    if (!phone.matches) {
      root.classList.remove('mobile-keyboard-open');
      root.style.removeProperty('--mobile-visible-height');
      root.style.removeProperty('--mobile-visible-top');
      width = restingHeight = 0;
      keyboardOpen = visualOnlyKeyboard = false;
      return;
    }

    // Pinch zoom shrinks the visible viewport too. Leave zoom gestures alone.
    if (viewport && Math.abs(viewport.scale - 1) > 0.02) return;
    const height = viewport?.height ?? window.innerHeight;
    root.style.setProperty('--mobile-visible-height', `${height}px`);
    root.style.setProperty('--mobile-visible-top', `${viewport?.offsetTop ?? 0}px`);

    if (width !== root.clientWidth) {
      width = root.clientWidth;
      restingHeight = Math.max(height, window.innerHeight);
      keyboardOpen = visualOnlyKeyboard = false;
    }

    const active = document.activeElement;
    const editing = active?.isContentEditable || active?.matches(`${editableInput}, textarea:not([readonly]):not([inputmode="none"])`);
    // A toolbar can change height during focus. Require a keyboard-sized
    // reduction and keep it detected through the closing animation.
    const layoutGap = window.innerHeight - height;
    const loss = visualOnlyKeyboard ? layoutGap : Math.max(restingHeight - height, layoutGap);
    const wasOpen = keyboardOpen;
    keyboardOpen = touch.matches && (editing || keyboardOpen) && loss > (keyboardOpen ? 90 : 125);
    // If the layout viewport never shrank, it is the better reference when
    // the keyboard closes with the browser bars in a different position.
    visualOnlyKeyboard = keyboardOpen && (visualOnlyKeyboard || layoutGap > 125);
    if (!keyboardOpen && (!editing || wasOpen)) restingHeight = height;
    root.classList.toggle('mobile-keyboard-open', Boolean(keyboardOpen));
  };

  const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
  window.addEventListener('resize', schedule);
  viewport?.addEventListener('resize', schedule);
  viewport?.addEventListener('scroll', schedule);
  document.addEventListener('focusin', schedule);
  document.addEventListener('focusout', schedule);
  phone.addEventListener('change', schedule);
  touch.addEventListener('change', schedule);
  update();
}
