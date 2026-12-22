
import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CheckCircle2, Loader2, Clock, Check } from 'lucide-react';
import { subscriptionApi } from '../../services/subscriptionApi';
import { authApi } from '../../services/auth/authApi';
import { useSubscriptionStore } from '../../stores/subscriptionStore';
import { useAuthStore } from '../../stores/authStore';
import { useNotificationStore } from '../../stores/notificationStore';
import { getHomeRoute } from '../../utils/redirectUser';

export default function CheckoutSuccess() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const sessionId = searchParams.get('session_id');
  const subId = searchParams.get('sub_id');

  const [verifying, setVerifying] = useState(true);
  const [countdown, setCountdown] = useState(5);

  const { setCurrentSubscription, upsertHistoryItem } =
    useSubscriptionStore();

  useEffect(() => {
    let redirectTimeout;
    let countdownInterval;

    if (!sessionId) {
      navigate('/client/plans');
      return;
    }

    const verifyPayment = async () => {
      try {
        if (subId) {
          useNotificationStore.getState().suppressToast(
            'SUBSCRIPTION_ACTIVATED'
          );

          await subscriptionApi.confirmPayment(subId, sessionId).catch(() => {
            useNotificationStore.getState().clearSuppressedToast(
              'SUBSCRIPTION_ACTIVATED'
            );
          });
        }

        const res = await subscriptionApi.getCurrent();

        if (res.success && res.data?.payment_status === 'ACTIVE') {
          setCurrentSubscription(res.data);
          upsertHistoryItem(res.data);

          const userRes = await authApi.me().catch(() => null);

          if (userRes?.success) {
            useAuthStore.getState().setAuth(userRes.data);
          }

          setVerifying(false);

          const currentUser = useAuthStore.getState().user;
          const route = getHomeRoute(currentUser);

          countdownInterval = setInterval(() => {
            setCountdown((prev) => Math.max(prev - 1, 0));
          }, 1000);

          redirectTimeout = setTimeout(() => {
            navigate(route);
          }, 5000);
        } else {
          setVerifying(false);
          const currentUser = useAuthStore.getState().user;
          navigate(getHomeRoute(currentUser));
        }
      } catch {
        setVerifying(false);
        const currentUser = useAuthStore.getState().user;
        navigate(getHomeRoute(currentUser));
      }
    };

    verifyPayment();

    return () => {
      clearTimeout(redirectTimeout);
      clearInterval(countdownInterval);
    };
  }, [
    sessionId,
    subId,
    navigate,
    setCurrentSubscription,
    upsertHistoryItem,
  ]);

  const handleContinue = () => {
    const currentUser = useAuthStore.getState().user;
    navigate(getHomeRoute(currentUser));
  };

  return (
    <div className="flex items-center justify-center min-h-[75vh] px-4 py-10">
      <div className="w-full max-w-lg rounded-3xl border border-border/30 bg-black/30 p-8 sm:p-10 text-center shadow-2xl">

        {verifying ? (
          <>
            <Loader2 className="w-16 h-16 animate-spin text-primary mx-auto mb-6" />

            <h1 className="text-2xl font-bold text-white mb-3">
              Verifying Your Payment...
            </h1>

            <p className="text-gray-400">
              Please wait while we confirm your payment and activate your subscription.
            </p>
          </>
        ) : (
          <>
            <div className="flex justify-center mb-6">
              <div className="w-24 h-24 rounded-full bg-green-500/15 flex items-center justify-center">
                <CheckCircle2 className="w-16 h-16 text-green-500" />
              </div>
            </div>

            <h1 className="text-3xl font-bold text-white mb-3">
              Payment Successful!
            </h1>

            <h2 className="text-lg font-semibold text-green-400 mb-4">
              Welcome to FitNexa Premium 🎉
            </h2>

            <p className="text-gray-400 leading-relaxed mb-8">
              Your payment has been verified and your subscription is now active.
              Enjoy your fitness journey with FitNexa!
            </p>

            <div className="rounded-2xl border border-border/30 bg-white/5 p-5 mb-6 text-left space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-gray-400 text-sm">Payment status</span>
                <span className="flex items-center gap-2 text-green-400 font-semibold text-sm">
                  <Check size={16} /> Successful
                </span>
              </div>

              <div className="flex items-center justify-between">
                <span className="text-gray-400 text-sm">Subscription</span>
                <span className="text-green-400 font-semibold text-sm">
                  Active
                </span>
              </div>

              <div className="flex items-center justify-between">
                <span className="text-gray-400 text-sm">Premium benefits</span>
                <span className="text-white font-semibold text-sm">
                  Unlocked
                </span>
              </div>
            </div>

            <div className="rounded-2xl bg-primary/10 border border-primary/20 p-5 mb-7">
              <div className="flex items-center justify-center gap-2 mb-3">
                <Clock className="w-5 h-5 text-primary" />
                <span className="text-white font-semibold">
                  Redirecting to your dashboard
                </span>
              </div>

              <p className="text-gray-400 text-sm mb-3">
                You will be redirected in {countdown} seconds...
              </p>

              <div className="w-full h-2 bg-white/10 rounded-full overflow-hidden">
                <div
                  className="h-full bg-primary rounded-full transition-all duration-1000"
                  style={{
                    width: `${((5 - countdown) / 5) * 100}%`,
                  }}
                />
              </div>
            </div>

            <button
              onClick={handleContinue}
              className="w-full bg-primary hover:bg-primary/90 text-black font-bold py-3.5 px-6 rounded-xl transition-all"
            >
              Continue to Dashboard
            </button>

            <button
              onClick={() => navigate('/client/plans')}
              className="mt-4 text-primary hover:text-primary/80 text-sm font-semibold transition-all"
            >
              View Subscription Plans
            </button>
          </>
        )}
      </div>
    </div>
  );
}
