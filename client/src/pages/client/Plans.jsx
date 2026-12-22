import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { subscriptionApi } from '../../services/subscriptionApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import toast from 'react-hot-toast';
import { Check, Crown, Users, Loader2, ShieldCheck, X } from 'lucide-react';
import MySubscriptionCard from '../../components/subscriptions/MySubscriptionCard';
import { deduplicateRequest } from '../../utils/requestDeduplication';

const formatUsd = (val) => {
  const num = Number(val || 0);
  return num.toLocaleString(undefined, {
    minimumFractionDigits: num % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  });
};

const getYearlyDetails = (plan) => {
  const monthly = Number(plan.price_monthly) || 0;
  const yearly = Number(plan.price_yearly) || 0;
  const regularAnnual = plan.regular_yearly_price != null
    ? Number(plan.regular_yearly_price)
    : +(monthly * 12).toFixed(2);
  const savingsAmount = plan.yearly_savings_amount != null
    ? Number(plan.yearly_savings_amount)
    : +Math.max(0, regularAnnual - yearly).toFixed(2);
  let discountPct = Number(plan.yearly_discount_percent ?? 0);
  if (discountPct === 0 && regularAnnual > 0 && savingsAmount > 0) {
    discountPct = +((savingsAmount / regularAnnual) * 100).toFixed(2);
  }
  return { monthly, yearly, regularAnnual, savingsAmount, discountPct };
};

const PLAN_META = {
  GROUP: {
    icon: Users,
    subtitle: 'Group training and live sessions.',
    gradient: 'from-blue-900/40 to-blue-950/40',
    border: 'border-blue-500/30',
    highlight: 'text-blue-400',
    badge: 'Popular',
    buttonStyle: 'bg-blue-600 hover:bg-blue-500 text-white',
  },
  PREMIUM: {
    icon: Crown,
    subtitle: 'Personal training and AI plans.',
    gradient: 'from-yellow-900/30 to-orange-950/40',
    border: 'border-yellow-500/30',
    highlight: 'text-yellow-400',
    badge: 'Best Value',
    buttonStyle: 'bg-gradient-to-r from-yellow-500 to-orange-500 hover:from-yellow-400 hover:to-orange-400 text-black font-bold',
  },
};

export default function ClientPlans() {
  const navigate = useNavigate();
  const { plans, setPlans, currentSubscription, setCurrentSubscription } =
    useSubscriptionStore();

  const [billing, setBilling] = useState('MONTHLY');
  const [loading, setLoading] = useState(true);
  const [selectedPlan, setSelectedPlan] = useState(null);
  const [autoRenew, setAutoRenew] = useState(true);
  const [purchasing, setPurchasing] = useState(null); // plan id being purchased

  const fetchData = useCallback(async () => {
    try {
      const [plansRes, currentRes] = await Promise.all([
        deduplicateRequest(
          'subscription-plans',
          () => subscriptionApi.getPlans()
        ),
        deduplicateRequest(
          'current-subscription',
          () => subscriptionApi.getCurrent()
        ).catch(() => ({ success: false }))
      ]);

      if (plansRes.success) {
        setPlans(plansRes.data);
      }

      setCurrentSubscription(
        currentRes.success ? currentRes.data : null
      );

    } catch {
      toast.error('Failed to load plans.');
    } finally {
      setLoading(false);
    }
  }, [setPlans, setCurrentSubscription]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const handleContinueToPayment = async (plan) => {
    setPurchasing(plan.id);
    try {
      const purchaseRes = await subscriptionApi.purchase({
        plan_id: plan.id,
        billing_cycle: billing,
        auto_renew: autoRenew,
      });

      if (!purchaseRes.success) {
        toast.error(purchaseRes.message || 'Purchase failed.');
        return;
      }

      if (purchaseRes.url) {
        window.location.assign(purchaseRes.url);
      } else {
        setSelectedPlan(null);
        setLoading(true);
        await fetchData();
        toast.success(purchaseRes.message || 'Subscribed successfully!');
      }
    } catch (err) {
      const msg = err.response?.data?.errors?.detail || err.response?.data?.message || String(err);
      toast.error(msg);
    } finally {
      setPurchasing(null);
    }
  };

  const isCurrentPlan = (plan) =>
    currentSubscription?.plan?.id === plan.id &&
    currentSubscription?.payment_status === 'ACTIVE';

  // Plan rank: GROUP=1, PREMIUM=2. Upgrade button shows only if the card's rank > current plan's rank.
  const PLAN_RANK = { GROUP: 1, PREMIUM: 2 };
  const isUpgradeable = (plan) => {
    if (!currentSubscription || currentSubscription.payment_status !== 'ACTIVE') return false;
    const currentRank = PLAN_RANK[currentSubscription.plan?.name] ?? 0;
    const cardRank = PLAN_RANK[plan.name] ?? 0;
    return cardRank > currentRank;
  };

  const getButtonLabel = (plan, isCurrent) => {
    if (isCurrent) return 'Current Plan';
    if (isUpgradeable(plan)) return `Upgrade to ${plan.name}`;
    return `Select ${plan.name}`;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  const paidPlans = plans.filter((p) => p.name !== 'FREE');

  return (
    <div className="max-w-5xl mx-auto px-4 py-12">
      {/* After successful subscription: My Subscription section */}
      {currentSubscription && (
        <div className="max-w-2xl mx-auto mb-14">
          <MySubscriptionCard subscription={currentSubscription} />
        </div>
      )}

      {/* Header */}
      <div className="text-center mb-10">
        <h1 className="text-4xl font-bold text-gray-100 mb-3">
          {currentSubscription ? (
            <>Available <span className="text-primary">Plans</span></>
          ) : (
            <>Choose your <span className="text-primary">fitness plan</span></>
          )}
        </h1>
        <p className="text-muted max-w-xl mx-auto">
          {currentSubscription
            ? 'Review available plans or upgrade your active membership anytime.'
            : 'Select a plan that matches your fitness goals.'}
        </p>
      </div>

      {/* Billing toggle */}
      <div className="flex justify-center mb-10">
        <div className="flex items-center bg-surface rounded-full p-1 border border-border/20">
          <button
            type="button"
            onClick={() => setBilling('MONTHLY')}
            className={`px-5 py-2 rounded-full text-sm font-medium transition-all ${billing === 'MONTHLY'
              ? 'bg-primary text-black'
              : 'text-muted hover:text-gray-200'
              }`}
          >
            Monthly
          </button>
          <button
            type="button"
            onClick={() => setBilling('YEARLY')}
            className={`px-4 sm:px-5 py-2 rounded-full text-xs sm:text-sm font-medium transition-all ${billing === 'YEARLY'
              ? 'bg-primary text-black'
              : 'text-muted hover:text-gray-200'
              }`}
          >
            Yearly – Save more
          </button>
        </div>
      </div>

      {/* Plan Cards */}
      {paidPlans.length === 0 ? (
        <div className="max-w-xl mx-auto bg-surface border border-border/25 rounded-2xl p-8 text-center text-muted text-sm">
          No active subscription plans are available right now. Please check back shortly.
        </div>
      ) : (
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch max-w-4xl mx-auto">
        {paidPlans.map((plan) => {
          const meta = PLAN_META[plan.name] || PLAN_META.GROUP;
          const Icon = meta.icon;
          const { yearly, savingsAmount, discountPct } = getYearlyDetails(plan);
          const price = billing === 'YEARLY' ? yearly : Number(plan.price_monthly || 0);
          const isCurrent = isCurrentPlan(plan);

          return (
            <div
              key={plan.id}
              className={`relative h-full rounded-2xl border bg-gradient-to-b ${meta.gradient} ${meta.border} p-5 sm:p-6 flex flex-col gap-5 transition-all duration-200 ${plan.name === 'PREMIUM'
                ? 'shadow-xl shadow-yellow-500/10 ring-1 ring-yellow-500/20'
                : ''
                }`}
            >
              {/* Badge */}
              {meta.badge && (
                <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                  <span className="bg-gradient-to-r from-yellow-500 to-orange-500 text-black text-xs font-bold px-3 py-1 rounded-full">
                    {meta.badge}
                  </span>
                </div>
              )}

              {/* Current plan badge */}
              {isCurrent && (
                <div className="absolute top-3 right-3">
                  <span className="bg-primary/20 text-primary text-xs font-semibold px-2 py-0.5 rounded-full border border-primary/30">
                    Current
                  </span>
                </div>
              )}

              {/* Icon */}
              <div className="w-12 h-12 rounded-xl bg-black/20 flex items-center justify-center">
                <Icon className={`w-6 h-6 ${meta.highlight}`} />
              </div>

              {/* Name & Price */}
              <div>
                <h2 className={`text-xl font-bold ${meta.highlight}`}>
                  {plan.name}
                </h2>
                <p className="text-xs text-muted mt-0.5">{meta.subtitle}</p>
                <div className="flex items-baseline gap-1.5 mt-3">
                  <span className="text-3xl font-bold text-gray-100">
                    ${formatUsd(price)}
                  </span>
                  <span className="text-muted text-sm">
                    {billing === 'YEARLY' ? 'per year' : 'per month'}
                  </span>
                </div>

                {billing === 'YEARLY' ? (
                  <div className="mt-2 space-y-1 text-xs">
                    {discountPct > 0 && (
                      <div className="inline-flex items-center gap-1.5 bg-green-500/15 text-green-400 border border-green-500/25 px-2.5 py-0.5 rounded-full font-medium">
                        Save {formatUsd(discountPct)}%
                        {savingsAmount > 0 && ` ($${formatUsd(savingsAmount)} saved vs 12 monthly payments)`}
                      </div>
                    )}
                    <p className="text-muted">Renewal frequency: once every year</p>
                  </div>
                ) : (
                  <p className="text-xs text-muted mt-2">
                    Renewal frequency: once every month
                  </p>
                )}
              </div>

              {/* Features */}
              <ul className="space-y-2.5 flex-1">
                {plan.features.map((f, i) => (
                  <li key={i} className="flex items-start gap-2.5 text-sm text-gray-300">
                    <Check className={`w-4 h-4 ${meta.highlight} shrink-0 mt-0.5`} />
                    {f}
                  </li>
                ))}
              </ul>

              {/* CTA */}
              <button
                type="button"
                onClick={() => {
                  if (!isCurrent) {
                    setAutoRenew(true);
                    setSelectedPlan(plan);
                  }
                }}
                disabled={isCurrent || purchasing === plan.id}
                className={`w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200 flex items-center justify-center gap-2 ${isCurrent
                  ? 'bg-primary/10 text-primary border border-primary/20 cursor-default'
                  : meta.buttonStyle
                  } disabled:opacity-60`}
              >
                {purchasing === plan.id && <Loader2 className="w-4 h-4 animate-spin" />}
                {getButtonLabel(plan, isCurrent)}
              </button>
            </div>
          );
        })}
      </div>
      )}

      {/* Subscription history / manage link */}
      <div className="mt-10 text-center">
        <button
          type="button"
          onClick={() => navigate('/client/subscription-history')}
          className="text-muted text-sm hover:text-gray-200 underline underline-offset-2 transition-colors"
        >
          Manage my subscription &amp; billing history →
        </button>
      </div>

      {/* Checkout Summary Modal */}
      {selectedPlan && (() => {
        const { regularAnnual, yearly, savingsAmount, discountPct } = getYearlyDetails(selectedPlan);
        const payToday = billing === 'YEARLY' ? yearly : Number(selectedPlan.price_monthly || 0);
        const isYearly = billing === 'YEARLY';
        return (
          <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div className="bg-surface border border-border/30 rounded-2xl w-full max-w-md p-6 space-y-5 shadow-2xl">
              <div className="flex items-center justify-between">
                <h2 className="text-xl font-bold text-gray-100">Subscription summary</h2>
                <button
                  type="button"
                  onClick={() => !purchasing && setSelectedPlan(null)}
                  className="text-muted hover:text-white"
                  aria-label="Close summary"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="space-y-3 text-sm bg-black/25 rounded-xl p-4 border border-border/20">
                <div className="flex justify-between">
                  <span className="text-muted">Plan</span>
                  <span className="font-semibold text-gray-100">{selectedPlan.name}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted">Billing</span>
                  <span className="font-medium text-gray-100">
                    {isYearly ? 'Yearly' : 'Monthly'}
                  </span>
                </div>
                {isYearly && (
                  <>
                    <div className="flex justify-between">
                      <span className="text-muted">Original annual price</span>
                      <span className="text-gray-300">${formatUsd(regularAnnual)}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-muted">
                        Yearly discount{discountPct > 0 ? ` (${formatUsd(discountPct)}%)` : ''}
                      </span>
                      <span className="text-green-400">−${formatUsd(savingsAmount)}</span>
                    </div>
                  </>
                )}
                <div className="flex justify-between items-center pt-1">
                  <span className="text-muted">Auto-renewal</span>
                  <div className="flex items-center gap-2.5">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={autoRenew}
                      aria-label={autoRenew ? 'Turn off auto-renewal' : 'Turn on auto-renewal'}
                      onClick={() => setAutoRenew((prev) => !prev)}
                      className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
                        autoRenew
                          ? 'bg-emerald-500 border-emerald-400'
                          : 'bg-zinc-700 border-zinc-600'
                      }`}
                    >
                      <span
                        className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
                          autoRenew ? 'translate-x-6' : 'translate-x-1'
                        }`}
                      />
                    </button>
                    <span className={`text-xs font-semibold ${autoRenew ? 'text-emerald-400' : 'text-gray-300'}`}>
                      {autoRenew ? 'ON' : 'OFF'}
                    </span>
                  </div>
                </div>
                <div className="flex justify-between items-baseline pt-3 border-t border-border/20">
                  <span className="font-semibold text-gray-100">Pay today</span>
                  <span className="text-2xl font-bold text-primary">${formatUsd(payToday)}</span>
                </div>
              </div>

              <p className="text-xs text-muted leading-relaxed flex items-start gap-2">
                <ShieldCheck className="w-4 h-4 text-primary shrink-0 mt-0.5" />
                <span>
                  {autoRenew
                    ? `Your subscription automatically renews ${isYearly ? 'yearly' : 'monthly'} unless you turn off auto-renewal.`
                    : `Auto-renewal is turned off — you will keep full access for this ${isYearly ? 'year' : 'month'} and will not be charged again unless you turn it back on.`}
                </span>
              </p>

              <div className="flex gap-3">
                <button
                  type="button"
                  onClick={() => setSelectedPlan(null)}
                  disabled={purchasing === selectedPlan.id}
                  className="flex-1 py-2.5 rounded-xl border border-border/30 text-sm font-medium text-gray-300 hover:bg-white/5 transition-colors disabled:opacity-60"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => handleContinueToPayment(selectedPlan)}
                  disabled={purchasing === selectedPlan.id}
                  className="flex-[1.6] py-2.5 px-4 rounded-xl bg-primary hover:bg-primary/90 text-black text-sm font-bold transition-colors flex items-center justify-center gap-2 disabled:opacity-60"
                >
                  {purchasing === selectedPlan.id && <Loader2 className="w-4 h-4 animate-spin" />}
                  Continue to secure payment
                </button>
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
