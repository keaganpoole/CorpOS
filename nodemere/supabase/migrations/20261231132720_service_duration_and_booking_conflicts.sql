-- Authoritative, optional duration for services that can be booked.
-- Existing services and appointments are not rewritten.
ALTER TABLE public.services
    ADD COLUMN IF NOT EXISTS duration_minutes integer;

ALTER TABLE public.services
    ADD CONSTRAINT services_duration_minutes_check
    CHECK (duration_minutes IS NULL OR duration_minutes BETWEEN 1 AND 1440);

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA extensions;
SET LOCAL search_path = public, extensions, pg_catalog;

-- The calendar stores local date/time separately; use a half-open interval so
-- an appointment ending at 11:00 and one beginning at 11:00 are compatible.
-- This is a database exclusion constraint, not a check-then-write race.
ALTER TABLE public.appointments
    ADD CONSTRAINT appointments_active_slot_time_check
    CHECK (
        staff_id IS NULL OR business_id IS NULL
        OR lower(coalesce(status, '')) IN ('cancelled','completed','missed')
        OR time ~ '^([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?$'
    );

ALTER TABLE public.appointments
    ADD CONSTRAINT appointments_staff_slot_exclusion
    EXCLUDE USING gist (
        business_id WITH =,
        staff_id WITH =,
        (
            CASE WHEN time ~ '^([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?$' THEN
                tsrange(
                    date + make_time(substring(time,1,2)::integer, substring(time,4,2)::integer, 0),
                    date + make_time(substring(time,1,2)::integer, substring(time,4,2)::integer, 0)
                         + make_interval(mins => CASE WHEN coalesce(duration,0) <= 0 THEN 30 ELSE least(duration,1440) END),
                    '[)'
                )
            END
        ) WITH &&
    ) WHERE (business_id IS NOT NULL AND staff_id IS NOT NULL
             AND lower(coalesce(status, '')) NOT IN ('cancelled','completed','missed'));
