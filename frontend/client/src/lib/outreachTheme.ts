/** OUT-30 D4/B5: the login page's blue to indigo as the one accent; green, amber and red say what state things are in. */
export const BRAND = {
  gradient: 'linear-gradient(135deg, #1E40AF 0%, #4F46E5 100%)',
  blue: '#1E40AF',
  indigo: '#4F46E5',
  green: '#11734B',
  amber: '#B45309',
  red: '#B4232C',
  greenBg: 'rgba(17, 115, 75, 0.10)',
  amberBg: 'rgba(180, 83, 9, 0.10)',
  redBg: 'rgba(180, 35, 44, 0.10)',
};
export const CENTRED = { width: '100%', maxWidth: 1040, mx: 'auto', minWidth: 0, px: { xs: 0, sm: 1 } } as const;
export type Tone = 'good' | 'wait' | 'bad' | 'info';
export const toneColour = (t: Tone) => ({ good: BRAND.green, wait: BRAND.amber, bad: BRAND.red, info: BRAND.indigo }[t]);
export const toneBg = (t: Tone) => ({ good: BRAND.greenBg, wait: BRAND.amberBg, bad: BRAND.redBg, info: 'rgba(79, 70, 229, 0.08)' }[t]);
