import React, { useEffect, useState, useCallback } from 'react';
import { useLeads } from '../hooks/useLeads';
import LeadsTable from './LeadsTable';
import { useAuth } from '../../contexts/AuthContext';

const SALON_DEMO_ZONES = [
  { id: 'salon_demo_contact', startColumnId: 'first_name', endColumnId: 'email', color: '#3b82f6' },
  { id: 'salon_demo_preferences', startColumnId: 'custom_product_sensitivities', endColumnId: 'custom_last_keratin_treatment', color: '#14b8a6' },
];

const PeoplePage = ({ hideTitle = false, onToolbarMetaChange = null }) => {
  const { workforce } = useAuth();
  const {
    leads, totalCount, loading, error, loadMore, hasMore, loadingMore,
    justAddedLeadIds,
    selectedId, setSelectedId,
    searchQuery, setSearchQuery,
    sourceFilter, setSourceFilter,
    setSortRules, setContactFilter,
    createLead, updateLead, deleteLead, refresh,
  } = useLeads();

  const [creating, setCreating] = useState(false);
  const [tableSchema, setTableSchema] = useState(null);

  useEffect(() => {
    onToolbarMetaChange?.({ count: totalCount, loading });
  }, [totalCount, loading, onToolbarMetaChange]);

  const handleInlineCreate = async () => {
    try {
      await createLead({}, { placement: 'end' });
      setCreating(false);
    } catch (err) {
      console.error("LeadsPage.jsx:event_28");
    }
  };

  const handleSaveNew = async (data) => {
    const result = await createLead(data);
    setCreating(false);
    return result;
  };

  // Inline edit autosave — no debounce, instant save
  const handleInlineUpdate = useCallback(async (leadId, updates) => {
    try {
      await updateLead(leadId, updates);
    } catch (err) {
      console.error("LeadsPage.jsx:event_43");
    }
  }, [updateLead]);

  const handleDeleteMany = async (ids) => {
    for (const id of ids) {
      await deleteLead(id);
    }
  };

  return (
    <div className="flex h-full bg-[#020202] relative overflow-hidden" style={{ fontFamily: "'Inter', sans-serif" }}>
      {/* Error banner */}
      {error && (
        <div className="absolute top-0 left-0 right-0 z-50 bg-rose-500/10 border-b border-rose-500/20 px-8 py-2 flex items-center gap-3">
          <span className="text-[11px] text-rose-400 font-medium">{error}</span>
          <button onClick={refresh} className="text-[10px] text-rose-400 underline hover:text-rose-300 ml-auto">Retry</button>
        </div>
      )}

      {/* Table */}
      <LeadsTable
        responsive
        onCreateRecord={createLead}
        onSaveRecord={updateLead}
        leads={leads} loading={loading} selectedId={selectedId}
        justAddedLeadIds={justAddedLeadIds}
        searchQuery={searchQuery} onSearchChange={setSearchQuery}
        sourceFilter={sourceFilter} onSourceFilterChange={setSourceFilter}
        onSortRules={setSortRules} onContactFilter={setContactFilter}
        loadMore={loadMore} hasMore={hasMore} loadingMore={loadingMore}
        totalCount={totalCount}
        onCreateInline={handleInlineCreate}
        onDeleteMany={handleDeleteMany}
        onUpdateLead={handleInlineUpdate}
        onSchemaChange={setTableSchema}
        hideTitle={hideTitle}
        onRefresh={refresh}
        demoDefaultZones={workforce?.tenant?.is_demo ? SALON_DEMO_ZONES : undefined}
      />
    </div>
  );
};

export default PeoplePage;
