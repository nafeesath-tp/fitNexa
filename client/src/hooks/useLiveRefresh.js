import { useEffect, useRef } from 'react';
import { useNotificationStore } from '../stores/notificationStore';

/**
 * Keeps a view fresh without manual page refreshes by triggering `onRefresh` on:
 * 1. Matching real-time WebSocket notifications arriving in the store
 * 2. Window focus or browser tab becoming visible again
 * 3. A periodic background interval while the tab is visible
 */
export const useLiveRefresh = ({
  enabled = true,
  onRefresh,
  intervalMs = 15000,
  notificationTypes = [],
}) => {
  const onRefreshRef = useRef(onRefresh);
  const notifications = useNotificationStore((state) => state.notifications);
  const initializedRef = useRef(false);
  const lastSeenTopIdRef = useRef(null);

  useEffect(() => {
    onRefreshRef.current = onRefresh;
  }, [onRefresh]);

  useEffect(() => {
    const latestId = notifications[0]?.id ?? null;

    if (!initializedRef.current) {
      initializedRef.current = true;
      lastSeenTopIdRef.current = latestId;
      return;
    }

    const prevTopId = lastSeenTopIdRef.current;
    if (latestId && latestId !== prevTopId) {
      lastSeenTopIdRef.current = latestId;

      if (!enabled) return;

      const newItems = [];
      for (const item of notifications) {
        if (item.id === prevTopId) break;
        newItems.push(item);
      }

      const hasMatchingNotification = newItems.some(
        (item) =>
          notificationTypes.length === 0 ||
          notificationTypes.includes(item.notification_type)
      );

      if (hasMatchingNotification) {
        onRefreshRef.current?.();
      }
    }
  }, [notifications, enabled, notificationTypes]);

  useEffect(() => {
    if (!enabled) return undefined;

    const triggerIfVisible = () => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        onRefreshRef.current?.();
      }
    };

    window.addEventListener('focus', triggerIfVisible);
    document.addEventListener('visibilitychange', triggerIfVisible);
    const timer = setInterval(triggerIfVisible, intervalMs);

    return () => {
      window.removeEventListener('focus', triggerIfVisible);
      document.removeEventListener('visibilitychange', triggerIfVisible);
      clearInterval(timer);
    };
  }, [enabled, intervalMs]);
};
