'use client';

import { useState, type FormEvent } from 'react';
import { KeyRound, Sparkles } from 'lucide-react';
import { api, errorText, formatDate } from '@/lib/api';
import { type Connections, type Provider } from '@/lib/chat';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Dialog } from './dialog';
import { ErrorState } from './states';

export function AISettings() {
  const { t } = useLocale();
  const info = useResource<Connections>('/ai/connections');
  const [provider, setProvider] = useState<Provider>('openai');
  const [pro, setPro] = useState(false);
  const item = info.data?.catalog.find((entry) => entry.id === provider);
  const saved = info.data?.connections.find((entry) => entry.provider === provider);
  return <section className="settings-card ai-settings" aria-labelledby="ai-settings-title">
    <h2 id="ai-settings-title">{t('AI access', 'AI 이용 방식')}</h2>
    {info.error && <ErrorState message={info.error} onRetry={info.refresh} />}
    <div className="access-grid">
      <div className="access-option">
        <KeyRound size={20} aria-hidden />
        <h3>{t('Bring your own API key', '내 API 키 연결')}</h3>
        <p>{t('Connect your provider account. The provider bills you for usage. LockIn does not charge a subscription fee for this option.',
          '외부 AI 계정을 연결하세요. 사용 요금은 해당 AI 제공자가 직접 청구하며, LockIn 구독료는 없습니다.')}</p>
      </div>
      <div className="access-option">
        <Sparkles size={20} aria-hidden />
        <h3>LockIn Pro <span className="status-pill">{t('Coming soon', '출시 예정')}</span></h3>
        <p>{t('$9.99/month proposed. Managed AI access without a personal key.',
          '예정 요금 월 $9.99. 개인 API 키 없이 AI를 이용할 수 있는 방식입니다.')}</p>
        <Button variant="secondary" size="small" onClick={() => setPro(true)}>{t('About LockIn Pro', 'LockIn Pro 알아보기')}</Button>
      </div>
    </div>
    <div className="provider-tabs" role="group" aria-label={t('AI providers', 'AI 제공자')}>
      {info.data?.catalog.map((entry) => <Button key={entry.id} size="small" variant={entry.id === provider ? 'primary' : 'secondary'}
        aria-pressed={entry.id === provider} onClick={() => setProvider(entry.id)}>
        {entry.name}{info.data?.default_provider === entry.id && <span aria-label={t('Default', '기본')}> · {t('Default', '기본')}</span>}
      </Button>)}
    </div>
    {item && <ConnectionForm key={`${provider}-${saved?.validated_at ?? 'new'}`} provider={item} saved={saved}
      isDefault={info.data?.default_provider === provider} changed={info.refresh} />}
    {pro && <Dialog title="LockIn Pro" onClose={() => setPro(false)}>
      <p>{t('Billing is not available yet. LockIn Pro is planned at $9.99 per month and would include managed AI access.',
        '결제 서비스는 아직 제공되지 않습니다. LockIn Pro는 월 $9.99 요금으로 관리형 AI 이용을 제공할 예정입니다.')}</p>
      <div className="dialog-actions"><Button onClick={() => setPro(false)}>{t('Close', '닫기')}</Button></div>
    </Dialog>}
  </section>;
}

function ConnectionForm({ provider, saved, isDefault, changed }: {
  provider: Connections['catalog'][number]; saved?: Connections['connections'][number]; isDefault: boolean; changed: () => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [remove, setRemove] = useState(false);
  const path = `/ai/connections/${provider.id}`;

  async function act(run: () => Promise<void>) {
    setBusy(true); setNotice(''); setError('');
    try { await run(); } catch (cause) { setError(errorText(cause)); } finally { setBusy(false); }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const model = String(fields.get('model'));
    const key = String(fields.get('key')).trim();
    const validate = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'validate';
    void act(async () => {
      if (!key && !saved) { setError(t('Enter an API key.', 'API 키를 입력하세요.')); return; }
      if (validate && key) {
        await api(`${path}/validate`, { method: 'POST', body: { model, key } });
        setNotice(t('The provider accepted the key.', '제공자가 API 키를 확인했습니다.'));
      } else {
        await api(key ? path : `${path}/model`, { method: 'PUT', body: key ? { model, key } : { model } });
        form.reset();
        setNotice(t('Connection saved.', '연결을 저장했습니다.'));
        changed();
      }
    });
  }

  return <>
    {saved && <p className="connection-status">{saved.status === 'connected' ? t('Connected', '연결됨') : t('Key rejected', '키 거부됨')}
      {' · '}{saved.masked}{' · '}{t('Validated', '확인한 날짜')} {formatDate(saved.validated_at)}</p>}
    <form className="connection-form" onSubmit={submit} autoComplete="off">
      <label>{t('Model', '모델')}<select name="model" className="field" defaultValue={saved?.model}>
        {provider.models.map((model) => <option value={model.id} key={model.id}>{model.name}</option>)}
      </select></label>
      <label>{saved ? t('Replacement API key', '새 API 키') : t('API key', 'API 키')}
        <Input type="password" name="key" autoComplete="new-password" maxLength={1024} spellCheck={false}
          placeholder={saved ? saved.masked : undefined} /></label>
      <div className="connection-actions">
        <Button type="submit" disabled={busy}>{t('Validate and save', '확인 후 저장')}</Button>
        <Button type="submit" variant="secondary" value="validate" disabled={busy}>{t('Validate key', '키 확인')}</Button>
        {saved && !isDefault && <Button type="button" variant="secondary" disabled={busy} onClick={() => void act(async () => {
          await api('/ai/default', { method: 'PUT', body: { provider: provider.id } }); changed();
        })}>{t('Make default', '기본으로 설정')}</Button>}
        {saved && <Button type="button" variant="ghost" className="danger-text" disabled={busy}
          onClick={() => setRemove(true)}>{t('Remove key', '키 제거')}</Button>}
      </div>
    </form>
    {notice && <p role="status">{notice}</p>}
    {error && <ErrorState message={error} />}
    {remove && <Dialog title={t('Remove this API key?', '이 API 키를 제거할까요?')} onClose={() => setRemove(false)}>
      <p>{t('Existing conversations will remain available. Connect this provider again to send new messages with it.',
        '기존 대화는 계속 볼 수 있습니다. 이 제공자로 새 메시지를 보내려면 키를 다시 연결하세요.')}</p>
      <div className="dialog-actions"><Button variant="secondary" onClick={() => setRemove(false)}>{t('Cancel', '취소')}</Button>
        <Button variant="danger" disabled={busy} onClick={() => void act(async () => {
          await api(path, { method: 'DELETE' }); setRemove(false); changed();
        })}>{t('Remove key', '키 제거')}</Button></div>
    </Dialog>}
  </>;
}
