'use client';

import { useState } from 'react';
import type { Conversation, Turn } from '@/lib/knowledge';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';

export function LegacyTutorHistory({ course }: { course: string }) {
  const { t } = useLocale();
  const [thread, setThread] = useState('');
  const base = `/courses/${course}/tutor/conversations`;
  const history = useResource<Conversation[]>(base);
  const messages = useResource<Turn[]>(thread ? `${base}/${thread}/turns` : null);
  if (!history.data?.length) return null;
  return <details className="legacy-history">
    <summary>{t('Previous tutor conversations', '이전 튜터 대화')}</summary>
    <select className="field" aria-label={t('Previous conversation', '이전 대화')} value={thread} onChange={(event) => setThread(event.target.value)}>
      <option value="">{t('Choose a conversation', '대화 선택')}</option>
      {history.data.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
    </select>
    {messages.data?.map((turn) => <article key={turn.id}><h3>{turn.question}</h3><p>{turn.answer}</p></article>)}
  </details>;
}
