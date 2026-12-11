import React from 'react';

export default function SettingsToggle({ value, onChange, label }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!value)}
      className={`flex h-5 w-9 items-center rounded-full p-0.5 transition-all ${value ? 'bg-zinc-100/90 shadow-[0_0_10px_rgba(244,244,245,0.16)]' : 'bg-zinc-800 border border-white/[0.06]'}`}
      aria-pressed={value}
      aria-label={label}
    >
      <div
        className={`h-4 w-4 rounded-full transition-transform ${value ? 'bg-zinc-900' : 'bg-white'}`}
        style={{ transform: value ? 'translateX(16px)' : 'translateX(0px)' }}
      />
    </button>
  );
}
