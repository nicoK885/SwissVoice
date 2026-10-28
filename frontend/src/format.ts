import type { ObservedStyle, OutputStyle } from './api';

export function formatClock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}

export function formatSeconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '–';
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–';
  return `${(value * 100).toFixed(1)} %`;
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export const STYLE_LABELS: Record<OutputStyle, string> = {
  standard_german: 'Standard German',
  swiss_german: 'Swiss German (dialect)',
};

export const OBSERVED_LABELS: Record<ObservedStyle, string> = {
  unknown: 'Not checked',
  standard_german: 'Standard German',
  swiss_german: 'Swiss German (dialect)',
  mixed: 'Mixed',
};
