"""Locker-managed, demo-only invitations and individual Supabase identities."""
import base64
import hashlib
import io
import logging
import secrets
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from .authorization import current_tenant

LOG = logging.getLogger(__name__)
LEGAL_VERSION = '2026-10-28'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Invite(Strict):
    email: EmailStr
    label: str = Field(default='', max_length=100)


class Token(Strict):
    token: str = Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]+$')


class Join(Token):
    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=12, max_length=72)
    photo: str | None = Field(default=None, max_length=140000)
    legal_version: str
    terms_accepted: bool


class Password(Strict):
    password: str = Field(min_length=12, max_length=72)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clean_photo(photo):
    if not photo:
        return None
    try:
        from PIL import Image, ImageOps
        raw = base64.b64decode(photo, validate=True)
        if len(raw) > 100000:
            raise ValueError()
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 2_000_000 or image.format not in {'JPEG','PNG','WEBP'}:
                raise ValueError()
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((256, 256))
            output = io.BytesIO()
            image.save(output, format='JPEG', quality=85)
            return base64.b64encode(output.getvalue()).decode()
    except Exception:
        raise HTTPException(422, 'Choose a valid profile photo.') from None


def build_router(store):
    router = APIRouter(prefix='/api/demo/team', tags=['Demo team'])

    def owner():
        tenant = current_tenant.get()
        if not tenant or tenant.service:
            raise HTTPException(403, 'Locker owner access required.')
        config = store.table('demo_locker').select('owner_id').limit(1).execute().data or []
        if not config or str(config[0]['owner_id']) != tenant.actor_id:
            raise HTTPException(403, 'Locker owner access required.')
        return tenant.actor_id

    def call(operation, **params):
        result = store.rpc('nodemere_demo_team', {'operation': operation, **params}).execute().data
        if result is None:
            raise HTTPException(409, 'The invitation or demo workspace is unavailable.')
        return result

    @router.post('/workspace')
    def create_workspace():
        actor = owner()
        if store.table('businesses').select('id').eq('is_demo',True).eq('prospect_demo',False).limit(1).execute().data:
            raise HTTPException(409, 'A demo workspace is already connected.')
        try:
            created = store.auth.admin.create_user({
                'email':f'demo-workspace-{secrets.token_hex(12)}@example.com',
                'password':secrets.token_urlsafe(48), 'email_confirm':True,
                'app_metadata':{'nodemere_demo_principal':True}})
            principal = str(created.user.id)
        except Exception:
            raise HTTPException(503, 'Could not create the demo workspace identity.') from None
        try:
            bid = store.rpc('nodemere_create_demo_workspace', {'actor':actor,'principal':principal}).execute().data
            if bid is None:
                raise ValueError('Workspace unavailable')
            return {'business_id':bid}
        except Exception:
            try:
                existing = store.table('businesses').select('id').eq('user_id',principal).eq('is_demo',True).limit(1).execute().data
                if existing:
                    return {'business_id':existing[0]['id']}
                store.auth.admin.delete_user(principal)
            except Exception:
                LOG.warning('demo_team.workspace_cleanup.event_2')
            raise HTTPException(409, 'Could not initialize the demo workspace.') from None

    @router.get('')
    def list_team(response: Response):
        response.headers['Cache-Control'] = 'private, no-store'
        return call('list', actor=owner())

    @router.post('/invitations')
    def invite(payload: Invite):
        actor = owner()
        token = secrets.token_urlsafe(32)
        row = call('invite', actor=actor, token_digest=digest(token),
                   input={'email':str(payload.email).lower().strip(),'label':payload.label.strip()})
        return {'id':row['id'], 'token':token}

    @router.post('/invitations/{invite_id}/revoke')
    def revoke(invite_id: UUID):
        return call('revoke', actor=owner(), target=str(invite_id))

    @router.post('/reps/{rep_id}/access/{action}')
    def access(rep_id: UUID, action: str):
        if action not in {'enable','disable'}:
            raise HTTPException(422, 'Choose an access action.')
        return call(action, actor=owner(), target=str(rep_id))

    @router.post('/reps/{rep_id}/password')
    def reset_password(rep_id: UUID, payload: Password):
        checked = call('password', actor=owner(), target=str(rep_id))
        try:
            store.auth.admin.update_user_by_id(checked['id'], {'password':payload.password})
        except Exception:
            raise HTTPException(422, 'The password could not be changed. Choose a supported password.') from None
        return {'ok':True}

    @router.post('/presence')
    def presence():
        tenant = current_tenant.get()
        if not tenant or not tenant.is_demo or tenant.service:
            raise HTTPException(403, 'Demo access required.')
        return call('presence', actor=tenant.actor_id)

    @router.post('/preview')
    def preview(payload: Token):
        invitation = call('preview', token_digest=digest(payload.token))
        return {'email':invitation['email']}

    @router.post('/join')
    def join(payload: Join):
        invitation = call('preview', token_digest=digest(payload.token))
        email = str(payload.email).strip().lower()
        name = payload.name.strip()
        if email != invitation['email'] or not name or any(ord(c)<32 for c in name):
            raise HTTPException(422, 'Enter your name and the email on the invitation.')
        if not payload.terms_accepted or payload.legal_version != LEGAL_VERSION:
            raise HTTPException(422, 'Accept the current Nodemere terms to continue.')
        photo = clean_photo(payload.photo)
        marker = {'invite_id':invitation['id'], 'business_id':invitation['business_id']}
        # Only create a new Auth identity. Never confirm or modify an existing email.
        try:
            response = store.auth.admin.create_user({'email':email, 'password':payload.password,
                'email_confirm':True, 'user_metadata':{'full_name':name},
                'app_metadata':{'nodemere_demo_rep':marker}})
            actor = str(response.user.id)
        except Exception:
            raise HTTPException(409, 'Could not create this demo login. Use an unused email and a valid password.') from None
        terms = {f'nodemere_legal_acceptance_v{LEGAL_VERSION.replace("-", "_")}':{
            'accepted':True,'version':LEGAL_VERSION,'accepted_at':datetime.now(timezone.utc).isoformat(),
            'source':'demo_invitation','certified_permitted_use':True}}
        try:
            call('join', actor=actor, token_digest=digest(payload.token), input={'name':name,'photo':photo,'terms':terms})
        except Exception:
            # A lost response may have committed the membership. Reconcile before cleanup.
            try:
                rows = store.table('business_memberships').select('business_id,role,status').eq('user_id',actor).execute().data or []
                if any(str(row['business_id'])==str(invitation['business_id']) and row['status']=='active' for row in rows):
                    return {'joined':True}
                store.auth.admin.delete_user(actor)
            except Exception:
                LOG.warning('demo_team.join_cleanup.event_1')
            raise HTTPException(409, 'Could not finish the invitation. Ask your Locker owner to check your access.') from None
        return {'joined':True}

    return router
