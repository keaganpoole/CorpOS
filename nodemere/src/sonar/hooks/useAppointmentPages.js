import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { readAllPages } from '../lib/pagination';

import { useRecordPages } from './useRecordPages';

const monthStart = (year, month) => {
  const date = new Date(year, month, 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-01`;
};

export function useAppointmentPages({ listVisible, calendarVisible, query, revision, mergeRows, setError }) {
  const list = useRecordPages({
    readPage: api.getAppointmentPage, resource: 'appointments', listVisible, query, revision, mergeRows, setError,
  });
  const [calendar, setCalendar] = useState({ rows: [] });
  const [month, setMonth] = useState(null);
  const [calendarLoading, setCalendarLoading] = useState(true);
  const setCalendarMonth = useCallback((year, index) => {
    setMonth({ start: monthStart(year, index), end: monthStart(year, index + 1) });
  }, []);

  useEffect(() => {
    if (!calendarVisible || !month) return;
    if (calendar.month === month && calendar.revision === revision) return;
    let cancelled = false;
    setCalendarLoading(true);
    const timer = setTimeout(async () => {
      try {
        const rows = await readAllPages(
          (limit, offset) => api.getCalendarAppointments(month.start, month.end, limit, offset),
          () => cancelled,
        );
        if (!cancelled) setCalendar((current) => ({ month, revision, rows: mergeRows(rows, current.rows) }));
      } catch {
        if (!cancelled) setError('Could not refresh the calendar.');
      } finally {
        if (!cancelled) setCalendarLoading(false);
      }
    }, 0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [calendar.month, calendar.revision, calendarVisible, mergeRows, month, revision, setError]);

  const setAppointments = useCallback((update) => {
    list.setRows(update);
    setCalendar((current) => ({ ...current, rows: update(current.rows) }));
  }, [list.setRows]);
  return {
    ...list, appointments: list.rows, calendarRows: calendar.rows, setAppointments, setCalendarMonth,
    calendarLoading: calendarLoading || calendar.month !== month,
  };
}
