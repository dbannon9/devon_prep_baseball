import { createClient } from 'npm:@supabase/supabase-js@2';
import { handle } from './handler.js';

// Both are provided to every edge function by Supabase.
const client = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!, {
  auth: { persistSession: false },
});

function check<T>({ data, error }: { data: T; error: unknown }): T {
  if (error) throw error;
  return data;
}

const db = {
  async findCode(hash: string) {
    return check(await client.from('scorer_codes').select('id, label, level').eq('code_hash', hash).eq('active', true).maybeSingle());
  },
  // Current players only, and only what the scorer needs.
  async roster() {
    const now = new Date();
    const seniorYear = now.getUTCFullYear() + (now.getUTCMonth() >= 8 ? 1 : 0);
    const rows = check(await client.from('players')
      .select('id, first_name, last_name, roster, bats, throws, pitcher, pos_1, gc_name_with_number_1')
      .gte('grad_year', seniorYear).lte('grad_year', seniorYear + 3).order('last_name')) ?? [];
    return rows.map(({ gc_name_with_number_1: gc, ...p }) => ({ ...p, num: /#(\d+)/.exec(gc ?? '')?.[1] ?? null }));
  },
  async opponents() { return check(await client.rpc('scorer_opponents')); },
  // deno-lint-ignore no-explicit-any
  async submit(b: any, codeId: number) {
    return check(await client.rpc('scorer_submit', {
      p_client_id: b.client_id, p_code_id: codeId, p_scorer_name: String(b.scorer_name ?? '').slice(0, 80) || null,
      p_revision: b.revision, p_is_final: b.is_final === true, p_document: b.document, p_rows: b.rows,
    }));
  },
  // deno-lint-ignore no-explicit-any
  async submitDk(b: any, codeId: number) {
    return check(await client.rpc('dk_log_submit', {
      p_client_id: b.client_id, p_code_id: codeId, p_recorded_by: String(b.scorer_name ?? '').slice(0, 80) || null,
      p_revision: b.revision, p_is_final: b.is_final === true, p_session_date: b.session.date,
      p_ended_at: b.session.ended_at, p_turns: b.turns,
    }));
  },
};

Deno.serve((req) => handle(req, db));
