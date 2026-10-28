import type { OutputStyle, Provider } from '../api';
import { STYLE_LABELS } from '../format';

export type Mode = 'single' | 'compare';

interface Props {
  providers: Provider[];
  mode: Mode;
  onModeChange: (mode: Mode) => void;
  providerA: string;
  providerB: string;
  onProviderA: (id: string) => void;
  onProviderB: (id: string) => void;
  outputStyle: OutputStyle;
  onOutputStyle: (style: OutputStyle) => void;
  contextHint: string;
  onContextHint: (hint: string) => void;
  disabled: boolean;
}

function optionLabel(provider: Provider): string {
  const tag = provider.kind === 'fixture' ? 'TEST · ' : provider.kind === 'cloud' ? 'Cloud · ' : 'Local · ';
  return `${tag}${provider.label}${provider.available ? '' : ' (unavailable)'}`;
}

function ProviderSelect({
  id,
  label,
  value,
  providers,
  exclude,
  onChange,
  disabled,
}: {
  id: string;
  label: string;
  value: string;
  providers: Provider[];
  exclude?: string;
  onChange: (id: string) => void;
  disabled: boolean;
}) {
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
        <option value="" disabled>
          Select a provider
        </option>
        {providers.map((p) => (
          <option key={p.id} value={p.id} disabled={!p.available || p.id === exclude}>
            {optionLabel(p)}
          </option>
        ))}
      </select>
    </div>
  );
}

export function ProviderControls(props: Props) {
  const { providers, mode, disabled } = props;
  const unavailable = providers.filter((p) => !p.available);
  const selected = providers.filter(
    (p) => p.id === props.providerA || (mode === 'compare' && p.id === props.providerB),
  );
  const hintSupported = selected.some((p) => p.supports_context_hint);

  return (
    <section className="controls" aria-label="Transcription settings">
      <div className="segmented" role="radiogroup" aria-label="Mode">
        {(['single', 'compare'] as const).map((m) => (
          <button
            key={m}
            type="button"
            role="radio"
            aria-checked={mode === m}
            className={`segmented__item${mode === m ? ' is-active' : ''}`}
            onClick={() => props.onModeChange(m)}
            disabled={disabled}
          >
            {m === 'single' ? 'Transcribe' : 'Compare'}
          </button>
        ))}
      </div>

      <div className={`controls__grid${mode === 'compare' ? ' controls__grid--two' : ''}`}>
        <ProviderSelect
          id="provider-a"
          label={mode === 'compare' ? 'Provider A' : 'Provider'}
          value={props.providerA}
          providers={providers}
          exclude={mode === 'compare' ? props.providerB : undefined}
          onChange={props.onProviderA}
          disabled={disabled}
        />
        {mode === 'compare' && (
          <ProviderSelect
            id="provider-b"
            label="Provider B"
            value={props.providerB}
            providers={providers}
            exclude={props.providerA}
            onChange={props.onProviderB}
            disabled={disabled}
          />
        )}
      </div>

      <fieldset className="field">
        <legend className="field__label">Requested output</legend>
        <div className="segmented segmented--small" role="radiogroup" aria-label="Requested output">
          {(Object.keys(STYLE_LABELS) as OutputStyle[]).map((style) => (
            <button
              key={style}
              type="button"
              role="radio"
              aria-checked={props.outputStyle === style}
              className={`segmented__item${props.outputStyle === style ? ' is-active' : ''}`}
              onClick={() => props.onOutputStyle(style)}
              disabled={disabled}
            >
              {STYLE_LABELS[style]}
            </button>
          ))}
        </div>
        <p className="field__help muted">
          A preference sent to the provider. Providers may not follow it; label the actual output
          after transcription.
        </p>
      </fieldset>

      <details className="advanced">
        <summary>Context hint (names, technical terms)</summary>
        <div className="field">
          <label className="sr-only" htmlFor="context-hint">
            Context hint
          </label>
          <input
            id="context-hint"
            type="text"
            maxLength={500}
            placeholder="e.g. SBB, Zürich HB, Frau Gerber"
            value={props.contextHint}
            onChange={(e) => props.onContextHint(e.target.value)}
            disabled={disabled}
          />
        </div>
        <p className="field__help muted">
          {hintSupported
            ? 'Sent to the provider as a prompt to improve spelling of names and terms.'
            : 'The selected provider ignores context hints.'}
        </p>
      </details>

      {unavailable.length > 0 && (
        <details className="provider-status">
          <summary>
            {unavailable.length} provider{unavailable.length > 1 ? 's' : ''} unavailable
          </summary>
          <ul>
            {unavailable.map((p) => (
              <li key={p.id}>
                <strong>{p.label}:</strong> {p.unavailable_detail ?? p.unavailable_reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
