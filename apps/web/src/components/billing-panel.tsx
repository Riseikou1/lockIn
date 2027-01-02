'use client';

import { useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { Sparkles } from 'lucide-react';
import { api, errorText, formatDate } from '@/lib/api';
import { useResource } from '@/lib/use-resource';
import { useLocale } from '@/lib/locale';
import { Button } from './ui/button';
import { ErrorState } from './states';

type Subscription = {
  configured: boolean; environment: 'test_mode' | 'live_mode'; active: boolean; status: string;
  paid_until: string | null; cancel_at_period_end: boolean; can_manage: boolean;
  model: string; daily_request_limit: number; daily_output_token_limit: number; requests_today: number;
  access_mode: 'pro' | 'byok'; price: { amount: number; currency: string; name: string } | null;
};

function priceText(price: Subscription['price']) {
  if (!price) return '';
  const formatter = new Intl.NumberFormat(undefined, { style: 'currency', currency: price.currency });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return formatter.format(price.amount / 10 ** digits);
}

export function BillingPanel({ changed }: { changed: () => void }) {
  const { t } = useLocale();
  const status = useResource<Subscription>('/billing/status');
  const returnKind = useSearchParams().get('billing');
  const returned = returnKind === 'return';
  const managedReturn = returnKind === 'managed';
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const subscription = status.data;
  const refresh = status.refresh;
  useEffect(() => {
    if (returned && subscription?.active) changed();
  }, [returned, subscription?.active, changed]);
  useEffect(() => {
    if ((!returned && !managedReturn) || !subscription?.can_manage && !subscription?.configured
      || returned && subscription?.active) return;
    let count = 0;
    const timer = window.setInterval(() => {
      if (++count > 20) window.clearInterval(timer);
      else { refresh(); changed(); }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [returned, managedReturn, subscription?.configured, subscription?.active, subscription?.can_manage, refresh, changed]);

  async function open(path: 'checkout' | 'portal') {
    setPending(true); setError('');
    try {
      const result = await api<{ url: string }>(`/billing/${path}`, { method: 'POST' });
      window.location.assign(result.url);
    } catch (cause) { setError(errorText(cause)); setPending(false); }
  }

  async function access(mode: 'pro' | 'byok') {
    setPending(true); setError('');
    try {
      await api('/billing/access', { method: 'PUT', body: { access_mode: mode } });
      refresh(); changed();
    } catch (cause) { setError(errorText(cause)); }
    finally { setPending(false); }
  }

  return <div className="access-option subscription-access">
    <Sparkles size={20} aria-hidden />
    <h3>LockIn Pro {subscription?.active && <span className="status-pill">{t('Active', '이용 중')}</span>}</h3>
    <p>{subscription?.price
      ? t(`${priceText(subscription.price)} / month`, `${priceText(subscription.price)} / 월`)
      : t('Monthly subscription · price confirmed at checkout', '월 구독 · 결제 시 가격 확인')}</p>
    <p>{t('Use the included AI without entering your own API key.', '개인 API 키 없이 포함된 AI를 이용하세요.')}</p>
    <p className="knowledge-muted">{t('The final price, taxes, and renewal terms are shown at checkout.', '최종 가격, 세금 및 갱신 조건은 결제 시 표시됩니다.')}</p>
    {subscription && <p className="knowledge-muted">{t(
      `Up to ${subscription.daily_request_limit} AI requests and ${subscription.daily_output_token_limit.toLocaleString()} output tokens per day. Model: ${subscription.model}.`,
      `하루 최대 ${subscription.daily_request_limit}회 AI 요청, 출력 토큰 ${subscription.daily_output_token_limit.toLocaleString()}개. 모델: ${subscription.model}.`)}</p>}
    {subscription?.environment === 'test_mode' && subscription.configured && <p className="status-pill">{t('Test checkout', '테스트 결제')}</p>}
    {subscription?.active && <>
      <p>{t(`${subscription.requests_today} requests used today`, `오늘 ${subscription.requests_today}회 사용`)}</p>
      {subscription.paid_until && <p>{subscription.cancel_at_period_end
        ? t(`Access ends ${formatDate(subscription.paid_until)}. Renewal is cancelled.`, `${formatDate(subscription.paid_until)}까지 이용 가능합니다. 다음 갱신은 취소되었습니다.`)
        : t(`Current paid period ends ${formatDate(subscription.paid_until)}.`, `현재 결제 기간은 ${formatDate(subscription.paid_until)}까지입니다.`)}</p>}
      <div className="connection-actions">
        <Button size="small" variant={subscription.access_mode === 'pro' ? 'primary' : 'secondary'} disabled={pending}
          onClick={() => void access('pro')}>{t('Use included AI', '포함된 AI 사용')}</Button>
        <Button size="small" variant={subscription.access_mode === 'byok' ? 'primary' : 'secondary'} disabled={pending}
          onClick={() => void access('byok')}>{t('Use my own API key', '내 API 키 사용')}</Button>
      </div>
    </>}
    {returned && !subscription?.active && <p role="status">{t('Waiting for payment confirmation…', '결제 확인을 기다리는 중…')}</p>}
    {!subscription?.active && !['active', 'pending', 'on_hold', 'past_due', 'paused'].includes(subscription?.status ?? '') && <Button size="small" disabled={pending || status.loading || !subscription?.configured}
      onClick={() => void open('checkout')}>{t('Subscribe monthly', '월 구독 시작')}</Button>}
    {subscription?.can_manage && <Button variant="secondary" size="small" disabled={pending}
      onClick={() => void open('portal')}>{t('Manage subscription', '구독 관리')}</Button>}
    {subscription?.can_manage && !subscription.active && <Button variant="ghost" size="small" disabled={pending}
      onClick={() => void access('byok')}>{t('Use my own API key', '내 API 키 사용')}</Button>}
    {subscription && !subscription.configured && <p>{subscription.active
      ? t('Included AI is temporarily unavailable. You can still manage your subscription.', '포함된 AI를 일시적으로 사용할 수 없습니다. 구독 관리는 계속 이용할 수 있습니다.')
      : t('Subscription checkout is not available yet.', '구독 결제는 아직 이용할 수 없습니다.')}</p>}
    {(returned || managedReturn || status.error) && <Button variant="ghost" size="small" disabled={pending}
      onClick={() => { refresh(); changed(); }}>{t('Refresh subscription', '구독 새로고침')}</Button>}
    {(error || status.error) && <ErrorState message={error || status.error!} />}
  </div>;
}
