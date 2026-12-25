import { useCallback, useEffect, useRef, useState } from 'react';

const PAGE_SIZE = 200;

export function useRecordPages({ readPage, resource, listVisible = true, query, revision, mergeRows, setError }) {
  const [list, setList] = useState({ rows: [], offset: 0, count: 0, total: 0 });
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const request = useRef(null);
  const loaded = useRef(null);
  const key = JSON.stringify(query);

  const fetchList = useCallback(async (append = false) => {
    if (!listVisible || request.current) return;
    const previous = loaded.current;
    const sameQuery = previous?.key === key;
    const offset = append ? previous.offset : 0;
    const target = append ? offset + PAGE_SIZE : sameQuery ? previous.offset : PAGE_SIZE;
    const token = {};
    request.current = token;
    if (!sameQuery) setLoading(true);
    setLoadingMore(append);
    try {
      const rows = [];
      let page;
      do {
        page = await readPage({ ...JSON.parse(key), offset: offset + rows.length, limit: PAGE_SIZE });
        if (request.current !== token) return;
        rows.push(...page.rows);
      } while (page.rows.length && offset + rows.length < Math.min(target, page.count));
      const next = { key, revision, offset: offset + rows.length, count: page.count };
      loaded.current = next;
      setList((current) => ({
        ...next, total: page.total,
        rows: mergeRows(append ? [...current.rows, ...rows] : rows, current.rows),
      }));
    } catch {
      if (request.current === token) {
        setError(`Could not refresh ${resource}. Showing the last loaded records.`);
        if (previous) loaded.current = { ...previous, revision: -1 };
      }
    } finally {
      if (request.current === token) {
        request.current = null;
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, [key, listVisible, mergeRows, revision, setError, readPage, resource]);

  useEffect(() => {
    if (!listVisible) return;
    if (loaded.current?.key === key && loaded.current.revision === revision) {
      setLoading(false);
      return;
    }
    const timer = setTimeout(() => fetchList(), query.search ? 250 : 0);
    return () => {
      clearTimeout(timer);
      request.current = null;
      setLoadingMore(false);
    };
  }, [fetchList, key, listVisible, query.search, revision]);

  const loadMore = useCallback(() => {
    const current = loaded.current;
    if (current?.key === key && current.revision === revision && current.offset < current.count) {
      fetchList(true);
    }
  }, [fetchList, key, revision]);

  const setRows = useCallback((update) => {
    setList((current) => ({ ...current, rows: update(current.rows) }));
  }, []);
  return {
    rows: list.rows, setRows, loading, loadingMore, loadMore, totalCount: list.total,
    hasMore: list.offset < list.count,
  };
}
