begin;
-- Serialize selections on the existing salon business, then switch the staff flags.
create or replace function nodemere_private.guard_salon_escalations()
returns trigger language plpgsql security definer set search_path='' as $$
begin
  perform 1 from public.businesses
    where id=new.business_id and is_demo and lower(industry::text) like '%salon%'
    for no key update;
  if not found then return new; end if;

  if new.escalations is true and new.is_active is not false then
    update public.staff set escalations=false, escalation_hours='{}'::jsonb
      where business_id=new.business_id and id<>new.id and escalations is true;
    new.escalation_hours := new.working_hours;
  else
    new.escalations := false;
    new.escalation_hours := '{}'::jsonb;
  end if;
  return new;
end $$;
revoke all on function nodemere_private.guard_salon_escalations() from public,anon,authenticated,service_role;
drop trigger if exists salon_escalations on public.staff;
create trigger salon_escalations before insert or update of escalations,escalation_hours,working_hours,is_active
  on public.staff for each row execute function nodemere_private.guard_salon_escalations();

create or replace function nodemere_private.load_salon(b public.businesses, plan jsonb) returns void
language plpgsql security invoker set search_path='' as $$
declare
  profile public.businesses;
  item record;
  ids jsonb := '{}';
  inserted bigint;
  expected int;
begin
  if plan->>'template' is distinct from 'salon-v2'
     or (plan->>'business_id')::bigint is distinct from b.id
     or (plan->>'generation')::bigint is distinct from b.demo_generation
     or (plan->'profile'->>'encryption_record_id')::uuid is distinct from b.encryption_record_id
     or b.encryption_record_id is null then
    raise exception 'Demo is no longer empty or plan is stale';
  end if;
  select * into profile from jsonb_populate_record(null::public.businesses,plan->'profile');
  insert into public.services(id,business_id,user_id,name,description,category,unit,price_type,price_min,price_max,is_active,sort_order)
    select id,b.id,b.user_id,name,description,category,unit,price_type,price_min,price_max,true,sort_order
    from jsonb_populate_recordset(null::public.services,plan->'services');
  if not found then raise exception 'No salon services'; end if;
  if not b.is_demo or (select count(*) from jsonb_populate_recordset(null::public.staff,plan->'staff')
      where escalations is true) <> 1 then
    raise exception 'Choose exactly one salon escalation contact';
  end if;
  insert into public.staff(id,business_id,full_name,first_name,last_name,role,staff_type,knowledge,working_hours,escalation_hours,acknowledgements,is_active,escalations)
    select id,b.id,full_name,first_name,last_name,role,'team_member',knowledge,working_hours,escalation_hours,acknowledgements,true,coalesce(escalations,false)
    from jsonb_populate_recordset(null::public.staff,plan->'staff');
  if not found then raise exception 'No salon team'; end if;
  insert into public.people_schema(business_id,field_key,field_type,label,position,is_active,config)
    select b.id,field_key,field_type,label,position,true,config
    from jsonb_populate_recordset(null::public.people_schema,plan->'people_schema');
  insert into public.drop_ins(id,business_id,name,purpose,prompt,available_on_status,sort_order,is_active)
    select id,b.id,name,purpose,prompt,available_on_status,sort_order,true
    from jsonb_populate_recordset(null::public.drop_ins,plan->'drop_ins');
  for item in select * from jsonb_each(plan->'people') loop
    insert into public.people(business_id,user_id,encryption_record_id,first_name,last_name,phone,email,notes,
      custom_fields,created_at,street_address,city,state,zip_code,preferred_contact_method,preferred_language,
      best_time_to_contact,status,source,lead_source_detail,last_call_status,last_intent,last_outcome,
      last_sms_status,last_email_status,assigned_staff,call_route,payment_status,invoice_id,special_instructions,
      stripe_customer_id,stripe_payment_method_id)
    select b.id,b.user_id,encryption_record_id,first_name,last_name,phone,email,notes,
      custom_fields,created_at,street_address,city,state,zip_code,preferred_contact_method,preferred_language,
      best_time_to_contact,status,source,lead_source_detail,last_call_status,last_intent,last_outcome,
      last_sms_status,last_email_status,assigned_staff,call_route,payment_status,invoice_id,special_instructions,
      stripe_customer_id,stripe_payment_method_id
    from jsonb_populate_record(null::public.people,item.value) returning id into strict inserted;
    ids := ids || jsonb_build_object(item.key,inserted);
  end loop;
  insert into public.appointments(id,business_id,person_id,service_id,staff_id,date,time,duration,status,notes,custom_fields,created_at,updated_at)
    select a.id,b.id,(ids->>(x->>'person_ref'))::bigint,a.service_id,a.staff_id,a.date,a.time,a.duration,a.status,
           a.notes,a.custom_fields,a.created_at,a.updated_at
    from jsonb_array_elements(plan->'appointments') x
    cross join lateral jsonb_populate_record(null::public.appointments,x) a
    join public.services s on s.id=a.service_id and s.business_id=b.id
    join public.staff t on t.id=a.staff_id and t.business_id=b.id
    where ids ? (x->>'person_ref');
  get diagnostics expected = row_count;
  if expected=0 or expected <> jsonb_array_length(plan->'appointments') then raise exception 'Invalid appointment links'; end if;
  insert into public.call_logs(id,business_id,user_id,demo_generation,person_id,appointment_id,source,status,
    caller_name,caller_phone,direction,started_at,ended_at,created_at,duration_seconds,summary,outcome,
    transcript_jsonb,has_audio,has_user_audio,has_response_audio)
    select c.id,b.id,b.user_id,b.demo_generation,(ids->>(x->>'person_ref'))::bigint,c.appointment_id,'demo','completed',
      c.caller_name,c.caller_phone,c.direction,c.started_at,c.ended_at,c.created_at,c.duration_seconds,c.summary,
      case lower(c.outcome)
        when 'booked' then 'booked'
        when 'rescheduled' then 'modified'
        when 'modified' then 'modified'
        when 'cancelled' then 'cancelled'
        when 'transferred' then 'transferred'
        when 'no_answer' then 'no_answer'
        when 'missed' then 'missed'
        else 'info_only'
      end,
      c.transcript_jsonb,false,false,false
    from jsonb_array_elements(plan->'call_logs') x
    cross join lateral jsonb_populate_record(null::public.call_logs,x) c
    where ids ? (x->>'person_ref') and (c.appointment_id is null or exists (
      select from public.appointments a where a.id=c.appointment_id and a.business_id=b.id
       and a.person_id=(ids->>(x->>'person_ref'))::bigint));
  get diagnostics expected = row_count;
  if expected=0 or expected <> jsonb_array_length(plan->'call_logs') then raise exception 'Invalid call links'; end if;
  update public.businesses set name=profile.name,industry=profile.industry,phone=profile.phone,email=profile.email,
    address=profile.address,city=profile.city,state=profile.state,zip=profile.zip,website=profile.website,
    about_us=profile.about_us,policies=profile.policies,faq=profile.faq,business_hours=profile.business_hours,
    business_timezone=profile.business_timezone,people_field_config=plan->'people_field_config',
    updated_at=now(),demo_state='active' where id=b.id;
end $$;

commit;
