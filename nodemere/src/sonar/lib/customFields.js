import { supabase } from './supabase';
import { api } from './api';

export const CUSTOM_FIELD_PREFIX = 'custom_';

export const CUSTOM_FIELD_TYPES = [
  { type: 'boolean', label: 'Yes/No', icon: 'toggle' },
  { type: 'text', label: 'Text', icon: 'type' },
  { type: 'number', label: 'Number', icon: 'hash' },
  { type: 'date', label: 'Date', icon: 'calendar' },
  { type: 'select', label: 'Single Select', icon: 'tag' },
  { type: 'multi_select', label: 'Multi Select', icon: 'layers' },
];

export const SPECIAL_FIELD_TYPES = [
  { type: 'docs', label: 'Docs', icon: 'file-text' },
];

const titleCase = (value) => String(value || '')
  .replace(/[_-]+/g, ' ')
  .replace(/\s+/g, ' ')
  .trim()
  .replace(/\b\w/g, (char) => char.toUpperCase());

export const isCustomFieldKey = (key) => typeof key === 'string' && key.startsWith(CUSTOM_FIELD_PREFIX);

let businessIdRequest = null;

export const getCurrentBusinessId = async () => {
  if (businessIdRequest) return businessIdRequest;

  businessIdRequest = (async () => {
  const { data: { user }, error: userError } = await supabase.auth.getUser();
  if (userError) throw userError;
  if (!user) throw new Error('User not found');

  const { data, error } = await supabase
    .from('businesses')
    .select('id')
    .eq('user_id', user.id)
    .order('created_at', { ascending: true })
    .limit(1)
    .single();

  if (error) throw error;
  if (!data?.id) throw new Error('Business not found');
  return data.id;
  })().finally(() => { businessIdRequest = null; });

  return businessIdRequest;
};

export const fetchCustomFields = async (businessId, snapshot = null) => {
  const result = snapshot || await api.getPeopleColumns();
  if (String(result.business_id) !== String(businessId)) throw new Error('Business context changed');
  const data = result.fields;
  return (data || []).map((field) => ({
    key: field.field_key,
    label: field.label,
    description: field.config?.description || '',
    type: field.field_type,
    options: Array.isArray(field.config?.options) ? field.config.options : [],
    table: true,
    editable: true,
    tableWidth: field.config?.tableWidth || {
      boolean: '110px',
      text: '180px',
      number: '120px',
      date: '150px',
      select: '140px',
      multi_select: '220px',
      docs: '240px',
    }[field.field_type] || '160px',
    position: field.position ?? 0,
    config: field.config || {},
    id: field.id,
    createdAt: field.created_at,
  }));
};

export const createCustomField = async (type, existingFields = [], businessId) => {
  if (type === 'docs' && existingFields.some((field) => field.type === 'docs')) {
    throw new Error('The Docs column has already been added.');
  }
  const countForType = existingFields.filter((field) => field.type === type).length + 1;
  const fieldKey = `${CUSTOM_FIELD_PREFIX}${type}_${Date.now()}`;
  const label = type === 'docs' ? 'Docs' : `${titleCase(type)} Field ${countForType}`;
  const position = existingFields.length;
  const tableWidth = {
    boolean: '110px',
    text: '180px',
    number: '120px',
    date: '150px',
    select: '140px',
    multi_select: '220px',
    docs: '240px',
  }[type] || '160px';

  const { field: data } = await api.changePeopleColumns({
    action: 'create', business_id: businessId, key: fieldKey,
    updates: { label, field_type: type, position, config: { tableWidth, description: '', options: [] } },
  });
  if (!data || data.field_key !== fieldKey) throw new Error('Column was not saved');

  return {
    key: data.field_key,
    label: data.label,
    description: data.config?.description || '',
    type: data.field_type,
    options: Array.isArray(data.config?.options) ? data.config.options : [],
    table: true,
    editable: true,
    tableWidth,
    position: data.position ?? position,
    config: data.config || {},
    id: data.id,
    createdAt: data.created_at,
  };
};

export const updateCustomField = async (fieldKey, businessId, updates = {}) => {
  const dbUpdates = {};
  if (updates.label != null) dbUpdates.label = updates.label;
  if (updates.position != null) dbUpdates.position = updates.position;
  if (updates.config != null) dbUpdates.config = updates.config;
  if (updates.is_active != null) dbUpdates.is_active = updates.is_active;

  const { field: data } = await api.changePeopleColumns({ action: 'update', business_id: businessId, key: fieldKey, updates: dbUpdates });
  if (!data || data.field_key !== fieldKey) throw new Error('Column was not saved');
  return data;
};

export const updateCustomFieldPositions = async (businessId, orderedFieldKeys = [], columnOrder = null) => {
  return api.changePeopleColumns({ action: 'order', business_id: businessId, keys: orderedFieldKeys, column_order: columnOrder });
};

export const deleteCustomField = async (fieldKey, businessId) => {
  if (!fieldKey || !businessId) throw new Error('fieldKey and businessId are required');
  const result = await api.changePeopleColumns({ action: 'delete', business_id: businessId, key: fieldKey });
  if (!Array.isArray(result.fields) || result.fields.some(field => field.field_key === fieldKey)) throw new Error('Column deletion was not confirmed');
  return result;
};

export const getCustomValue = (rowCustomFields, fieldKey) => rowCustomFields?.[fieldKey];

export const setCustomFieldValue = (rowCustomFields, fieldKey, value) => {
  const next = { ...(rowCustomFields || {}) };
  if (value == null || value === '') {
    delete next[fieldKey];
  } else {
    next[fieldKey] = value;
  }
  return next;
};
