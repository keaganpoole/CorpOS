export const CHARACTERISTICS = [
  { key: 'gender', label: 'Identity', title: 'Choose a\nname.', hint: "Give your receptionist a name.", options: ['Female', 'Male'], notes: ['A lighter vocal character with a higher typical range.', 'A fuller vocal character with a lower typical range.'] },
  { key: 'age', label: 'Age', title: 'Choose an age\nrange.', hint: 'Choose the age range that best fits your brand.', options: ['Young adult', 'Middle-aged', 'Mature'], notes: ['Fresh and youthful', 'Experienced and assured', 'Mature and established'] },
  { key: 'accent', label: 'Accent', title: 'Choose an\naccent.', hint: 'Give their voice an authentic sound rooted in place and culture.', options: ['African', 'American', 'Australian', 'British', 'Canadian', 'Chinese', 'Indian', 'Irish', 'Italian', 'Japanese', 'Hispanic / Latina'], notes: ['African accent', 'American accent', 'Australian accent', 'British accent', 'Canadian accent', 'Chinese accent', 'Indian accent', 'Irish accent', 'Italian accent', 'Japanese accent', 'Latina accent'] },
  { key: 'tone', label: 'Personality', title: 'Set the vibe.', hint: 'Give their voice a personality people can feel and remember.', control: 'blend', options: ['Calm', 'Caring', 'Charming', 'Friendly', 'Motivational', 'Playful', 'Serious'], notes: ['Steady and reassuring', 'Attentive and warm', 'Polished with ease', 'Open and welcoming', 'Bright and encouraging', 'Light and expressive', 'Focused and composed'] },
];

export const MAX_VOICE_PROMPT_LENGTH = 818;
export const MAX_GENERATED_VOICE_PROMPT_LENGTH = 650;

export const SUB_ACCENTS = {
  African: ['Nigerian', 'Ghanaian', 'Kenyan', 'South African', 'Ethiopian', 'Ugandan'],
  American: ['New York', 'New England', 'Texan', 'Midwest', 'Californian', 'Southern'],
  Australian: ['Sydney', 'Melbourne', 'Queensland', 'Adelaide', 'Perth', 'Tasmanian'],
  British: ['London', 'Yorkshire', 'Scottish', 'Welsh', 'Liverpool', 'Manchester'],
  Canadian: ['Toronto', 'Quebec English', 'Newfoundland', 'Maritime', 'Vancouver', 'Ottawa Valley'],
  Chinese: ['Beijing', 'Shanghai', 'Cantonese-influenced', 'Taiwanese', 'Sichuanese', 'Hong Kong'],
  Indian: ['Hindi', 'Bengali', 'Tamil', 'Punjabi', 'Gujarati', 'Malayalam'],
  Irish: ['Dublin', 'Cork', 'Belfast', 'Galway', 'Limerick', 'Donegal'],
  Italian: ['Roman', 'Sicilian', 'Neapolitan', 'Tuscan', 'Milanese', 'Venetian'],
  Japanese: ['Tokyo', 'Kansai', 'Osaka', 'Kyoto', 'Hokkaido', 'Okinawan'],
  'Hispanic / Latina': ['Mexican', 'Puerto Rican', 'Cuban', 'Colombian', 'Argentinian', 'Dominican'],
};

const REGIONAL_ACCENT_NAMES = {
  Midwest: 'Midwestern American',
  Southern: 'Southern American',
  Maritime: 'Canadian Maritime',
};

const COUNTRY_LANDSCAPE_BASE = 'https://grpgmhhtmfiwukncucaq.supabase.co/storage/v1/object/public/audition_faces/countries';

export const ACCENT_LANDSCAPES = {
  African: `${COUNTRY_LANDSCAPE_BASE}/african_landscape2.png`,
  American: `${COUNTRY_LANDSCAPE_BASE}/american_landscape2.png`,
  Australian: `${COUNTRY_LANDSCAPE_BASE}/australian_landscape2.png`,
  British: `${COUNTRY_LANDSCAPE_BASE}/british_landscape2.png`,
  Canadian: `${COUNTRY_LANDSCAPE_BASE}/canadian_landscape2.png`,
  Chinese: `${COUNTRY_LANDSCAPE_BASE}/chinese_landscape2.png`,
  Indian: `${COUNTRY_LANDSCAPE_BASE}/indian_landscape2.png`,
  Irish: `${COUNTRY_LANDSCAPE_BASE}/irish_landscape2.png`,
  Italian: `${COUNTRY_LANDSCAPE_BASE}/italian_landscape2.png`,
  Japanese: `${COUNTRY_LANDSCAPE_BASE}/japanese_landscape2.png`,
  'Hispanic / Latina': `${COUNTRY_LANDSCAPE_BASE}/latino_landscape2.png`,
};

// Studio DNA colors use cinematic light families rather than literal flags.
export const ACCENT_PALETTES = {
  African: ['#080708', '#8b3f6f', '#d7a86a'], American: ['#070912', '#2c5cff', '#d94a63'],
  Australian: ['#071014', '#15a6b8', '#d8aa61'], British: ['#090914', '#6847d8', '#d15c7a'],
  Canadian: ['#0d070b', '#cf3659', '#e2b9a5'], Indian: ['#0d0709', '#c76230', '#e1b84d'],
  Chinese: ['#0d0709', '#cf3c4d', '#d7a35f'], Irish: ['#07100b', '#2f8a68', '#d4bd7a'], Italian: ['#07100f', '#42805f', '#d75d77'],
  Japanese: ['#0b0910', '#cc6387', '#d9b4c4'],
  'Hispanic / Latina': ['#0e0709', '#d04f55', '#d79b4e'],
};

export const SUB_ACCENT_PALETTES = {
  Nigerian: ['#080708', '#8a3d73', '#dfa966'], Ghanaian: ['#080708', '#a84563', '#d9af4f'], Kenyan: ['#070708', '#7d3e5a', '#d5a978'],
  'South African': ['#070912', '#2761d8', '#d29457'], Ethiopian: ['#07100b', '#3d8d65', '#d8ad4c'], Ugandan: ['#080708', '#8c4a58', '#d5a45b'],
  'New York': ['#070912', '#2f5cff', '#d64b63'], 'New England': ['#080d13', '#3d67d8', '#d7b0a3'],
  Texan: ['#0d0709', '#bd4f47', '#d8a25d'], Midwest: ['#080d12', '#5164d2', '#d8b16d'],
  Californian: ['#071014', '#13a6bf', '#d7a968'], Southern: ['#0d0709', '#c05166', '#d5a065'],
  Roman: ['#07100f', '#42805f', '#d65d77'], Sicilian: ['#0d0709', '#b04c69', '#d89b64'],
  Neapolitan: ['#0d0709', '#c04f5f', '#d5a46e'], Tuscan: ['#080d09', '#6d8056', '#dbb55d'],
  Milanese: ['#080a12', '#5a57c8', '#d1b1a0'], Venetian: ['#071014', '#168e9a', '#d4b17b'],
  Sydney: ['#071014', '#149eb5', '#d9a95e'], Melbourne: ['#080a14', '#5262d5', '#d1a988'],
  Queensland: ['#07100b', '#27a06f', '#d6ad5f'], Adelaide: ['#0d070b', '#9c4b67', '#d5aa7d'],
  Perth: ['#071014', '#148da4', '#d7a965'], Tasmanian: ['#07100f', '#338874', '#d0b476'],
  London: ['#090914', '#6847d8', '#d15c7a'], Yorkshire: ['#080d13', '#4a6dcf', '#d2ad85'], Scottish: ['#080d16', '#2d65d6', '#d6b992'],
  Welsh: ['#0d0709', '#c34960', '#d5ac62'], Liverpool: ['#080a14', '#6a57d2', '#d56d83'], Manchester: ['#080b14', '#5967d5', '#d0ac8d'],
  Toronto: ['#0d070b', '#cf3659', '#e1b5a2'], 'Quebec English': ['#080d16', '#3566d5', '#d6aaa2'], Newfoundland: ['#080d14', '#4b72d3', '#d5b095'],
  Maritime: ['#071014', '#1889b5', '#d2ae80'], Vancouver: ['#07100b', '#2b8f72', '#d2b27e'], 'Ottawa Valley': ['#0a080e', '#7b59ca', '#d3b099'],
  Beijing: ['#0d0709', '#cf3c4d', '#d7a35f'], Shanghai: ['#0d0709', '#c94a5e', '#d6a16a'], 'Cantonese-influenced': ['#0d0709', '#d04a4d', '#d2ac6f'],
  Taiwanese: ['#07100f', '#268f7b', '#d7a866'], Sichuanese: ['#0d0708', '#d3483a', '#d78f50'], 'Hong Kong': ['#080a14', '#655bd1', '#d56275'],
  Hindi: ['#0d0709', '#c76230', '#e1b84d'], Bengali: ['#0d0709', '#bd4b66', '#d9a45f'],
  Tamil: ['#0d0709', '#b35535', '#d9a956'], Punjabi: ['#0d0709', '#c56a37', '#dfb64b'],
  Gujarati: ['#0d0709', '#af6541', '#dcb45b'], Malayalam: ['#07100b', '#378c66', '#d4b35c'],
  Dublin: ['#07100b', '#2f8a68', '#d4bd7a'], Cork: ['#07100b', '#47905f', '#d8b86c'], Belfast: ['#080b14', '#5960d0', '#d56a80'],
  Galway: ['#071014', '#238883', '#d3ba7b'], Limerick: ['#07100b', '#568d62', '#d6b56b'], Donegal: ['#07100f', '#3d8978', '#d0bd82'],
  Tokyo: ['#0b0910', '#cc6387', '#d9b4c4'], Kansai: ['#0d0709', '#bd4e74', '#d7ad9b'], Osaka: ['#0d0709', '#c75367', '#d7a866'],
  Kyoto: ['#0b0910', '#9a64c8', '#d6b2bf'], Hokkaido: ['#071014', '#3b8fb5', '#d2bcb9'], Okinawan: ['#071014', '#1aa0a5', '#d7a27a'],
  Mexican: ['#0d0709', '#c04f4c', '#d99a4d'], 'Puerto Rican': ['#070912', '#2d60dc', '#d4556a'], Cuban: ['#071014', '#2877d8', '#d65d68'],
  Colombian: ['#0d0907', '#d0923b', '#d7545e'], Argentinian: ['#071014', '#23a0c5', '#d2b59b'], Dominican: ['#070912', '#3c66d9', '#d5586d'],
};

export const DEFAULT_PREVIEW = 'Hello, thank you for calling. I’m here to help you find what you need, answer your questions, or arrange a time that works for you. How can I make your day a little easier?';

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

// Instructions are ordered Subtle, Present, Strong and describe distinct vocal cues.
const TONE_DIRECTIONS = {
  Calm: [
    'Pause briefly after important details.',
    'Keep an even pace and leave a short pause after key details.',
    'Keep a steady, unhurried pace throughout, with space after key details.',
  ],
  Caring: [
    'Soften your tone briefly when acknowledging a concern.',
    'Acknowledge concerns with audible warmth and patience.',
    'Respond to concerns with sustained warmth and gentle reassurance.',
  ],
  Charming: [
    'Give the greeting a touch of polished ease.',
    'Make offers and suggestions sound gracious and effortless.',
    'Carry an easy, gracious polish through the conversation.',
  ],
  Friendly: [
    'Give the greeting a slightly warmer tone.',
    'Use a welcoming tone in greetings and follow-up questions.',
    'Sound openly welcoming throughout, with a smile in the voice.',
  ],
  Motivational: [
    'Give the next step a small lift in energy.',
    'Emphasize next steps with encouraging energy.',
    'Use confident, upbeat emphasis when encouraging someone.',
  ],
  Playful: [
    'Add a hint of playful inflection in the greeting.',
    'Use lively inflection in light moments and keep key details clear.',
    'Use lively, conversational inflection throughout and keep key details clear.',
  ],
  Serious: [
    'Articulate key names and numbers clearly.',
    'Speak clearly and confidently when explaining details.',
    'Keep articulation crisp and phrasing composed throughout.',
  ],
};

const TONE_LOUDNESS = {
  Calm: -.25,
  Caring: -.05,
  Charming: .1,
  Friendly: .15,
  Motivational: .45,
  Playful: .35,
  Serious: -.1,
};

function weightedTones(toneWeights = {}) {
  return Object.entries(toneWeights)
    .map(([tone, value]) => ({ tone, value: Number(value) || 0 }))
    .filter(item => item.value > 0)
    .sort((a, b) => b.value - a.value);
}

function joinNatural(parts) {
  if (parts.length <= 1) return parts[0] || '';
  if (parts.length === 2) return `${parts[0]} and ${parts[1]}`;
  return `${parts.slice(0, -1).join(', ')}, and ${parts.at(-1)}`;
}

function toneLevel(value) {
  if (value >= 85) return 'strong';
  if (value >= 60) return 'leading';
  if (value >= 30) return 'supporting';
  return 'accent';
}

export function describeToneWeights(toneWeights = {}) {
  return weightedTones(toneWeights)
    .map(({ tone, value }) => `${tone === 'Serious' ? 'professional' : tone.toLowerCase()} ${toneLevel(value)}`)
    .join(', ');
}

export function inferLoudnessFromToneWeights(toneWeights = {}, fallback = .25) {
  const tones = weightedTones(toneWeights);
  if (!tones.length) return fallback;
  const total = tones.reduce((sum, { value }) => sum + value, 0);
  const weighted = tones.reduce((sum, { tone, value }) => sum + (TONE_LOUDNESS[tone] ?? 0) * value, 0) / total;
  return Math.max(-1, Math.min(1, Number(weighted.toFixed(1))));
}

export function buildToneDirection(toneWeights = {}, fallbackTone = '') {
  if (!Object.keys(toneWeights).length && fallbackTone) {
    return TONE_DIRECTIONS[fallbackTone]?.[1] || `The emotional delivery should feel ${fallbackTone.toLowerCase()}.`;
  }

  return weightedTones(toneWeights)
    .map(({ tone, value }) => TONE_DIRECTIONS[tone]?.[vibePosition(value) - 1]
      || `Use a ${vibeIntensity(value)} ${tone.toLowerCase()} quality in the delivery.`)
    .join(' ');
}

export function voiceAccentNames(values) {
  const accents = values.accents?.length ? values.accents : values.accent ? [{ accent: values.accent, subAccent: values.subAccent }] : [];
  const regionalParents = new Set(accents.filter(({ subAccent }) => subAccent).map(({ accent }) => accent));
  return accents
    .filter(({ accent, subAccent }) => subAccent || !regionalParents.has(accent))
    .map(({ accent, subAccent }) => REGIONAL_ACCENT_NAMES[subAccent] || subAccent || accent);
}

function buildVoiceIdentity(values) {
  const gender = { Female: 'female', Male: 'male' }[values.gender] || 'natural';
  const age = values.age?.toLowerCase();
  const accentDirection = voiceAccentNames(values).map(name => `a natural ${name} accent`);
  const accentSentence = accentDirection.length === 1
    ? `Speak with ${accentDirection[0]}.`
    : accentDirection.length > 1
      ? `Blend ${joinNatural(accentDirection)}.`
      : '';
  return [`${age ? `A ${age}` : 'An adult'} ${gender} voice.`, accentSentence].filter(Boolean).join(' ');
}

export function buildVoiceDescription(values) {
  return [buildVoiceIdentity(values),
    buildToneDirection(values.toneWeights, values.tone),
    'Keep the delivery natural and conversational.'].filter(Boolean).join(' ');
}
// Keep the edited prose separate: selections never silently replace writing.
export function composeDescription(values, direction) {
  return [buildVoiceDescription(values), direction.trim()].filter(Boolean).join('\n\n');
}
