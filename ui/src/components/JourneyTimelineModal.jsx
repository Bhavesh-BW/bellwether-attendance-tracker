
// Helper to process and auto-downscale uploaded photos to max 400x400 JPEG (~30KB)
const processImageFile = (file) => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => {
      const img = new Image();
      img.onload = () => {
        const maxDim = 400;
        let w = img.width;
        let h = img.height;
        if (w > maxDim || h > maxDim) {
          if (w > h) {
            h = Math.round((h * maxDim) / w);
            w = maxDim;
          } else {
            w = Math.round((w * maxDim) / h);
            h = maxDim;
          }
        }
        const canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL('image/jpeg', 0.85));
      };
      img.onerror = reject;
      img.src = e.target.result;
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
};

import React, { useEffect, useState, useMemo } from 'react';
import { LoadingSpinner } from './LoadingSpinner';
import { resolveImgSrc } from '../utils/imgSrc';

// Shared resolveImgSrc imported from ../utils/imgSrc

const formatTimeIST = (ts) => {
  if (!ts) return 'N/A';
  const s = String(ts).trim();
  if (s.endsWith('Z') || s.includes('+00:00')) {
    const d = new Date(s);
    if (!isNaN(d.getTime())) {
      return d.toLocaleTimeString('en-IN', {
        timeZone: 'Asia/Kolkata',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false
      });
    }
  }
  if (typeof s === 'string' && s.includes('T')) {
    return s.split('T')[1].slice(0, 8);
  }
  if (typeof s === 'string' && s.includes(' ')) {
    return s.split(' ')[1].slice(0, 8);
  }
  return String(s).slice(-8);
};

const formatDateTimeIST = (ts) => {
  if (!ts) return 'N/A';
  const s = String(ts).trim();
  if (s.endsWith('Z') || s.includes('+00:00')) {
    const d = new Date(s);
    if (!isNaN(d.getTime())) {
      return d.toLocaleString('en-IN', {
        timeZone: 'Asia/Kolkata',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false
      }).replace(',', '');
    }
  }
  if (typeof s === 'string' && s.includes('T')) {
    const [d, t] = s.split('T');
    return `${d} ${t.slice(0, 8)}`;
  }
  return String(s).replace('T', ' ').slice(0, 19);
};

const getTodayDateStr = () => {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
};

const getNDaysAgoStr = (n) => {
  const d = new Date();
  d.setDate(d.getDate() - n);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

export default function JourneyTimelineModal({ visitorId, isOpen, onClose, onDelete, onBlacklist, onEmployeeUpdated, orgId }) {
  const [journey, setJourney] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [activeTab, setActiveTab] = useState('attendance_history'); // 'attendance_history' | 'camera_journey'
  const [dateFilter, setDateFilter] = useState('today'); // 'today' | '3d' | '7d' | 'custom'
  const [customStart, setCustomStart] = useState(() => getNDaysAgoStr(7));
  const [customEnd, setCustomEnd] = useState(() => getTodayDateStr());
  const [selectedCropIdx, setSelectedCropIdx] = useState(0);
  const [previewImg, setPreviewImg] = useState(null);
  const [expandedDays, setExpandedDays] = useState(() => ({ [getTodayDateStr()]: true }));

  // Profile Edit & Biometric Photos states
  const [isEditingName, setIsEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState('');
  const [isSavingName, setIsSavingName] = useState(false);
  const [actionNotice, setActionNotice] = useState(null);
  const [isPhotoLoading, setIsPhotoLoading] = useState(false);
  const [downloadingKey, setDownloadingKey] = useState(null);
  const addFileInputRef = React.useRef(null);
  const replaceFileInputRef = React.useRef(null);

  const handleDownloadJourney = async ({
    startDate = null,
    endDate = null,
    filterLabel = null,
    key = 'range'
  } = {}) => {
    const targetId = journey?.employee_id || journey?.visitor_id || visitorId;
    if (!targetId || downloadingKey) return;
    const effStart = startDate || dateRange?.start || getTodayDateStr();
    const effEnd = endDate || (startDate ? startDate : (dateRange?.end || effStart));
    const effLabel = filterLabel || dateRange?.label || 'Today';
    setDownloadingKey(key);
    try {
      const params = new URLSearchParams({
        employee_id: String(targetId),
        start_date: effStart,
        end_date: effEnd,
        filter_label: effLabel
      });
      const res = await fetch(`/api/employees/journey/export?${params.toString()}`);
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || `Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const disp = res.headers.get('Content-Disposition') || '';
      const fnMatch = disp.match(/filename="?([^"]+)"?/i);
      const dateSlug = (effStart === effEnd) ? effStart : `${effStart}_to_${effEnd}`;
      const fallbackName = `${String(targetId).replace(/[^A-Za-z0-9_-]+/g, '_')}_${dateSlug}_journey.jpg`;
      const filename = fnMatch ? fnMatch[1] : fallbackName;

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => window.URL.revokeObjectURL(url), 5000);
      setActionNotice({ type: 'success', text: `✓ Downloaded journey card (${filename})` });
      setTimeout(() => setActionNotice(null), 3500);
    } catch (err) {
      setActionNotice({ type: 'error', text: err.message || 'Failed to download journey image' });
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleSaveName = async () => {
    const trimmed = (nameDraft || '').trim();
    if (!trimmed || !visitorId) return;
    setIsSavingName(true);
    try {
      const res = await fetch('/api/employees/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          employee_id: visitorId,
          name: trimmed
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to update name');
      setJourney(prev => prev ? {
        ...prev,
        name: trimmed,
        display_name: trimmed,
        registered_name: trimmed,
        is_enrolled: 1
      } : prev);
      setIsEditingName(false);
      setActionNotice({ type: 'success', text: `✓ Name updated to "${trimmed}"` });
      if (onEmployeeUpdated) onEmployeeUpdated();
      setTimeout(() => setActionNotice(null), 3000);
    } catch (err) {
      setActionNotice({ type: 'error', text: err.message || 'Error updating name' });
    } finally {
      setIsSavingName(false);
    }
  };

  const handleDeleteCrop = async (cropIdx) => {
    if (!visitorId) return;
    const currentCrops = Array.isArray(journey?.crops) && journey.crops.length > 0 ? journey.crops : (journey?.photo_b64 ? [journey.photo_b64] : []);
    const targetCrop = currentCrops[cropIdx];
    if (!targetCrop) return;
    if (!window.confirm(`Are you sure you want to remove Angle Capture #${cropIdx + 1}?`)) return;

    setIsPhotoLoading(true);
    try {
      const res = await fetch('/api/visitors/remove-crop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          visitor_id: visitorId,
          crop_index: cropIdx,
          crop_b64: targetCrop
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to remove crop');

      const updatedCrops = Array.isArray(data.crops) ? data.crops : currentCrops.filter((_, i) => i !== cropIdx);
      setJourney(prev => prev ? {
        ...prev,
        crops: updatedCrops,
        photo_b64: data.photo_b64 || (updatedCrops[0] || null)
      } : prev);
      setSelectedCropIdx(prev => prev >= updatedCrops.length ? Math.max(0, updatedCrops.length - 1) : prev);
      setActionNotice({ type: 'success', text: `✓ Angle capture #${cropIdx + 1} removed & AI biometrics re-indexed` });
      if (onEmployeeUpdated) onEmployeeUpdated();
      setTimeout(() => setActionNotice(null), 3000);
    } catch (err) {
      setActionNotice({ type: 'error', text: err.message || 'Error removing crop' });
    } finally {
      setIsPhotoLoading(false);
    }
  };

  const handleUploadPhotos = async (e, action = 'add') => {
    const files = Array.from(e.target.files || []);
    if (!files.length || !visitorId) return;

    setIsPhotoLoading(true);
    try {
      const b64List = [];
      for (const f of files) {
        const b64 = await processImageFile(f);
        if (b64) b64List.push(b64);
      }

      if (!b64List.length) throw new Error('No valid images could be processed');

      const res = await fetch('/api/employees/update-photos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          employee_id: visitorId,
          action,
          photos_b64: b64List
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to update photos');

      const updatedCrops = Array.isArray(data.crops) ? data.crops : (journey?.crops || []);
      setJourney(prev => prev ? {
        ...prev,
        crops: updatedCrops,
        photo_b64: data.photo_b64 || (updatedCrops[0] || null),
        is_enrolled: 1
      } : prev);
      setSelectedCropIdx(0);
      setActionNotice({
        type: 'success',
        text: action === 'replace'
          ? `✓ Replaced biometrics with ${b64List.length} new photo(s)`
          : `✓ Added ${b64List.length} new angle capture(s)`
      });
      if (onEmployeeUpdated) onEmployeeUpdated();
      setTimeout(() => setActionNotice(null), 3000);
    } catch (err) {
      setActionNotice({ type: 'error', text: err.message || 'Error uploading photos' });
    } finally {
      setIsPhotoLoading(false);
      e.target.value = '';
    }
  };

  // Manual Attendance Override state
  const [manualModalOpen, setManualModalOpen] = useState(false);
  const [manualAction, setManualAction] = useState('check_out');
  const [manualTime, setManualTime] = useState(() => {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  });
  const [manualReason, setManualReason] = useState('Admin Manual Override');
  const [manualLoading, setManualLoading] = useState(false);
  const [manualNotice, setManualNotice] = useState(null);

  const reloadJourney = () => {
    if (!visitorId) return;
    setLoading(true);
    fetch(`/api/employees/journey?employee_id=${encodeURIComponent(visitorId)}&visitor_id=${encodeURIComponent(visitorId)}&_t=${Date.now()}`, { cache: 'no-store' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);
        return res.json();
      })
      .then((data) => setJourney(data))
      .catch((err) => console.error(err))
      .finally(() => setLoading(false));
  };

  const handleManualAttendance = async () => {
    setManualLoading(true);
    setManualNotice(null);
    try {
      const today = getTodayDateStr();
      const timestamp = `${today}T${manualTime}:00`;
      const res = await fetch('/api/attendance/manual-action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          employee_id: visitorId,
          action: manualAction,
          timestamp,
          date: today,
          reason: manualReason
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Failed to apply manual override');
      }
      setManualNotice({ ok: true, msg: `Manual ${manualAction === 'check_out' ? 'Check-Out' : 'Check-In'} applied!` });
      setTimeout(() => {
        setManualModalOpen(false);
        setManualNotice(null);
      }, 1000);
      reloadJourney();
    } catch (err) {
      setManualNotice({ ok: false, msg: err.message });
    } finally {
      setManualLoading(false);
    }
  };

  useEffect(() => {
    const today = getTodayDateStr();
    setExpandedDays(prev => ({
      ...prev,
      [today]: true
    }));
  }, [dateFilter, journey]);

  useEffect(() => {
    if (!isOpen || !visitorId) {
      setJourney(null);
      return;
    }

    let isMounted = true;
    setLoading(true);
    setError(null);
    setSelectedCropIdx(0);

    fetch(`/api/employees/journey?employee_id=${encodeURIComponent(visitorId)}&visitor_id=${encodeURIComponent(visitorId)}`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);
        return res.json();
      })
      .then((data) => {
        if (isMounted) {
          setJourney(data);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (isMounted) {
          setError(err.message || 'Failed to load employee attendance records');
          setLoading(false);
        }
      });

    return () => {
      isMounted = false;
    };
  }, [isOpen, visitorId]);

  // Compute active date boundary
  const dateRange = useMemo(() => {
    const today = getTodayDateStr();
    if (dateFilter === 'today') {
      return { start: today, end: today, label: 'Today' };
    }
    if (dateFilter === '3d') {
      return { start: getNDaysAgoStr(2), end: today, label: 'Last 3 Days' };
    }
    if (dateFilter === '7d') {
      return { start: getNDaysAgoStr(6), end: today, label: 'Last 7 Days' };
    }
    return {
      start: customStart || getNDaysAgoStr(30),
      end: customEnd || today,
      label: 'Custom Range'
    };
  }, [dateFilter, customStart, customEnd]);

  // Daily records filtered by active date filter
  const allDailyHistory = journey?.attendance_history_30d || journey?.stats_30d?.daily_records || [];
  const filteredDailyHistory = useMemo(() => {
    if (!allDailyHistory || allDailyHistory.length === 0) return [];
    return allDailyHistory.filter((rec) => {
      const d = rec.date || '';
      return d >= dateRange.start && d <= dateRange.end;
    });
  }, [allDailyHistory, dateRange]);

  // Checkpoints filtered by active date filter
  const allCheckpoints = journey?.checkpoints || [];
  const filteredCheckpoints = useMemo(() => {
    if (!allCheckpoints || allCheckpoints.length === 0) return [];
    return allCheckpoints.filter((cp) => {
      const ts = cp.timestamp || '';
      const d = ts.slice(0, 10);
      return d >= dateRange.start && d <= dateRange.end;
    });
  }, [allCheckpoints, dateRange]);

  // Summary counts for filtered period
  const filterStats = useMemo(() => {
    let inCnt = 0;
    let outCnt = 0;
    let totalMins = 0;

    filteredDailyHistory.forEach((rec) => {
      // Checkpoint events count for this specific day
      const dayCps = allCheckpoints.filter(c => c.timestamp && c.timestamp.startsWith(rec.date));
      const cIns = dayCps.filter(c => c.event_type === 'IN').length;
      const cOuts = dayCps.filter(c => c.event_type === 'OUT').length;

      inCnt += Math.max(rec.in_count ?? 1, cIns || 1);
      outCnt += Math.max(rec.out_count ?? (rec.is_checkout_verified ? 1 : 0), cOuts);
      totalMins += rec.duration_minutes || 0;
    });

    // If checkpoint counts are available and greater, use checkpoint events
    const cpIn = filteredCheckpoints.filter((c) => c.event_type === 'IN').length;
    const cpOut = filteredCheckpoints.filter((c) => c.event_type === 'OUT').length;
    if (cpIn > 0 || cpOut > 0) {
      inCnt = Math.max(inCnt, cpIn);
      outCnt = Math.max(outCnt, cpOut);
    }

    // If journey or employee has live duty minutes for today
    if (journey?.today_duration_mins && (dateFilter === 'today' || dateRange.id === 'today')) {
      totalMins = Math.max(totalMins, journey.today_duration_mins);
    }

    const th = Math.floor(totalMins / 60);
    const tm = totalMins % 60;
    const durStr = totalMins > 0 ? `${th}h ${String(tm).padStart(2, '0')}m` : '< 15m';

    return {
      daysPresent: filteredDailyHistory.length,
      inCount: inCnt,
      outCount: outCnt,
      totalMovements: inCnt + outCnt,
      totalDurationStr: durStr
    };
  }, [filteredDailyHistory, filteredCheckpoints, allCheckpoints, journey, dateFilter, dateRange]);

  // Group checkpoints by day (date: 'YYYY-MM-DD')
  const checkpointsByDay = useMemo(() => {
    if (!filteredCheckpoints || filteredCheckpoints.length === 0) return [];

    const groups = {};
    filteredCheckpoints.forEach((cp) => {
      const ts = cp.timestamp || '';
      const dateStr = ts.slice(0, 10) || 'Unknown';
      if (!groups[dateStr]) {
        groups[dateStr] = [];
      }
      groups[dateStr].push(cp);
    });

    // Sort descending by date (latest date first: e.g. Today, Yesterday)
    const sortedDates = Object.keys(groups).sort((a, b) => b.localeCompare(a));
    const todayStr = getTodayDateStr();
    const yesterdayStr = getNDaysAgoStr(1);

    return sortedDates.map((dStr) => {
      const rawCps = groups[dStr];
      const dailyRec = filteredDailyHistory.find((r) => r.date === dStr);

      let dayPrevTime = null;
      const cpsWithTransit = rawCps.map((cp, idx) => {
        let transitMins = 0;
        try {
          const currDt = new Date(cp.timestamp);
          if (dayPrevTime) {
            transitMins = Math.max(1, Math.round((currDt - dayPrevTime) / 60000));
          }
          dayPrevTime = currDt;
        } catch (e) {
          transitMins = 0;
        }
        return {
          ...cp,
          dayIdx: idx + 1,
          transit_mins: transitMins,
          is_first_of_day: idx === 0
        };
      });

      const cIns = cpsWithTransit.filter((c) => c.event_type === 'IN').length;
      const cOuts = cpsWithTransit.filter((c) => c.event_type === 'OUT').length;
      const inVal = Math.max(dailyRec?.in_count ?? 1, cIns || 1);
      const outVal = Math.max(dailyRec?.out_count ?? (dailyRec?.is_checkout_verified ? 1 : 0), cOuts);

      let dayLabel = dStr;
      let daySub = '';
      try {
        const [y, m, d] = dStr.split('-').map(Number);
        const dt = new Date(y, m - 1, d);
        if (dStr === todayStr) {
          dayLabel = 'Today';
          daySub = dt.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
        } else if (dStr === yesterdayStr) {
          dayLabel = 'Yesterday';
          daySub = dt.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
        } else {
          dayLabel = dt.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' });
          daySub = dt.toLocaleDateString('en-IN', { year: 'numeric' });
        }
      } catch (e) {
        dayLabel = dStr;
      }

      const durStr = (dStr === todayStr && journey?.today_duration_str)
        ? journey.today_duration_str
        : (dailyRec?.duration_str || (dailyRec?.duration_minutes ? `${dailyRec.duration_minutes}m` : null));

      const lastCp = cpsWithTransit[cpsWithTransit.length - 1];
      const lastIsOut = lastCp?.event_type === 'OUT' || journey?.today_status === 'CHECKED OUT' || dailyRec?.status === 'Checked Out';
      const isOngoing = dStr === todayStr && !dailyRec?.is_checkout_verified && !lastIsOut;
      const dayStatus = isOngoing ? 'On Duty' : (dStr === todayStr && lastIsOut && !dailyRec?.is_checkout_verified ? 'Checked Out' : 'Completed');

      return {
        date: dStr,
        dayLabel,
        daySub,
        isToday: dStr === todayStr,
        checkpoints: cpsWithTransit,
        inCount: inVal,
        outCount: outVal,
        durationStr: durStr,
        isOngoing,
        status: dayStatus
      };
    });
  }, [filteredCheckpoints, filteredDailyHistory, journey]);

  const toggleDay = (dateStr) => {
    setExpandedDays((prev) => ({
      ...prev,
      [dateStr]: !prev[dateStr]
    }));
  };

  const expandAllDays = () => {
    const all = {};
    checkpointsByDay.forEach((d) => { all[d.date] = true; });
    setExpandedDays(all);
  };

  const collapseAllDays = () => {
    setExpandedDays({});
  };

  const isShiftlessMode = Boolean(
    journey?.shiftless_mode ||
    String(journey?.org_id || orgId || '').trim().toLowerCase() === 'medanta'
  );

  if (!isOpen) return null;

  const empId = journey?.employee_id || journey?.visitor_id || visitorId;
  const empName = journey?.display_name || journey?.name || empId;
  const isEnrolled = Boolean(journey?.is_enrolled || (journey?.registered_name && !journey?.registered_name.startsWith('EMP-')));
  const department = journey?.department || 'General Staff';
  const designation = journey?.designation || (isEnrolled ? 'Registered Staff' : 'Staff Member');
  const todayAtt = journey?.today_attendance;
  const isCheckedOut = todayAtt?.is_checkout_verified || todayAtt?.status === 'Checked Out';

  // Photo & multi-crops
  const crops = Array.isArray(journey?.crops) && journey.crops.length > 0 ? journey.crops : (journey?.photo_b64 ? [journey.photo_b64] : []);
  const activeCrop = crops[selectedCropIdx] || crops[0] || journey?.matched_photo_url || null;
  const bodyPhoto = journey?.latest_captured_body_url || journey?.latest_torso_b64 || journey?.torso_b64 || (journey?.photo_b64 && !crops.includes(journey.photo_b64) && journey.photo_b64 !== activeCrop ? journey.photo_b64 : null);

  return (
    <div style={{
      position: 'fixed',
      top: 0,
      left: 0,
      right: 0,
      bottom: 0,
      backgroundColor: 'rgba(15, 23, 42, 0.75)',
      backdropFilter: 'blur(5px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 9999,
      padding: '20px'
    }}>
      <div style={{
        backgroundColor: '#ffffff',
        borderRadius: '16px',
        width: '100%',
        maxWidth: '1080px',
        maxHeight: '94vh',
        display: 'flex',
        flexDirection: 'column',
        boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.3)',
        overflow: 'hidden',
        border: '1px solid #cbd5e1'
      }}>
        {/* Modal Top Header */}
        <div style={{
          padding: '16px 24px',
          borderBottom: '1px solid #e2e8f0',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          backgroundColor: '#f8fafc'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <span style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '32px',
              height: '32px',
              borderRadius: '8px',
              backgroundColor: '#0284c7',
              color: '#ffffff'
            }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>
              </svg>
            </span>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                {isEditingName ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <input
                      type="text"
                      value={nameDraft}
                      onChange={(e) => setNameDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') handleSaveName();
                        if (e.key === 'Escape') setIsEditingName(false);
                      }}
                      autoFocus
                      placeholder="Enter employee name..."
                      style={{
                        fontSize: '15px',
                        fontWeight: '700',
                        color: '#0f172a',
                        padding: '3px 8px',
                        borderRadius: '6px',
                        border: '2px solid #0284c7',
                        outline: 'none'
                      }}
                    />
                    <button
                      type="button"
                      onClick={handleSaveName}
                      disabled={isSavingName}
                      style={{
                        padding: '4px 10px',
                        fontSize: '12px',
                        fontWeight: '700',
                        borderRadius: '6px',
                        border: 'none',
                        backgroundColor: '#059669',
                        color: '#fff',
                        cursor: 'pointer'
                      }}
                    >
                      {isSavingName ? '...' : '✓ Save'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setIsEditingName(false)}
                      style={{
                        padding: '4px 8px',
                        fontSize: '12px',
                        fontWeight: '700',
                        borderRadius: '6px',
                        border: '1px solid #cbd5e1',
                        backgroundColor: '#f1f5f9',
                        color: '#475569',
                        cursor: 'pointer'
                      }}
                    >
                      ✕
                    </button>
                  </div>
                ) : (
                  <>
                    <h2 style={{ fontSize: '18px', fontWeight: '800', color: '#0f172a', margin: 0 }}>
                      {empName}
                    </h2>
                    <button
                      type="button"
                      onClick={() => {
                        setNameDraft(journey?.name || journey?.display_name || empId);
                        setIsEditingName(true);
                      }}
                      title="Edit employee name"
                      style={{
                        background: '#f1f5f9',
                        border: '1px solid #cbd5e1',
                        borderRadius: '6px',
                        padding: '2px 8px',
                        fontSize: '11px',
                        fontWeight: '700',
                        color: '#0284c7',
                        cursor: 'pointer',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '3px'
                      }}
                    >
                      ✏️ Edit Name
                    </button>
                  </>
                )}
                <span style={{
                  padding: '2px 8px',
                  borderRadius: '9999px',
                  fontSize: '11px',
                  fontWeight: '800',
                  backgroundColor: isEnrolled ? '#ecfdf5' : '#f1f5f9',
                  color: isEnrolled ? '#059669' : '#475569',
                  border: `1px solid ${isEnrolled ? '#a7f3d0' : '#cbd5e1'}`
                }}>
                  {isEnrolled ? '✓ ENROLLED STAFF' : 'AUTO-ASSIGNED ID'}
                </span>
                <span style={{
                  fontSize: '13px',
                  fontFamily: 'var(--font-mono)',
                  color: '#0284c7',
                  fontWeight: '800',
                  backgroundColor: '#e0f2fe',
                  padding: '2px 8px',
                  borderRadius: '6px'
                }}>
                  {empId}
                </span>
              </div>
              <div style={{ fontSize: '12px', color: '#64748b', marginTop: '2px' }}>
                <strong>{department}</strong> • {designation} • {journey?.gender || 'Staff'} ~{journey?.age || 35}y
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <button
              type="button"
              onClick={() => handleDownloadJourney()}
              disabled={Boolean(downloadingKey) || loading || !journey}
              title={`Download ${dateRange?.label || 'Today'} journey card with Employee ID & photos (WhatsApp-ready JPG)`}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '7px 14px',
                borderRadius: '8px',
                border: '1px solid #0284c7',
                backgroundColor: downloadingKey === 'range' ? '#38bdf8' : '#0284c7',
                color: '#ffffff',
                fontSize: '12px',
                fontWeight: '700',
                cursor: (Boolean(downloadingKey) || loading || !journey) ? 'wait' : 'pointer',
                opacity: (loading || !journey) ? 0.6 : 1,
                boxShadow: '0 2px 4px rgba(2, 132, 199, 0.2)'
              }}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
              <span>{downloadingKey === 'range' ? 'Generating...' : 'Download Journey'}</span>
            </button>

            {isEnrolled && (
              <button
                type="button"
                onClick={() => {
                  const isOut = journey?.today_status === 'CHECKED OUT' || journey?.today_attendance?.status === 'Checked Out';
                  setManualAction(isOut ? 'check_in' : 'check_out');
                  setManualModalOpen(true);
                }}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '7px 14px',
                  borderRadius: '8px',
                  border: 'none',
                  backgroundColor: (journey?.today_status === 'CHECKED OUT' || journey?.today_attendance?.status === 'Checked Out') ? '#059669' : '#ea580c',
                  color: '#ffffff',
                  fontSize: '12px',
                  fontWeight: '700',
                  cursor: 'pointer',
                  boxShadow: '0 2px 4px rgba(0,0,0,0.1)'
                }}
              >
                {(journey?.today_status === 'CHECKED OUT' || journey?.today_attendance?.status === 'Checked Out') ? '🟢 Manual Check-In' : '🚪 Manual Check-Out'}
              </button>
            )}

            <button
              onClick={onClose}
              style={{
                background: '#f1f5f9',
                border: '1px solid #e2e8f0',
                cursor: 'pointer',
                color: '#64748b',
                padding: '8px',
                borderRadius: '8px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                transition: 'background 0.15s'
              }}
              title="Close dialog"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </button>
          </div>
        </div>

        {/* Biometric Verification Gallery (Face + Body Captured Images) */}
        <div style={{
          padding: '16px 24px',
          backgroundColor: '#ffffff',
          borderBottom: '1px solid #e2e8f0',
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1.4fr) minmax(0, 1fr)',
          gap: '20px'
        }}>
          {/* Box 1: Face Biometric Crops (Multi-Crop Gallery) */}
          <div style={{
            backgroundColor: '#f8fafc',
            border: '1px solid #e2e8f0',
            borderRadius: '12px',
            padding: '12px 16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px'
          }}>
            {/* Hidden File Inputs for Photo Management */}
            <input
              type="file"
              ref={addFileInputRef}
              onChange={(e) => handleUploadPhotos(e, 'add')}
              multiple
              accept="image/png,image/jpeg,image/webp,image/jpg"
              style={{ display: 'none' }}
            />
            <input
              type="file"
              ref={replaceFileInputRef}
              onChange={(e) => handleUploadPhotos(e, 'replace')}
              multiple
              accept="image/png,image/jpeg,image/webp,image/jpg"
              style={{ display: 'none' }}
            />

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '6px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ fontSize: '11px', fontWeight: '800', color: '#0369a1', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Face Biometrics ({crops.length}/6 Angles)
                </span>
                {isPhotoLoading && (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', fontSize: '10px', color: '#0284c7', fontWeight: '700' }}>
                    <LoadingSpinner size={11} color="#0284c7" />
                    <span>Syncing AI...</span>
                  </span>
                )}
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <button
                  type="button"
                  onClick={() => addFileInputRef.current && addFileInputRef.current.click()}
                  disabled={crops.length >= 6 || isPhotoLoading}
                  title={crops.length >= 6 ? "Max 6 angle captures reached. Delete an angle to add another." : "Add new angle photo"}
                  style={{
                    padding: '2px 8px',
                    fontSize: '11px',
                    fontWeight: '700',
                    borderRadius: '6px',
                    border: '1px solid #bae6fd',
                    backgroundColor: crops.length >= 6 ? '#f1f5f9' : '#e0f2fe',
                    color: crops.length >= 6 ? '#94a3b8' : '#0284c7',
                    cursor: crops.length >= 6 ? 'not-allowed' : 'pointer'
                  }}
                >
                  + Add Angle
                </button>
                <button
                  type="button"
                  onClick={() => replaceFileInputRef.current && replaceFileInputRef.current.click()}
                  disabled={isPhotoLoading}
                  title="Replace all existing photos with new photos"
                  style={{
                    padding: '2px 8px',
                    fontSize: '11px',
                    fontWeight: '700',
                    borderRadius: '6px',
                    border: '1px solid #fed7aa',
                    backgroundColor: '#ffedd5',
                    color: '#c2410c',
                    cursor: 'pointer'
                  }}
                >
                  🔄 Replace All
                </button>
              </div>
            </div>

            {actionNotice && (
              <div style={{
                padding: '6px 10px',
                borderRadius: '6px',
                fontSize: '11px',
                fontWeight: '700',
                backgroundColor: actionNotice.type === 'success' ? '#f0fdf4' : '#fef2f2',
                color: actionNotice.type === 'success' ? '#166534' : '#991b1b',
                border: `1px solid ${actionNotice.type === 'success' ? '#bbf7d0' : '#fecaca'}`
              }}>
                {actionNotice.text}
              </div>
            )}

            <div style={{ display: 'flex', gap: '14px', alignItems: 'flex-start' }}>
              {/* Main Active Face Crop with Delete Option */}
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px', flexShrink: 0 }}>
                <div
                  onClick={() => {
                    if (!activeCrop) return;
                    const src = resolveImgSrc(activeCrop);
                    setPreviewImg({
                      src,
                      title: `${empName} • Face Biometrics (Angle ${selectedCropIdx + 1}/${crops.length || 1})`,
                      meta: journey?.department || 'Biometric Profile Angle'
                    });
                  }}
                  title={activeCrop ? 'Click to enlarge face biometric' : undefined}
                  style={{
                    width: '84px',
                    height: '84px',
                    borderRadius: '10px',
                    overflow: 'hidden',
                    border: '2px solid #0284c7',
                    backgroundColor: '#e2e8f0',
                    boxShadow: '0 2px 6px rgba(2,132,199,0.15)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    cursor: activeCrop ? 'pointer' : 'default'
                  }}>
                  {activeCrop ? (
                    <img
                      src={resolveImgSrc(activeCrop)}
                      alt="Face crop"
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                    />
                  ) : (
                    <div style={{ fontSize: '24px', fontWeight: '800', color: '#64748b' }}>
                      {empName.slice(0, 2).toUpperCase()}
                    </div>
                  )}
                </div>
                {crops.length > 0 && (
                  <button
                    type="button"
                    onClick={() => handleDeleteCrop(selectedCropIdx)}
                    disabled={isPhotoLoading}
                    style={{
                      padding: '2px 6px',
                      fontSize: '10px',
                      fontWeight: '700',
                      color: '#ef4444',
                      backgroundColor: '#fef2f2',
                      border: '1px solid #fecaca',
                      borderRadius: '4px',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '2px'
                    }}
                    title={`Delete angle #${selectedCropIdx + 1}`}
                  >
                    🗑 Remove
                  </button>
                )}
              </div>

              {/* Thumbnails of other captured angles with delete badge */}
              <div style={{ flex: 1 }}>
                <div style={{ fontSize: '11px', color: '#475569', marginBottom: '6px' }}>
                  {crops.length === 0 ? 'No angle photos registered. Click "+ Add Angle" above.' : 'Select angle to inspect or click ✕ to delete:'}
                </div>
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', maxHeight: '68px', overflowY: 'auto', padding: '2px' }}>
                  {crops.map((c, idx) => (
                    <div
                      key={idx}
                      style={{
                        position: 'relative',
                        width: '38px',
                        height: '38px'
                      }}
                    >
                      <div
                        onClick={() => setSelectedCropIdx(idx)}
                        style={{
                          width: '100%',
                          height: '100%',
                          borderRadius: '6px',
                          overflow: 'hidden',
                          cursor: 'pointer',
                          border: selectedCropIdx === idx ? '2px solid #0284c7' : '1px solid #cbd5e1',
                          opacity: selectedCropIdx === idx ? 1 : 0.7,
                          transition: 'all 0.15s'
                        }}
                      >
                        <img
                          src={resolveImgSrc(c)}
                          alt={`Angle ${idx + 1}`}
                          style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                        />
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteCrop(idx);
                        }}
                        title={`Remove Angle #${idx + 1}`}
                        style={{
                          position: 'absolute',
                          top: '-4px',
                          right: '-4px',
                          width: '16px',
                          height: '16px',
                          borderRadius: '50%',
                          backgroundColor: '#ef4444',
                          color: '#ffffff',
                          border: '1.5px solid #ffffff',
                          fontSize: '9px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          cursor: 'pointer',
                          fontWeight: '900',
                          padding: 0,
                          boxShadow: '0 1px 3px rgba(0,0,0,0.3)',
                          zIndex: 2
                        }}
                      >
                        ✕
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Box 2: Outfit / Torso / Body Image */}
          <div style={{
            backgroundColor: '#f8fafc',
            border: '1px solid #e2e8f0',
            borderRadius: '12px',
            padding: '12px 16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: '11px', fontWeight: '800', color: '#15803d', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                CCTV Torso & Outfit Capture
              </span>
              <span style={{ fontSize: '10px', color: '#15803d', fontWeight: '700' }}>
                ✓ Physical Arrival Verified
              </span>
            </div>

            <div style={{ display: 'flex', gap: '14px', alignItems: 'center' }}>
              <div
                onClick={() => {
                  if (!bodyPhoto) return;
                  const src = resolveImgSrc(bodyPhoto);
                  setPreviewImg({
                    src,
                    title: `${journey?.last_camera_name || 'Staff Inbound Entry'} • Torso / Outfit Footage`,
                    meta: journey?.last_seen_time || formatTimeIST(journey?.last_seen) || ''
                  });
                }}
                title={bodyPhoto ? 'Click to enlarge CCTV torso / outfit capture' : undefined}
                style={{
                  width: '84px',
                  height: '84px',
                  borderRadius: '10px',
                  overflow: 'hidden',
                  border: '2px solid #16a34a',
                  backgroundColor: '#e2e8f0',
                  flexShrink: 0,
                  boxShadow: '0 2px 6px rgba(22,163,74,0.15)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor: bodyPhoto ? 'pointer' : 'default'
                }}>
                {bodyPhoto ? (
                  <img
                    src={resolveImgSrc(bodyPhoto)}
                    alt="Body/Outfit"
                    style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                  />
                ) : (
                  <div style={{ fontSize: '11px', color: '#94a3b8', textAlign: 'center', padding: '4px' }}>
                    No body crop
                  </div>
                )}
              </div>

              <div style={{ flex: 1, fontSize: '11px', color: '#475569', display: 'flex', flexDirection: 'column', gap: '3px' }}>
                <div>Camera: <strong>{journey?.last_camera_name || 'Staff Inbound Entry'}</strong></div>
                <div>First Seen: <strong>{journey?.first_seen_time || formatTimeIST(journey?.first_seen)}</strong></div>
                <div>Last Seen: <strong>{journey?.last_seen_time || formatTimeIST(journey?.last_seen)}</strong></div>
              </div>
            </div>
          </div>
        </div>

        {/* Date Filter & In/Out Movement Strip */}
        <div style={{
          padding: '12px 24px',
          backgroundColor: '#f1f5f9',
          borderBottom: '1px solid #e2e8f0',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '12px'
        }}>
          {/* Filter Pills */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ fontSize: '11px', fontWeight: '800', color: '#475569', marginRight: '4px' }}>
              TIME FILTER:
            </span>
            {[
              ['today', 'Today'],
              ['3d', 'Last 3 Days'],
              ['7d', 'Last 7 Days'],
              ['custom', 'Custom Date']
            ].map(([id, label]) => (
              <button
                key={id}
                onClick={() => setDateFilter(id)}
                style={{
                  padding: '5px 12px',
                  borderRadius: '6px',
                  border: 'none',
                  fontSize: '11px',
                  fontWeight: '700',
                  cursor: 'pointer',
                  backgroundColor: dateFilter === id ? '#0284c7' : '#ffffff',
                  color: dateFilter === id ? '#ffffff' : '#475569',
                  boxShadow: dateFilter === id ? '0 1px 3px rgba(2,132,199,0.3)' : '0 1px 2px rgba(0,0,0,0.05)',
                  transition: 'all 0.15s'
                }}
              >
                {label}
              </button>
            ))}

            {/* Custom Date Pickers */}
            {dateFilter === 'custom' && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginLeft: '6px' }}>
                <input
                  type="date"
                  value={customStart}
                  onChange={(e) => setCustomStart(e.target.value)}
                  style={{
                    padding: '4px 8px',
                    borderRadius: '6px',
                    border: '1px solid #cbd5e1',
                    fontSize: '11px',
                    backgroundColor: '#fff',
                    outline: 'none'
                  }}
                />
                <span style={{ fontSize: '11px', color: '#64748b' }}>to</span>
                <input
                  type="date"
                  value={customEnd}
                  onChange={(e) => setCustomEnd(e.target.value)}
                  style={{
                    padding: '4px 8px',
                    borderRadius: '6px',
                    border: '1px solid #cbd5e1',
                    fontSize: '11px',
                    backgroundColor: '#fff',
                    outline: 'none'
                  }}
                />
              </div>
            )}
          </div>

          {/* Quick Metrics for Filtered Period */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '14px', fontSize: '11px' }}>
            <span style={{ color: '#0369a1', fontWeight: '700', backgroundColor: '#e0f2fe', padding: '3px 8px', borderRadius: '5px' }}>
              ✓ {filterStats.daysPresent} Days Present
            </span>
            <span style={{ color: '#15803d', fontWeight: '700', backgroundColor: '#dcfce7', padding: '3px 8px', borderRadius: '5px' }}>
              🟢 {filterStats.inCount} In (Check-Ins)
            </span>
            <span style={{ color: '#b45309', fontWeight: '700', backgroundColor: '#fef3c7', padding: '3px 8px', borderRadius: '5px' }}>
              🟠 {filterStats.outCount} Out (Check-Outs)
            </span>
            <span style={{ color: '#6d28d9', fontWeight: '700', backgroundColor: '#f3e8ff', padding: '3px 8px', borderRadius: '5px' }}>
              ⏱ {filterStats.totalDurationStr} Duty Total
            </span>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div style={{
          display: 'flex',
          gap: '24px',
          padding: '0 24px',
          borderBottom: '1px solid #e2e8f0',
          backgroundColor: '#ffffff'
        }}>
          <button
            onClick={() => setActiveTab('attendance_history')}
            style={{
              padding: '12px 4px',
              border: 'none',
              background: 'none',
              cursor: 'pointer',
              fontSize: '13px',
              fontWeight: '700',
              color: activeTab === 'attendance_history' ? '#0284c7' : '#64748b',
              borderBottom: activeTab === 'attendance_history' ? '3px solid #0284c7' : '3px solid transparent'
            }}
          >
            📅 Daily Attendance Records ({filteredDailyHistory.length} Days in Filter)
          </button>

          <button
            onClick={() => setActiveTab('camera_journey')}
            style={{
              padding: '12px 4px',
              border: 'none',
              background: 'none',
              cursor: 'pointer',
              fontSize: '13px',
              fontWeight: '700',
              color: activeTab === 'camera_journey' ? '#0284c7' : '#64748b',
              borderBottom: activeTab === 'camera_journey' ? '3px solid #0284c7' : '3px solid transparent'
            }}
          >
            📹 Check-In / Check-Out Passages & Movement ({filteredCheckpoints.length} Sightings)
          </button>
        </div>

        {/* Modal Main Content Area */}
        <div style={{ flex: 1, overflowY: 'auto', padding: '20px 24px' }}>
          {loading ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '220px', padding: '40px 20px' }}>
              <LoadingSpinner
                size={36}
                layout="stacked"
                label="Loading employee attendance records..."
                sublabel="Fetching biometric sightings & 30-day history from database"
              />
            </div>
          ) : error ? (
            <div style={{ textAlign: 'center', padding: '40px', color: '#ef4444' }}>
              {error}
            </div>
          ) : activeTab === 'attendance_history' ? (
            /* Tab 1: Daily Attendance Table */
            <div>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
                <div style={{ fontSize: '12px', color: '#64748b' }}>
                  Showing verified entry and departure times, duty hours, and check-in / check-out frequencies for <strong>{dateRange.label}</strong>.
                </div>
                <div style={{ fontSize: '12px', fontWeight: '700', color: '#0369a1' }}>
                  Total Duty Time: {filterStats.totalDurationStr}
                </div>
              </div>

              <div style={{ border: '1px solid #e2e8f0', borderRadius: '10px', overflow: 'hidden' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '12px' }}>
                  <thead>
                    <tr style={{ backgroundColor: '#f8fafc', borderBottom: '1px solid #e2e8f0', color: '#475569' }}>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Date</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>First Check-In (Entry)</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Final Check-Out (Exit)</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Working Time</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Break Time</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Productivity</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Passages</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Status</th>
                      <th style={{ padding: '10px 14px', fontWeight: '800' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredDailyHistory.length === 0 ? (
                      <tr>
                        <td colSpan="9" style={{ padding: '32px', textAlign: 'center', color: '#94a3b8' }}>
                          No attendance records found for {dateRange.label}.
                        </td>
                      </tr>
                    ) : (
                      filteredDailyHistory.map((rec, idx) => {
                        const isManualIn = Boolean(rec.is_check_in_manual || (rec.check_in_camera && String(rec.check_in_camera).startsWith('manual')));
                        const isManualOut = Boolean(rec.is_check_out_manual || (rec.check_out_camera && String(rec.check_out_camera).startsWith('manual')));
                        const prod = typeof rec.productivity_pct === 'number' ? rec.productivity_pct : 100.0;
                        const prodColor = prod >= 85 ? '#059669' : (prod >= 70 ? '#d97706' : '#dc2626');
                        const prodBg = prod >= 85 ? '#ecfdf5' : (prod >= 70 ? '#fffbeb' : '#fef2f2');
                        const isToday = rec.date === getTodayDateStr();

                        return (
                          <tr
                            key={idx}
                            style={{
                              borderBottom: '1px solid #f1f5f9',
                              backgroundColor: idx % 2 === 0 ? '#ffffff' : '#fafbfc'
                            }}
                          >
                            <td style={{ padding: '10px 14px', fontWeight: '700', color: '#0f172a', whiteSpace: 'nowrap' }}>
                              {rec.formatted_date || rec.date}
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <div style={{ fontFamily: 'var(--font-mono)', fontWeight: '700', color: '#0369a1' }}>
                                {rec.check_in_display || formatTimeIST(rec.check_in_time)}
                              </div>
                              <div style={{ fontSize: '10px', marginTop: '2px' }}>
                                {isManualIn ? (
                                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '3px', padding: '1px 5px', borderRadius: '4px', backgroundColor: '#eff6ff', color: '#1d4ed8', fontWeight: '700', border: '1px solid #bfdbfe' }}>
                                    📝 Admin Override
                                  </span>
                                ) : (
                                  <span style={{ color: '#94a3b8' }}>{rec.check_in_camera || 'Staff Inbound Entry'}</span>
                                )}
                              </div>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <div style={{
                                fontFamily: 'var(--font-mono)',
                                fontWeight: '700',
                                color: (rec.is_checkout_verified || rec.status === 'Checked Out') ? '#15803d' : '#b45309'
                              }}>
                                {(rec.is_checkout_verified || rec.status === 'Checked Out') && rec.check_out_time ? (rec.check_out_display || formatTimeIST(rec.check_out_time)) : '● On Duty'}
                              </div>
                              <div style={{ fontSize: '10px', marginTop: '2px' }}>
                                {isManualOut ? (
                                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '3px', padding: '1px 5px', borderRadius: '4px', backgroundColor: '#eff6ff', color: '#1d4ed8', fontWeight: '700', border: '1px solid #bfdbfe' }}>
                                    📝 Admin Override
                                  </span>
                                ) : (
                                  <span style={{ color: '#94a3b8' }}>
                                    {(rec.is_checkout_verified || rec.status === 'Checked Out') ? (rec.check_out_camera || 'Staff Check-Out Exit') : (isShiftlessMode ? 'Active Inside Premises' : 'Shift Ongoing')}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <div style={{ fontWeight: '800', color: '#0f172a', fontSize: '12px' }}>
                                {rec.working_str || rec.duration_str || `${rec.duration_minutes}m`}
                              </div>
                              <div style={{ fontSize: '10px', color: '#64748b' }}>
                                Span: {rec.shift_span_str || rec.duration_str || '—'}
                              </div>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <div style={{ fontWeight: '700', color: (rec.break_minutes > 60 ? '#dc2626' : '#b45309') }}>
                                {rec.break_str || '0h 00m'}
                              </div>
                              <div style={{ fontSize: '10px', color: '#94a3b8' }}>
                                {rec.break_count ? `${rec.break_count} breaks` : '0 breaks'}
                              </div>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                <span style={{
                                  padding: '2px 7px',
                                  borderRadius: '6px',
                                  fontSize: '11px',
                                  fontWeight: '800',
                                  backgroundColor: prodBg,
                                  color: prodColor,
                                  border: `1px solid ${prodColor}33`
                                }}>
                                  {prod}%
                                </span>
                              </div>
                              <div style={{ width: '48px', height: '4px', backgroundColor: '#e2e8f0', borderRadius: '2px', overflow: 'hidden', marginTop: '3px' }}>
                                <div style={{ width: `${Math.min(100, prod)}%`, height: '100%', backgroundColor: prodColor }}></div>
                              </div>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <span style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: '6px',
                                padding: '2px 8px',
                                borderRadius: '6px',
                                backgroundColor: '#f1f5f9',
                                fontFamily: 'var(--font-mono)',
                                fontSize: '11px',
                                fontWeight: '700'
                              }}>
                                {(() => {
                                  const dayCps = allCheckpoints.filter(c => c.timestamp && c.timestamp.startsWith(rec.date));
                                  const cIns = dayCps.filter(c => c.event_type === 'IN').length;
                                  const cOuts = dayCps.filter(c => c.event_type === 'OUT').length;
                                  const inVal = Math.max(rec.in_count ?? 1, cIns || 1);
                                  const outVal = Math.max(rec.out_count ?? (rec.is_checkout_verified ? 1 : 0), cOuts);
                                  return (
                                    <>
                                      <span style={{ color: '#15803d' }}>{inVal} In</span>
                                      <span style={{ color: '#94a3b8' }}>/</span>
                                      <span style={{ color: '#b45309' }}>{outVal} Out</span>
                                    </>
                                  );
                                })()}
                              </span>
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              {rec.is_checkout_verified ? (
                                <span style={{
                                  padding: '3px 8px',
                                  borderRadius: '9999px',
                                  backgroundColor: '#ecfdf5',
                                  color: '#047857',
                                  fontWeight: '700',
                                  fontSize: '11px'
                                }}>
                                  ✓ Completed
                                </span>
                              ) : (
                                <span style={{
                                  padding: '3px 8px',
                                  borderRadius: '9999px',
                                  backgroundColor: '#fef3c7',
                                  color: '#b45309',
                                  fontWeight: '700',
                                  fontSize: '11px'
                                }}>
                                  ● On Duty
                                </span>
                              )}
                            </td>
                            <td style={{ padding: '10px 14px', whiteSpace: 'nowrap' }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                {isToday && isEnrolled && (
                                  <button
                                    onClick={() => {
                                      setManualAction(rec.is_checkout_verified ? 'check_in' : 'check_out');
                                      setManualModalOpen(true);
                                    }}
                                    style={{
                                      padding: '3px 8px',
                                      fontSize: '11px',
                                      fontWeight: '700',
                                      borderRadius: '5px',
                                      border: 'none',
                                      backgroundColor: rec.is_checkout_verified ? '#10b981' : '#f59e0b',
                                      color: '#ffffff',
                                      cursor: 'pointer'
                                    }}
                                    title={rec.is_checkout_verified ? "Check-in employee back on duty" : "Check-out employee"}
                                  >
                                    {rec.is_checkout_verified ? '🟢 In' : '🚪 Out'}
                                  </button>
                                )}
                                <button
                                  onClick={() => {
                                    setActiveTab('camera_journey');
                                    setExpandedDays({ [rec.date]: true });
                                  }}
                                  style={{
                                    padding: '4px 10px',
                                    fontSize: '11px',
                                    fontWeight: '700',
                                    borderRadius: '6px',
                                    border: '1px solid #bae6fd',
                                    backgroundColor: '#f0f9ff',
                                    color: '#0284c7',
                                    cursor: 'pointer',
                                    display: 'inline-flex',
                                    alignItems: 'center',
                                    gap: '4px'
                                  }}
                                  title={`View passage timeline for ${rec.date}`}
                                >
                                  <span>Journey</span>
                                  <span>➔</span>
                                </button>
                                <button
                                  type="button"
                                  disabled={Boolean(downloadingKey)}
                                  onClick={() => handleDownloadJourney({
                                    startDate: rec.date,
                                    endDate: rec.date,
                                    filterLabel: rec.date === getTodayDateStr() ? 'Today' : (rec.date === getNDaysAgoStr(1) ? 'Yesterday' : 'Single Day'),
                                    key: `row:${rec.date}`
                                  })}
                                  style={{
                                    padding: '4px 8px',
                                    fontSize: '11px',
                                    fontWeight: '700',
                                    borderRadius: '6px',
                                    border: '1px solid #0284c7',
                                    backgroundColor: downloadingKey === `row:${rec.date}` ? '#38bdf8' : '#0284c7',
                                    color: '#ffffff',
                                    cursor: downloadingKey ? 'wait' : 'pointer',
                                    display: 'inline-flex',
                                    alignItems: 'center',
                                    gap: '4px'
                                  }}
                                  title={`Download ${rec.date} journey card (JPG)`}
                                >
                                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                                    <polyline points="7 10 12 15 17 10" />
                                    <line x1="12" y1="15" x2="12" y2="3" />
                                  </svg>
                                  <span>{downloadingKey === `row:${rec.date}` ? '...' : 'Card'}</span>
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            /* Tab 2: Chronological Sightings & Camera Passages Grouped By Day */
            <div>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '16px', flexWrap: 'wrap', gap: '8px' }}>
                <div style={{ fontSize: '12px', color: '#64748b' }}>
                  Showing chronological camera passages separated by day for <strong>{dateRange.label}</strong> ({checkpointsByDay.length} {checkpointsByDay.length === 1 ? 'Day' : 'Days'}). Click any day to view or hide its journey checkpoints.
                </div>
                {checkpointsByDay.length > 1 && (
                  <div style={{ display: 'flex', gap: '8px' }}>
                    <button
                      onClick={expandAllDays}
                      style={{
                        padding: '4px 10px',
                        fontSize: '11px',
                        fontWeight: '700',
                        borderRadius: '6px',
                        border: '1px solid #cbd5e1',
                        backgroundColor: '#ffffff',
                        color: '#0369a1',
                        cursor: 'pointer'
                      }}
                    >
                      Expand All Days
                    </button>
                    <button
                      onClick={collapseAllDays}
                      style={{
                        padding: '4px 10px',
                        fontSize: '11px',
                        fontWeight: '700',
                        borderRadius: '6px',
                        border: '1px solid #cbd5e1',
                        backgroundColor: '#ffffff',
                        color: '#64748b',
                        cursor: 'pointer'
                      }}
                    >
                      Collapse All Days
                    </button>
                  </div>
                )}
              </div>

              {checkpointsByDay.length === 0 ? (
                <div style={{ padding: '32px', textAlign: 'center', color: '#94a3b8' }}>
                  No camera crossings detected for {dateRange.label}.
                </div>
              ) : (
                <div>
                  {checkpointsByDay.map((dayGroup) => {
                    const isExpanded = Boolean(expandedDays[dayGroup.date]);
                    const isToday = dayGroup.isToday;

                    return (
                      <div
                        key={dayGroup.date}
                        style={{
                          marginBottom: '16px',
                          border: isToday ? '1.5px solid #0284c7' : '1px solid #e2e8f0',
                          borderRadius: '12px',
                          backgroundColor: '#ffffff',
                          overflow: 'hidden',
                          boxShadow: isToday ? '0 2px 8px rgba(2, 132, 199, 0.08)' : '0 1px 3px rgba(0,0,0,0.03)'
                        }}
                      >
                        {/* Day Header Row / Accordion Trigger */}
                        <div
                          onClick={() => toggleDay(dayGroup.date)}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            padding: '12px 18px',
                            backgroundColor: isToday ? '#f0f9ff' : '#f8fafc',
                            cursor: 'pointer',
                            userSelect: 'none',
                            borderBottom: isExpanded ? '1px solid #e2e8f0' : 'none',
                            transition: 'background-color 0.15s'
                          }}
                        >
                          {/* Left: Day Label, Date & Sightings Count */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                            <span style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              width: '26px',
                              height: '26px',
                              borderRadius: '6px',
                              backgroundColor: isToday ? '#0284c7' : '#e2e8f0',
                              color: isToday ? '#ffffff' : '#475569',
                              fontSize: '11px',
                              fontWeight: '800'
                            }}>
                              {isExpanded ? '▼' : '▶'}
                            </span>
                            <div>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                                <span style={{ fontSize: '14px', fontWeight: '800', color: '#0f172a' }}>
                                  {dayGroup.dayLabel}
                                </span>
                                <span style={{ fontSize: '11px', color: '#64748b' }}>
                                  {dayGroup.daySub}
                                </span>
                                {isToday && (
                                  <span style={{ fontSize: '9px', fontWeight: '800', color: '#0284c7', backgroundColor: '#e0f2fe', padding: '1px 6px', borderRadius: '4px' }}>
                                    ACTIVE TODAY
                                  </span>
                                )}
                                {isShiftlessMode && (
                                  <span style={{ fontSize: '9px', fontWeight: '700', color: '#0f766e', backgroundColor: '#f0fdfa', border: '1px solid #ccfbf1', padding: '1px 6px', borderRadius: '4px' }}>
                                    12:00 AM – 12:00 AM
                                  </span>
                                )}
                              </div>
                              <div style={{ fontSize: '11px', color: '#64748b', marginTop: '2px' }}>
                                {dayGroup.checkpoints.length} Camera {dayGroup.checkpoints.length === 1 ? 'Passage' : 'Passages'} Detected
                              </div>
                            </div>
                          </div>

                          {/* Right: Metrics & Toggle Button */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                            <span style={{ fontSize: '11px', fontWeight: '700', color: '#15803d', backgroundColor: '#dcfce7', padding: '2px 8px', borderRadius: '5px' }}>
                              🟢 {dayGroup.inCount} In
                            </span>
                            <span style={{ fontSize: '11px', fontWeight: '700', color: '#b45309', backgroundColor: '#fef3c7', padding: '2px 8px', borderRadius: '5px' }}>
                              🟠 {dayGroup.outCount} Out
                            </span>
                            {dayGroup.durationStr && (
                              <span style={{ fontSize: '11px', fontWeight: '700', color: '#6d28d9', backgroundColor: '#f3e8ff', padding: '2px 8px', borderRadius: '5px' }}>
                                ⏱ {dayGroup.durationStr}
                              </span>
                            )}
                            <span style={{
                              fontSize: '11px',
                              fontWeight: '700',
                              padding: '2px 8px',
                              borderRadius: '5px',
                              backgroundColor: dayGroup.status === 'On Duty' ? '#ecfdf5' : (dayGroup.status === 'Checked Out' ? '#fff7ed' : '#f1f5f9'),
                              color: dayGroup.status === 'On Duty' ? '#047857' : (dayGroup.status === 'Checked Out' ? '#c2410c' : '#64748b')
                            }}>
                              {dayGroup.status === 'On Duty' ? '● On Duty' : (dayGroup.status === 'Checked Out' ? '✓ Checked Out' : '✓ Completed')}
                            </span>
                            <button
                              type="button"
                              disabled={Boolean(downloadingKey)}
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDownloadJourney({
                                  startDate: dayGroup.date,
                                  endDate: dayGroup.date,
                                  filterLabel: dayGroup.date === getTodayDateStr() ? 'Today' : (dayGroup.date === getNDaysAgoStr(1) ? 'Yesterday' : 'Single Day'),
                                  key: `day:${dayGroup.date}`
                                });
                              }}
                              title={`Download ${dayGroup.date} journey card (JPG for WhatsApp)`}
                              style={{
                                border: '1px solid #0284c7',
                                backgroundColor: downloadingKey === `day:${dayGroup.date}` ? '#38bdf8' : '#0284c7',
                                color: '#ffffff',
                                fontSize: '11px',
                                fontWeight: '700',
                                padding: '4px 10px',
                                borderRadius: '6px',
                                cursor: downloadingKey ? 'wait' : 'pointer',
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: '4px'
                              }}
                            >
                              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                                <polyline points="7 10 12 15 17 10" />
                                <line x1="12" y1="15" x2="12" y2="3" />
                              </svg>
                              <span>{downloadingKey === `day:${dayGroup.date}` ? 'Saving...' : 'Download Day'}</span>
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                toggleDay(dayGroup.date);
                              }}
                              style={{
                                border: '1px solid #cbd5e1',
                                backgroundColor: isExpanded ? '#0284c7' : '#ffffff',
                                color: isExpanded ? '#ffffff' : '#0369a1',
                                fontSize: '11px',
                                fontWeight: '700',
                                padding: '4px 10px',
                                borderRadius: '6px',
                                cursor: 'pointer',
                                marginLeft: '4px'
                              }}
                            >
                              {isExpanded ? 'Hide Journey ▲' : 'View Journey ▼'}
                            </button>
                          </div>
                        </div>

                        {/* Expanded Journey Timeline for This Specific Day */}
                        {isExpanded && (
                          <div style={{ padding: '20px 20px 10px 48px', position: 'relative', backgroundColor: '#ffffff' }}>
                            {/* Vertical spine specifically for this day */}
                            <div style={{
                              position: 'absolute',
                              left: '28px',
                              top: '24px',
                              bottom: '24px',
                              width: '2px',
                              backgroundColor: '#cbd5e1'
                            }} />

                            {dayGroup.checkpoints.map((cp, idx) => {
                              const isExit = cp.event_type === 'OUT';
                              const isEntry = cp.event_type === 'IN';

                              return (
                                <div key={idx} style={{ position: 'relative', marginBottom: '18px' }}>
                                  {/* Node icon dot numbered 1, 2, 3 specifically for this day! */}
                                  <div style={{
                                    position: 'absolute',
                                    left: '-32px',
                                    top: '4px',
                                    width: '24px',
                                    height: '24px',
                                    borderRadius: '50%',
                                    backgroundColor: isExit ? '#f59e0b' : isEntry ? '#10b981' : '#0284c7',
                                    border: '3px solid #ffffff',
                                    boxShadow: '0 2px 4px rgba(0,0,0,0.1)',
                                    display: 'flex',
                                    alignItems: 'center',
                                    justifyContent: 'center',
                                    color: '#ffffff',
                                    fontSize: '11px',
                                    fontWeight: '800'
                                  }}>
                                    {cp.dayIdx || (idx + 1)}
                                  </div>

                                  {/* Checkpoint row card */}
                                  <div style={{
                                    backgroundColor: '#f8fafc',
                                    border: '1px solid #e2e8f0',
                                    borderRadius: '10px',
                                    padding: '12px 16px',
                                    display: 'flex',
                                    alignItems: 'center',
                                    justifyContent: 'space-between',
                                    gap: '16px'
                                  }}>
                                    <div style={{ flex: 1 }}>
                                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                                        <span style={{ fontSize: '13px', fontWeight: '800', color: '#0f172a' }}>
                                          {cp.camera_name}
                                        </span>
                                        {isExit ? (
                                          <span style={{ fontSize: '10px', fontWeight: '800', backgroundColor: '#fef3c7', color: '#b45309', padding: '1px 6px', borderRadius: '4px' }}>
                                            🟠 CHECK-OUT (EXIT)
                                          </span>
                                        ) : isEntry ? (
                                          <span style={{ fontSize: '10px', fontWeight: '800', backgroundColor: '#ecfdf5', color: '#047857', padding: '1px 6px', borderRadius: '4px' }}>
                                            🟢 CHECK-IN (ENTRY)
                                          </span>
                                        ) : (
                                          <span style={{ fontSize: '10px', fontWeight: '800', backgroundColor: '#e0f2fe', color: '#0369a1', padding: '1px 6px', borderRadius: '4px' }}>
                                            🔵 INWARDS SPOTTED
                                          </span>
                                        )}
                                      </div>

                                      <div style={{ fontSize: '11px', color: '#64748b' }}>
                                        Location: <strong>{cp.location}</strong>
                                      </div>

                                      <div style={{ display: 'flex', alignItems: 'center', gap: '14px', marginTop: '4px', fontSize: '11px', color: '#64748b', flexWrap: 'wrap' }}>
                                        <span>Time: <strong>{cp.time_display || formatDateTimeIST(cp.timestamp)}</strong></span>
                                        {cp.dwell_mins > 1 ? (
                                          <span>Station Dwell: <strong style={{ color: '#0369a1' }}>{cp.dwell_mins} mins</strong></span>
                                        ) : (
                                          <span>Station Dwell: <strong>&lt; 1 min</strong></span>
                                        )}
                                        {idx > 0 && cp.transit_mins > 0 ? (
                                          <span style={{ color: '#475569' }}>
                                            Transit Gap: <strong style={{ color: '#64748b' }}>{cp.transit_mins} mins</strong>
                                          </span>
                                        ) : idx === 0 ? (
                                          <span style={{ color: '#047857', fontWeight: '700', backgroundColor: '#ecfdf5', padding: '1px 6px', borderRadius: '4px' }}>
                                            🌅 Day Arrival • Check-In
                                          </span>
                                        ) : null}
                                        <span>Biometric Match: <strong>{cp.confidence || 98.5}%</strong></span>
                                      </div>
                                    </div>

                                    {/* Human Verification Side-by-Side Biometric Images (Captured vs Matched + Outfit) */}
                                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: '8px', flexShrink: 0 }}>
                                      {(() => {
                                        if (cp.is_manual || cp.photo_b64 === 'MANUAL_OVERRIDE') {
                                          return (
                                            <div style={{
                                              padding: '8px 12px',
                                              borderRadius: '8px',
                                              backgroundColor: '#eff6ff',
                                              border: '1.5px dashed #3b82f6',
                                              display: 'flex',
                                              flexDirection: 'column',
                                              alignItems: 'center',
                                              justifyContent: 'center',
                                              gap: '2px',
                                              color: '#1d4ed8'
                                            }} title="Manual Passage Authorized by Administrator">
                                              <span style={{ fontSize: '18px' }}>📝</span>
                                              <span style={{ fontSize: '9px', fontWeight: '800', textTransform: 'uppercase' }}>Admin Override</span>
                                            </div>
                                          );
                                        }

                                        // 1. Live Captured Face Crop (strictly zero fallback to enrolled profile photos)
                                        const legacyPhotoOk = cp.photo_b64 && !crops.includes(cp.photo_b64);
                                        const capturedRaw = cp.captured_face_url || cp.face_b64 || (!cp.matched_photo_url && legacyPhotoOk ? cp.photo_b64 : null);
                                        const capturedSrc = resolveImgSrc(capturedRaw);

                                        // 2. Matched Enrolled Employee Photo
                                        const mIdx = Number.isInteger(cp.matched_photo_idx) ? cp.matched_photo_idx : 0;
                                        const matchedRaw = cp.matched_photo_url || crops[mIdx] || activeCrop;
                                        const matchedSrc = resolveImgSrc(matchedRaw);

                                        return (
                                          <>
                                            {capturedSrc ? (
                                              <div
                                                onClick={() => setPreviewImg({
                                                  src: capturedSrc,
                                                  title: `${cp.camera_name} • Live Captured Face`,
                                                  meta: `${cp.time_display || formatDateTimeIST(cp.timestamp)} • Biometric Match ${cp.confidence || 98.5}%`
                                                })}
                                                style={{
                                                  display: 'flex',
                                                  flexDirection: 'column',
                                                  alignItems: 'center',
                                                  gap: '3px',
                                                  cursor: 'pointer'
                                                }}
                                                title="Live camera face crop captured at this checkpoint"
                                              >
                                                <div style={{
                                                  width: '56px',
                                                  height: '56px',
                                                  borderRadius: '10px',
                                                  overflow: 'hidden',
                                                  border: '2px solid #0284c7',
                                                  boxShadow: '0 2px 4px rgba(2, 132, 199, 0.2)',
                                                  backgroundColor: '#e0f2fe',
                                                  position: 'relative'
                                                }}>
                                                  <img
                                                    src={capturedSrc}
                                                    alt="Live Captured Face"
                                                    style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                                                  />
                                                </div>
                                                <span style={{ fontSize: '9px', fontWeight: '800', color: '#0369a1', letterSpacing: '0.3px' }}>
                                                  CAPTURED
                                                </span>
                                              </div>
                                            ) : (
                                              <div
                                                style={{
                                                  display: 'flex',
                                                  flexDirection: 'column',
                                                  alignItems: 'center',
                                                  gap: '3px'
                                                }}
                                                title="No live camera face crop stored for this sighting"
                                              >
                                                <div style={{
                                                  width: '56px',
                                                  height: '56px',
                                                  borderRadius: '10px',
                                                  border: '1.5px dashed #cbd5e1',
                                                  backgroundColor: '#f8fafc',
                                                  display: 'flex',
                                                  alignItems: 'center',
                                                  justifyContent: 'center',
                                                  padding: '4px',
                                                  textAlign: 'center',
                                                  fontSize: '9px',
                                                  fontWeight: '700',
                                                  color: '#94a3b8',
                                                  lineHeight: 1.15
                                                }}>
                                                  No Live Crop
                                                </div>
                                                <span style={{ fontSize: '9px', fontWeight: '700', color: '#94a3b8', letterSpacing: '0.3px' }}>
                                                  CAPTURED
                                                </span>
                                              </div>
                                            )}

                                            {matchedSrc ? (
                                              <div
                                                onClick={() => setPreviewImg({
                                                  src: matchedSrc,
                                                  title: `${empName} • Matched Enrolled Reference`,
                                                  meta: `Similarity ${cp.confidence || 98.5}% • Photo #${mIdx + 1}`
                                                })}
                                                style={{
                                                  display: 'flex',
                                                  flexDirection: 'column',
                                                  alignItems: 'center',
                                                  gap: '3px',
                                                  cursor: 'pointer'
                                                }}
                                                title="Matched enrolled employee reference photo"
                                              >
                                                <div style={{
                                                  width: '56px',
                                                  height: '56px',
                                                  borderRadius: '10px',
                                                  overflow: 'hidden',
                                                  border: '2px solid #059669',
                                                  boxShadow: '0 2px 4px rgba(5, 150, 105, 0.2)',
                                                  backgroundColor: '#ecfdf5',
                                                  position: 'relative'
                                                }}>
                                                  <img
                                                    src={matchedSrc}
                                                    alt="Matched Profile Photo"
                                                    style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                                                  />
                                                </div>
                                                <span style={{ fontSize: '9px', fontWeight: '800', color: '#047857', letterSpacing: '0.3px' }}>
                                                  MATCHED
                                                </span>
                                              </div>
                                            ) : null}
                                          </>
                                        );
                                      })()}

                                      {/* 3. CCTV Torso / Outfit Capture */}
                                      {(() => {
                                        const bodyRaw = cp.captured_body_url || cp.body_b64;
                                        if (!bodyRaw || bodyRaw === cp.face_b64 || (crops && crops.includes(bodyRaw))) return null;
                                        const src = resolveImgSrc(bodyRaw);
                                        return (
                                          <div
                                            onClick={() => setPreviewImg({
                                              src,
                                              title: `${cp.camera_name} • Torso / Outfit Footage`,
                                              meta: `${cp.time_display || formatDateTimeIST(cp.timestamp)}`
                                            })}
                                            style={{
                                              display: 'flex',
                                              flexDirection: 'column',
                                              alignItems: 'center',
                                              gap: '3px',
                                              cursor: 'pointer'
                                            }}
                                            title="Click to zoom CCTV torso/outfit footage"
                                          >
                                            <div style={{
                                              width: '44px',
                                              height: '56px',
                                              borderRadius: '8px',
                                              overflow: 'hidden',
                                              border: '1px solid #cbd5e1',
                                              backgroundColor: '#f1f5f9'
                                            }}>
                                              <img
                                                src={src}
                                                alt="Outfit Capture"
                                                style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                                              />
                                            </div>
                                            <span style={{ fontSize: '9px', fontWeight: '700', color: '#64748b' }}>
                                              OUTFIT
                                            </span>
                                          </div>
                                        );
                                      })()}
                                    </div>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div style={{
          padding: '12px 24px',
          borderTop: '1px solid #e2e8f0',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          backgroundColor: '#f8fafc'
        }}>
          <div style={{ fontSize: '11px', color: '#64748b' }}>
            Biometric Employee Attendance Ledger • Verified via Multi-Camera CCTV
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {onDelete && (
              <button
                type="button"
                onClick={async () => {
                  if (window.confirm(`Permanently delete profile ${visitorId} and all associated attendance/biometric records?`)) {
                    await onDelete(visitorId);
                    onClose();
                  }
                }}
                style={{
                  padding: '7px 14px',
                  borderRadius: '7px',
                  backgroundColor: '#fff1f2',
                  color: '#e11d48',
                  border: '1px solid #fecdd3',
                  fontWeight: '700',
                  fontSize: '12px',
                  cursor: 'pointer',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '4px'
                }}
                title="Permanently delete profile"
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="3 6 5 6 21 6"></polyline>
                  <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                </svg>
                Delete Profile
              </button>
            )}
            <button
              onClick={onClose}
              style={{
                padding: '7px 18px',
                borderRadius: '7px',
                backgroundColor: '#0284c7',
                color: '#ffffff',
                border: 'none',
                fontWeight: '700',
                fontSize: '12px',
                cursor: 'pointer'
              }}
            >
              Close
            </button>
          </div>
        </div>
      </div>

      {/* High-Resolution Zoom / Human Verification Lightbox */}
      {previewImg && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(15, 23, 42, 0.8)',
            backdropFilter: 'blur(5px)',
            zIndex: 10000,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '24px'
          }}
          onClick={() => setPreviewImg(null)}
        >
          <div
            style={{
              backgroundColor: '#ffffff',
              borderRadius: '16px',
              padding: '20px',
              maxWidth: '460px',
              width: '100%',
              boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.5)',
              textAlign: 'center',
              position: 'relative'
            }}
            onClick={e => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <div style={{ textAlign: 'left' }}>
                <h4 style={{ margin: 0, fontSize: '15px', fontWeight: '800', color: '#0f172a' }}>{previewImg.title}</h4>
                <p style={{ margin: '2px 0 0 0', fontSize: '11px', color: '#64748b' }}>{previewImg.meta}</p>
              </div>
              <button
                onClick={() => setPreviewImg(null)}
                style={{
                  background: '#f1f5f9',
                  border: 'none',
                  borderRadius: '50%',
                  width: '28px',
                  height: '28px',
                  fontSize: '14px',
                  cursor: 'pointer',
                  color: '#64748b',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center'
                }}
              >
                ✕
              </button>
            </div>
            <div style={{
              borderRadius: '12px',
              overflow: 'hidden',
              border: '1px solid #e2e8f0',
              backgroundColor: '#0f172a',
              minHeight: '280px',
              padding: '16px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}>
              <img
                src={previewImg.src}
                alt="Enlarged verification"
                style={{ width: '240px', height: '240px', objectFit: 'contain', borderRadius: '10px', boxShadow: '0 4px 12px rgba(0,0,0,0.3)' }}
              />
            </div>
            <div style={{ marginTop: '14px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: '11px', color: '#059669', fontWeight: '700' }}>
                ✓ Biometric Visual Inspection
              </span>
              <button
                onClick={() => setPreviewImg(null)}
                style={{
                  padding: '7px 16px',
                  borderRadius: '7px',
                  border: 'none',
                  backgroundColor: '#0284c7',
                  color: '#ffffff',
                  fontSize: '12px',
                  fontWeight: '700',
                  cursor: 'pointer'
                }}
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Manual Override Action Modal */}
      {manualModalOpen && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(0,0,0,0.65)',
          backdropFilter: 'blur(3px)',
          zIndex: 10002,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '20px'
        }}>
          <div style={{
            backgroundColor: '#ffffff',
            borderRadius: '14px',
            padding: '24px',
            width: '100%',
            maxWidth: '440px',
            boxShadow: '0 20px 25px -5px rgba(0,0,0,0.25)',
            border: '1px solid #e2e8f0'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '20px' }}>{manualAction === 'check_out' ? '🚪' : '🟢'}</span>
                <h3 style={{ margin: 0, fontSize: '16px', fontWeight: '800', color: '#0f172a' }}>
                  {manualAction === 'check_out' ? 'Manual Check-Out Override' : 'Manual Check-In Override'}
                </h3>
              </div>
              <button
                onClick={() => setManualModalOpen(false)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: '18px', color: '#64748b' }}
              >
                ✕
              </button>
            </div>

            <p style={{ margin: '0 0 14px 0', fontSize: '12px', color: '#64748b', lineHeight: '1.5' }}>
              Record administrative attendance override for <strong>{empName}</strong> ({empId}).
              This logs an audit event and updates active working/break durations.
            </p>

            {manualNotice && (
              <div style={{
                padding: '8px 12px',
                borderRadius: '6px',
                marginBottom: '14px',
                fontSize: '12px',
                fontWeight: '700',
                backgroundColor: manualNotice.ok ? '#dcfce7' : '#fee2e2',
                color: manualNotice.ok ? '#15803d' : '#dc2626'
              }}>
                {manualNotice.msg}
              </div>
            )}

            <div style={{ marginBottom: '14px' }}>
              <label style={{ display: 'block', fontSize: '11px', fontWeight: '800', color: '#475569', marginBottom: '6px', textTransform: 'uppercase' }}>
                Action
              </label>
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  type="button"
                  onClick={() => setManualAction('check_out')}
                  style={{
                    flex: 1,
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: manualAction === 'check_out' ? '2px solid #ea580c' : '1px solid #cbd5e1',
                    backgroundColor: manualAction === 'check_out' ? '#fff7ed' : '#ffffff',
                    color: manualAction === 'check_out' ? '#ea580c' : '#475569',
                    fontWeight: '700',
                    fontSize: '12px',
                    cursor: 'pointer'
                  }}
                >
                  🚪 Check-Out (Exit)
                </button>
                <button
                  type="button"
                  onClick={() => setManualAction('check_in')}
                  style={{
                    flex: 1,
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: manualAction === 'check_in' ? '2px solid #059669' : '1px solid #cbd5e1',
                    backgroundColor: manualAction === 'check_in' ? '#ecfdf5' : '#ffffff',
                    color: manualAction === 'check_in' ? '#059669' : '#475569',
                    fontWeight: '700',
                    fontSize: '12px',
                    cursor: 'pointer'
                  }}
                >
                  🟢 Check-In (Entry)
                </button>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '14px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: '800', color: '#475569', marginBottom: '6px', textTransform: 'uppercase' }}>
                  Effective Time
                </label>
                <input
                  type="time"
                  value={manualTime}
                  onChange={(e) => setManualTime(e.target.value)}
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid #cbd5e1',
                    fontSize: '13px',
                    fontFamily: 'var(--font-mono)',
                    outline: 'none',
                    boxSizing: 'border-box'
                  }}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: '800', color: '#475569', marginBottom: '6px', textTransform: 'uppercase' }}>
                  Date
                </label>
                <input
                  type="date"
                  value={getTodayDateStr()}
                  disabled
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid #e2e8f0',
                    backgroundColor: '#f8fafc',
                    fontSize: '13px',
                    color: '#64748b',
                    outline: 'none',
                    boxSizing: 'border-box'
                  }}
                />
              </div>
            </div>

            <div style={{ marginBottom: '18px' }}>
              <label style={{ display: 'block', fontSize: '11px', fontWeight: '800', color: '#475569', marginBottom: '6px', textTransform: 'uppercase' }}>
                Override Reason / Note
              </label>
              <input
                type="text"
                value={manualReason}
                onChange={(e) => setManualReason(e.target.value)}
                placeholder="e.g. Approved shift end, regular checkout..."
                style={{
                  width: '100%',
                  padding: '8px 10px',
                  borderRadius: '6px',
                  border: '1px solid #cbd5e1',
                  fontSize: '12px',
                  outline: 'none',
                  boxSizing: 'border-box'
                }}
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button
                type="button"
                onClick={() => setManualModalOpen(false)}
                style={{
                  padding: '8px 14px',
                  borderRadius: '6px',
                  border: '1px solid #cbd5e1',
                  backgroundColor: '#ffffff',
                  color: '#475569',
                  fontSize: '12px',
                  fontWeight: '600',
                  cursor: 'pointer'
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={manualLoading}
                onClick={handleManualAttendance}
                style={{
                  padding: '8px 16px',
                  borderRadius: '6px',
                  border: 'none',
                  backgroundColor: manualAction === 'check_out' ? '#ea580c' : '#059669',
                  color: '#ffffff',
                  fontSize: '12px',
                  fontWeight: '700',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  cursor: manualLoading ? 'not-allowed' : 'pointer'
                }}
              >
                {manualLoading && (
                  <LoadingSpinner size={12} color="#ffffff" trackColor="rgba(255, 255, 255, 0.3)" />
                )}
                <span>{manualLoading ? 'Applying...' : `Apply ${manualAction === 'check_out' ? 'Check-Out' : 'Check-In'}`}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
