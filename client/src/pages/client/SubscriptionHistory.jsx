import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { subscriptionApi } from '../../services/subscriptionApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import { confirmDialog } from '../../components/ui/CustomAlert';
import toast from 'react-hot-toast';
import {
  Crown, Star, Users, CheckCircle2, Clock, XCircle,
  AlertCircle, RefreshCw, ArrowUpRight, Loader2, Zap, ShieldAlert
} from 'lucide-react';

const formatAmount = (amount, currency = 'USD') => {
  const num = Number(amount || 0);
  if (num === 0) return 'Free';
  const symbol = (currency || 'USD').toUpperCase() === 'INR' ? '₹' : '$';
  return `${symbol}${num.toLocaleString(undefined, {
    minimumFractionDigits: num % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
};

const formatLongDate = (value) =>
  value
    ? new Date(value).toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
      })
    : '—';

const STATUS_STYLE = {
  ACTIVE:    { label: 'Active',    color: 'text-green-400',  bg: 'bg-green-500/10  border-green-500/20',  icon: CheckCircle2  },
  PENDING:   { label: 'Pending',   color: 'text-yellow-400', bg: 'bg-yellow-500/10 border-yellow-500/20', icon: Clock         },
  EXPIRED:   { label: 'Expired',   color: 'text-red-400',    bg: 'bg-red-500/10    border-red-500/20',    icon: XCircle       },
  CANCELLED: { label: 'Cancelled', color: 'text-gray-400',   bg: 'bg-gray-500/10   border-gray-500/20',   icon: XCircle       },
  FAILED:    { label: 'Failed',    color: 'text-red-400',    bg: 'bg-red-500/10    border-red-500/20',    icon: AlertCircle   },
};

const PLAN_ICON = { FREE: Star, GROUP: Users, PREMIUM: Crown };

export default function SubscriptionHistory() {
  const navigate = useNavigate();
  const { currentSubscription, setCurrentSubscription, upsertHistoryItem, history, setHistory } =
    useSubscriptionStore();
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(null);
  const [cancelingAutoRenew, setCancelingAutoRenew] = useState(false);

  const fetchData = useCallback(async () => {
    try {
      const [currentRes, historyRes] = await Promise.all([
        subscriptionApi.getCurrent().catch(() => ({ success: false })),
        subscriptionApi.getHistory(),
      ]);
      if (currentRes.success)  setCurrentSubscription(currentRes.data);
      else                     setCurrentSubscription(null);
      if (historyRes.success)  setHistory(historyRes.data);
    } catch {
      toast.error('Failed to load subscription data.');
    } finally {
      setLoading(false);
    }
  }, [setCurrentSubscription, setHistory]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const handleConfirm = async (sub) => {
    setConfirming(sub.id);
    try {
      const res = await subscriptionApi.confirmPayment(sub.id);
      if (res.success) {
        toast.success('Payment confirmed! Subscription is now active.');
        setCurrentSubscription(res.data);
        await fetchData();
      } else {
        toast.error(res.message || 'Confirmation failed.');
      }
    } catch (err) {
      toast.error(
        err.response?.data?.errors?.detail ||
          err.response?.data?.message ||
          'Something went wrong.'
      );
    } finally {
      setConfirming(null);
    }
  };

  const handleTurnOffAutoRenew = async () => {
    if (!currentSubscription) return;
    const expiryText = formatLongDate(currentSubscription.expires_at);
    const confirmed = await confirmDialog({
      title: 'Turn off auto-renewal?',
      message: `Your ${currentSubscription.plan?.name} benefits will continue until ${expiryText}. No further automatic payments will be charged.`,
      confirmText: 'Turn off auto-renewal',
      variant: 'warning',
    });
    if (!confirmed) return;

    setCancelingAutoRenew(true);
    try {
      const res = await subscriptionApi.cancelAutoRenew(currentSubscription.id);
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
      setCancelingAutoRenew(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  const ActiveIcon = currentSubscription ? (PLAN_ICON[currentSubscription.plan?.name] || Star) : Star;

  return (
    <div className="max-w-4xl mx-auto px-4 py-10">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-100">My Subscription</h1>
          <p className="text-muted text-sm mt-1">Manage your plan and view billing history</p>
        </div>
        <button
          onClick={() => navigate('/client/plans')}
          className="flex items-center gap-2 px-4 py-2 bg-primary text-black rounded-lg text-sm font-semibold hover:bg-primary/80 transition-colors"
        >
          <ArrowUpRight className="w-4 h-4" />
          View Plans
        </button>
      </div>

      {/* ── Current Subscription Card ── */}
      {currentSubscription ? (() => {
        const isAutoRenewOn = Boolean(
          currentSubscription.auto_renew && !currentSubscription.cancel_at_period_end
        );
        const expiryFormatted = formatLongDate(currentSubscription.expires_at);
        return (
          <div className="bg-gradient-to-br from-primary/10 to-transparent border border-primary/20 rounded-2xl p-6 mb-8 space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
              <div className="flex items-center gap-4">
                <div className="w-14 h-14 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center shrink-0">
                  <ActiveIcon className="w-7 h-7 text-primary" />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-xl font-bold text-gray-100">
                      {currentSubscription.plan?.name}
                    </h2>
                    <span
                      className={`flex items-center gap-1 text-xs border px-2.5 py-0.5 rounded-full font-medium ${
                        isAutoRenewOn
                          ? 'bg-green-500/15 text-green-400 border-green-500/20'
                          : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                      }`}
                    >
                      <CheckCircle2 className="w-3 h-3" />
                      {isAutoRenewOn ? 'Active' : 'Active until expiry'}
                    </span>
                  </div>
                  <p className="text-muted text-sm mt-1">
                    {currentSubscription.billing_cycle === 'YEARLY' ? 'Yearly billing' : 'Monthly billing'}
                  </p>
                </div>
              </div>

              <div className="sm:text-right shrink-0">
                <div className="flex items-center sm:justify-end gap-2">
                  <RefreshCw className={`w-4 h-4 ${isAutoRenewOn ? 'text-primary' : 'text-amber-400'}`} />
                  <span className={`text-sm font-semibold ${isAutoRenewOn ? 'text-primary' : 'text-amber-300'}`}>
                    Auto-renewal: {isAutoRenewOn ? 'ON' : 'OFF'}
                  </span>
                </div>
                {!isAutoRenewOn && (
                  <p className="text-xs text-muted mt-0.5">No next payment</p>
                )}
              </div>
            </div>

            {/* Summary metrics */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-4 border-t border-primary/10">
              <div>
                <p className="text-xs text-muted uppercase tracking-wider mb-1">Amount paid</p>
                <p className="text-sm text-gray-100 font-semibold">
                  {formatAmount(currentSubscription.amount_paid, currentSubscription.currency)}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted uppercase tracking-wider mb-1">Started</p>
                <p className="text-sm text-gray-200 font-medium">
                  {formatLongDate(currentSubscription.started_at)}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted uppercase tracking-wider mb-1">
                  {isAutoRenewOn ? 'Next renewal' : 'Access valid until'}
                </p>
                <p className="text-sm text-gray-100 font-semibold">{expiryFormatted}</p>
              </div>
            </div>

            {/* Manage Subscription / Auto-Renewal Control */}
            <div className="rounded-xl bg-black/25 border border-border/20 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              {isAutoRenewOn ? (
                <>
                  <div className="space-y-1">
                    <h3 className="text-sm font-semibold text-gray-100">Manage subscription</h3>
                    <p className="text-xs text-muted">
                      You can turn off automatic renewal at any time. Your benefits will continue until the current billing period ends.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleTurnOffAutoRenew}
                    disabled={cancelingAutoRenew}
                    className="shrink-0 inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20 text-xs font-semibold transition-colors disabled:opacity-60"
                  >
                    {cancelingAutoRenew && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    Turn off auto-renewal
                  </button>
                </>
              ) : (
                <div className="flex items-start gap-2.5 text-xs text-amber-200">
                  <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                  <div>
                    <p className="font-semibold text-amber-300">
                      Your subscription will not renew.
                    </p>
                    <p className="text-muted mt-0.5">
                      Status: Active until expiry — your access remains available until {expiryFormatted}. No next payment will be charged.
                    </p>
                  </div>
                </div>
              )}
            </div>

            {/* Features */}
            {currentSubscription.plan?.features?.length > 0 && (
              <div className="pt-2 border-t border-primary/10">
                <p className="text-xs text-muted uppercase tracking-wider mb-2">Included Features</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                  {currentSubscription.plan.features.map((f, i) => (
                    <div key={i} className="flex items-center gap-1.5 text-sm text-gray-300">
                      <Zap className="w-3.5 h-3.5 text-primary shrink-0" />
                      {f}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        );
      })() : (
        <div className="bg-surface border border-border/20 rounded-2xl p-8 text-center mb-8">
          <Star className="w-12 h-12 text-muted mx-auto mb-3" />
          <h2 className="text-lg font-semibold text-gray-100 mb-1">No Active Subscription</h2>
          <p className="text-muted text-sm mb-4">Choose a plan to unlock FitNexa features.</p>
          <button
            onClick={() => navigate('/client/plans')}
            className="px-6 py-2.5 bg-primary text-black rounded-xl text-sm font-semibold hover:bg-primary/80 transition-colors"
          >
            Browse Plans
          </button>
        </div>
      )}

      {/* ── History Table ── */}
      <div>
        <h2 className="text-lg font-semibold text-gray-100 mb-4">Billing History</h2>
        <div className="bg-surface border border-border/20 rounded-2xl overflow-hidden">
          {history.length === 0 ? (
            <div className="text-center py-12 text-muted">No billing history yet.</div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border/20">
                <tr>
                  {['Plan', 'Cycle', 'Amount', 'Status', 'Date', 'Expires', ''].map((h) => (
                    <th key={h} className="px-4 py-3 text-left text-xs font-medium text-muted uppercase tracking-wider">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border/10">
                {history.map((sub) => {
                  const st = STATUS_STYLE[sub.payment_status] || STATUS_STYLE.CANCELLED;
                  const StatusIcon = st.icon;
                  const PlanIcon = PLAN_ICON[sub.plan?.name] || Star;
                  return (
                    <tr key={sub.id} className="hover:bg-white/2 transition-colors">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <PlanIcon className="w-4 h-4 text-primary" />
                          <span className="text-gray-200 font-medium">{sub.plan?.name}</span>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-muted capitalize">
                        {sub.billing_cycle?.toLowerCase()}
                      </td>
                      <td className="px-4 py-3 text-gray-200">
                        {formatAmount(sub.amount_paid, sub.currency)}
                      </td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${st.bg} ${st.color}`}>
                          <StatusIcon className="w-3 h-3" />
                          {sub.status_label || st.label}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-muted">
                        {new Date(sub.created_at).toLocaleDateString('en-IN')}
                      </td>
                      <td className="px-4 py-3 text-muted">
                        {sub.expires_at ? new Date(sub.expires_at).toLocaleDateString('en-IN') : '—'}
                      </td>
                      <td className="px-4 py-3">
                        {sub.payment_status === 'PENDING' && (
                          <button
                            onClick={() => handleConfirm(sub)}
                            disabled={confirming === sub.id}
                            className="flex items-center gap-1 px-3 py-1.5 bg-primary/10 text-primary border border-primary/20 rounded-lg text-xs font-medium hover:bg-primary/20 transition-colors disabled:opacity-60"
                          >
                            {confirming === sub.id
                              ? <Loader2 className="w-3 h-3 animate-spin" />
                              : <CheckCircle2 className="w-3 h-3" />}
                            Confirm
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
