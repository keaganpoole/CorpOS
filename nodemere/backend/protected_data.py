"""Small persistence adapter for existing server-only payload columns.

Authorization stays in ScopedClient/RLS. This adapter neither grants access nor
accepts a tenant supplied by the browser. No plaintext or key material is logged.
"""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4
from fastapi import HTTPException
from .envelope import Envelope, is_encrypted, KeyUnavailable

FIELDS = {
    'drop_ins': {'prompt': False},
    'businesses': {
        'phone': False, 'email': False, 'address': False, 'city': False,
        'state': False, 'zip': False, 'about_us': False, 'policies': False,
        'faq': False,
    },
    'appointments': {'notes': False, 'custom_fields': True},
    'call_logs': {
        'caller_phone': False, 'caller_name': False, 'from_number': False,
        'to_number': False, 'notes': False, 'summary': False,
        'transcript_jsonb': True, 'transcript_text': False, 'call_report': True,
        'analysis_results': True, 'conversation_initiation_data': True,
        'conversation_metadata': True, 'telephony_metadata': True,
        'failure_reason': False,
    },
    'flow_executions': {'flow_context': True, 'pause_data': True, 'trigger_event': True},
    'integrations': {'credentials': True},
    'requests': {'phone': False, 'metadata': True},
    'people_docs': {'file_name': False, 'metadata': True},
    'contracts': {
        'signer_name': False, 'signer_email': False, 'voice_display_name': False,
        'agreement_body': False, 'consent': True, 'metadata': True,
        'signer_ip': False, 'signer_user_agent': False,
    },
    'custom_voices': {
        'voice_name': False, 'speaker_name': False, 'speaker_email': False,
        'sample_storage_paths': True, 'provider_response': True, 'metadata': True,
    },
    'scenarios': {
        'name': False, 'description': False, 'nodes_data': True,
        'edges_data': True, 'assigned_to': False, 'notes': False,
        'schedule_config': True,
    },
    'jobs': {'schedule_config': True, 'payload': True, 'last_error': False},
    'scheduled_call_tasks': {'details': True, 'failure_reason': False},
    'scenario_events': {'payload': True},
    'payments': {
        'description': False, 'receipt_url': False, 'error_message': False,
        'metadata': True,
    },
    'invoices': {
        'hosted_invoice_url': False, 'invoice_pdf': False, 'description': False,
        'metadata': True, 'raw_stripe_invoice': True,
    },
    'staff': {
        'full_name': False, 'first_name': False, 'last_name': False,
        'email': False, 'phone': False, 'knowledge': False,
        'working_hours': True, 'acknowledgements': True,
    },
    'bugs': {'description': False, 'page': False, 'user_agent': False},
    # Keep relational/operational columns usable while encrypting the fields
    # that can contain identity, contact, financial, or free-form PHI.
    'people': {
        'first_name': False, 'last_name': False, 'phone': False, 'email': False,
        'street_address': False, 'city': False, 'state': False, 'zip_code': False,
        'preferred_contact_method': False, 'preferred_language': False,
        'best_time_to_contact': False, 'status': False, 'source': False,
        'lead_source_detail': False, 'tags': True, 'last_call_status': False,
        'last_intent': False, 'last_outcome': False, 'last_sms_status': False,
        'last_email_status': False, 'assigned_staff': False, 'call_route': False,
        'payment_status': False, 'invoice_id': False, 'notes': False,
        'special_instructions': False, 'stripe_customer_id': False,
        'stripe_payment_method_id': False, 'custom_fields': True,
    },
}

# People retains its established bigint primary key. A separate immutable UUID
# binds ciphertext to the row without changing any existing foreign keys.
RECORD_ID_FIELDS = {
    'people': 'encryption_record_id',
    'businesses': 'encryption_record_id',
}

# These legacy tables are scoped through the immutable business owner rather
# than a business_id column. The lookup must resolve to exactly one business.
OWNER_LINKED_TABLES = {'integrations', 'invoices'}


class ProtectedClient:
    def __init__(self, database):
        from .audit import DatabaseClient
        self.database = DatabaseClient(database)
    def __getattr__(self, name): return getattr(self.database, name)
    def table(self, name):
        return ProtectedQuery(self, name) if name in FIELDS else self.database.table(name)
    from_ = table

    def business(self, table, row):
        if table == 'businesses':
            if row.get('id') is None: raise KeyUnavailable()
            return row['id']
        if table not in OWNER_LINKED_TABLES:
            if row.get('business_id') is None: raise KeyUnavailable()
            return row['business_id']
        rows = self.database.table('businesses').select('id').eq('user_id', row.get('user_id')).limit(2).execute().data
        if len(rows or []) != 1: raise KeyUnavailable()
        return rows[0]['id']

    def decode(self, table, row, engine=None):
        row = dict(row)
        engine = engine or Envelope(self.database)
        record_id = row.get(RECORD_ID_FIELDS.get(table, 'id'))
        # The salon trigger copies the authenticated working-hours envelope.
        # Its field binding remains working_hours, even on the escalation track.
        mirrored = (table == 'staff' and row.get('escalations') is True
                    and is_encrypted(row.get('working_hours'))
                    and row.get('working_hours') == row.get('escalation_hours'))
        for field in FIELDS[table]:
            if is_encrypted(row.get(field)):
                if record_id is None: raise KeyUnavailable()
                row[field] = engine.decode(row[field], business_id=self.business(table, row),
                    resource=table, record_id=record_id, field=field)
        if mirrored:
            row['escalation_hours'] = row['working_hours']
        row.pop('security_revision', None)
        if table in RECORD_ID_FIELDS: row.pop(RECORD_ID_FIELDS[table], None)
        return row

    def encode(self, table, values, existing=None, *, engine=None):
        row = dict(values)
        engine = engine or Envelope(self.database)
        context = {**(existing or {}), **row}
        record_field = RECORD_ID_FIELDS.get(table, 'id')
        if existing is None and table in RECORD_ID_FIELDS:
            # Never accept this server-managed binding identifier from a caller.
            row[record_field] = context[record_field] = str(uuid4())
            if table == 'people':
                if row.get('tags') in (None, [], ''):
                    row.pop('tags', None)
                    context.pop('tags', None)
                for field in FIELDS['people']:
                    if field == 'tags':
                        continue
                    if field == 'custom_fields':
                        row.setdefault(field, {})
                    else:
                        row.setdefault(field, '')
                    context.setdefault(field, row[field])
        elif context.get(record_field) is None:
            row[record_field] = context[record_field] = str(uuid4())
        for field, json_column in FIELDS[table].items():
            if field in row and row[field] is not None:
                row[field] = engine.encode(row[field], json_column=json_column,
                    business_id=self.business(table, context), resource=table,
                    record_id=context[record_field], field=field)
        return row


class ProtectedQuery:
    def __init__(self, client, table, operation=None, values=None, options=None, steps=(), columns='*'):
        self.client, self.name, self.operation = client, table, operation
        self.values, self.options, self.steps, self.columns = values, options or {}, steps, columns

    def select(self, columns='*', **kwargs):
        return ProtectedQuery(self.client, self.name, 'select', options=kwargs, steps=self.steps, columns=columns)
    def insert(self, values, **kwargs): return ProtectedQuery(self.client, self.name, 'insert', deepcopy(values), kwargs)
    def upsert(self, values, **kwargs): return ProtectedQuery(self.client, self.name, 'upsert', deepcopy(values), kwargs)
    def update(self, values, **kwargs): return ProtectedQuery(self.client, self.name, 'update', deepcopy(values), kwargs)
    def delete(self, **kwargs): return ProtectedQuery(self.client, self.name, 'delete', options=kwargs)

    def __getattr__(self, name):
        if name == 'not_':
            return ProtectedQuery(self.client, self.name, self.operation, self.values, self.options, self.steps + (('not_', (), {}),), self.columns)
        def chain(*args, **kwargs):
            return ProtectedQuery(self.client, self.name, self.operation, self.values, self.options, self.steps + ((name, args, kwargs),), self.columns)
        return chain

    def filters(self, query):
        for method, args, kwargs in self.steps:
            query = getattr(query, method) if method == 'not_' else getattr(query, method)(*args, **kwargs)
        return query

    def read(self):
        columns = self.columns
        # Extra routing IDs are used only to authenticate ciphertext and removed
        # from explicit projections afterward. Do not decrypt unrequested fields.
        requested = {c.strip() for c in columns.split(',')}
        if columns != '*' and requested & FIELDS[self.name].keys():
            routing = ['id'] if self.name == 'businesses' else (
                ['user_id'] if self.name in OWNER_LINKED_TABLES else ['business_id']
            )
            columns = ','.join(dict.fromkeys([
                *columns.split(','), 'id', *routing,
                RECORD_ID_FIELDS.get(self.name, 'id'),
            ]))
        result = self.filters(self.client.database.table(self.name).select(columns, **self.options)).execute()
        engine = Envelope(self.client.database)
        def decode(row):
            decoded = self.client.decode(self.name, row, engine=engine)
            return decoded if self.columns == '*' else {k: v for k, v in decoded.items() if k in requested}
        if isinstance(result.data, list): result.data = [decode(row) for row in result.data]
        elif isinstance(result.data, dict): result.data = decode(result.data)
        return result

    def execute(self):
        if self.operation == 'select': return self.read()
        db = self.client.database
        sensitive_write = self.operation in {'insert', 'upsert', 'update'} and any(
            set(row) & FIELDS[self.name].keys() for row in (self.values if isinstance(self.values, list) else [self.values]))
        if self.operation == 'insert' and self.name in RECORD_ID_FIELDS:
            sensitive_write = True
        if not sensitive_write:
            query = getattr(db.table(self.name), self.operation)(self.values, **self.options) if self.values is not None else db.table(self.name).delete(**self.options)
            result = self.filters(query).execute()
            if isinstance(result.data, list):
                engine = Envelope(self.client.database)
                result.data = [self.client.decode(self.name, row, engine=engine) for row in result.data]
            return result
        if self.operation == 'insert':
            values = [self.client.encode(self.name, row) for row in self.values] if isinstance(self.values, list) else self.client.encode(self.name, self.values)
            result = db.table(self.name).insert(values, **self.options).execute()
        elif self.operation == 'update':
            if not self.steps: raise HTTPException(400, 'Protected update requires a record filter')
            existing = self.filters(db.table(self.name).select('*')).limit(201).execute().data or []
            if len(existing) > 200: raise HTTPException(400, 'Protected update batch is too large')
            rows = []
            for row in existing:
                values = self.client.encode(self.name, self.values, row)
                result = db.table(self.name).update(values).eq('id', row['id']).eq('security_revision', row['security_revision']).execute()
                if not result.data: raise HTTPException(409, 'Record changed; reload before retrying')
                rows.extend(result.data)
            result = SimpleNamespace(data=rows, count=None)
        else:
            # The existing application uses upsert for these tables only on ID.
            # Other conflict targets cannot safely rebind ciphertext to a row.
            if self.options.get('on_conflict', 'id') != 'id': raise HTTPException(400, 'Protected upsert requires a stable record ID')
            values = self.values if isinstance(self.values, list) else [self.values]
            if len(values) > 200: raise HTTPException(400, 'Protected upsert batch is too large')
            rows = []
            for value in values:
                if not value.get('id'): raise HTTPException(400, 'Protected upsert requires a record ID')
                existing = db.table(self.name).select('*').eq('id', value['id']).limit(1).execute().data
                encoded = self.client.encode(self.name, value, existing[0] if existing else None)
                if existing:
                    updated = db.table(self.name).update(encoded).eq('id', value['id']).eq('security_revision', existing[0]['security_revision']).execute()
                    if not updated.data: raise HTTPException(409, 'Record changed; reload before retrying')
                else:
                    updated = db.table(self.name).insert(encoded).execute()
                rows.extend(updated.data or [])
            result = SimpleNamespace(data=rows, count=None)
        engine = Envelope(self.client.database)
        result.data = [self.client.decode(self.name, row, engine=engine) for row in (result.data or [])]
        return result
