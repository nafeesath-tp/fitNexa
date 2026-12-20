/**
 * Format a 24-hour time string ("HH:MM" or "HH:MM:SS") into 12-hour format ("09:00 AM").
 */
export const formatTime12Hour = (time24) => {
  if (!time24) return '';
  const [h, m] = time24.split(':');
  let hours = parseInt(h, 10);
  if (Number.isNaN(hours)) return time24;
  const ampm = hours >= 12 ? 'PM' : 'AM';
  hours = hours % 12 || 12;
  return `${hours.toString().padStart(2, '0')}:${m} ${ampm}`;
};

/**
 * Return local YYYY-MM-DD date string with an optional day offset.
 */
export const getLocalDateString = (offsetDays = 0) => {
  const d = new Date(Date.now() + offsetDays * 86400000);
  return d.toLocaleDateString('en-CA');
};

/**
 * Determine whether a slot has passed.
 * A slot remains bookable/available until its end time; it becomes passed when now >= slotEnd.
 */
export const isSlotPast = (slotDateStr, slotEndTimeStr, slotStartTimeStr = null) => {
  if (!slotDateStr) return false;
  const timeStr = slotEndTimeStr || slotStartTimeStr;
  if (!timeStr) return false;

  const [year, month, day] = slotDateStr.split('-').map(Number);
  const [hours, minutes, seconds = 0] = timeStr.split(':').map(Number);
  const slotEnd = new Date(year, month - 1, day, hours, minutes, seconds, 0);

  return Date.now() >= slotEnd.getTime();
};
