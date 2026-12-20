import { create } from 'zustand';
import toast from 'react-hot-toast';
import { notificationsApi } from '../services/notificationsApi';
import { getWsBase } from '../utils/wsUrl';

let activeMounts = 0;
let connectSeq = 0;
let reconnectTimer = null;
let pollTimer = null;
let reconnectAttempts = 0;
let isExplicitDisconnect = false;
const suppressedToastUntil = new Map();

export const useNotificationStore = create((set, get) => ({
  notifications: [],
  unreadCount: 0,
  loading: false,
  ws: null,
  wsConnected: false,
  wsConnecting: false,
  initializedForUserId: null,

  suppressToast: (notificationType, windowMs = 10000) => {
    if (notificationType) {
      suppressedToastUntil.set(notificationType, Date.now() + windowMs);
    }
  },

  clearSuppressedToast: (notificationType) => {
    if (notificationType) {
      suppressedToastUntil.delete(notificationType);
    }
  },

  fetchNotifications: async ({ silent = true } = {}) => {
    try {
      if (!silent) set({ loading: true });
      const data = await notificationsApi.getNotifications();
      set({
        notifications: Array.isArray(data?.notifications) ? data.notifications : [],
        unreadCount: typeof data?.unread_count === 'number' ? data.unread_count : 0,
      });
    } catch {
      if (!silent) {
        toast.error('Failed to load notifications');
      }
    } finally {
      if (!silent) set({ loading: false });
    }
  },

  markAsRead: async (id) => {
    if (!id) return;
    set((state) => {
      const target = state.notifications.find((n) => n.id === id);
      if (!target || target.is_read) return state;
      return {
        notifications: state.notifications.map((n) => (n.id === id ? { ...n, is_read: true } : n)),
        unreadCount: Math.max(0, state.unreadCount - 1),
      };
    });

    try {
      const data = await notificationsApi.markAsRead(id);
      if (typeof data?.unread_count === 'number') {
        set({ unreadCount: data.unread_count });
      }
    } catch {
      get().fetchNotifications();
    }
  },

  markAllAsRead: async () => {
    set((state) => ({
      notifications: state.notifications.map((n) => ({ ...n, is_read: true })),
      unreadCount: 0,
    }));

    try {
      await notificationsApi.markAllAsRead();
    } catch {
      get().fetchNotifications();
    }
  },

  connectWs: async (userId) => {
    if (!userId) return;
    const { ws, wsConnected, wsConnecting } = get();
    if (
      wsConnecting ||
      (ws && (wsConnected || ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING))
    ) {
      return;
    }

    const mySeq = ++connectSeq;
    isExplicitDisconnect = false;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }

    if (ws) {
      ws.onclose = null;
      ws.onerror = null;
      ws.close();
    }

    set({ wsConnecting: true });

    let token = '';
    try {
      const res = await notificationsApi.getWsToken();
      if (res?.token) token = res.token;
    } catch {
      // Cookie auth fallback
    }

    if (mySeq !== connectSeq || isExplicitDisconnect || activeMounts === 0) {
      set({ wsConnecting: false });
      return;
    }

    const currentWs = get().ws;
    if (currentWs) {
      currentWs.onclose = null;
      currentWs.onerror = null;
      currentWs.close();
    }

    const tokenQuery = token ? `?token=${encodeURIComponent(token)}` : '';
    const socketUrl = `${getWsBase()}/ws/notifications/${tokenQuery}`;

    try {
      const socket = new WebSocket(socketUrl);

      socket.onopen = () => {
        reconnectAttempts = 0;
        set({ wsConnected: true, wsConnecting: false });
      };

      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'notification.created' && data.notification) {
            const incoming = data.notification;
            let shouldToast = false;
            set((state) => {
              const exists = state.notifications.some((n) => n.id === incoming.id);
              shouldToast = !exists;
              const updatedList = exists
                ? state.notifications
                : [incoming, ...state.notifications].slice(0, 50);
              return {
                notifications: updatedList,
                unreadCount:
                  typeof data.unread_count === 'number'
                    ? data.unread_count
                    : state.unreadCount + (exists ? 0 : 1),
              };
            });
            if (shouldToast) {
              const isChatNotif =
                incoming.notification_type === 'CLIENT_MESSAGE' ||
                incoming.notification_type === 'TRAINER_MESSAGE';
              const isOnChatPage =
                typeof window !== 'undefined' && window.location.pathname.endsWith('/chat');
              const suppressedUntil = suppressedToastUntil.get(incoming.notification_type) || 0;
              if (suppressedUntil) {
                suppressedToastUntil.delete(incoming.notification_type);
              }
              const isSuppressedSelfAction = suppressedUntil > Date.now();

              if (!(isChatNotif && isOnChatPage) && !isSuppressedSelfAction) {
                toast(incoming.message || incoming.title, {
                  id: isChatNotif ? 'latest-chat-message' : `notif-${incoming.id}`,
                  icon: '🔔',
                  duration: 4000,
                });
              }
            }
          } else if (data.type === 'notification.read_sync') {
            set((state) => ({
              unreadCount:
                typeof data.unread_count === 'number' ? data.unread_count : state.unreadCount,
              notifications: data.notification_id
                ? state.notifications.map((n) =>
                  n.id === data.notification_id ? { ...n, is_read: true } : n
                )
                : state.notifications.map((n) => ({ ...n, is_read: true })),
            }));
          }
        } catch (err) {
          console.error('[Notifications WS] Failed to parse message:', err);
        }
      };

      socket.onerror = () => {
        set({ wsConnected: false, wsConnecting: false });
      };

      socket.onclose = (event) => {
        set({ ws: null, wsConnected: false, wsConnecting: false });
        if (!isExplicitDisconnect && activeMounts > 0 && event.code !== 1000 && event.code !== 4001 && reconnectAttempts < 6) {
          const delay = Math.min(1000 * Math.pow(1.5, reconnectAttempts), 15000);
          reconnectAttempts += 1;
          reconnectTimer = setTimeout(() => {
            if (!isExplicitDisconnect && activeMounts > 0) {
              get().connectWs(get().initializedForUserId);
            }
          }, delay);
        }
      };

      set({ ws: socket });
    } catch (err) {
      console.error('[Notifications WS] Failed to connect:', err);
      set({ wsConnecting: false, wsConnected: false });
    }
  },

  mountBell: (userId) => {
    activeMounts += 1;
    const prevUserId = get().initializedForUserId;
    if (userId && prevUserId !== userId) {
      set({ initializedForUserId: userId });
      get().fetchNotifications({ silent: false });
      get().connectWs(userId);
    } else if (activeMounts === 1 && userId) {
      get().fetchNotifications();
      get().connectWs(userId);
    }

    if (!pollTimer) {
      pollTimer = setInterval(() => {
        if (activeMounts > 0 && get().initializedForUserId) {
          get().fetchNotifications();
        }
      }, 30000);
    }
  },

  unmountBell: () => {
    activeMounts = Math.max(0, activeMounts - 1);
    if (activeMounts === 0) {
      get().disconnectWs();
    }
  },

  disconnectWs: () => {
    connectSeq += 1;
    isExplicitDisconnect = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    reconnectAttempts = 0;

    const { ws } = get();
    if (ws) {
      ws.onclose = null;
      ws.onerror = null;
      ws.close(1000);
    }
    set({ ws: null, wsConnected: false, wsConnecting: false });
  },

  clearNotifications: () => {
    activeMounts = 0;
    suppressedToastUntil.clear();
    get().disconnectWs();
    set({ notifications: [], unreadCount: 0, loading: false, initializedForUserId: null });
  },
}));

if (import.meta.hot) {
  import.meta.hot.dispose(() => {
    activeMounts = 0;
    useNotificationStore.getState().disconnectWs();
  });
}
