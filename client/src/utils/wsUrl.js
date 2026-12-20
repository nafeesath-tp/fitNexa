/**
 * Resolve the WebSocket base URL cleanly for both local Vite dev
 * (direct backend port) and Nginx-proxied Docker/production builds.
 */
export const getWsBase = () => {
  const explicitWs = (import.meta.env.VITE_WS_BASE || '').trim();
  if (explicitWs) {
    return explicitWs.replace(/\/+$/, '');
  }

  const apiBase = (import.meta.env.VITE_API_BASE_URL || '').trim();
  if (/^https?:\/\//i.test(apiBase)) {
    try {
      const parsed = new URL(apiBase);
      const wsProto = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${wsProto}//${parsed.host}`;
    } catch {
      // Fall through to window.location
    }
  }

  const protocol = typeof window !== 'undefined' && window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = typeof window !== 'undefined' ? window.location.host : 'localhost';
  return `${protocol}//${host}`;
};
