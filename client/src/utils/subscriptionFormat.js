export const formatSubscriptionAmount = (amount, currency = 'USD') => {
  const num = Number(amount || 0);
  if (num === 0) return 'Free';
  const symbol = (currency || 'USD').toUpperCase() === 'INR' ? '₹' : '$';
  return `${symbol}${num.toLocaleString(undefined, {
    minimumFractionDigits: num % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
};

export const formatSubscriptionDate = (value) =>
  value
    ? new Date(value).toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
      })
    : '—';
