import { useState } from 'react';
import { Check, Loader2 } from 'lucide-react';
import toast from 'react-hot-toast';
import { subscriptionApi } from '../../services/subscriptionApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import { confirmDialog } from '../ui/CustomAlert';
import {
  formatSubscriptionAmount,
  formatSubscriptionDate,
} from '../../utils/subscriptionFormat';

export default function MySubscriptionCard({ subscription }) {
  const { setCurrentSubscription, upsertHistoryItem } = useSubscriptionStore();
  const [updatingAutoRenew, setUpdatingAutoRenew] = useState(false);

  if (!subscription) return null;

  const isAutoRenewOn = Boolean(
    subscription.auto_renew && !subscription.cancel_at_period_end
  );
  const canResumeAutoRenew = Boolean(
    subscription.stripe_subscription_id || subscription.cancel_at_period_end
  );
  const isSwitchInteractive = isAutoRenewOn || canResumeAutoRenew;
  const expiryFormatted = formatSubscriptionDate(subscription.expires_at);
  const billingLabel =
    subscription.billing_cycle === 'YEARLY' ? 'Yearly billing' : 'Monthly billing';

  const handleTurnOffAutoRenew = async () => {
    const confirmed = await confirmDialog({
      title: 'Turn off auto-renewal?',
      message: `Your ${subscription.plan?.name} benefits will continue until ${expiryFormatted}. No further automatic payments will be charged.`,
      confirmText: 'Turn off auto-renewal',
      variant: 'warning',
    });
    if (!confirmed) return;

    setUpdatingAutoRenew(true);
    try {
      const res = await subscriptionApi.cancelAutoRenew(subscription.id);
      if (res.success && res.data) {
        setCurrentSubscription(res.data);
        upsertHistoryItem(res.data);
        toast.success('Your subscription will not renew.');
      } else {
        toast.error(res.message || 'Could not turn off auto-renewal.');
      }
    } catch (err) {
      toast.error(
        err.response?.data?.errors?.detail ||
          err.response?.data?.message ||
          'Failed to turn off auto-renewal.'
      );
    } finally {
      setUpdatingAutoRenew(false);
    }
  };

  const handleTurnOnAutoRenew = async () => {
    setUpdatingAutoRenew(true);
    try {
      const res = await subscriptionApi.resumeAutoRenew(subscription.id);
      if (res.success && res.data) {
        setCurrentSubscription(res.data);
        upsertHistoryItem(res.data);
        toast.success('Auto-renewal turned on.');
      } else {
        toast.error(res.message || 'Could not turn on auto-renewal.');
      }
    } catch (err) {
      toast.error(
        err.response?.data?.errors?.detail ||
          err.response?.data?.message ||
          'Failed to turn on auto-renewal.'
      );
    } finally {
      setUpdatingAutoRenew(false);
    }
  };

  const handleToggleSwitch = () => {
    if (updatingAutoRenew || !isSwitchInteractive) return;
    if (isAutoRenewOn) {
      handleTurnOffAutoRenew();
    } else {
      handleTurnOnAutoRenew();
    }
  };

  return (
    <div className="bg-surface border border-border/25 rounded-2xl p-6 sm:p-7 space-y-6 shadow-lg">
      {/* Header row: My Subscription + Status badge */}
      <div>
        <div className="flex items-center justify-between gap-3">
          <span className="text-sm font-medium text-gray-300">My Subscription</span>
          <span
            className={`px-3 py-0.5 rounded-full text-xs font-semibold border ${
              isAutoRenewOn
                ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
                : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
            }`}
          >
            {isAutoRenewOn ? 'Active' : 'Active until expiry'}
          </span>
        </div>

        <h2 className="text-3xl font-extrabold tracking-tight text-white mt-2">
          {subscription.plan?.name}
        </h2>
        <p className="text-sm text-muted mt-1">{billingLabel}</p>
      </div>

      {/* Key-value details */}
      <div className="border-t border-border/20 pt-5 space-y-3.5 text-sm">
        <div className="flex items-center justify-between gap-4">
          <span className="text-muted">Amount paid</span>
          <span className="font-semibold text-gray-100">
            {formatSubscriptionAmount(subscription.amount_paid, subscription.currency)}
          </span>
        </div>

        {isAutoRenewOn ? (
          <div className="flex items-center justify-between gap-4">
            <span className="text-muted">Next renewal</span>
            <span className="font-semibold text-gray-100">{expiryFormatted}</span>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-4">
              <span className="text-muted">Access remains available until</span>
              <span className="font-semibold text-gray-100">{expiryFormatted}</span>
            </div>
            <div className="flex items-center justify-between gap-4">
              <span className="text-muted">Next payment</span>
              <span className="font-semibold text-amber-300">No next payment</span>
            </div>
          </>
        )}

        <div className="flex items-center justify-between gap-4">
          <span className="text-muted">Auto-renewal</span>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              role="switch"
              aria-checked={isAutoRenewOn}
              aria-label={isAutoRenewOn ? 'Turn off auto-renewal' : 'Turn on auto-renewal'}
              onClick={handleToggleSwitch}
              disabled={updatingAutoRenew || !isSwitchInteractive}
              className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors ${
                isAutoRenewOn
                  ? 'bg-emerald-500 border-emerald-400'
                  : 'bg-zinc-700 border-zinc-600'
              } ${
                updatingAutoRenew || !isSwitchInteractive
                  ? 'opacity-50 cursor-not-allowed'
                  : 'cursor-pointer hover:brightness-110'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
                  isAutoRenewOn ? 'translate-x-6' : 'translate-x-1'
                }`}
              />
            </button>
            <span
              className={`text-xs font-semibold ${
                isAutoRenewOn ? 'text-emerald-400' : 'text-gray-300'
              }`}
            >
              {isAutoRenewOn ? 'ON' : 'OFF'}
            </span>
          </div>
        </div>
      </div>

      {/* Included features */}
      {subscription.plan?.features?.length > 0 && (
        <div className="border-t border-border/20 pt-4">
          <p className="text-xs text-muted uppercase tracking-wider mb-2.5">Included Benefits</p>
          <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-gray-300">
            {subscription.plan.features.map((feat, idx) => (
              <li key={idx} className="flex items-center gap-1.5">
                <Check className="w-3.5 h-3.5 text-primary shrink-0" />
                <span>{feat}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Manage subscription box */}
      <div className="rounded-xl border border-border/25 bg-black/20 p-5 space-y-4">
        {isAutoRenewOn ? (
          <>
            <div className="space-y-1">
              <h3 className="text-sm font-semibold text-gray-100">Manage subscription</h3>
              <p className="text-xs text-muted leading-relaxed">
                You can turn off automatic renewal at any time. Your benefits will continue until the current billing period ends.
              </p>
            </div>
            <button
              type="button"
              onClick={handleTurnOffAutoRenew}
              disabled={updatingAutoRenew}
              className="w-full py-2.5 px-4 rounded-xl border border-red-400/50 text-red-400 hover:bg-red-500/10 font-semibold text-sm transition-colors flex items-center justify-center gap-2 disabled:opacity-60"
            >
              {updatingAutoRenew && <Loader2 className="w-4 h-4 animate-spin" />}
              Turn off auto-renewal
            </button>
          </>
        ) : (
          <>
            <div className="space-y-1.5">
              <h3 className="text-sm font-semibold text-amber-300">
                Your subscription will not renew.
              </h3>
              <p className="text-xs text-muted leading-relaxed">
                {canResumeAutoRenew
                  ? `Status: Active until expiry — access remains available until ${expiryFormatted}, with no next payment.`
                  : `Status: Active until expiry — access remains available until ${expiryFormatted}. This subscription was created before recurring billing; subscribe to a plan below to enable Stripe auto-renewal.`}
              </p>
            </div>
            {canResumeAutoRenew && (
              <button
                type="button"
                onClick={handleTurnOnAutoRenew}
                disabled={updatingAutoRenew}
                className="w-full py-2.5 px-4 rounded-xl border border-emerald-500/50 text-emerald-400 hover:bg-emerald-500/10 font-semibold text-sm transition-colors flex items-center justify-center gap-2 disabled:opacity-60"
              >
                {updatingAutoRenew && <Loader2 className="w-4 h-4 animate-spin" />}
                Turn on auto-renewal
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}
