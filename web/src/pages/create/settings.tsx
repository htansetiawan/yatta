// The sections of Create's settings column: engine, face, speech model,
// voice and background.
import type {MouseEvent} from 'react';
import {useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import type {
  Avatar,
  Background,
  EngineInfo,
  Quick,
  Voice,
  VoiceCatalogue,
} from '../../api/client';
import {api, call, uploadFile} from '../../api/client';
import type {Choice} from '../../components/choices';
import {ChoiceList} from '../../components/choices';
import {chipColor, icons, SectionLabel, useToast} from '../../components/ui';
import type {Bg, Draft, Provider} from './draft';
import {canRender} from './draft';

const PROVIDER_LABEL: Record<Provider, string> = {
  clone: 'My voices',
  kokoro: 'Kokoro',
  elevenlabs: 'ElevenLabs',
  mms: 'MMS',
};
const PROVIDERS: Provider[] = ['clone', 'kokoro', 'elevenlabs', 'mms'];
const COLORS = ['#ffffff', '#f1ede6', '#dfe4ea', '#e8e0d2', '#1c1c1c'];

/** Why `engine` cannot render a face. */
function misfitNote(engine?: EngineInfo): string {
  return engine?.needs === 'trained'
    ? 'Needs a trained avatar'
    : `Not available with ${engine?.model ?? 'this engine'}`;
}

export function EngineSection({
  engines,
  selected,
  onSelect,
}: {
  engines: EngineInfo[];
  selected?: string;
  onSelect: (id: string) => void;
}) {
  const choices: Choice[] = engines.map(e => ({
    id: e.id,
    search: `${e.model} ${e.name} ${e.summary}`,
    title: (
      <>
        {e.model}
        {e.badge && (
          <span
            className={`badge ${e.badge === 'Recommended' ? 'shu' : 'ink'}`}
          >
            {e.badge}
          </span>
        )}
      </>
    ),
    sub: `${e.name} · ${e.summary}`,
    detail: e.speed,
  }));
  return (
    <section>
      <SectionLabel label="Engine" kanji="方式" />
      <ChoiceList
        choices={choices}
        selected={selected}
        onSelect={onSelect}
        noun="models"
      />
    </section>
  );
}

export function FaceSection({
  avatars,
  engine,
  selected,
  preparing,
  onSelect,
}: {
  avatars: Avatar[];
  engine?: EngineInfo;
  selected?: Avatar;
  preparing: Quick[];
  onSelect: (id: string) => void;
}) {
  const fits = (a: Avatar) => canRender(a, engine);
  const misfit = misfitNote(engine);
  const ordered = [...avatars.filter(fits), ...avatars.filter(a => !fits(a))];
  const choices: Choice[] = ordered.map(a => ({
    id: a.id,
    search: `${a.name} ${a.edition ?? ''} ${a.summary ?? ''} ${a.source}`,
    lead: (
      <img
        className="thumb"
        alt=""
        src={a.variants.find(v => v.poster_url)?.poster_url ?? ''}
      />
    ),
    title: (
      <>
        {a.name}
        {a.edition ? ` ${a.edition}` : ''}
        {a.source !== 'experiment' && <span className="badge">{a.source}</span>}
      </>
    ),
    sub: a.summary,
    note: fits(a) ? undefined : misfit,
  }));
  return (
    <section>
      <SectionLabel label="Face" kanji="顔">
        <Link className="faint small" to="/avatars">
          Gallery
        </Link>
      </SectionLabel>
      <ChoiceList
        choices={choices}
        selected={selected?.id}
        onSelect={onSelect}
        noun="faces"
      />
      {preparing.map(q => (
        <div key={q.id} className="notice mt-8">
          <b>{q.name}</b> is still preparing: {q.detail || 'starting'}. It
          appears here when ready.
        </div>
      ))}
      {selected && !fits(selected) && (
        <div className="notice warn mt-8">
          {selected.name} can't be rendered with {engine?.model} (
          {misfit.toLowerCase()}). Pick another face or engine.
        </div>
      )}
    </section>
  );
}

export function SpeechSection({
  avatar,
  selected,
  onSelect,
}: {
  avatar: Avatar;
  selected?: string;
  onSelect: (feature: string) => void;
}) {
  const choices: Choice[] = avatar.variants.map(v => ({
    id: v.feature,
    search: `${v.label} ${v.note}`,
    title: (
      <>
        {v.label}
        {v.feature === avatar.default_feature && (
          <span className="badge ink">Best</span>
        )}
      </>
    ),
    sub: v.note,
    trailing: (
      <span className="small muted mono">
        {(v.metrics as {lse_d?: number}).lse_d?.toFixed(2) ?? ''}
      </span>
    ),
  }));
  return (
    <section>
      <SectionLabel label="Speech model" kanji="音声">
        <span className="faint small">lip-sync error ↓</span>
      </SectionLabel>
      <ChoiceList
        choices={choices}
        selected={selected}
        onSelect={onSelect}
        noun="speech models"
      />
    </section>
  );
}

function isReady(voice: Voice): boolean {
  return !voice.state || voice.state === 'ready';
}

export function VoiceSection({
  draft,
  voices,
  elevenlabsMissing,
  onChange,
  onClone,
}: {
  draft: Draft;
  voices: VoiceCatalogue | null;
  elevenlabsMissing: boolean;
  onChange: (patch: Partial<Draft>) => void;
  onClone: () => void;
}) {
  if (draft.mode !== 'text') {
    return (
      <section>
        <SectionLabel label="Voice" kanji="声" />
        <div className="notice">
          Your uploaded or recorded audio is the voice.
        </div>
      </section>
    );
  }
  const pickProvider = (provider: Provider) => {
    const ready = (voices?.[provider] ?? []).filter(isReady);
    onChange({provider, voice: ready[0]?.id ?? ''});
  };
  // A source with no voices (ElevenLabs without a key, or one the server
  // doesn't offer this user) gets no tab. Cloning is always offered.
  const offered = PROVIDERS.filter(
    p =>
      p === 'clone' || p === draft.provider || (voices?.[p]?.length ?? 0) > 0,
  );
  const choices: Choice[] = (voices?.[draft.provider] ?? []).map(v => ({
    id: v.id,
    disabled: !isReady(v),
    search: `${v.name} ${v.gender ?? ''} ${v.accent ?? ''} ${v.style ?? ''}`,
    lead: (
      <span className="chip" style={{background: chipColor(v.id)}}>
        {v.name[0]}
      </span>
    ),
    title: (
      <>
        {v.name}
        {v.state === 'preparing' && (
          <span className="badge warn">Preparing</span>
        )}
        {v.state === 'failed' && <span className="badge shu">Failed</span>}
      </>
    ),
    sub:
      v.state === 'failed'
        ? v.detail
        : [v.gender, v.accent, v.style].filter(Boolean).join(' · '),
    trailing: isReady(v) ? (
      <SampleButton
        provider={draft.provider}
        voiceId={v.id}
        sampleUrl={v.sample_url}
      />
    ) : undefined,
  }));
  return (
    <section>
      <SectionLabel label="Voice" kanji="声" />
      <div className="seg">
        {offered.map(p => (
          <button
            key={p}
            className={draft.provider === p ? 'active' : ''}
            onClick={() => pickProvider(p)}
          >
            {PROVIDER_LABEL[p]}
          </button>
        ))}
      </div>
      {draft.provider === 'clone' && (
        <button
          className="btn sm"
          style={{width: '100%', marginBottom: 8}}
          onClick={onClone}
        >
          ＋ Clone a voice
        </button>
      )}
      {draft.provider === 'elevenlabs' && elevenlabsMissing && (
        <div className="notice warn">No ElevenLabs key on the server.</div>
      )}
      {draft.provider === 'elevenlabs' && (
        <div className="notice">
          ElevenLabs uses paid credits. Kokoro is free and runs on this machine.
        </div>
      )}
      <ChoiceList
        choices={choices}
        selected={draft.voice}
        onSelect={id => onChange({voice: id})}
        noun="voices"
        empty={
          <p className="small muted">
            {draft.provider === 'clone'
              ? 'No cloned voices yet.'
              : 'No voices available.'}
          </p>
        }
      />
    </section>
  );
}

function SampleButton({
  provider,
  voiceId,
  sampleUrl,
}: {
  provider: Provider;
  voiceId: string;
  sampleUrl?: string | null;
}) {
  const toast = useToast();
  const [state, setState] = useState<'idle' | 'loading' | 'playing'>('idle');
  const audio = useRef<HTMLAudioElement | null>(null);
  const click = async (e: MouseEvent) => {
    // The button sits inside a selectable row; playing a sample must not
    // select the voice.
    e.stopPropagation();
    if (state === 'playing') {
      audio.current?.pause();
      setState('idle');
      return;
    }
    setState('loading');
    try {
      // A cloned voice plays its own sample; a stock voice without one is
      // synthesised on request.
      const url =
        sampleUrl ??
        (provider !== 'clone'
          ? (
              await call(
                api.POST('/api/v1/voices/sample', {
                  body: {provider, id: voiceId},
                }),
              )
            ).url
          : null);
      if (!url) throw new Error('no sample yet');
      audio.current = new Audio(url);
      audio.current.onended = () => setState('idle');
      await audio.current.play();
      setState('playing');
    } catch (err) {
      setState('idle');
      toast((err as Error).message, true);
    }
  };
  let content = icons.play;
  if (state === 'loading') {
    content = <span className="spinner" style={{width: 12, height: 12}} />;
  } else if (state === 'playing') {
    content = icons.pause;
  }
  return (
    <button className="icon-btn" onClick={click} aria-label="Play sample">
      {content}
    </button>
  );
}

export function BackgroundSection({
  engine,
  background,
  backgrounds,
  onChange,
  onBackgroundsChange,
}: {
  engine?: EngineInfo;
  background: Bg;
  backgrounds: Background[];
  onChange: (background: Bg) => void;
  onBackgroundsChange: (backgrounds: Background[]) => void;
}) {
  const toast = useToast();
  const addImage = async (file?: File) => {
    if (!file) return;
    try {
      const rec = await uploadFile(file, 'background');
      onBackgroundsChange(await call(api.GET('/api/v1/backgrounds')));
      onChange({type: 'image', upload: rec.id});
    } catch (err) {
      toast((err as Error).message, true);
    }
  };
  const swatch = (selected: boolean) => `swatch${selected ? ' selected' : ''}`;
  if (!engine?.backgrounds) {
    return (
      <section>
        <SectionLabel label="Background" kanji="背景" />
        <div className="notice">
          {engine?.background_note || 'Keeps the room from the recording.'}
        </div>
      </section>
    );
  }
  return (
    <section>
      <SectionLabel label="Background" kanji="背景" />
      <div className="swatches">
        <button
          className={`${swatch(background.type === 'original')} original`}
          title="Original backdrop"
          onClick={() => onChange({type: 'original'})}
        />
        {COLORS.map(hex => (
          <button
            key={hex}
            className={swatch(
              background.type === 'color' && background.value === hex,
            )}
            style={{background: hex}}
            title={hex}
            onClick={() => onChange({type: 'color', value: hex})}
          />
        ))}
        {backgrounds.map(b => (
          <button
            key={b.id}
            className={swatch(
              background.type === 'image' && background.upload === b.id,
            )}
            style={{backgroundImage: `url('${b.url}')`}}
            title={b.name}
            onClick={() => onChange({type: 'image', upload: b.id})}
          />
        ))}
        <label className="swatch add" title="Upload a background image">
          +
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={e => addImage(e.target.files?.[0])}
          />
        </label>
      </div>
      <p className="small faint mt-8">
        Light backgrounds look cleanest; dark ones show a faint halo at the
        hair.
      </p>
    </section>
  );
}
