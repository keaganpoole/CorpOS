import unittest
from datetime import datetime, timezone
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch, Mock
from fastapi import HTTPException
from pydantic import ValidationError
from backend.voice_design import VoiceDesignRequest, VoiceSaveRequest, candidate_ticket, verify_ticket, design_voice, save_voice, _upload_preview, VOICE_AUDIO_QUALITY_GUIDANCE
from backend.audition_quota import LIMITS, quota_snapshot, reserve_creation

SECRET = 'test-only-signing-key'
DESCRIPTION = 'A warm adult voice with a clear American accent and thoughtful delivery.'


class MemoryDB:
    def __init__(self): self.tables = {"businesses": [{"id": 7, "name": "Acme"}]}; self.writes = []; self.lock = Lock(); self.plan = 'free'
    @property
    def rows(self): return {r["id"]: r for r in self.tables.get("created_receptionists", [])}
    def table(self, name): return Query(self, name)
    def rpc(self, name, values): return RpcQuery(self, name, values)


class RpcQuery:
    def __init__(self, db, name, values): self.db=db; self.name=name; self.values=values
    def execute(self):
        owner=self.values['target_owner']; business=self.values['target_business']; candidate=self.values['candidate_id']
        with self.db.lock:
            usage=self.db.tables.setdefault('audition_creation_usage', [])
            matching=[row for row in usage if row['user_id']==owner and row['business_id']==business and row['design_candidate_id']==candidate]
            if self.name=='nodemere_finish_audition_creation':
                if matching:
                    if self.values['completed']: matching[0]['state']='completed'
                    elif matching[0]['state']=='reserved': usage.remove(matching[0])
            elif not matching:
                month=datetime.now(timezone.utc).date().replace(day=1).isoformat()
                if sum(row['user_id']==owner and row['month_start']==month for row in usage)>=LIMITS[self.db.plan]:
                    raise RuntimeError('audition_creation_limit_reached')
                usage.append({'id':len(usage)+1,'user_id':owner,'business_id':business,
                              'design_candidate_id':candidate,'month_start':month,'state':'reserved'})
            else:
                return SimpleNamespace(data=-1)
        return SimpleNamespace(data=None)


class Query:
    def __init__(self, db, table): self.db=db; self.table=table; self.filters=[]; self.operation='select'; self.payload=None
    def select(self, *_): return self
    def eq(self, key, value): self.filters.append((key,value)); return self
    def order(self, *_ , **kwargs): return self
    def limit(self, *_): return self
    def insert(self, value): self.operation='insert'; self.payload=value; return self
    def update(self, value): self.operation='update'; self.payload=value; return self
    def execute(self):
        table=self.db.tables.setdefault(self.table, [])
        if self.operation=='insert':
            if self.payload.get('design_candidate_id') and any(r.get('design_candidate_id') == self.payload.get('design_candidate_id') and r.get('user_id') == self.payload.get('user_id') and r.get('business_id') == self.payload.get('business_id') for r in table):
                raise RuntimeError('duplicate')
            row=dict(self.payload, id=len(table)+1); table.append(row)
            self.db.writes.append((self.table, self.operation))
            return SimpleNamespace(data=[dict(row)])
        rows=[v for v in table if all(str(v.get(k))==str(value) for k,value in self.filters)]
        if self.operation=='update':
            for row in rows: row.update(self.payload)
            self.db.writes.append((self.table, self.operation))
        return SimpleNamespace(data=[dict(r) for r in rows])


class VoiceDesignTests(unittest.TestCase):
    def test_boundaries_and_script_validation(self):
        for body in ({'voice_description':'short','auto_generate_text':True},
                     {'voice_description':DESCRIPTION},
                     {'voice_description':DESCRIPTION,'auto_generate_text':True,'loudness':1.1},
                     {'voice_description':DESCRIPTION,'auto_generate_text':True,'seed':-1},
                     {'voice_description':DESCRIPTION,'auto_generate_text':True,'quality':0},
                     {'voice_description':DESCRIPTION,'auto_generate_text':True,'guidance_scale':float('nan')},
                     {'voice_description':DESCRIPTION,'auto_generate_text':True,'invented_pitch':5}):
            with self.assertRaises(ValidationError): VoiceDesignRequest(**body)

    def test_save_accepts_catalog_sized_trait_set(self):
        payload = VoiceSaveRequest(ticket=candidate_ticket('candidate',DESCRIPTION,'owner',SECRET), voice_name='Avery', traits=['one','two','three','four','five','six'])
        self.assertEqual(len(payload.traits), 6)
        with self.assertRaises(ValidationError):
            VoiceSaveRequest(ticket=candidate_ticket('candidate',DESCRIPTION,'owner',SECRET), voice_name='Avery', traits=['one','two','three','four','five','six','seven'])

    def test_ticket_is_owned_signed_and_expiring(self):
        ticket=candidate_ticket('candidate',DESCRIPTION,'owner',SECRET,now=100)
        self.assertEqual(verify_ticket(ticket,'owner',SECRET,now=200)['id'],'candidate')
        for token,owner,now in [(ticket,'other',200),(ticket+'a','owner',200),(ticket,'owner',4000)]:
            with self.assertRaises(HTTPException): verify_ticket(token,owner,SECRET,now=now)

    @patch('backend.voice_design.provider_post')
    def test_candidate_count_and_ids_follow_provider(self, post):
        post.return_value={'text':'provider text','previews':[{'generated_voice_id':str(i),'audio_base_64':'YWJj'} for i in range(2)]}
        result=design_voice(VoiceDesignRequest(voice_description=DESCRIPTION,auto_generate_text=True),api_key=SECRET,owner_id='owner')
        self.assertEqual(len(result['previews']),2)
        self.assertEqual(result['text'],'provider text')
        self.assertNotIn('text',post.call_args.args[1])
        self.assertEqual(post.call_args.kwargs.get('params'), {'output_format': 'mp3_44100_128'})
        self.assertEqual(verify_ticket(result['previews'][1]['ticket'],'owner',SECRET)['id'],'1')

    @patch('backend.voice_design.provider_post')
    def test_empty_provider_result_does_not_fake_success(self,post):
        post.return_value={'previews':[]}
        with self.assertRaises(HTTPException): design_voice(VoiceDesignRequest(voice_description=DESCRIPTION,auto_generate_text=True),api_key=SECRET,owner_id='owner')

    @patch('backend.voice_design.requests.post')
    @patch('backend.voice_design.provider_post')
    def test_preset_writes_the_entire_description_and_leaves_room_for_additional_direction(self, elevenlabs, openrouter):
        elevenlabs.return_value = {'previews': [{'generated_voice_id': 'candidate', 'audio_base_64': 'YWJj'}]}
        delivery = 'Her measured New England cadence has a gentle lift, with the easy rhythm of a woman in middle age.'
        addition = 'Leave room for a natural pause between thoughts.'
        request = VoiceDesignRequest(voice_description=DESCRIPTION, auto_generate_text=True, audition_prompt_profile={
            'age': 'Middle-aged', 'gender': 'Female', 'accents': ['New England'],
            'vibes': {'Calm': 'strong', 'Playful': 'subtle', 'Professional': 'none'},
            'delivery': 'Keep the pace steady.', 'additional_direction': addition,
        })
        for content, expected in [
            (delivery, f'{delivery} {addition}'),
            ('She has a relaxed, measured pace and a general American accent.', f'{DESCRIPTION} {addition}'),
            ('Speak like a receptionist at a front desk.', f'{DESCRIPTION} {addition}'),
            ('x' * 650, f'{DESCRIPTION} {addition}'),
        ]:
            openrouter.return_value.json.return_value = {'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]}
            result = design_voice(request, api_key=SECRET, owner_id='owner', prompt_api_key='preset-key')
            self.assertEqual(result['voice_description'], expected)
            self.assertEqual(verify_ticket(result['previews'][0]['ticket'], 'owner', SECRET)['description'], expected)
            body = elevenlabs.call_args.args[1]
            self.assertNotIn('audition_prompt_profile', body)
            self.assertEqual(body['voice_description'], f'{expected} {VOICE_AUDIO_QUALITY_GUIDANCE}')
        outgoing = openrouter.call_args.kwargs['json']
        self.assertEqual(outgoing['model'], '@preset/nodemere-audition-prompting')
        self.assertIn('Professional suggests relaxed, informal phrasing', outgoing['messages'][0]['content'])
        self.assertIn('"Professional":"none"', outgoing['messages'][-1]['content'])
        self.assertNotIn(addition, outgoing['messages'][-1]['content'])

    @patch('backend.voice_design.requests.post')
    def test_preset_budget_can_shrink_to_make_room_for_direction(self, openrouter):
        from backend.voice_design import AuditionPromptProfile, _write_audition_prompt

        profile = AuditionPromptProfile(age='Mature', gender='Male', accents=['New England'], vibes={'Calm': 'strong'}, delivery='Speak naturally.')
        opening = 'He has a New England accent and an easy rhythm. '
        delivery = opening + 'Keep a steady, natural pace. ' * 20
        openrouter.return_value.json.return_value = {'choices': [{'finish_reason': 'stop', 'message': {'content': delivery}}]}
        expanded = _write_audition_prompt(profile, DESCRIPTION, 'preset-key')
        self.assertGreater(len(expanded), 560)
        self.assertLessEqual(len(expanded), 650)
        smaller = _write_audition_prompt(profile, DESCRIPTION, 'preset-key', written_limit=567)
        self.assertNotEqual(smaller, DESCRIPTION)
        self.assertTrue(smaller.startswith(opening))
        self.assertTrue(smaller.endswith('Keep a steady, natural pace.'))
        self.assertLessEqual(len(smaller), 567)

    @patch('backend.voice_design.provider_post')
    def test_provider_prompt_limit_includes_quality_and_unicode(self, elevenlabs):
        elevenlabs.return_value = {'previews': [{'generated_voice_id': 'candidate', 'audio_base_64': 'YWJj'}]}
        request = VoiceDesignRequest(voice_description='Speak naturally. ' + '🎙' * 780, auto_generate_text=True)
        design_voice(request, api_key=SECRET, owner_id='owner')
        prompt = elevenlabs.call_args.args[1]['voice_description']
        self.assertLessEqual(len(prompt.encode('utf-16-le')) // 2, 1000)
        self.assertTrue(prompt.endswith(VOICE_AUDIO_QUALITY_GUIDANCE))

    def payload(self):
        return VoiceSaveRequest(ticket=candidate_ticket('candidate',DESCRIPTION,'owner',SECRET),voice_name='Avery',traits=['Thoughtful'])

    @patch('backend.voice_design.provider_post')
    def test_save_is_idempotent_and_uses_generated_description(self,post):
        post.return_value={'voice_id':'voice-1','preview_url':'https://example.com/preview.mp3'}
        db=MemoryDB(); args=dict(db=db,api_key=SECRET,owner_id='owner',business_id=7)
        first=save_voice(self.payload(),**args); second=save_voice(self.payload(),**args)
        self.assertEqual(first,second); self.assertEqual(post.call_count,1)
        self.assertEqual(post.call_args.args[1]['voice_description'], f'{DESCRIPTION} {VOICE_AUDIO_QUALITY_GUIDANCE}')
        row=next(iter(db.rows.values())); self.assertEqual(row['status'],'ready'); self.assertEqual(row['design_candidate_id'],'candidate')
        self.assertEqual(row['voice_preview_url'], 'https://example.com/preview.mp3')
        self.assertEqual(first['created_receptionist_id'], row['id'])
        self.assertTrue(all(table == 'created_receptionists' for table, operation in db.writes))
        self.assertEqual(db.tables['audition_creation_usage'][0]['state'], 'completed')

    @patch('backend.voice_design.provider_post')
    def test_demo_guard_releases_unspent_reservation_before_provider_save(self, post):
        db = MemoryDB()
        args = dict(db=db, api_key=SECRET, owner_id='owner', business_id=7)
        def guard():
            raise HTTPException(409, 'Demo reset requested')
        with self.assertRaises(HTTPException):
            save_voice(self.payload(), before_provider=guard, **args)
        post.assert_not_called()
        self.assertEqual(next(iter(db.rows.values()))['status'], 'draft')
        self.assertEqual(db.tables['audition_creation_usage'], [])
        post.return_value = {'voice_id': 'voice-1'}
        self.assertEqual(save_voice(self.payload(), **args)['voice_id'], 'voice-1')
        post.assert_called_once()

    def test_monthly_creation_limits_reset_and_survive_deletion(self):
        for plan, limit in LIMITS.items():
            db=MemoryDB(); db.plan=plan
            db.tables['created_receptionists']=[{'id':1,'user_id':'owner','business_id':7,'status':'ready'}]
            db.tables['audition_creation_usage']=[{'id':0,'user_id':'owner','business_id':7,
                'design_candidate_id':'old','month_start':'2000-01-01','state':'completed'}]
            self.assertEqual(quota_snapshot(db,'owner',plan)['used'],0)
            for number in range(limit): reserve_creation(db,'owner',7,f'{plan}-{number}',plan)
            db.tables['created_receptionists'].clear()
            self.assertTrue(quota_snapshot(db,'owner',plan)['capped'])
            with self.assertRaises(HTTPException) as error:
                reserve_creation(db,'owner',7,'one-more',plan)
            self.assertEqual(error.exception.detail['code'],'audition_creation_limit_reached')

    def test_concurrent_reservations_cannot_exceed_last_slot(self):
        db=MemoryDB()
        reserve_creation(db,'owner',7,'first','free')
        def attempt(candidate):
            try: reserve_creation(db,'owner',7,candidate,'free'); return True
            except HTTPException: return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(attempt,[f'candidate-{i}' for i in range(8)]))
        self.assertEqual(sum(results),1)
        self.assertEqual(quota_snapshot(db,'owner','free')['used'],2)

    def test_same_candidate_cannot_start_twice(self):
        db=MemoryDB()
        reserve_creation(db,'owner',7,'clone:contract-1','free')
        with self.assertRaises(HTTPException) as error:
            reserve_creation(db,'owner',7,'clone:contract-1','free')
        self.assertEqual(error.exception.status_code,409)
        self.assertEqual(quota_snapshot(db,'owner','free')['used'],1)

    @patch('backend.voice_design.provider_post')
    def test_uncertain_save_never_reissues_provider_creation(self,post):
        post.side_effect=HTTPException(504,'timeout')
        db=MemoryDB(); args=dict(db=db,api_key=SECRET,owner_id='owner',business_id=7)
        with self.assertRaises(HTTPException): save_voice(self.payload(),**args)
        with self.assertRaises(HTTPException) as error: save_voice(self.payload(),**args)
        self.assertEqual(error.exception.status_code,409); self.assertEqual(post.call_count,1)

    @patch('backend.voice_design.provider_post')
    def test_definitive_rejection_can_retry(self,post):
        error=HTTPException(502,'no slots'); error.provider_rejected=True
        post.side_effect=[error,{'voice_id':'voice-2'}]
        db=MemoryDB(); args=dict(db=db,api_key=SECRET,owner_id='owner',business_id=7)
        with self.assertRaises(HTTPException): save_voice(self.payload(),**args)
        self.assertEqual(save_voice(self.payload(),**args)['voice_id'],'voice-2')

    @patch('backend.voice_design.provider_post')
    def test_other_owner_cannot_save_candidate(self,post):
        with self.assertRaises(HTTPException): save_voice(self.payload(),db=MemoryDB(),api_key=SECRET,owner_id='other',business_id=8)
        post.assert_not_called()

    @patch('backend.voice_design._upload_preview', return_value='https://example.com/audition.mp3')
    @patch('backend.voice_design.upload_portrait', return_value='https://example.com/generated.png')
    @patch('backend.voice_design.provider_post', return_value={'voice_id': 'voice-portrait'})
    def test_save_preserves_generated_portrait_and_playable_audition_without_hiring(self, post, portrait, preview):
        db = MemoryDB()
        result = save_voice(self.payload(), db=db, api_key=SECRET, owner_id='owner', business_id=7)
        row = db.rows[result['created_receptionist_id']]
        self.assertEqual(row['selected_portrait_url'], 'https://example.com/generated.png')
        self.assertEqual(row['voice_preview_url'], 'https://example.com/audition.mp3')
        self.assertEqual(row['voice_id'], 'voice-portrait')
        self.assertEqual(db.tables.get('hired_receptionists', []), [])
        self.assertEqual(db.tables.get('receptionist_catalog', []), [])

    def test_preview_uses_audio_bucket_and_rejects_invalid_data(self):
        db = Mock()
        db.storage.from_.return_value.get_public_url.return_value = 'https://example.com/preview.mp3'
        self.assertEqual(_upload_preview(db, 'YWJj', owner_id='owner', candidate_id='candidate'), 'https://example.com/preview.mp3')
        db.storage.from_.assert_called_once_with('voices')
        self.assertEqual(db.storage.from_.return_value.upload.call_args.args[2]['content-type'], 'audio/mpeg')
        with self.assertRaises(HTTPException): _upload_preview(db, '!invalid!', owner_id='owner', candidate_id='candidate')


if __name__=='__main__': unittest.main()
