import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { subscriptionApi } from '../../services/subscriptionApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import {
  formatSubscriptionAmount,
  formatSubscriptionDate,
} from '../../utils/subscriptionFormat';
import toast from 'react-hot-toast';
import {
  Crown, Star, Users, CheckCircle2, Clock, XCircle,
  AlertCircle, ArrowLeft, ArrowUpRight, Loader2
} from 'lucide-react';

const STATUS_STYLE = {
  ACTIVE:    { label: 'Active',    color: 'text-green-400',  bg: 'bg-green-500/10  border-green-500/20',  icon: CheckCircle2  },
  PENDING:   { label: 'Pending',   color: 'text-yellow-400', bg: 'bg-yellow-500/10 border-yellow-500/20', icon: Clock         },
  EXPIRED:   { label: 'Expired',   color: 'text-red-400',    bg: 'bg-red-500/10    border-red-500/20',    icon: XCircle       },
  CANCELLED: { label: 'Cancelled', color: 'text-gray-400',   bg: 'bg-gray-500/10   border-gray-500/20',   icon: XCircle       },
  FAILED:    { label: 'Failed',    color: 'text-red-400',    bg: 'bg-red-500/10    border-red-500/20',    icon: AlertCircle   },
};

const PLAN_ICON = { FREE: Star, GROUP: Users, PREMIUM: Crown };

export default function SubscriptionHistory() {
  const { currentSubscription, setCurrentSubscription, history, setHistory } =
    useSubscriptionStore();
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(null);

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

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  const hasAutoRenew = Boolean(
    currentSubscription?.auto_renew && !currentSubscription?.cancel_at_period_end
  );
  const currentStatusLabel = currentSubscription
    ? currentSubscription.status_label || (hasAutoRenew ? 'Active' : 'Active until expiry')
    : 'No Active Plan';

  return (
    <div className="max-w-4xl mx-auto px-4 py-10 space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-100">Billing History</h1>
          <p className="text-muted text-sm mt-1">View past payments and subscription status summary</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Link
            to="/client/plans"
            className="flex items-center gap-2 px-4 py-2 border border-border/30 bg-surface text-gray-200 rounded-lg text-sm font-medium hover:bg-white/5 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
            My Subscription
          </Link>
          <Link
            to="/client/available-plans"
            className="flex items-center gap-2 px-4 py-2 bg-primary text-black rounded-lg text-sm font-semibold hover:bg-primary/90 transition-colors"
          >
            View Available Plans
            <ArrowUpRight className="w-4 h-4" />
          </Link>
        </div>
      </div>

      {/* ── Compact Current Subscription Summary ── */}
      <div className="bg-surface border border-border/20 rounded-2xl px-5 py-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-xs uppercase tracking-wider text-muted">Current Plan</p>
          <p className="text-base font-bold text-gray-100 mt-0.5">
            {currentSubscription?.plan?.name || 'None'}
          </p>
        </div>
        <div>
          <p className="text-xs uppercase tracking-wider text-muted">Status</p>
          <span
            className={`inline-block mt-0.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
              currentSubscription
                ? hasAutoRenew
                  ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                : 'bg-gray-500/10 text-gray-400 border-gray-500/20'
            }`}
          >
            {currentStatusLabel}
          </span>
        </div>
        <div>
          <p className="text-xs uppercase tracking-wider text-muted">
            {currentSubscription && !hasAutoRenew ? 'Access Until' : 'Next Renewal Date'}
          </p>
          <p className="text-sm font-semibold text-gray-100 mt-0.5">
            {currentSubscription?.expires_at
              ? formatSubscriptionDate(currentSubscription.expires_at)
              : '—'}
          </p>
        </div>
      </div>

      {/* ── History Table ── */}
      <div>
        <h2 className="text-lg font-semibold text-gray-100 mb-4">Billing History</h2>
        <div className="bg-surface border border-border/20 rounded-2xl overflow-x-auto">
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
                        {formatSubscriptionAmount(sub.amount_paid, sub.currency)}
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
