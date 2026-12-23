import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { subscriptionApi } from '../../services/subscriptionApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import toast from 'react-hot-toast';
import { Loader2, Star, ArrowUpRight, History } from 'lucide-react';
import MySubscriptionCard from '../../components/subscriptions/MySubscriptionCard';
import { deduplicateRequest } from '../../utils/requestDeduplication';

export default function ClientPlans() {
  const { currentSubscription, setCurrentSubscription } =
    useSubscriptionStore();

  const [loading, setLoading] = useState(true);

  const fetchData = useCallback(async () => {
    try {
      const currentRes = await deduplicateRequest(
        'current-subscription',
        () => subscriptionApi.getCurrent()
      ).catch(() => ({ success: false }));

      setCurrentSubscription(
        currentRes.success ? currentRes.data : null
      );
    } catch {
      toast.error('Failed to load subscription details.');
    } finally {
      setLoading(false);
    }
  }, [setCurrentSubscription]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="max-w-3xl mx-auto px-4 py-12 space-y-8">
      <div className="text-center">
        <h1 className="text-3xl sm:text-4xl font-bold text-gray-100">
          My <span className="text-primary">Subscription</span>
        </h1>
        <p className="text-muted text-sm mt-2">
          Manage your active membership, auto-renewal preference, and billing records.
        </p>
      </div>

      {currentSubscription ? (
        <MySubscriptionCard subscription={currentSubscription} />
      ) : (
        <div className="bg-surface border border-border/25 rounded-2xl p-8 text-center shadow-lg">
          <Star className="w-12 h-12 text-muted mx-auto mb-3" />
          <h2 className="text-lg font-semibold text-gray-100 mb-1">No Active Subscription</h2>
          <p className="text-muted text-sm mb-6">
            You do not have an active plan yet. Explore our available plans to get started.
          </p>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Link
          to="/client/available-plans"
          className="flex items-center justify-center gap-2 px-5 py-3.5 rounded-xl bg-primary text-black text-sm font-semibold hover:bg-primary/90 transition-colors"
        >
          View Available Plans
          <ArrowUpRight className="w-4 h-4" />
        </Link>
        <Link
          to="/client/subscription-history"
          className="flex items-center justify-center gap-2 px-5 py-3.5 rounded-xl border border-border/30 bg-surface text-gray-200 text-sm font-semibold hover:bg-white/5 transition-colors"
        >
          <History className="w-4 h-4 text-primary" />
          View Billing History
        </Link>
      </div>
    </div>
  );
}
