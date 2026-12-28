// What a DK hitter log looks like when it is sent.

export const isDk = doc => doc.kind === 'dk';

export function dkSubmission(doc) {
  return {
    kind: 'dk', client_id: doc.id, revision: doc.rev, scorer_name: doc.scorerName || '', is_final: !!doc.final,
    session: { date: doc.setup.date, level: doc.setup.level, ended_at: doc.endedAt || null },
    turns: doc.turns.map(t => ({ at: t.at, player_id: t.player.id, name: t.player.name, bat_length: t.bat })),
  };
}
