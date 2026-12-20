import { useState, useEffect, useCallback } from 'react';
import { schedulingApi } from '../../services/schedulingApi';
import { Clock, Calendar, ShieldAlert, CheckCircle2, Lock, Unlock, Settings2, Trash2 } from 'lucide-react';
import toast from 'react-hot-toast';
import { cn } from '../../utils/cn';
import { formatTime12Hour, getLocalDateString, isSlotPast } from '../../utils/slotTime';
import { useLiveRefresh } from '../../hooks/useLiveRefresh';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const SLOT_SYNC_EVENTS = ['SESSION_BOOKED', 'SESSION_CANCELLED_BY_CLIENT'];

const convertTo24Hour = (hour, minute, period) => {
  let hours = parseInt(hour, 10);

  if (period === 'PM' && hours !== 12) hours += 12;
  if (period === 'AM' && hours === 12) hours = 0;

  return `${String(hours).padStart(2, '0')}:${minute}`;
};

export default function TrainerSlots() {
  const [activeTab, setActiveTab] = useState('slots');
  const [loading, setLoading] = useState(true);

  // Configuration State
  const [settings, setSettings] = useState({ session_duration: 60 });
  const [availabilities, setAvailabilities] = useState([]);
  const [blockedDates, setBlockedDates] = useState([]);

  const [newAvail, setNewAvail] = useState({ day_of_week: 0, start_time: '09:00', end_time: '17:00' });
  // 12-hour time selector states
  const [startHour, setStartHour] = useState('09');
  const [startMinute, setStartMinute] = useState('00');
  const [startPeriod, setStartPeriod] = useState('AM');

  const [endHour, setEndHour] = useState('05');
  const [endMinute, setEndMinute] = useState('00');
  const [endPeriod, setEndPeriod] = useState('PM');
  const [newBlocked, setNewBlocked] = useState({ date: '', reason: '' });


  // Slots State
  const [slots, setSlots] = useState([]);
  const [slotFilters, setSlotFilters] = useState({
    start_date: getLocalDateString(0),
    end_date: getLocalDateString(14) // +14 days
  });
  const [genRange, setGenRange] = useState({
    start_date: getLocalDateString(0),
    end_date: getLocalDateString(14)
  });
  const [isGenerating, setIsGenerating] = useState(false);
  const [deletingSlotId, setDeletingSlotId] = useState(null);
  const [, setTimeTick] = useState(0);

  const fetchSlots = useCallback(async ({ silent = false } = {}) => {
    try {
      const res = await schedulingApi.getSlots(slotFilters.start_date, slotFilters.end_date);
      setSlots(res);
    } catch {
      if (!silent) {
        toast.error('Failed to load slots');
      }
    }
  }, [slotFilters.start_date, slotFilters.end_date]);

  useEffect(() => {
    const timer = setInterval(() => setTimeTick(t => t + 1), 30000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let ignore = false;
    Promise.all([
      schedulingApi.getSettings(),
      schedulingApi.getAvailability(),
      schedulingApi.getBlockedDates()
    ])
      .then(([setRes, availRes, blockRes]) => {
        if (ignore) return;
        setSettings(setRes);
        setAvailabilities(availRes);
        setBlockedDates(blockRes);
      })
      .catch(() => {
        if (!ignore) toast.error('Failed to load scheduling configuration');
      })
      .finally(() => {
        if (!ignore) setLoading(false);
      });
    return () => {
      ignore = true;
    };
  }, []);

  useEffect(() => {
    if (activeTab !== 'slots') return undefined;
    let ignore = false;
    schedulingApi.getSlots(slotFilters.start_date, slotFilters.end_date)
      .then((res) => {
        if (!ignore) setSlots(res);
      })
      .catch(() => {
        if (!ignore) toast.error('Failed to load slots');
      });
    return () => {
      ignore = true;
    };
  }, [activeTab, slotFilters.start_date, slotFilters.end_date]);

  useLiveRefresh({
    enabled: activeTab === 'slots',
    onRefresh: () => fetchSlots({ silent: true }),
    intervalMs: 15000,
    notificationTypes: SLOT_SYNC_EVENTS,
  });



  const handleDeleteSlot = async (slotId) => {
    if (deletingSlotId === slotId) return;
    setDeletingSlotId(slotId);
    try {
      await schedulingApi.deleteSlot(slotId);
      toast.success('Slot removed');
      fetchSlots();
    } catch (error) {
      const detail = error.response?.data?.detail;
      const msg = Array.isArray(detail) ? detail[0] : detail;
      toast.error(msg || 'Failed to remove slot');
      if (error.response?.status === 404) {
        fetchSlots();
      }
    } finally {
      setDeletingSlotId(null);
    }
  };

  // --- Configuration Handlers ---
  const handleUpdateDuration = async (e) => {
    const newDuration = parseInt(e.target.value);
    try {
      await schedulingApi.updateSettings({ session_duration: newDuration });
      setSettings({ session_duration: newDuration });
      toast.success('Session duration updated');
    } catch {
      toast.error('Failed to update duration');
    }
  };

  const handleAddAvailability = async (e) => {
    e.preventDefault();

    const availabilityData = {
      day_of_week: newAvail.day_of_week,
      start_time: convertTo24Hour(startHour, startMinute, startPeriod),
      end_time: convertTo24Hour(endHour, endMinute, endPeriod),
    };

    try {
      const res = await schedulingApi.createAvailability(availabilityData);

      setAvailabilities(prev =>
        [...prev, res].sort(
          (a, b) =>
            a.day_of_week - b.day_of_week ||
            a.start_time.localeCompare(b.start_time)
        )
      );

      toast.success('Availability added');
    } catch (error) {
      const msg =
        error.response?.data?.non_field_errors?.[0] ||
        error.response?.data?.detail ||
        'Failed to add availability. Check for overlaps.';

      toast.error(msg);
    }
  };

  const handleDeleteAvailability = async (id) => {
    try {
      await schedulingApi.deleteAvailability(id);
      setAvailabilities(prev => prev.filter(a => a.id !== id));
      toast.success('Availability removed');
      fetchSlots();
    } catch {
      toast.error('Failed to remove availability');
    }
  };

  const handleAddBlockedDate = async (e) => {
    e.preventDefault();
    try {
      const res = await schedulingApi.createBlockedDate(newBlocked);
      setBlockedDates(prev => [res.blocked_date, ...prev]);
      toast.success(`Date blocked. ${res.slots_affected} slots were automatically blocked.`);
      setNewBlocked({ date: '', reason: '' });
      fetchSlots();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to block date');
    }
  };

  const handleDeleteBlockedDate = async (id) => {
    try {
      await schedulingApi.deleteBlockedDate(id);
      setBlockedDates(prev => prev.filter(b => b.id !== id));
      toast.success('Date unblocked. Slots have been restored.');
      fetchSlots();
    } catch {
      toast.error('Failed to unblock date');
    }
  };

  // --- Slot Handlers ---
  const handleGenerateSlots = async (e) => {
    e.preventDefault();
    setIsGenerating(true);
    try {
      const res = await schedulingApi.generateSlots(genRange);
      toast.success(res.message);
      fetchSlots();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to generate slots');
    } finally {
      setIsGenerating(false);
    }
  };

  const handleToggleSlotBlock = async (slot) => {
    try {
      if (slot.status === 'AVAILABLE') {
        await schedulingApi.blockSlot(slot.id);
        toast.success('Slot blocked');
      } else if (slot.status === 'BLOCKED') {
        await schedulingApi.unblockSlot(slot.id);
        toast.success('Slot unblocked');
      }
      fetchSlots();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to toggle slot');
    }
  };

  if (loading) {
    return <div className="flex justify-center py-20"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  // Group slots by date for rendering
  const slotsByDate = slots.reduce((acc, slot) => {
    if (!acc[slot.date]) acc[slot.date] = [];
    acc[slot.date].push(slot);
    return acc;
  }, {});

  return (
    <div className="space-y-6 max-w-6xl mx-auto px-2 sm:px-4 lg:px-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Clock className="w-6 h-6 text-primary" />
            Scheduling & Availability
          </h1>
          <p className="text-sm text-gray-400 mt-1"> Configure your weekly availability and generate bookable training slots.</p>
        </div>
      </div>


      {/* Tabs */}
      <div className="border-b border-border">
        <div className="flex gap-6">
          <button
            onClick={() => setActiveTab('slots')}
            className={cn("flex items-center pb-3 text-sm font-medium transition-colors border-b-2", activeTab === 'slots' ? "border-primary text-primary" : "border-transparent text-gray-400 hover:text-white")}
          >
            <Calendar className="w-4 h-4 mr-2" /> Bookable Slots ({slots.length})
          </button>
          <button
            onClick={() => setActiveTab('configuration')}
            className={cn("flex items-center pb-3 text-sm font-medium transition-colors border-b-2", activeTab === 'configuration' ? "border-primary text-primary" : "border-transparent text-gray-400 hover:text-white")}
          >
            <Settings2 className="w-4 h-4 mr-2" /> Weekly Templates & Rules
          </button>
        </div>
      </div>

      {/* --- BOOKABLE SLOTS TAB --- */}
      {activeTab === 'slots' && (
        <div className="space-y-6">

          {/* Slot Filters & Batch Generator */}
          <div className="bg-card border border-border rounded-xl p-4 sm:p-5 flex flex-col md:flex-row gap-6 justify-between items-start md:items-end">

            {/* View Filter */}
            <div className="w-full md:flex-1">
              <label className="block text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Filter View Dates</label>
              <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 sm:gap-3">
                <input
                  type="date"
                  value={slotFilters.start_date}
                  onChange={e => setSlotFilters({ ...slotFilters, start_date: e.target.value })}
                  className="flex-1 min-w-[130px] bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
                <span className="text-gray-500 text-xs sm:text-sm">to</span>
                <input
                  type="date"
                  value={slotFilters.end_date}
                  onChange={e => setSlotFilters({ ...slotFilters, end_date: e.target.value })}
                  className="flex-1 min-w-[130px] bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
              </div>
            </div>

            {/* Batch Generator */}
            <div className="w-full md:flex-1 border-t md:border-t-0 md:border-l border-border pt-4 md:pt-0 md:pl-6">
              <label className="block text-xs font-bold text-gray-400 uppercase tracking-wider mb-2">Batch Generate from Weekly Template</label>
              <form onSubmit={handleGenerateSlots} className="flex flex-wrap sm:flex-nowrap items-center gap-2 sm:gap-3">
                <input
                  type="date"
                  required
                  value={genRange.start_date}
                  onChange={e => setGenRange({ ...genRange, start_date: e.target.value })}
                  className="flex-1 min-w-[120px] bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
                <span className="text-gray-500 text-xs sm:text-sm">-</span>
                <input
                  type="date"
                  required
                  value={genRange.end_date}
                  onChange={e => setGenRange({ ...genRange, end_date: e.target.value })}
                  className="flex-1 min-w-[120px] bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
                <button
                  type="submit"
                  disabled={isGenerating}
                  className="w-full sm:w-auto bg-primary/20 hover:bg-primary/30 text-primary border border-primary/30 disabled:opacity-50 disabled:cursor-not-allowed px-4 py-2 rounded-lg text-sm font-bold flex items-center justify-center gap-2 whitespace-nowrap transition-colors"
                >
                  {isGenerating && (
                    <div className="w-4 h-4 border-2 border-primary border-t-transparent rounded-full animate-spin"></div>
                  )}
                  Generate
                </button>
              </form>
            </div>
          </div>

          {/* Slots List */}
          {Object.keys(slotsByDate).length === 0 ? (
            <div className="bg-card border border-border rounded-xl p-12 text-center">
              <Calendar className="w-12 h-12 text-gray-600 mx-auto mb-4" />
              <h3 className="text-lg font-bold text-white mb-2">No Slots Scheduled Yet</h3>
              <p className="text-gray-400">
                Configure your weekly availability and generate slots for your preferred date range.
              </p>
            </div>
          ) : (
            <div className="space-y-6">
              {Object.keys(slotsByDate).sort().map(dateStr => (
                <div key={dateStr} className="bg-card border border-border rounded-xl overflow-hidden">
                  <div className="bg-background/50 px-5 py-3 border-b border-border flex justify-between items-center">
                    <h3 className="text-white font-bold">{new Date(`${dateStr}T00:00:00`).toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}</h3>
                    <span className="text-xs font-medium text-gray-400 bg-gray-800 px-2.5 py-1 rounded-full">{slotsByDate[dateStr].length} slots</span>
                  </div>
                  <div className="p-5 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
                    {slotsByDate[dateStr].map(slot => {
                      const isPast = isSlotPast(slot.date, slot.end_time, slot.start_time);
                      const isCompleted = slot.status === 'BOOKED' && slot.session_status === 'COMPLETED';
                      const isActiveBooked = slot.status === 'BOOKED' && !isCompleted;
                      return (
                        <div
                          key={slot.id}
                          className={cn(
                            "border rounded-lg p-4 transition-all relative group overflow-hidden",
                            isCompleted ? "bg-emerald-500/10 border-emerald-500/30" :
                              isActiveBooked ? "bg-primary/10 border-primary/30" :
                                isPast ? "bg-card/30 border-border/40 opacity-40" :
                                  slot.status === 'AVAILABLE' ? "bg-background border-border hover:border-primary/50" :
                                    "bg-red-500/5 border-red-500/20 opacity-75"
                          )}
                        >
                          <div className={cn("text-sm font-bold mb-1", isPast && slot.status !== 'BOOKED' ? "text-gray-400 line-through" : "text-white")}>
                            {formatTime12Hour(slot.start_time.slice(0, 5))} — {formatTime12Hour(slot.end_time.slice(0, 5))}
                          </div>

                          <div className="flex items-center justify-between mt-3">
                            <span className={cn(
                              "text-xs font-bold uppercase flex items-center gap-1",
                              isCompleted ? "text-emerald-400" :
                                isActiveBooked ? "text-primary" :
                                  isPast ? "text-gray-500" :
                                    slot.status === 'AVAILABLE' ? "text-green-500" :
                                      "text-red-500"
                            )}>
                              {isCompleted && <span className="flex items-center gap-1 text-emerald-400"><CheckCircle2 className="w-3 h-3" /> COMPLETED</span>}
                              {isActiveBooked && isPast && <span className="flex items-center gap-1 text-gray-400"><Lock className="w-3 h-3 text-gray-400" /> BOOKED (PAST)</span>}
                              {isActiveBooked && !isPast && <span className="flex items-center gap-1 text-primary"><Lock className="w-3 h-3" /> BOOKED</span>}
                              {slot.status !== 'BOOKED' && isPast && <span className="flex items-center gap-1"><Clock className="w-3 h-3" /> PASSED</span>}
                              {slot.status === 'AVAILABLE' && !isPast && <span className="flex items-center gap-1"><CheckCircle2 className="w-3 h-3" /> AVAILABLE</span>}
                              {slot.status === 'BLOCKED' && !isPast && <span className="flex items-center gap-1"><ShieldAlert className="w-3 h-3" /> BLOCKED</span>}
                            </span>

                            {/* Action Buttons */}
                            {slot.status !== 'BOOKED' && (
                              <div className="flex items-center gap-1">
                                {!isPast && (
                                  <button
                                    onClick={() => handleToggleSlotBlock(slot)}
                                    className="text-gray-400 hover:text-white transition-colors p-1"
                                    title={slot.status === 'AVAILABLE' ? 'Block Slot' : 'Unblock Slot'}
                                  >
                                    {slot.status === 'AVAILABLE' ? <Lock className="w-3.5 h-3.5" /> : <Unlock className="w-3.5 h-3.5" />}
                                  </button>
                                )}
                                <button
                                  onClick={() => handleDeleteSlot(slot.id)}
                                  disabled={deletingSlotId === slot.id}
                                  className="text-gray-400 hover:text-red-400 disabled:opacity-40 transition-colors p-1"
                                  title="Delete Slot"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}

        </div>
      )}

      {/* --- CONFIGURATION TAB --- */}
      {activeTab === 'configuration' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Left Column */}
          <div className="space-y-6">

            {/* Session Duration */}
            <div className="bg-card border border-border rounded-xl p-6">
              <h3 className="text-lg font-bold text-white mb-4">Default Slot Duration</h3>
              <p className="text-sm text-gray-400 mb-4">Standard slot duration applied when creating slots or generating weekly availability windows.</p>
              <select
                value={settings.session_duration}
                onChange={handleUpdateDuration}
                className="w-full bg-background border border-border rounded-lg px-4 py-3 text-white focus:border-primary focus:outline-none"
              >
                <option value={30}>30 Minutes</option>
                <option value={45}>45 Minutes</option>
                <option value={60}>60 Minutes</option>
                <option value={90}>90 Minutes</option>
              </select>
            </div>

            {/* Blocked Dates */}
            <div className="bg-card border border-border rounded-xl p-6">
              <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2"><ShieldAlert className="w-5 h-5 text-red-400" /> Blocked Dates</h3>
              <p className="text-sm text-gray-400 mb-4">Need a day off? Blocking a date will instantly remove all available slots on that day.</p>

              <form onSubmit={handleAddBlockedDate} className="flex gap-2 mb-6">
                <input
                  type="date"
                  required
                  value={newBlocked.date}
                  onChange={(e) => setNewBlocked({ ...newBlocked, date: e.target.value })}
                  className="bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
                <input
                  type="text"
                  placeholder="Reason (optional)"
                  value={newBlocked.reason}
                  onChange={(e) => setNewBlocked({ ...newBlocked, reason: e.target.value })}
                  className="flex-1 bg-background border border-border rounded-lg px-3 py-2 text-white focus:border-primary focus:outline-none text-sm"
                />
                <button type="submit" className="bg-red-500/20 text-red-500 hover:bg-red-500/30 px-4 py-2 rounded-lg text-sm font-bold transition-colors">
                  Block
                </button>
              </form>

              <div className="space-y-2">
                {blockedDates.map(bd => (
                  <div key={bd.id} className="flex items-center justify-between bg-background/50 border border-border rounded-lg p-3">
                    <div>
                      <div className="text-white font-medium text-sm">{bd.date}</div>
                      {bd.reason && <div className="text-xs text-gray-500">{bd.reason}</div>}
                    </div>
                    <button onClick={() => handleDeleteBlockedDate(bd.id)} className="text-gray-500 hover:text-red-400 transition-colors p-1">
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}
                {blockedDates.length === 0 && <p className="text-sm text-gray-500 text-center py-2">No blocked dates.</p>}
              </div>
            </div>

          </div>

          {/* Right Column - Recurring Availability */}
          <div className="bg-card border border-border rounded-xl p-6">
            <h3 className="text-lg font-bold text-white mb-4">Weekly Availability Template</h3>
            <p className="text-sm text-gray-400 mb-6">Set your standard working hours used when generating recurring slots.</p>

            <form
              onSubmit={handleAddAvailability}
              className="flex flex-col gap-5 mb-8 bg-background/50 p-5 sm:p-6 rounded-xl border border-border"
            >
              <h4 className="text-sm font-bold text-white">
                Add Recurring Window
              </h4>

              {/* Day */}
              <div>
                <label className="text-xs text-gray-400 block mb-2">Day</label>
                <select
                  value={newAvail.day_of_week}
                  onChange={(e) =>
                    setNewAvail({
                      ...newAvail,
                      day_of_week: parseInt(e.target.value),
                    })
                  }
                  className="w-full bg-background border border-border rounded-lg px-4 py-3 text-white focus:border-primary focus:outline-none"
                >
                  {DAYS.map((day, idx) => (
                    <option key={idx} value={idx}>
                      {day}
                    </option>
                  ))}
                </select>
              </div>

              {/* From */}
              <div>
                <label className="text-xs text-gray-400 block mb-2">From</label>

                <div className="grid grid-cols-3 gap-3">
                  <select
                    value={startHour}
                    onChange={(e) => setStartHour(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    {Array.from({ length: 12 }, (_, i) =>
                      String(i + 1).padStart(2, '0')
                    ).map((h) => (
                      <option key={h} value={h}>{h}</option>
                    ))}
                  </select>

                  <select
                    value={startMinute}
                    onChange={(e) => setStartMinute(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    {Array.from({ length: 60 }, (_, i) =>
                      String(i).padStart(2, '0')
                    ).map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>

                  <select
                    value={startPeriod}
                    onChange={(e) => setStartPeriod(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    <option value="AM">AM</option>
                    <option value="PM">PM</option>
                  </select>
                </div>
              </div>

              {/* To */}
              <div>
                <label className="text-xs text-gray-400 block mb-2">To</label>

                <div className="grid grid-cols-3 gap-3">
                  <select
                    value={endHour}
                    onChange={(e) => setEndHour(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    {Array.from({ length: 12 }, (_, i) =>
                      String(i + 1).padStart(2, '0')
                    ).map((h) => (
                      <option key={h} value={h}>{h}</option>
                    ))}
                  </select>

                  <select
                    value={endMinute}
                    onChange={(e) => setEndMinute(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    {Array.from({ length: 60 }, (_, i) =>
                      String(i).padStart(2, '0')
                    ).map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>

                  <select
                    value={endPeriod}
                    onChange={(e) => setEndPeriod(e.target.value)}
                    className="w-full min-w-0 bg-background border border-border rounded-lg px-3 py-3 text-white focus:border-primary focus:outline-none"
                  >
                    <option value="AM">AM</option>
                    <option value="PM">PM</option>
                  </select>
                </div>
              </div>

              <button
                type="submit"
                className="w-full bg-primary hover:bg-primary/90 text-background py-3 rounded-lg text-sm font-bold transition-all shadow-md shadow-primary/20"
              >
                + Add Weekly Window
              </button>
            </form>

            <div className="space-y-4">
              {DAYS.map((day, dayIdx) => {
                const dayAvails = availabilities.filter(a => a.day_of_week === dayIdx);
                if (dayAvails.length === 0) return null;

                return (
                  <div key={dayIdx}>
                    <h5 className="text-sm font-bold text-gray-300 mb-2 uppercase tracking-wider">{day}</h5>
                    <div className="space-y-2">
                      {dayAvails.map(avail => (
                        <div key={avail.id} className="flex items-center justify-between bg-primary/5 border border-primary/20 rounded-lg p-3">
                          <span className="text-white text-sm font-medium">
                            {formatTime12Hour(avail.start_time.slice(0, 5))} — {formatTime12Hour(avail.end_time.slice(0, 5))}
                          </span>
                          <button onClick={() => handleDeleteAvailability(avail.id)} className="text-gray-500 hover:text-red-400 transition-colors p-1">
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )
              })}
              {availabilities.length === 0 && <p className="text-sm text-gray-500 text-center py-4">No weekly availability configured yet.</p>}
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
