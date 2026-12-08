import React, { useId } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { X } from 'lucide-react';
import ModalSpectrumLine from '../ModalSpectrumLine';

export const DashboardWelcomeModal = ({ isOpen, onClose, onContinue = onClose, title, description, eyebrow = 'Welcome', actionLabel = 'Got it', focusAction = false, animateSteps = false, spectrumAccent, spectrumErrorPulse, children }) => {
  const titleId = useId();
  if (typeof document === 'undefined') return null;
  return createPortal(
    <>
      <AnimatePresence>
        {isOpen && (
          <motion.div
            className="fixed inset-0 z-[1400] flex items-center justify-center bg-black/70 px-5 backdrop-blur-sm"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onMouseDown={onClose}
          >
            <motion.div
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 16, scale: 0.98 }}
              transition={{ duration: 0.18 }}
              role="dialog"
              aria-modal="true"
              aria-labelledby={titleId}
              className="relative max-h-[calc(100vh-48px)] w-full max-w-[760px] overflow-y-auto overflow-x-hidden rounded-[30px] border border-white/[0.08] bg-[#070707] shadow-[0_28px_90px_rgba(0,0,0,0.62)]"
              onMouseDown={(event) => event.stopPropagation()}
              onKeyDown={(event) => {
                if (event.key === 'Escape') onClose();
                if (event.key !== 'Tab' || !focusAction) return;
                const controls = event.currentTarget.querySelectorAll('button:not([disabled]), input:not([disabled]), a[href]');
                const first = controls[0];
                const last = controls[controls.length - 1];
                if (event.shiftKey ? event.target === first : event.target === last) {
                  event.preventDefault();
                  (event.shiftKey ? last : first)?.focus();
                }
              }}
            >
              <ModalSpectrumLine variant="gasp" accentColor={spectrumAccent?.color} accentActive={spectrumAccent?.active} errorPulse={spectrumErrorPulse} />
              <div className="pointer-events-none absolute right-[-140px] top-[-180px] h-72 w-72 rounded-full bg-white/[0.035] blur-[72px]" />

              <motion.div key={title} className="p-7 sm:p-8"
                initial={animateSteps ? { opacity: 0, x: 12 } : false}
                animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.18 }}>
                <div className="relative flex items-start justify-center text-center">
                  <div className="relative w-full text-center">
                    <p className="mb-3 text-[11px] font-bold uppercase tracking-[0.18em] text-zinc-600">{eyebrow}</p>
                    <h2 id={titleId} className="text-xl font-semibold tracking-[-0.04em] text-white sm:text-2xl">{title}</h2>
                    <p className="mx-auto mt-3 max-w-[520px] text-center text-sm leading-6 text-zinc-500">
                      {description}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={onClose}
                    autoFocus={focusAction && !actionLabel}
                    className="absolute right-0 top-0 flex h-8 w-8 items-center justify-center text-zinc-600 transition hover:text-white"
                    aria-label={`Close ${title}`}
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                {children}

                {actionLabel && <div className="relative mt-8 flex justify-center">
                  <button
                    type="button"
                    onClick={onContinue}
                    autoFocus={focusAction}
                    className="h-11 rounded-full bg-white px-6 text-sm font-bold text-black transition hover:bg-zinc-200"
                  >
                    {actionLabel}
                  </button>
                </div>}
              </motion.div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>,
    document.body
  );
};

const PlanChangePopupModal = ({ isOpen, onClose }) => (
  <DashboardWelcomeModal isOpen={isOpen} onClose={onClose} title="Welcome to Nodemere"
    description="It’s time to revolutionize your front desk. Your Free plan includes 20 call minutes on us.">
    <div className="relative mt-8 text-center">
      <p className="mb-3 text-[10px] font-bold uppercase tracking-[0.2em] text-zinc-600">A quick look inside Nodemere</p>
      <div className="aspect-video overflow-hidden rounded-2xl border border-white/[0.08] bg-black">
        <iframe className="h-full w-full" src="https://www.youtube.com/embed/4TIA8uirPV8?list=PLNXYRvegVNok"
          title="Nodemere tutorial" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowFullScreen />
      </div>
    </div>
  </DashboardWelcomeModal>
);

export default PlanChangePopupModal;
