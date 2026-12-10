import {useState} from 'react';
import type {Render, RenderCreate} from '../api/client';
import {api, call} from '../api/client';
import {PublishModal} from '../components/renders';
import {PageHead, useToast} from '../components/ui';
import {useSession} from '../session';
import {Composer} from './create/composer';
import {useCatalogue, useRenders} from './create/data';
import type {AudioUpload} from './create/draft';
import {canRender, useDraft} from './create/draft';
import {FocusedRender, RecentRenders} from './create/recent';
import {
  BackgroundSection,
  EngineSection,
  FaceSection,
  SpeechSection,
  VoiceSection,
} from './create/settings';
import {CloneDialog} from './Voices';

const DEFAULT_MAX_SCRIPT_CHARS = 5000;

export function Create() {
  const toast = useToast();
  const session = useSession();
  const [draft, update] = useDraft();
  const {
    avatars,
    engines,
    voices,
    refreshVoices,
    backgrounds,
    setBackgrounds,
    status,
    preparing,
  } = useCatalogue();
  const {renders, refresh: refreshRenders} = useRenders();
  const [focus, setFocus] = useState<string | null>(null);
  const [upload, setUpload] = useState<AudioUpload | null>(null);
  const [sharing, setSharing] = useState<Render | null>(null);
  const [cloning, setCloning] = useState(false);
  const [busy, setBusy] = useState(false);

  const installed = engines.filter(e => e.available);
  const engine = installed.find(e => e.id === draft.engine) ?? installed[0];
  // The chosen face stays chosen; if the engine cannot render it, the picker
  // says so instead of switching faces.
  const avatar =
    avatars.find(a => a.id === draft.avatar) ??
    avatars.find(a => canRender(a, engine));
  const feature =
    avatar?.variants.find(v => v.feature === draft.feature)?.feature ??
    avatar?.default_feature;
  const focused =
    renders.find(j => j.id === focus) ?? renders.find(j => j.state === 'done');
  const maxChars = session.max_script_chars ?? DEFAULT_MAX_SCRIPT_CHARS;

  const generate = async () => {
    if (!avatar || !engine) return;
    if (!canRender(avatar, engine)) {
      toast(
        `${avatar.name} can't be rendered with ${engine.model}: pick another face or engine`,
        true,
      );
      return;
    }
    let speech: Pick<RenderCreate, 'text' | 'voice' | 'audio_upload' | 'title'>;
    if (draft.mode === 'text') {
      const text = draft.text.trim();
      if (!text) {
        toast('Write something for the avatar to say', true);
        return;
      }
      if (!draft.voice) {
        toast('Pick a voice first', true);
        return;
      }
      speech = {text, voice: {provider: draft.provider, id: draft.voice}};
    } else {
      if (!upload) {
        toast('Upload or record audio first', true);
        return;
      }
      speech = {
        text: '',
        voice: {provider: 'upload'},
        audio_upload: upload.id,
        title: draft.mode === 'record' ? 'Recorded voice' : upload.name,
      };
    }
    const body: RenderCreate = {
      avatar: avatar.id,
      feature: engine.speech_models
        ? (feature ?? avatar.default_feature)
        : null,
      engine: engine.id,
      background: draft.background,
      ...speech,
    };
    setBusy(true);
    try {
      const job = await call(api.POST('/api/v1/renders', {body}));
      setFocus(job.id);
      toast('Queued — rendering starts in a moment');
      refreshRenders();
    } catch (e) {
      toast((e as Error).message, true);
    }
    setBusy(false);
  };

  // Picking a face the engine cannot render switches to an engine that can.
  const pickFace = (id: string) => {
    const picked = avatars.find(a => a.id === id);
    if (!picked) return;
    const choice = {avatar: picked.id, feature: picked.default_feature};
    if (canRender(picked, engine)) {
      update(choice);
      return;
    }
    const next = installed.find(e => picked.engines.includes(e.id));
    update(next ? {...choice, engine: next.id} : choice);
    if (next) {
      toast(
        `Switched to ${next.model}: ${engine?.model} can't render ${picked.name}`,
      );
    }
  };

  const retryRender = async (job: Render) => {
    try {
      await call(
        api.POST('/api/v1/renders/{job_id}/retry', {
          params: {path: {job_id: job.id}},
        }),
      );
      setFocus(job.id);
      refreshRenders();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  const removeRender = async (job: Render) => {
    try {
      await call(
        api.DELETE('/api/v1/renders/{job_id}', {
          params: {path: {job_id: job.id}},
        }),
      );
      refreshRenders();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };

  return (
    <>
      <PageHead
        kanji="作る"
        title="Create"
        lead="Write a script, pick a voice and a face, and Yatta renders the video."
      />
      <div className="create">
        <div>
          <Composer
            mode={draft.mode}
            text={draft.text}
            maxChars={maxChars}
            upload={upload}
            busy={busy}
            onModeChange={mode => update({mode})}
            onTextChange={text => update({text})}
            onUploadChange={setUpload}
            onGenerate={generate}
          />
          {focused?.state === 'done' && (
            <FocusedRender job={focused} onShare={() => setSharing(focused)} />
          )}
          <RecentRenders
            renders={renders}
            onPlay={job => setFocus(job.id)}
            onRetry={retryRender}
            onDelete={removeRender}
          />
        </div>

        <aside className="settings">
          <EngineSection
            engines={installed}
            selected={engine?.id}
            onSelect={id => update({engine: id})}
          />
          <FaceSection
            avatars={avatars}
            engine={engine}
            selected={avatar}
            preparing={preparing}
            onSelect={pickFace}
          />
          {avatar && engine?.speech_models && avatar.variants.length > 1 && (
            <SpeechSection
              avatar={avatar}
              selected={feature}
              onSelect={id => update({feature: id})}
            />
          )}
          <VoiceSection
            draft={draft}
            voices={voices}
            elevenlabsMissing={!!status && !status.elevenlabs}
            onChange={update}
            onClone={() => setCloning(true)}
          />
          <BackgroundSection
            engine={engine}
            background={draft.background}
            backgrounds={backgrounds}
            onChange={background => update({background})}
            onBackgroundsChange={setBackgrounds}
          />
        </aside>
      </div>
      {sharing && (
        <PublishModal
          job={sharing}
          onClose={() => {
            setSharing(null);
            refreshRenders();
          }}
        />
      )}
      {cloning && (
        <CloneDialog
          onClose={id => {
            setCloning(false);
            refreshVoices();
            if (id) update({provider: 'clone', voice: id});
          }}
        />
      )}
    </>
  );
}
