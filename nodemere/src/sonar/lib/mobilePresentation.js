const fullDate = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric' });
const fullDateWithYear = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric' });
const clockTime = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', hour12: true });

export function formatMobileDateTime(value, { now = new Date(), includeYear = false } = {}) {
  if (value == null || value === '') return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const dateFormat = includeYear || date.getFullYear() !== now.getFullYear() ? fullDateWithYear : fullDate;
  return `${dateFormat.format(date)} · ${clockTime.format(date)}`;
}

export function formatMobileDuration(value) {
  if (value == null || !Number.isFinite(Number(value))) return 'Unavailable';
  const seconds = Math.max(0, Math.floor(Number(value)));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const remaining = seconds % 60;
  return [hours && `${hours}h`, minutes && `${minutes}m`, remaining && `${remaining}s`].filter(Boolean).join(' ') || '0s';
}
